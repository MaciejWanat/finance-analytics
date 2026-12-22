"""Intraday quotes for the "1D", "1T" and "1M" ranges (D-070, D-097).

Three sources fill `intraday_quotes`:
- 5-minute bars from Yahoo for the held tickers, FX pairs, the S&P 500 and the US twins of European ETFs
  (`live.live_symbols`, D-091, D-113), pre-market and post-market included, over the last
  5 days (so Monday morning still has Friday's last price). Online, the live feed (`market.feed`) fetches them
  when it starts and every 15 minutes while some market trades; offline only on an explicit request (the
  "Pobierz dzisiejsze notowania" button, D-031);
- hourly bars of the same symbols over the last 40 days (D-097), for 1T and 1M: online when the feed starts and
  every 6 hours, offline on request. Each is saved at the moment its hour ends and never replaces a finer row;
- every live quote (`live.store_quotes`), at most one row per ticker and minute, so the chart reaches "now".

Rows older than 40 days are dropped; past 10 days only the rows on a full or half hour stay, which is all 1T and 1M
read.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Protocol

import pandas as pd

from finance_analytics.config import Settings
from finance_analytics.db import connect, migrate
from finance_analytics.market.closes import fill as fill_left_out_days
from finance_analytics.market.hours import US, has_post_market
from finance_analytics.market.network import require_online
from finance_analytics.market.yahoo import MINOR_UNITS, YahooRateLimitError

KEEP = timedelta(days=40)  # 1M and the days before it (D-097)
KEEP_FINE = timedelta(days=10)  # 5-minute rows and live quotes; older ones are thinned to full and half hours
WORKERS = 4
FIVE_MINUTES, HOURLY = "5m", "1h"
HOURLY_DAYS = 40
COARSE_MINUTES = ("00", "30")  # what stays of the fine rows past KEEP_FINE, and all that 1T and 1M read

Bar = tuple[datetime, float]  # (moment in UTC, price in the main currency unit)
Lookup = Callable[[str, datetime], Bar | None]  # (ticker, moment) -> its last quote at or before the moment


class BarClient(Protocol):
    def bars(self, ticker: str, interval: str = FIVE_MINUTES) -> list[Bar]: ...


def bar_ends(starts: pd.DatetimeIndex, length: timedelta, now: datetime) -> pd.DatetimeIndex:
    """When each bar's close was the price: the next bar's start, at most `length` after its own, never after `now`
    (the current bar's close is the latest price). Yahoo's US hourly bars start at 9:30, so the one before 16:00 is
    half an hour long."""
    if starts.empty:
        return starts
    ends = pd.Series(starts + length, index=starts)
    nexts = pd.Series(starts[1:].append(pd.DatetimeIndex([starts[-1] + length])), index=starts)
    ends = ends.where(ends <= nexts, nexts)
    ends = ends.where(ends <= pd.Timestamp(now), pd.Timestamp(now))
    return pd.DatetimeIndex(ends.to_numpy(), tz=starts.tz)


def with_us_close(ticker: str, bars: list[Bar], now: datetime) -> list[Bar]:
    """5-minute bars with the closing price at the moment of the US close. A bar is kept at its start (D-070), so the
    one at 22:00 in Warsaw is the first of the post-market, yet it stood for the close wherever the price at that
    moment was looked up, first of all in the estimate of D-113. The last bar of each finished session takes its place
    (D-131). In Europe nothing trades after the closing auction; a currency and an index have no close here."""
    if not has_post_market(ticker):
        return bars
    last: dict[date, Bar] = {}  # New York day -> the last bar of its regular session
    for bar in sorted(bars):
        local = bar[0].astimezone(US.tz)
        if US.is_trading_day(local.date()) and US.opens <= local.time() < US.closes(local.date()):
            last[local.date()] = bar
    ends = {datetime.combine(day, US.closes(day), tzinfo=US.tz).astimezone(UTC): price
            for day, (_, price) in last.items()}
    ends = {moment: price for moment, price in ends.items() if moment <= now}
    return [bar for bar in bars if bar[0] not in ends] + list(ends.items())


class YahooBarClient:
    """5-minute bars of the last 5 days, or hourly bars of the last 40 days (D-097), pre-market and post-market
    included. A 5-minute bar keeps its start (D-070); an hourly one gets the moment it ends (`bar_ends`)."""

    def bars(self, ticker: str, interval: str = FIVE_MINUTES) -> list[Bar]:
        import yfinance as yf
        from yfinance.exceptions import YFPricesMissingError, YFRateLimitError

        try:
            handle = yf.Ticker(ticker)
            # raise_errors: a ticker without bars raises here instead of yfinance logging an error to the console
            if interval == HOURLY:
                since = (datetime.now(UTC) - timedelta(days=HOURLY_DAYS)).date()
                frame = handle.history(start=since, interval="1h", prepost=True, auto_adjust=False, raise_errors=True)
            else:
                frame = handle.history(period="5d", interval="5m", prepost=True, auto_adjust=False,
                                       raise_errors=True)
            meta = handle.history_metadata or {}
        except YFRateLimitError as exc:
            raise YahooRateLimitError(f"{ticker}: Yahoo rate limit") from exc
        except YFPricesMissingError:
            return []
        if frame is None or frame.empty or "Close" not in frame:
            return []
        divisor = MINOR_UNITS.get(meta.get("currency"), (None, 1.0))[1]
        closes = frame["Close"].dropna()
        moments = pd.DatetimeIndex(closes.index).tz_convert(UTC)
        if interval == HOURLY:
            moments = bar_ends(moments, timedelta(hours=1), datetime.now(UTC))
        return [(moment.to_pydatetime(), float(price) / divisor) for moment, price in zip(moments, closes, strict=True)]


@dataclass
class IntradayReport:
    tickers: int = 0
    rows: int = 0
    missing: list[str] = field(default_factory=list)


def _minute(moment: datetime) -> str:
    return moment.astimezone(UTC).replace(second=0, microsecond=0).isoformat()


def store_bars(conn: sqlite3.Connection, rows: Iterable[tuple[str, datetime, float]], now: datetime, *,
               replace: bool = True, prune: bool = True) -> int:
    """Save (ticker, moment, price) rows; the newest price wins within a minute, unless `replace=False` (hourly bars:
    a finer row at the same minute stays). Drops rows older than 40 days, and past 10 days those not on a full or half
    hour (D-097), unless `prune=False`: live quotes come every second and leave that to the next fetch (D-111)."""
    data = [(ticker, _minute(moment), price) for ticker, moment, price in rows if price == price and price > 0]
    verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
    conn.executemany(f"{verb} INTO intraday_quotes (ticker, ts, price) VALUES (?, ?, ?)", data)
    if prune:
        conn.execute("DELETE FROM intraday_quotes WHERE ts < ?", (_minute(now - KEEP),))
        conn.execute("DELETE FROM intraday_quotes WHERE ts < ? AND substr(ts, 15, 2) NOT IN (?, ?)",
                     (_minute(now - KEEP_FINE), *COARSE_MINUTES))
    conn.commit()
    return len(data)


def update_intraday(
    settings: Settings,
    symbols: list[str],
    *,
    manual: bool = False,
    client: BarClient | None = None,
    now: datetime | None = None,
    hourly: bool = False,
) -> IntradayReport:
    """Fetch the 5-minute bars of `symbols`, and with `hourly` their hourly bars too (D-097). Automatic callers need
    online mode; `manual=True` is the user's explicit request and works offline too (D-031). Raises
    `YahooRateLimitError` when Yahoo refuses."""
    if not manual:
        require_online(settings)
    now = now or datetime.now(UTC)
    client = client or YahooBarClient()
    if not symbols:
        return IntradayReport()
    jobs = [(ticker, FIVE_MINUTES) for ticker in symbols] + ([(t, HOURLY) for t in symbols] if hourly else [])

    def one(job: tuple[str, str]) -> tuple[str, str, list[Bar] | None, Exception | None]:
        ticker, interval = job
        try:
            return ticker, interval, client.bars(ticker, interval), None
        except Exception as exc:  # one bad ticker must not stop the others
            return ticker, interval, None, exc

    with ThreadPoolExecutor(max_workers=min(WORKERS, len(jobs))) as pool:
        results = list(pool.map(one, jobs))
    limited = next((exc for *_, exc in results if isinstance(exc, YahooRateLimitError)), None)
    with closing(connect(settings.db_path)) as conn:
        migrate(conn)
        stored = sum(
            store_bars(conn, [(ticker, moment, price) for ticker, interval, bars, _ in results if interval == kind
                              for moment, price in (with_us_close(ticker, bars or [], now) if kind == FIVE_MINUTES
                                                    else bars or [])], now, replace=kind == FIVE_MINUTES)
            for kind in (FIVE_MINUTES, HOURLY)
        )
        fill_left_out_days(conn)  # a day Yahoo's daily prices leave out ends with its last quote (D-130)
        # Last, so a page that sees the new revision also sees every bar.
        conn.execute("UPDATE intraday_revision SET revision = revision + 1")
        conn.commit()
    if limited is not None:
        raise limited
    found = {ticker for ticker, _, bars, _ in results if bars}
    missing = sorted(set(symbols) - found)
    return IntradayReport(tickers=len(symbols) - len(missing), rows=stored, missing=missing)


def read_intraday(db_path, start: datetime, end: datetime, *, coarse_before: datetime | None = None,
                  lookback: timedelta = timedelta(days=5)) -> pd.DataFrame:
    """Quotes from `lookback` before `start` (the last price before a market opens) to `end`, as a wide frame:
    UTC moments x tickers. Empty when nothing is saved. `coarse_before`: before that moment only the rows on a full
    or half hour, enough for a chart every hour (1T, 1M, D-097) and a few times fewer rows."""
    sql = "SELECT ticker, ts, price FROM intraday_quotes WHERE ts >= ? AND ts <= ?"
    params: tuple = (_minute(start - lookback), end.astimezone(UTC).isoformat())
    if coarse_before is not None:
        sql += " AND (ts >= ? OR substr(ts, 15, 2) IN (?, ?))"
        params += (_minute(coarse_before), *COARSE_MINUTES)
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            frame = pd.read_sql_query(sql, conn, params=params)
        except (sqlite3.OperationalError, pd.errors.DatabaseError):  # table not there yet
            return pd.DataFrame()
    if frame.empty:
        return pd.DataFrame()
    frame["ts"] = pd.to_datetime(frame["ts"], utc=True, format="ISO8601")
    # One row per ticker and minute (the primary key), so a plain pivot: `pivot_table` took most of the time of this
    # read, which every live redraw does for the current hour (D-117).
    return frame.pivot(index="ts", columns="ticker", values="price").sort_index()


@contextmanager
def quote_lookup(db_path) -> Iterator[Lookup]:
    """Single saved quotes by ticker and moment, each read once: a few index lookups instead of a frame of everything
    (the estimate of D-113 needs the price at each European and US close)."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        read: dict[tuple[str, str], Bar | None] = {}

        def lookup(ticker: str, moment: datetime) -> Bar | None:
            key = ticker, _minute(moment)
            if key not in read:
                try:
                    row = conn.execute("SELECT ts, price FROM intraday_quotes WHERE ticker = ? AND ts <= ? "
                                       "ORDER BY ts DESC LIMIT 1", key).fetchone()
                except sqlite3.OperationalError:  # table not there yet
                    row = None
                read[key] = (datetime.fromisoformat(row[0]), float(row[1])) if row else None
            return read[key]

        yield lookup


def version(db_path, before: datetime) -> tuple[int, str | None]:
    """(fetches so far, the newest moment before `before`): changes when a fetch adds or corrects quotes, so a page
    can keep the older ones in its cache (D-097, D-111). `before`: live quotes are saved only after it."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            return tuple(conn.execute(
                "SELECT (SELECT revision FROM intraday_revision), MAX(ts) FROM intraday_quotes WHERE ts < ?",
                (before.astimezone(UTC).isoformat(),)).fetchone())
        except sqlite3.OperationalError:  # a table is not there yet
            return 0, None


def coverage(db_path, start: datetime, end: datetime) -> datetime | None:
    """The newest saved quote within [start, end], or None: tells the page whether 1D has data."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            value = conn.execute(
                "SELECT MAX(ts) FROM intraday_quotes WHERE ts >= ? AND ts <= ?",
                (_minute(start), end.astimezone(UTC).isoformat()),
            ).fetchone()[0]
        except sqlite3.OperationalError:
            return None
    return datetime.fromisoformat(value) if value else None
