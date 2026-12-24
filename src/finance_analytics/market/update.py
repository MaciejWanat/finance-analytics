"""Decide what market data the portfolio needs and bring the cache up to date."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date

from finance_analytics.config import Settings
from finance_analytics.db import connect, migrate
from finance_analytics.market import cache
from finance_analytics.market import property as property_market
from finance_analytics.market.gus import CpiFetch, CpiReport, fetch_cpi, update_cpi
from finance_analytics.market.nbp import (
    GOLD_FIRST_DAY,
    GOLD_KEY,
    GOLD_SOURCE,
    Fetch,
    FxReport,
    GoldFetch,
    GoldReport,
    fetch_gold,
    fetch_rates,
    update_fx,
    update_gold,
)
from finance_analytics.market.network import require_online
from finance_analytics.market.property import PropertyClients, PropertyReport, update_property
from finance_analytics.market.yahoo import PriceClient, PriceReport, update_prices
from finance_analytics.portfolio.benchmark import BENCHMARK_TICKER
from finance_analytics.portfolio.scenarios import REFERENCE_TICKERS
from finance_analytics.portfolio.valuation import market_update

# (source: yahoo/nbp/nbp_gold/gus/property, item, steps done, total steps)
Progress = Callable[[str, str, int, int], None]

# One update at a time in the app: a click on "Dane rynkowe" waits for the daily one, then finds little left to fetch.
_one_at_a_time = threading.Lock()


def update_running() -> bool:
    """Whether an update holds the turn now, so that a form need not wait minutes for it."""
    return _one_at_a_time.locked()


@dataclass
class MarketReport:
    prices: PriceReport
    fx: FxReport
    unresolved: list[str] = field(default_factory=list)  # broker symbols without a Yahoo ticker
    cpi: CpiReport = field(default_factory=CpiReport)
    gold: GoldReport = field(default_factory=GoldReport)
    property_prices: PropertyReport = field(default_factory=PropertyReport)

    @property
    def errors(self) -> dict[str, str]:
        errors = {**self.prices.errors, **self.fx.errors}
        if self.gold.error:
            errors["NBP złoto"] = self.gold.error
        if self.cpi.error:
            errors["GUS CPI"] = self.cpi.error
        return {**errors, **self.property_prices.errors}


def needed_tickers(conn: sqlite3.Connection) -> tuple[dict[str, date], list[str]]:
    """Yahoo ticker -> first day it is needed (first trade or cash event); plus unresolved symbols."""
    rows = conn.execute(
        """
        SELECT i.xtb_symbol, i.yahoo_ticker, MIN(x.day) FROM instruments i
        JOIN (
            SELECT instrument_id, substr(open_time, 1, 10) AS day FROM positions
            UNION ALL
            SELECT instrument_id, substr(ts, 1, 10) FROM cash_ledger WHERE instrument_id IS NOT NULL
        ) x ON x.instrument_id = i.id
        GROUP BY i.id
        """
    ).fetchall()
    tickers: dict[str, date] = {}
    unresolved = []
    for symbol, ticker, first in rows:
        if ticker is None:
            unresolved.append(symbol)
            continue
        day = date.fromisoformat(first)
        tickers[ticker] = min(day, tickers.get(ticker, day))
    return tickers, sorted(unresolved)


def gold_items(conn: sqlite3.Connection) -> list[tuple[date, date | None]]:
    """(first day held, day sold) of every automatically valued item of gold (D-146)."""
    rows = conn.execute(
        "SELECT COALESCE(w.since, (SELECT MIN(a.date) FROM wealth_amounts a WHERE a.item_id = w.id)), w.until "
        "FROM wealth_items w WHERE w.side = 'asset' AND w.method = 'auto' AND w.kind = 'gold'"
    ).fetchall()
    return [(date.fromisoformat(since), date.fromisoformat(until) if until else None)
            for since, until in rows if since]


def _gold_wanted(conn: sqlite3.Connection, today: date) -> list[date]:
    """First days of the gold that still needs prices: held now, or sold and its history not covered yet."""
    first, last = cache.coverage(conn, GOLD_SOURCE, GOLD_KEY) or (date.max, date.min)
    return [since for since, until in gold_items(conn)
            if until is None or until > today or first > max(since, GOLD_FIRST_DAY) or last < until]


def closed_until(conn: sqlite3.Connection) -> dict[str, date]:
    """Yahoo ticker -> last day it is needed, for tickers with no open position (D-042).

    That is the last close or cash event (e.g. a dividend paid after the sale). Prices
    after it are never used: a closed lot has no quantity to value.
    """
    rows = conn.execute(
        """
        SELECT i.yahoo_ticker, MAX(x.open), MAX(x.day) FROM instruments i
        JOIN (
            SELECT instrument_id, close_time IS NULL AS open, substr(COALESCE(close_time, open_time), 1, 10) AS day
            FROM positions
            UNION ALL
            SELECT instrument_id, 0, substr(ts, 1, 10) FROM cash_ledger WHERE instrument_id IS NOT NULL
        ) x ON x.instrument_id = i.id
        WHERE i.yahoo_ticker IS NOT NULL
        GROUP BY i.yahoo_ticker
        """
    ).fetchall()
    return {ticker: date.fromisoformat(last) for ticker, still_open, last in rows if not still_open}


def portfolio_start(conn: sqlite3.Connection, tickers: dict[str, date]) -> date | None:
    """The first day anything is valued: a broker operation, a trade, a bank balance or a bond purchase."""
    days = [d for (d,) in conn.execute(
        "SELECT MIN(substr(ts, 1, 10)) FROM cash_ledger UNION ALL SELECT MIN(date) FROM cash_snapshots "
        "UNION ALL SELECT MIN(purchase_date) FROM bond_lots") if d]
    firsts = [date.fromisoformat(d) for d in days] + list(tickers.values())
    return min(firsts) if firsts else None


def with_benchmark(conn: sqlite3.Connection, tickers: dict[str, date]) -> dict[str, date]:
    """The portfolio's tickers plus, from the portfolio's first day, the S&P 500 index (D-080) for the "Czy pobiłeś
    giełdę?" tile and the series of "Co by było, gdyby…" (MSCI World and WIG20TR, D-104). Nothing to compare before
    there is a portfolio."""
    first = portfolio_start(conn, tickers)
    if first is None:
        return tickers
    return {**tickers, **{t: min(first, tickers.get(t, first)) for t in (BENCHMARK_TICKER, *REFERENCE_TICKERS)}}


def needed_currencies(conn: sqlite3.Connection, tickers: dict[str, date]) -> dict[str, date]:
    """Currency -> first day it is needed: currencies of accounts with operations or bank balances, of prices, and of
    the assets and debts of "Majątek"."""
    needed: dict[str, date] = {}

    def need(currency: str | None, day: date) -> None:
        if currency and currency != "PLN":
            needed[currency] = min(day, needed.get(currency, day))

    for currency, first in conn.execute(
        "SELECT a.currency, MIN(substr(c.ts, 1, 10)) FROM accounts a JOIN cash_ledger c ON c.account_id = a.id "
        "GROUP BY a.currency "
        "UNION ALL "  # bank balances (D-027) are valued at NBP rates too
        "SELECT a.currency, MIN(s.date) FROM accounts a JOIN cash_snapshots s ON s.account_id = a.id "
        "GROUP BY a.currency"
    ):
        need(currency, date.fromisoformat(first))
    # "Majątek" (D-144): from the first day an item is valued; a linked debt runs from its asset's first day. An item
    # without amounts is not valued. These days stay out of `portfolio_start`: an old flat needs rates, not index
    # prices.
    for currency, *days in conn.execute(
        "WITH firsts AS (SELECT item_id, MIN(date) AS day FROM wealth_amounts GROUP BY item_id) "
        "SELECT w.currency, w.since, f.day, l.since, lf.day FROM wealth_items w "
        "JOIN firsts f ON f.item_id = w.id "
        "LEFT JOIN wealth_items l ON l.id = w.linked_id LEFT JOIN firsts lf ON lf.item_id = l.id"
    ):
        need(currency, min(date.fromisoformat(day) for day in days if day))
    info = dict(conn.execute("SELECT ticker, currency FROM ticker_info"))
    for ticker, first in tickers.items():
        need(info.get(ticker), first)
    return needed


def update_market(
    settings: Settings,
    *,
    today: date | None = None,
    price_client: PriceClient | None = None,
    fx_fetch: Fetch = fetch_rates,
    cpi_fetch: CpiFetch = fetch_cpi,
    gold_fetch: GoldFetch = fetch_gold,
    property_clients: PropertyClients | None = None,
    manual: bool = False,
    progress: Progress | None = None,
) -> MarketReport:
    """Bring the market cache up to date.

    `manual=True` marks an explicit request by the user (the button on "Dane rynkowe",
    `fa update-market`); it is allowed in offline mode too, because offline means "never
    on its own" (D-031). Automatic callers leave it False and are refused offline.
    `progress` is called before each step: every Yahoo ticker (the S&P 500 index and the series of D-104 among
    them), then the NBP rates, the NBP gold price (D-104), GUS and, when due, each download of property prices (D-145).
    """
    if not manual:
        require_online(settings)
    today = today or date.today()
    with _one_at_a_time, closing(connect(settings.db_path)) as conn:
        migrate(conn)
        with market_update(settings.db_path):
            report, total = _update(conn, today, price_client, fx_fetch, cpi_fetch, gold_fetch, progress)
        # Last and apart: its files take a minute or two, and the new share prices must not wait for them (D-151). Held
        # on its own, because every saved county would otherwise count as new data for all pages.
        with market_update(settings.db_path):
            report.property_prices = update_property(
                conn, today, clients=property_clients, force=manual,
                # Its downloads come on top of the steps before, so the total grows only when something is due.
                progress=progress and (lambda item, done, more: progress("property", item, total + done, total + more)),
            )
        return report


def update_property_prices(
    settings: Settings,
    *,
    today: date | None = None,
    clients: PropertyClients | None = None,
    gold_fetch: GoldFetch = fetch_gold,
    manual: bool = False,
    progress: Progress | None = None,
) -> PropertyReport:
    """Only the public prices of "Majątek" (D-145, D-146), for its button: property, indexes and, when there is
    gold valued automatically, the NBP gold price. `manual` as in `update_market` (D-031)."""
    if not manual:
        require_online(settings)
    today = today or date.today()
    with _one_at_a_time, closing(connect(settings.db_path)) as conn:
        migrate(conn)
        with market_update(settings.db_path):
            held = _gold_wanted(conn, today)
            steps = 0  # of the property downloads; the gold price is one more, asked for last

            def moved(item: str, done: int, total: int) -> None:
                nonlocal steps
                steps = total
                progress("property", item, done, total + bool(held))

            report = update_property(conn, today, clients=clients, force=manual, progress=progress and moved)
            if held:
                if progress:
                    progress("property", "cena złota", steps, steps + 1)
                gold = update_gold(conn, min(held), today, fetch=gold_fetch)
                report.gold = gold.fetched
                if gold.error:
                    report.errors["NBP złoto"] = gold.error
            return report


def update_county_areas(
    settings: Settings,
    county: str,
    *,
    today: date | None = None,
    clients: PropertyClients | None = None,
    manual: bool = False,
    progress: Progress | None = None,
) -> PropertyReport:
    """What the form of a flat needs to offer the areas of a county before the item is saved: its flat sales and the
    names of its busy areas; nothing when `reports.county_areas_ready`. The item then has its prices at once. `manual`
    as in `update_market` (D-031)."""
    if not manual:
        require_online(settings)
    today = today or date.today()
    with _one_at_a_time, closing(connect(settings.db_path)) as conn:
        migrate(conn)
        with market_update(settings.db_path):
            return property_market.update_county_areas(
                conn, county, today, clients=clients,
                progress=progress and (lambda item, done, total: progress("property", item, done, total)),
            )


def _update(conn: sqlite3.Connection, today: date, price_client: PriceClient | None, fx_fetch: Fetch,
            cpi_fetch: CpiFetch, gold_fetch: GoldFetch, progress: Progress | None) -> tuple[MarketReport, int]:
    """Everything but the prices of "Majątek", and the number of its steps."""
    tickers, unresolved = needed_tickers(conn)
    first = portfolio_start(conn, tickers)
    tickers = with_benchmark(conn, tickers)
    total = len(tickers) + 3

    def step(source: str, item: str, done: int) -> None:
        if progress:
            progress(source, item, done, total)

    prices = update_prices(
        conn, tickers, today, client=price_client, until=closed_until(conn),
        progress=lambda ticker, done, _: step("yahoo", ticker, done),
    )
    # Price currencies are known only after the first price download.
    step("nbp", "", len(tickers))
    fx = update_fx(conn, needed_currencies(conn, tickers), today, fetch=fx_fetch)
    step("nbp_gold", "", len(tickers) + 1)
    # Gold valued automatically needs the price from the day it was got, which may be before the portfolio (D-146).
    gold_first = min((d for d in [first, *(since for since, _ in gold_items(conn))] if d), default=None)
    gold = update_gold(conn, gold_first, today, fetch=gold_fetch)
    step("gus", "", len(tickers) + 2)
    cpi = update_cpi(conn, today, fetch=cpi_fetch)  # monthly data, fetched at most once a day (D-025)
    return MarketReport(prices=prices, fx=fx, unresolved=unresolved, cpi=cpi, gold=gold), total
