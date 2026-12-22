"""Daily closes Yahoo has not confirmed (D-130).

Yahoo sometimes leaves a past day out of its daily prices, for days at a time and for a whole kind of instruments at
once, while the quotes within that day are there. Without this the day before was carried on, or, worse, a price fetched
during the session stayed as the close, and the next day's result was measured from it.

`unconfirmed_closes` lists the days of a ticker whose saved price is not final: fetched before the session ended
(`confirm`), or left out by Yahoo when asked after it. A day left out gets the last quote of its session from
`intraday_quotes` (`fill`); every update asks for it again, and Yahoo's own close replaces it once it comes.
Nothing here uses the network.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta

from finance_analytics.market.hours import US, Exchange, exchange_of_ticker

LOOK_BACK = timedelta(days=40)  # as long as quotes within a day are kept (`market.intraday.KEEP`)
FINAL_AFTER = timedelta(minutes=30)  # after the close: the closing auction, and the delay of Yahoo's quotes


def _close(exchange: Exchange, day: date) -> datetime:
    return datetime.combine(day, exchange.closes(day), tzinfo=exchange.tz)


def ask_again_from(conn: sqlite3.Connection, ticker: str, today: date) -> date | None:
    """The first day of `ticker` still without Yahoo's final close; None when there is none."""
    first = conn.execute("SELECT MIN(date) FROM unconfirmed_closes WHERE ticker = ? AND date >= ?",
                         (ticker, (today - LOOK_BACK).isoformat())).fetchone()[0]
    return date.fromisoformat(first) if first else None


def confirm(conn: sqlite3.Connection, ticker: str, given: Iterable[date], start: date, end: date,
            now: datetime) -> None:
    """Note what Yahoo's answer for `start` to `end` says about each day; `given`: the days it had a price for."""
    exchange, given = exchange_of_ticker(ticker), set(given)
    first = max(start, (now - LOOK_BACK).date())

    def over(day: date) -> bool:
        return now >= _close(exchange, day) + FINAL_AFTER

    recent = sorted(day for day in given if day >= first)
    conn.executemany("DELETE FROM unconfirmed_closes WHERE ticker = ? AND date = ?",
                     [(ticker, day.isoformat()) for day in recent if over(day)])
    conn.executemany("INSERT OR REPLACE INTO unconfirmed_closes (ticker, date) VALUES (?, ?)",
                     [(ticker, day.isoformat()) for day in recent if not over(day)])
    days = (first + timedelta(n) for n in range((end - first).days + 1))
    for day in days:
        if day in given or not exchange.is_trading_day(day) or not over(day):
            continue
        key = ticker, day.isoformat()
        # A price saved earlier and known to be final stays: Yahoo had the day and lost it.
        if conn.execute("SELECT 1 FROM prices p WHERE ticker = ? AND date = ? AND NOT EXISTS (SELECT 1 FROM "
                        "unconfirmed_closes u WHERE u.ticker = p.ticker AND u.date = p.date)", key).fetchone():
            continue
        conn.execute("INSERT INTO unconfirmed_closes (ticker, date, left_out) VALUES (?, ?, 1) "
                     "ON CONFLICT (ticker, date) DO UPDATE SET left_out = 1", key)
    conn.execute("DELETE FROM unconfirmed_closes WHERE ticker = ? AND date < ?",
                 (ticker, (now - LOOK_BACK).date().isoformat()))


def left_out(conn: sqlite3.Connection) -> list[tuple[str, date, float | None]]:
    """The days Yahoo left out and has not given since: ticker, day, the quote that stands in for the close so far."""
    return [(ticker, date.fromisoformat(day), close) for ticker, day, close in conn.execute(
        "SELECT ticker, date, close FROM unconfirmed_closes WHERE left_out = 1 ORDER BY ticker, date")]


def fill(conn: sqlite3.Connection) -> int:
    """Give each day Yahoo left out the last quote saved within its session, and return how many prices changed. Run
    after every fetch: quotes that come later can reach further into the day. A day without a quote stays without a
    price, so the day before is carried on. The US session ends at its close, before the post-market; in Europe nothing
    trades after the closing auction, and an hourly bar can end after it, so the rest of the day counts."""
    changed, currencies = 0, dict(conn.execute("SELECT ticker, currency FROM ticker_info"))
    for ticker, day, saved in left_out(conn):
        exchange = exchange_of_ticker(ticker)
        opens = datetime.combine(day, exchange.opens, tzinfo=exchange.tz)
        until = _close(exchange, day) if exchange is US else datetime.combine(day, time(23, 59), tzinfo=exchange.tz)
        quote = conn.execute(
            "SELECT price FROM intraday_quotes WHERE ticker = ? AND ts >= ? AND ts <= ? ORDER BY ts DESC LIMIT 1",
            (ticker, opens.astimezone(UTC).isoformat(), until.astimezone(UTC).isoformat())).fetchone()
        price = round(float(quote[0]), 6) if quote else None
        if price is None or price == saved or not currencies.get(ticker):
            continue
        conn.execute("UPDATE unconfirmed_closes SET close = ? WHERE ticker = ? AND date = ?",
                     (price, ticker, day.isoformat()))
        conn.execute("INSERT OR REPLACE INTO prices (ticker, date, close, currency) VALUES (?, ?, ?, ?)",
                     (ticker, day.isoformat(), price, currencies[ticker]))
        changed += 1
    return changed
