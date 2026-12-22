"""The portfolio during one day, every 5 minutes, for the "1D" range (D-070), and over several days every hour, for
"1T" and "1M" (D-097). Pure functions of their inputs.

The day's holdings are the rows of the daily valuation (`Valuation.daily`) on that day. Each row moves with its
instrument's price and its currency's rate *relative to the end of the window*:

    value(t) = value at the end of the day x price(t) / price(end) x rate(t) / rate(end)

so the last point is exactly the daily valuation, and so the "Dzisiaj" tile. Before an exchange opens, its
instruments stay at the last price before (the previous close); bonds and cash in PLN stay flat; cash in a
foreign currency moves with the rate only. An instrument without intraday quotes stays flat and is reported.
Simplification: the holdings at the end of the day apply all day, so a trade during the day makes no jump.

Over several days (`span_values`) each moment holds the rows of its own day, and a row moves relative to the end of
its *anchor*, its last day in the span, at the price and rate of that day's valuation:

    value(t) = qty of the moment's day x price(anchor) x rate(anchor)
               x price(t) / price(anchor end) x rate(t) / rate(anchor end)

That is the market value (prices and rates of the moment) in the units of the anchor's valuation: continuous over
midnights while nothing is traded, and the last point is the daily valuation again. Anchoring every day on its own
close (closes and NBP rates) would make the line jump at every midnight by the gap between them and the market. The
first point is the market value too; `pinned` moves it onto the period's base close (D-097). A row without quotes
falls back to its daily values (a step at midnight).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from finance_analytics.market.hours import NEW_YORK, closing_time, previous_trading_day
from finance_analytics.portfolio.returns import at_risk, twr_index
from finance_analytics.portfolio.valuation import Valuation

STEP = "5min"
HOURLY = "1h"  # 1T and 1M (D-097)
FX_TICKER = "{currency}PLN=X"
ROW_COLUMNS = ["ts", "account", "kind", "symbol", "asset_class", "currency", "value_pln", "fx_pln", "px_pln",
               "rate_pln", "fx_move", "px_move"]


@dataclass(frozen=True)
class DayWindow:
    """The span of one "1D" chart: from `start` to `end` (aware), measured from the close of `base`."""

    day: pd.Timestamp  # the day in the daily valuation (the "Dzisiaj" tile's day or session)
    base: pd.Timestamp  # the daily close it is compared with
    start: datetime
    end: datetime  # the end of the day, or now while it lasts
    until: datetime  # the end of the day even while it lasts: the chart's x-axis runs to here
    # The last daily close in the day's result (`today.Today.until`): the period "1D" ends there (D-124). None: now.
    last: pd.Timestamp | None = None


def day_window(day: pd.Timestamp, *, by_us_session: bool, now: datetime) -> DayWindow:
    """Calendar day: midnight to midnight (local). US session (D-067): from the previous session's close to the end
    of the session's calendar day, so moves between sessions count towards it, as on the tile. Before the next open
    that day is over, and the morning after it is not in its result (`last`)."""
    local = now.astimezone().tzinfo
    midnight = datetime.combine(day.date(), datetime.min.time(), tzinfo=local)
    until = midnight + timedelta(days=1)
    if by_us_session:
        base = previous_trading_day(day.date())
        start = datetime.combine(base, closing_time(base), tzinfo=NEW_YORK).astimezone(local)
    else:
        base, start = (day - pd.Timedelta(days=1)).date(), midnight
    return DayWindow(day, pd.Timestamp(base), start, min(now.astimezone(local), until), until,
                     last=day if by_us_session else None)


@dataclass
class Intraday:
    # long: ts (aware, local), account, kind, symbol, asset_class, currency, value_pln; fx_pln: the foreign rows'
    # value moved by the rate only; px_pln / rate_pln: every row moved by its price only / its rate only;
    # fx_move / px_move: what the rate alone / the price alone changed since the moment before, with the row's holdings
    rows: pd.DataFrame
    missing: list[str] = field(default_factory=list)  # instruments without intraday quotes (kept flat)

    @property
    def total(self) -> pd.Series:
        return self.rows.groupby("ts")["value_pln"].sum()

    @property
    def fx_part(self) -> pd.Series:
        """What the foreign holdings gained or lost on exchange rates alone since the window start (PLN): each
        moment's rate change times what was held then, added up."""
        return self.rows.groupby("ts")["fx_move"].sum().cumsum()

    def fx_by_currency(self) -> pd.Series:
        """`fx_part` at the last moment, per currency."""
        foreign = self.rows[self.rows["currency"] != "PLN"]
        return foreign.groupby("currency")["fx_move"].sum()

    def split(self, flows: pd.Series | None = None) -> pd.DataFrame:
        """Return since the window start, split like the daily attribution (D-023): total, price (instrument prices
        alone), fx (exchange rates alone) and other (what is left: the two moving together).

        Within one day (no `flows`): each part's growth since the first moment. Over several days (`flows`, by date,
        D-097) the parts are chained moment by moment, as TWR: each step's price and rate changes over the value
        before it plus the flows that enter with the step."""
        if flows is None:
            sums = self.rows.groupby("ts")[["value_pln", "px_pln", "rate_pln"]].sum()
            if sums.empty:
                return pd.DataFrame(columns=["total", "price", "fx", "other"])
            growth = sums / sums.iloc[0]
            other = growth["value_pln"] / (growth["px_pln"] * growth["rate_pln"])
            return pd.DataFrame({"total": growth["value_pln"], "price": growth["px_pln"], "fx": growth["rate_pln"],
                                 "other": other}) - 1
        sums = self.rows.groupby("ts")[["value_pln", "px_move", "fx_move"]].sum()
        if sums.empty:
            return pd.DataFrame(columns=["total", "price", "fx", "other"])
        base, _ = at_risk(sums["value_pln"].shift(1), moment_flows(sums.index, flows))  # as TWR (D-122)
        valid = base > 0
        price = (1 + (sums["px_move"] / base).where(valid, 0.0).fillna(0.0)).cumprod()
        fx = (1 + (sums["fx_move"] / base).where(valid, 0.0).fillna(0.0)).cumprod()
        total = twr_index(sums["value_pln"], moment_flows(sums.index, flows))
        return pd.DataFrame({"total": total, "price": price, "fx": fx, "other": total / (price * fx)}) - 1

    def by(self, column: str) -> pd.DataFrame:
        """Value per part (account, asset class, symbol, currency): moments x parts."""
        return self.rows.pivot_table(index="ts", columns=column, values="value_pln", aggfunc="sum").fillna(0.0)


def _ratios(quotes: pd.DataFrame, columns: list[str], times: pd.DatetimeIndex) -> pd.DataFrame:
    """price(t) / price(end) per column at `times` (UTC), from the last quote at or before each moment; 1.0 where
    nothing is known."""
    if quotes.empty or not columns:
        return pd.DataFrame(1.0, index=times, columns=columns)
    known = quotes.reindex(columns=columns)
    asof = known.reindex(known.index.union(times)).sort_index().ffill().reindex(times)
    asof = asof.bfill()  # before the first quote: the earliest one known (rare: bars cover 5 days)
    return (asof / asof.iloc[-1]).fillna(1.0)


@dataclass(frozen=True)
class _DayFactors:
    """The day's rows and what moves each of them: price(t) / price(end) and rate(t) / rate(end), rows x moments."""

    rows: pd.DataFrame  # the day's rows of the daily valuation, with their tickers
    times: pd.DatetimeIndex  # UTC
    held: list[str]  # the tickers of the positions
    p: np.ndarray
    r: np.ndarray
    in_rate: np.ndarray  # per row: a foreign currency that moves with its rate


def _day_factors(v: Valuation, window: DayWindow, quotes: pd.DataFrame) -> _DayFactors | None:
    rows = v.daily[v.daily["date"] == window.day].copy()
    if rows.empty:
        return None
    start, end = pd.Timestamp(window.start).tz_convert("UTC"), pd.Timestamp(window.end).tz_convert("UTC")
    times = pd.date_range(start.ceil(STEP), end, freq=STEP)
    times = times.union(pd.DatetimeIndex([start, end])).unique()

    tickers = v.lots.drop_duplicates("symbol").set_index("symbol")["ticker"]
    rows["ticker"] = rows["symbol"].map(tickers).where(rows["kind"] == "position")
    held = sorted(t for t in rows["ticker"].dropna().unique())
    currencies = sorted(c for c in rows["currency"].dropna().unique() if c != "PLN")
    fx_columns = [FX_TICKER.format(currency=c) for c in currencies]
    price = _ratios(quotes, held, times)
    rate = _ratios(quotes, fx_columns, times)
    rate.columns = currencies
    # Every row times every moment at once (rows x moments), laid out row by row: a frame per row cost a
    # millisecond each, on every live redraw of 1D (D-071).
    ones = np.ones(len(times))
    p = np.vstack([price[t].to_numpy() if isinstance(t, str) else ones for t in rows["ticker"]])
    in_rate = rows["currency"].isin(rate.columns).to_numpy()
    r = np.vstack([rate[c].to_numpy() if ok else ones for c, ok in zip(rows["currency"], in_rate, strict=True)])
    return _DayFactors(rows, times, held, p, r, in_rate)


def day_total(v: Valuation, window: DayWindow, quotes: pd.DataFrame, *,
              leave_out: frozenset[str] = frozenset()) -> pd.Series:
    """`intraday_values(...).total` without the rows of the accounts (aliases) in `leave_out`, and without laying out
    the rows: the sparkline of "Dzisiaj" in every period, on every new price (D-117). Empty without rows that day."""
    factors = _day_factors(v, window, quotes if not quotes.empty else pd.DataFrame())
    if factors is None:
        return pd.Series(dtype=float)
    keep = ~factors.rows["account"].isin(leave_out).to_numpy()
    value = factors.rows["value_pln"].to_numpy(dtype=float)[keep, None]
    moments = factors.times.tz_convert(window.start.tzinfo)
    return pd.Series((value * factors.p[keep] * factors.r[keep]).sum(axis=0), index=moments, name="value_pln")


def intraday_values(v: Valuation, window: DayWindow, quotes: pd.DataFrame) -> Intraday:
    """`quotes`: UTC moments x tickers (prices in the main unit, FX as 'USDPLN=X'), e.g. `intraday.read_intraday`."""
    quotes = quotes if not quotes.empty else pd.DataFrame()
    factors = _day_factors(v, window, quotes)
    if factors is None:
        return Intraday(pd.DataFrame(columns=ROW_COLUMNS))
    rows, times, held, p, r, in_rate = (factors.rows, factors.times, factors.held, factors.p, factors.r,
                                        factors.in_rate)
    missing = sorted(set(rows.loc[rows["ticker"].isin([t for t in held if quotes.empty or t not in quotes.columns
                                                       or quotes[t].dropna().empty]), "symbol"]))
    value = rows["value_pln"].to_numpy(dtype=float)[:, None]
    n = len(times)

    def each(column: str) -> np.ndarray:
        return np.repeat(rows[column].to_numpy(), n)

    def steps(matrix: np.ndarray) -> np.ndarray:
        return np.diff(matrix, axis=1, prepend=matrix[:, :1])

    frame = pd.DataFrame({
        "ts": times.tz_convert(window.start.tzinfo)[np.tile(np.arange(n), len(rows))],
        "account": each("account"), "kind": each("kind"), "symbol": each("symbol"),
        "asset_class": each("asset_class"), "currency": each("currency"),
        "value_pln": (value * p * r).ravel(),
        "fx_pln": np.where(in_rate[:, None], value * r, 0.0).ravel(),
        "px_pln": (value * p).ravel(), "rate_pln": (value * r).ravel(),
        "fx_move": np.where(in_rate[:, None], value * steps(r), 0.0).ravel(),
        "px_move": (value * steps(p)).ravel(),
    })
    return Intraday(frame, missing)


# ------------------------------------------------------------------------------------- several days (D-097)

def moment_days(moments: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """The day each (aware, local) moment belongs to, as naive dates: midnight closes the day before it."""
    return (moments - pd.Timedelta(microseconds=1)).normalize().tz_localize(None)


def moment_flows(moments: pd.DatetimeIndex, flows: pd.Series) -> pd.Series:
    """Deposits (+) and withdrawals (−) by date, put at the first moment of their day: the holdings at the end of a
    day apply all day, so its flows are in the value from that moment on. The first moment's own day is the base:
    its flows are in the starting value already."""
    days = moment_days(moments)
    per_day = flows.groupby(level=0).sum() if len(flows) else pd.Series(dtype=float)
    amounts = per_day.reindex(days).fillna(0.0).to_numpy(dtype=float)
    amounts = np.where(~days.duplicated(), amounts, 0.0)
    if len(amounts):
        amounts[0] = 0.0
    return pd.Series(amounts, index=moments)


def moment_index(values: pd.Series, flows: pd.Series) -> pd.Series:
    """TWR growth over moments, 1.0 at the first (D-097), with the flows of `moment_flows`."""
    return twr_index(values, moment_flows(values.index, flows))


def pinned(series: pd.Series, first: float, last: float | None = None) -> pd.Series:
    """`series` plus a correction that fades out linearly in time, so it starts at `first` (and ends at `last`, else
    where it ends). The hourly curves are market values; the period starts at its base close, valued at the
    session's close and the NBP rate, a few tenths of a percent apart (D-097). Spread over the period, the gap
    is invisible, and the curve starts where the period's figures start."""
    if len(series) < 2:
        return series.astype(float)
    elapsed = (series.index - series.index[0]) / (series.index[-1] - series.index[0])
    weight = np.asarray(elapsed, dtype=float)
    end_gap = 0.0 if last is None else last - float(series.iloc[-1])
    return series.astype(float) + (first - float(series.iloc[0])) * (1 - weight) + end_gap * weight


@dataclass(frozen=True)
class Span:
    """Several days every hour (1T, 1M): from the end of `first` (the period's base close) to `end`."""

    first: pd.Timestamp  # the period's base day
    start: datetime  # local midnight after it
    end: datetime  # now, or the end of the last day of the valuation


def span_window(first: pd.Timestamp, last: pd.Timestamp, now: datetime) -> Span:
    local = now.astimezone().tzinfo
    start = datetime.combine((first + pd.Timedelta(days=1)).date(), datetime.min.time(), tzinfo=local)
    until = datetime.combine((last + pd.Timedelta(days=1)).date(), datetime.min.time(), tzinfo=local)
    return Span(first, start, min(now.astimezone(local), until))


def span_values(v: Valuation, span: Span, quotes: pd.DataFrame, step: str = HOURLY) -> Intraday:
    """The portfolio every `step` over `span` (D-097); see the module docstring. `quotes` as in `intraday_values`."""
    local = span.start.tzinfo
    start, end = pd.Timestamp(span.start).tz_convert("UTC"), pd.Timestamp(span.end).tz_convert("UTC")
    if end <= start:
        return Intraday(pd.DataFrame(columns=ROW_COLUMNS))
    times = pd.date_range(start, end, freq=step).union(pd.DatetimeIndex([start, end])).unique()
    days = moment_days(times.tz_convert(local))
    rows = v.daily[(v.daily["date"] >= span.first) & (v.daily["date"] <= days.max())].copy()
    if rows.empty:
        return Intraday(pd.DataFrame(columns=ROW_COLUMNS))

    tickers = v.lots.drop_duplicates("symbol").set_index("symbol")["ticker"]
    rows["ticker"] = rows["symbol"].map(tickers).where(rows["kind"] == "position")
    currencies = {c: FX_TICKER.format(currency=c) for c in rows["currency"].dropna().unique() if c != "PLN"}
    rows["fx_ticker"] = rows["currency"].map(currencies)
    # Each holding's anchor: its last day in the span, and the price and rate its valuation used that day.
    key = ["account_id", "kind", "symbol", "currency"]
    rows["anchor"] = rows.groupby(key, dropna=False)["date"].transform("max")
    anchors = rows[rows["date"] == rows["anchor"]].drop_duplicates(key)[key + ["price", "fx"]]
    rows = rows.merge(anchors.rename(columns={"price": "price_a", "fx": "fx_a"}), on=key, how="left")
    anchor_days = pd.DatetimeIndex(rows["anchor"].unique())
    ends = (anchor_days + pd.Timedelta(days=1)).tz_localize(local).tz_convert("UTC")
    ends = pd.DatetimeIndex([min(moment, end) for moment in ends])
    rows["m_a"] = rows["anchor"].map(dict(zip(anchor_days, times.get_indexer(ends), strict=True)))

    known = quotes if not quotes.empty else pd.DataFrame()
    columns = sorted({t for t in rows["ticker"].dropna()} | {t for t in rows["fx_ticker"].dropna()})
    have = [c for c in columns if c in known.columns and known[c].notna().any()]
    if have:
        frame = known[have]
        asof = frame.reindex(frame.index.union(times)).sort_index().ffill().reindex(times).bfill()
        matrix = asof.to_numpy(dtype=float)
    else:
        matrix = np.ones((len(times), 0))
    where = {c: i for i, c in enumerate(have)}

    moments = pd.DataFrame({"m": np.arange(len(times)), "date": days})
    long = rows.merge(moments, on="date")
    m, m_a = long["m"].to_numpy(), long["m_a"].to_numpy()
    previous = np.maximum(m - 1, 0)
    value = long["value_pln"].to_numpy(dtype=float)

    def factor(column: str, own: str, anchor: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(at the moment, at the moment before, at the anchor's end) per long row: the quote over its anchor-end
        quote times the anchor's valuation over the day's; 1.0 throughout without quotes (the daily value)."""
        idx = long[column].map(where).to_numpy(dtype=float)
        ok = ~np.isnan(idx)
        i = np.where(ok, idx, 0).astype(int)
        scale = (long[anchor] / long[own]).to_numpy(dtype=float)
        if matrix.shape[1]:
            at, before, ref = matrix[m, i], matrix[previous, i], matrix[m_a, i]
        else:
            at = before = ref = np.ones(len(long))
        ok &= np.isfinite(scale) & (scale > 0) & np.isfinite(ref) & (ref > 0)
        unit = np.where(ok, scale / np.where(ok, ref, 1.0), 0.0)
        return np.where(ok, unit * at, 1.0), np.where(ok, unit * before, 1.0), np.where(ok, scale, 1.0)

    p, p_before, p_anchor = factor("ticker", "price", "price_a")
    r, r_before, r_anchor = factor("fx_ticker", "fx", "fx_a")
    foreign = (long["currency"] != "PLN").to_numpy()
    first_moment = m == 0
    # The rate's move with the price held at the anchor, and the price's with the rate held; each from the moment
    # before, with the holdings of the moment's day (within one day: `intraday_values`' moves).
    fx_move = np.where(foreign & ~first_moment, value * p_anchor * (r - r_before), 0.0)
    px_move = np.where(~first_moment, value * r_anchor * (p - p_before), 0.0)
    frame = pd.DataFrame({
        "ts": times.tz_convert(local)[m], "account": long["account"].to_numpy(), "kind": long["kind"].to_numpy(),
        "symbol": long["symbol"].to_numpy(), "asset_class": long["asset_class"].to_numpy(),
        "currency": long["currency"].to_numpy(),
        "value_pln": value * p * r, "fx_pln": np.where(foreign, value * r, 0.0), "px_pln": value * p,
        "rate_pln": value * r, "fx_move": fx_move, "px_move": px_move,
    })
    held = sorted(t for t in rows["ticker"].dropna().unique())
    missing = sorted(set(rows.loc[rows["ticker"].isin([t for t in held if t not in where]), "symbol"]))
    return Intraday(frame, missing)
