"""Zwroty keeps its figures while nothing they depend on changes (D-111): what it draws from memory must be what a fresh
computation draws. Synthetic data, made-up quotes written straight to the database; no network."""

from __future__ import annotations

import datetime as clock
import gc
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from test_analysis_pages import PAGES, data_dir  # noqa: F401  (a fixture)
from test_portfolio_view import at_any_hour, base_quotes, moved  # noqa: F401  (`at_any_hour`: a fixture for all tests)

from finance_analytics.config import DATA_DIR_ENV, Settings
from finance_analytics.market.intraday import update_intraday
from finance_analytics.market.live import store_quotes
from finance_analytics.portfolio import attribution
from finance_analytics.portfolio.valuation import Valuation
from finance_analytics.preferences import Preferences, save_preferences

PERIODS = ["1D", "1T", "1M", "1R", "Maks."]
WITHIN_DAYS = ["1D", "1T", "1M"]  # the curves follow the saved quotes and end "now"


@pytest.fixture
def live(data_dir, tmp_path):  # noqa: F811
    """A copy of the pages' data directory for one test, online with the price stream."""
    settings = Settings(data_dir=tmp_path / "data")
    shutil.copytree(data_dir.data_dir, settings.data_dir)
    prefer(settings)
    return settings


class _AnyDatetime(type):
    def __instancecheck__(cls, value) -> bool:
        return isinstance(value, datetime)


class PageClock(datetime, metaclass=_AnyDatetime):
    """`datetime` as the page imports it, standing still: 1D, 1T and 1M end "now"."""

    moment: datetime

    @classmethod
    def now(cls, tz=None) -> datetime:
        return cls.moment.astimezone(tz)


@pytest.fixture
def page(live, monkeypatch):
    """Runs the page: `page(period)` gives everything it drew. `page.computed`: how many times that run worked out the
    figures and the composition. `page.quote`: new live prices, always from the same minute, so that the same prices
    again leave the same curves."""
    import ui.data

    monkeypatch.setenv(DATA_DIR_ENV, str(live.data_dir))
    monkeypatch.setattr(clock, "datetime", PageClock)
    monkeypatch.setattr(st, "page_link", lambda *_, **__: None)  # works only inside the app's navigation
    now = datetime.now(UTC)
    # A minute after a full 5 minutes, and after every saved quote: time alone then brings none of them into the curve.
    PageClock.moment = pd.Timestamp(now).ceil("5min").to_pydatetime() + timedelta(minutes=1)
    counts = {"attribute": 0, "composition": 0}
    for module, name in ((attribution, "attribute"), (ui.data, "composition")):  # each is called once per computation
        original = getattr(module, name)

        def counting(*args, _name=name, _original=original, **kwargs):
            counts[_name] += 1
            return _original(*args, **kwargs)

        monkeypatch.setattr(module, name, counting)
    st.cache_resource.clear()

    def run(period: str, breakdown: str = "Klasa aktywów") -> list[str]:
        counts.update(attribute=0, composition=0)
        at = AppTest.from_file(PAGES["returns"], default_timeout=90)
        at.session_state["returns_period"], at.session_state["returns_breakdown"] = period, breakdown
        at.run()
        assert not at.exception, at.exception
        run.computed = (counts["attribute"], counts["composition"])
        return drawn(at)

    run.quote = lambda quotes: store_quotes(live, quotes, now)
    run.quote(base_quotes(live))
    return run


def prefer(settings, today_tile: str = "calendar_day") -> None:
    save_preferences(settings, Preferences(network="online", live_source="stream", stream_seconds=1,
                                           today_tile=today_tile))


def drawn(at: AppTest) -> list[str]:
    """Every element of the page as it goes to the browser: the texts, the tables and the charts with all their points.
    Without the random name a table gets on every run."""
    elements = []

    def walk(block) -> None:
        for child in block.children.values():
            if getattr(child, "children", None):
                walk(child)
            elif getattr(child, "proto", None) is not None:
                text = str(child.proto)
                for name in set(re.findall(r'uuid: "(\w+)"', text)):
                    text = text.replace(name, "table")
                elements.append(f"{child.type}: {text}")

    walk(at._tree)
    assert sum(e.startswith("plotly_chart") for e in elements) >= 7 and any(e.startswith("dataframe") for e in elements)
    return elements


def change(settings, sql: str) -> None:
    with closing(sqlite3.connect(settings.db_path)) as conn:
        conn.execute(sql)
        conn.commit()


# ------------------------------------------------------------------------------------ the kept figures are right


@pytest.mark.parametrize("with_cpi", [True, False], ids=["after inflation", "no CPI"])
@pytest.mark.parametrize("period", PERIODS)
def test_kept_figures_are_what_a_fresh_computation_gives(live, page, period, with_cpi):
    """Every state is drawn, the others go through the memory after it, and it is drawn again: the same as with nothing
    kept at all."""
    if not with_cpi:
        change(live, "DELETE FROM cpi_monthly")
    quotes = base_quotes(live)
    states = [("calendar_day", 1), ("us_session", 1), ("calendar_day", 2)]

    def draw(state) -> list[str]:
        prefer(live, state[0])
        page.quote(moved(quotes, state[1]))
        return page(period, "Instrument")

    first = [draw(state) for state in states]
    assert any("Inflacja w okresie" in e for e in first[0]) == (with_cpi and period != "1D")
    assert first[0] != first[2]  # the prices did move
    again = draw(states[2])
    assert page.computed == (0, 0) and again == first[2]
    for state, shown in zip(states, first, strict=True):
        st.cache_resource.clear()
        fresh = draw(state)
        assert page.computed == (1, 1)
        assert fresh == shown, state


# ---------------------------------------------------------------------------------- when they are computed again


@pytest.mark.parametrize("period", PERIODS)
def test_a_rerun_without_anything_new_computes_nothing(live, page, period):
    page(period)
    assert page.computed == (1, 1)
    page(period)
    assert page.computed == (0, 0)
    PageClock.moment += timedelta(minutes=2)  # within the same 5 minutes
    page(period)
    assert page.computed == (0, 0)
    page(period, "Waluta")  # only the composition is split another way
    assert page.computed == (0, 1)


def test_everything_the_figures_depend_on_is_in_the_key(live, page, monkeypatch):
    """A missing part of the key would show old numbers: each one alone must compute again."""
    quotes = base_quotes(live)
    page("1D")

    def computes(happens, period: str = "1D") -> bool:
        page(period)
        happens()
        page(period)
        assert page.computed in ((0, 0), (1, 1))
        return page.computed == (1, 1)

    def quote(ticker: str):
        price, currency = quotes[ticker]
        return lambda: page.quote({ticker: (price * 1.01, currency)})

    def later() -> None:
        """Another 5 minutes, back when midnight is near: 1D ends there and would not move."""
        step, local = timedelta(minutes=5), PageClock.moment.astimezone()
        PageClock.moment += step if (local + step).date() == local.date() else -step

    for period in PERIODS:
        page.quote(quotes)
        page(period)
        assert page.computed == ((0, 0) if period == "1D" else (1, 1)), period  # each period has figures of its own
        assert computes(later, period) == (period in WITHIN_DAYS), period
        assert computes(quote("NVDA"), period) and computes(quote("USDPLN=X"), period), period
    # How "Dzisiaj" counts its day (D-067) moves 1D only.
    assert computes(lambda: prefer(live, "us_session"))
    prefer(live)
    assert not computes(lambda: prefer(live, "us_session"), "Maks.")
    # The CPI and an import or a market update are in the data version.
    assert computes(lambda: change(live, "INSERT INTO cpi_monthly (year, month, mom, yoy) "
                                         "VALUES (2023, 12, 100.3, 103.7)"), "1R")
    assert computes(lambda: change(live, "INSERT OR REPLACE INTO fetch_log (source, key, date_from, date_to, "
                                         "fetched_at) VALUES ('test', 'x', '2026-01-01', '2026-01-02', '2999')"))
    # The theme changes only the colours of the composition.
    monkeypatch.setattr("ui.charts.current_mode", lambda: "dark")
    page("1D")
    assert page.computed == (0, 1)


def test_tomorrow_is_another_day(live, page, monkeypatch):
    """An app left open over midnight, with no new price."""
    import ui.data

    class Tomorrow(date):
        @classmethod
        def today(cls) -> date:
            return date.today() + timedelta(days=1)

    page("Maks.")
    monkeypatch.setattr(ui.data, "date", Tomorrow)
    page("Maks.")
    assert page.computed == (1, 1)


@pytest.mark.parametrize("period", ["1D", "1T", "Maks."])
def test_fetched_bars_show_at_once(live, page, period):
    """Offline the bars come with a button (D-031): a fetch that only corrects a price counts too."""

    class Bars:
        price = 61.0

        def bars(self, ticker, interval="5m"):
            hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
            return [(hour - timedelta(hours=2), self.price)]

    client = Bars()
    page(period)
    for price in (61.0, 62.0):
        client.price = price
        update_intraday(live, ["NVDA"], manual=True, client=client)
        page(period)
        assert page.computed == ((1, 1) if period in WITHIN_DAYS else (0, 0))


def test_a_price_that_moved_and_came_back_stays_in_the_curve(live, page):
    """The live prices are the same as before, but the minute in between is a point of 1D."""
    now = datetime.now(UTC)
    price, currency = base_quotes(live)["NVDA"]
    store_quotes(live, {"NVDA": (price, currency)}, now)
    page("1D")
    store_quotes(live, {"NVDA": (price * 1.05, currency)}, now)
    store_quotes(live, {"NVDA": (price, currency)}, now + timedelta(minutes=1))
    shown = page("1D")
    assert page.computed == (1, 1)
    st.cache_resource.clear()
    assert page("1D") == shown


def test_many_prices_keep_no_old_valuations(live, page):
    """The kept figures must not hold the valuations they were worked out from (D-111)."""
    quotes = base_quotes(live)
    for seed in range(12):
        page.quote(moved(quotes, 100 + seed))
        page("1T")
        assert page.computed == (1, 1)
    for _ in range(3):  # what one pass finalises only the next one frees
        gc.collect()
    # The history (2) and the valuations (2), with room for the last run of the page; 8 views are kept.
    assert sum(isinstance(o, Valuation) for o in gc.get_objects()) <= 6
