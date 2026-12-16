"""NBP exchange rates, table A (average/mid rates), D-008; and the NBP gold price (D-104).

API: https://api.nbp.pl/api/exchangerates/rates/a/{code}/{from}/{to}/?format=json
- at most 93 days per request;
- 404 means "no quotes in this range" (weekends, holidays), not an error;
- data from 2002-01-02.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

from finance_analytics.market import cache
from finance_analytics.market.http import http_get
from finance_analytics.portfolio.scenarios import GOLD_TICKER

URL = "https://api.nbp.pl/api/exchangerates/rates/a/{code}/{start}/{end}/?format=json"
MAX_DAYS = 93
FIRST_DAY = date(2002, 1, 2)
HEADERS = {"Accept": "application/json", "User-Agent": "finance-analytics"}  # generic, no personal data

Rate = tuple[date, float, str]  # (effective date, PLN per unit, table number)
Fetch = Callable[[str, date, date], list[Rate]]


class NbpError(RuntimeError):
    pass


def fetch_rates(currency: str, start: date, end: date, *, get=http_get) -> list[Rate]:
    """Mid rates for one currency in [start, end], split into <=93-day requests."""
    rates: list[Rate] = []
    chunk_start = max(start, FIRST_DAY)
    while chunk_start <= end:
        chunk_end = min(end, chunk_start + timedelta(days=MAX_DAYS - 1))
        url = URL.format(code=currency.lower(), start=chunk_start.isoformat(), end=chunk_end.isoformat())
        try:
            response = get(url, headers=HEADERS, timeout=20)
        except OSError as exc:  # every error of `requests` is one
            raise NbpError(f"NBP {currency}: {exc}") from exc
        if response.status_code == 404:
            pass  # no quotes in this range
        elif response.status_code != 200:
            raise NbpError(f"NBP {currency} {chunk_start}..{chunk_end}: HTTP {response.status_code}")
        else:
            for item in response.json().get("rates", []):
                rates.append((date.fromisoformat(item["effectiveDate"]), float(item["mid"]), item.get("no")))
        chunk_start = chunk_end + timedelta(days=1)
    return rates


@dataclass
class FxReport:
    fetched: dict[str, int] = field(default_factory=dict)  # currency -> rows written
    errors: dict[str, str] = field(default_factory=dict)


def update_fx(
    conn: sqlite3.Connection,
    needed: dict[str, date],
    today: date,
    *,
    fetch: Fetch = fetch_rates,
) -> FxReport:
    """Bring the cache up to date for each currency from its first needed day to today.

    Today's rate is published around noon, so it is never marked as final: the next
    run asks for it again.
    """
    report = FxReport()
    final_until = today - timedelta(days=1)
    for currency, first_needed in sorted(needed.items()):
        if currency == "PLN":
            continue
        # A few days before the first needed day, so there is always an earlier rate to carry over.
        start = max(FIRST_DAY, first_needed - timedelta(days=7))
        written = 0
        try:
            for range_start, range_end in cache.missing_ranges(cache.coverage(conn, "nbp", currency), start, today):
                rows = fetch(currency, range_start, range_end)
                conn.executemany(
                    "INSERT OR REPLACE INTO fx_rates (currency, date, mid, table_no) VALUES (?, ?, ?, ?)",
                    [(currency, d.isoformat(), mid, no) for d, mid, no in rows],
                )
                written += len(rows)
                if range_start <= final_until:
                    cache.record(conn, "nbp", currency, range_start, min(range_end, final_until))
            conn.commit()
        except NbpError as exc:
            conn.commit()
            cache.record_error(conn, "nbp", currency, str(exc))
            conn.commit()
            report.errors[currency] = str(exc)
        report.fetched[currency] = written
    return report


# ------------------------------------------------------------------------------- gold (D-104)

GOLD_URL = "https://api.nbp.pl/api/cenyzlota/{start}/{end}/?format=json"
GOLD_MAX_DAYS = 367  # a longer range is refused with HTTP 400
GOLD_FIRST_DAY = date(2013, 1, 2)
# Stored in `prices` like a Yahoo close, as GOLD_TICKER: PLN per 1 g of gold, as NBP publishes it.
GOLD_SOURCE, GOLD_KEY = "nbp_gold", "XAU"

GoldPrice = tuple[date, float]  # (day, PLN per 1 g)
GoldFetch = Callable[[date, date], list[GoldPrice]]


def fetch_gold(start: date, end: date, *, get=http_get) -> list[GoldPrice]:
    """NBP gold prices in [start, end], split into <=367-day requests; 404 means no prices in a range."""
    prices: list[GoldPrice] = []
    chunk_start = max(start, GOLD_FIRST_DAY)
    while chunk_start <= end:
        chunk_end = min(end, chunk_start + timedelta(days=GOLD_MAX_DAYS - 1))
        url = GOLD_URL.format(start=chunk_start.isoformat(), end=chunk_end.isoformat())
        try:
            response = get(url, headers=HEADERS, timeout=20)
        except OSError as exc:  # every error of `requests` is one
            raise NbpError(f"NBP złoto: {exc}") from exc
        if response.status_code == 404:
            pass
        elif response.status_code != 200:
            raise NbpError(f"NBP złoto {chunk_start}..{chunk_end}: HTTP {response.status_code}")
        else:
            prices += [(date.fromisoformat(item["data"]), float(item["cena"])) for item in response.json()]
        chunk_start = chunk_end + timedelta(days=1)
    return prices


@dataclass
class GoldReport:
    fetched: int = 0
    error: str | None = None


def update_gold(conn: sqlite3.Connection, first_needed: date | None, today: date, *,
                fetch: GoldFetch = fetch_gold) -> GoldReport:
    """The gold price from the portfolio's first day to today, for "Co by było, gdyby…" (D-104). Today's price is
    published during the day, so it is never marked as final."""
    report = GoldReport()
    if first_needed is None:
        return report
    start = max(GOLD_FIRST_DAY, first_needed - timedelta(days=7))
    final_until = today - timedelta(days=1)
    try:
        for range_start, range_end in cache.missing_ranges(cache.coverage(conn, GOLD_SOURCE, GOLD_KEY), start, today):
            rows = fetch(range_start, range_end)
            conn.executemany("INSERT OR REPLACE INTO prices (ticker, date, close, currency) VALUES (?, ?, ?, 'PLN')",
                             [(GOLD_TICKER, d.isoformat(), price) for d, price in rows])
            report.fetched += len(rows)
            if range_start <= final_until:
                cache.record(conn, GOLD_SOURCE, GOLD_KEY, range_start, min(range_end, final_until))
        if report.fetched:
            conn.execute("INSERT OR REPLACE INTO ticker_info (ticker, currency, name, exchange, fetched_at) "
                         "VALUES (?, 'PLN', 'Złoto (NBP, 1 g)', 'NBP', datetime('now'))", (GOLD_TICKER,))
        conn.commit()
    except NbpError as exc:
        conn.commit()
        cache.record_error(conn, GOLD_SOURCE, GOLD_KEY, str(exc))
        conn.commit()
        report.error = str(exc)
    return report
