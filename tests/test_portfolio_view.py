"""Portfel's figures with live prices (D-111): computed once and kept until something they depend on changes, and with a
new price only finished from a kept history. Either way they must be what valuing everything again gives. Synthetic
data, made-up quotes written straight to the database; no network."""

from __future__ import annotations

import dataclasses
import gc
import json
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest
from test_analysis_pages import PAGES, data_dir  # noqa: F401  (a fixture)

from finance_analytics import reports
from finance_analytics.config import DATA_DIR_ENV, Settings
from finance_analytics.market import live as market_live
from finance_analytics.market.intraday import store_bars, update_intraday
from finance_analytics.market.live import store_quotes
from finance_analytics.portfolio.benchmark import BENCHMARK_TICKER, INTRADAY_TICKER
from finance_analytics.portfolio.slicing import Slice, slice_valuation, without_accounts
from finance_analytics.portfolio.today import today_result
from finance_analytics.portfolio.valuation import Valuation, load_inputs, market_days, value_portfolio
from finance_analytics.preferences import Preferences, save_preferences

PERIODS = ["1D", "1T", "1M", "1R", "Maks."]
WHOLE, STOCKS, CASH = Slice(), Slice(frozenset({"stock"})), Slice(frozenset({"cash"}))


@pytest.fixture(autouse=True)
def at_any_hour(monkeypatch):
    """The tests quote US shares "now": after midnight in Warsaw such a price is still yesterday's (D-133)."""
    monkeypatch.setattr(market_live, "us_day", lambda moment: moment.astimezone().date())


@pytest.fixture(scope="module")
def live(data_dir, tmp_path_factory):  # noqa: F811
    """A copy of the pages' data directory with the S&P 500 in it, online with the price stream."""
    settings = Settings(data_dir=tmp_path_factory.mktemp("view") / "data")
    shutil.copytree(data_dir.data_dir, settings.data_dir)
    now = datetime.now(UTC)
    with closing(sqlite3.connect(settings.db_path)) as conn:
        conn.execute("INSERT OR REPLACE INTO ticker_info (ticker, currency, fetched_at) VALUES (?, 'USD', 'x')",
                     (BENCHMARK_TICKER,))
        conn.executemany("INSERT OR REPLACE INTO prices (ticker, date, close, currency) VALUES (?, ?, ?, 'USD')",
                         [(BENCHMARK_TICKER, f"{d:%Y-%m-%d}", 100 + i * 0.1)
                          for i, d in enumerate(pd.date_range("2024-10-01", date.today(), freq="D"))])
        hour = now.replace(minute=0, second=0, microsecond=0)  # 1T and 1M read the older quotes on full hours
        store_bars(conn, [(INTRADAY_TICKER, hour - timedelta(hours=h), 6000.0 + h) for h in range(1, 24 * 35)], now,
                   replace=False)
        conn.commit()
    save_preferences(settings, Preferences(network="online", live_source="stream", stream_seconds=1))
    return settings


def base_quotes(settings) -> dict[str, tuple[float, str | None]]:
    with closing(sqlite3.connect(settings.db_path)) as conn:
        prices = conn.execute("SELECT ticker, close, MAX(date) FROM prices WHERE ticker != ? GROUP BY ticker",
                              (BENCHMARK_TICKER,)).fetchall()
        rates = conn.execute("SELECT currency, mid, MAX(date) FROM fx_rates GROUP BY currency").fetchall()
    return ({t: (p, None) for t, p, _ in prices} | {f"{c}PLN=X": (m, "PLN") for c, m, _ in rates}
            | {INTRADAY_TICKER: (6000.0, "USD")})


def moved(quotes: dict, seed: int) -> dict:
    rnd = np.random.default_rng(seed)
    return {t: (p * rnd.uniform(0.98, 1.02), c) for t, (p, c) in quotes.items()}


def page_state(settings, period: str, *, part: Slice = WHOLE, real: bool = False, us: bool = False,
               streaming: bool = True, mode: str = "light"):
    from ui.data import cached_valuation, day_of, live_key, period_start
    from ui.portfolio_view import PageState

    v = cached_valuation(live_key(settings)[0], part)
    end = v.total.index[-1]
    base = day_of(v, by_us_session=us, now=datetime.now(UTC)).base if period == "1D" else None
    return PageState(period=period, start=period_start(period, v.total.index[0], end, day_base=base), end=end,
                     real=real, part=part, mode=mode, by_us_session=us, streaming=streaming)


def from_scratch(settings, state, key, live_at, now, monkeypatch):
    """The same figures with the whole history valued with the quotes and nothing taken from memory."""
    from ui import portfolio_view

    prices, rates = (dict(part) for part in key.live)
    v = slice_valuation(value_portfolio(load_inputs(settings.db_path), key.today, live_prices=prices, live_fx=rates),
                        state.part)
    with monkeypatch.context() as patch:
        patch.setattr(portfolio_view, "cached_valuation", lambda *_: v)
        patch.setattr(portfolio_view, "on_history", lambda *_: False)
        return (portfolio_view.compute_headline(settings, state, key, live_at, now),
                portfolio_view.compute_positions(state, key, now))


def assert_close(got, want, where: str) -> None:
    if isinstance(want, dict):
        assert set(got) == set(want), where
        for name in want:
            assert_close(got[name], want[name], f"{where}.{name}")
    elif isinstance(want, list):
        assert len(got) == len(want), where
        for i, (a, b) in enumerate(zip(got, want, strict=True)):
            assert_close(a, b, f"{where}[{i}]")
    elif isinstance(want, float) and not isinstance(got, str):
        assert got == pytest.approx(want, rel=1e-9, abs=1e-6, nan_ok=True), where
    else:
        assert got == want, where


def assert_same_headline(got, want) -> None:
    assert got.headings == want.headings and got.has_index == want.has_index
    assert (got.day_without_quotes, got.hours_missing) == (want.day_without_quotes, want.hours_missing)
    for a, b in zip(got.tiles, want.tiles, strict=True):
        for name in (f.name for f in dataclasses.fields(b) if f.name not in ("series", "series_today", "badges")):
            assert_close(getattr(a, name), getattr(b, name), f"{b.label}.{name}")
        assert [text for text, _ in a.badges or []] == [text for text, _ in b.badges or []], b.label
        if b.series is None:
            assert a.series is None
        else:
            pd.testing.assert_series_equal(a.series, b.series, rtol=1e-9, atol=1e-6, obj=b.label)
    for measure in ("Wynik", "Wartość"):
        for with_index in {False, want.has_index}:
            assert_close(json.loads(got.chart(measure, with_index).json),
                         json.loads(want.chart(measure, with_index).json), f"chart {measure}")


def assert_view_is_right(settings, state, monkeypatch):
    from ui.data import live_key
    from ui.portfolio_view import headline_view, positions_view

    key, live_at = live_key(settings)
    now = datetime.now(UTC)
    view, table = headline_view(settings, state, key, live_at, now), positions_view(settings, state, key, now)
    expected, expected_table = from_scratch(settings, state, key, live_at, now, monkeypatch)
    assert_same_headline(view, expected)
    if len(expected_table):
        assert_close(table["trend"].tolist(), expected_table["trend"].tolist(), "trend")
    pd.testing.assert_frame_equal(table.drop(columns="trend"), expected_table.drop(columns="trend"), rtol=1e-9)
    return view, table


# ------------------------------------------------------------------------------------------- a stream of prices


@pytest.mark.parametrize("period", PERIODS)
@pytest.mark.parametrize("part, real, us", [(WHOLE, False, False), (WHOLE, True, True), (STOCKS, False, True),
                                            (CASH, True, False)])
def test_every_new_price_shows_what_a_full_valuation_gives(live, monkeypatch, period, part, real, us):
    """The price stream: a new price almost every second, often within the same minute."""
    quotes = base_quotes(live)
    store_quotes(live, quotes, datetime.now(UTC))
    state = page_state(live, period, part=part, real=real, us=us)
    values = set()
    for seed in range(2):
        store_quotes(live, moved(quotes, seed), datetime.now(UTC))
        view, _ = assert_view_is_right(live, state, monkeypatch)
        values.add(view.tiles[0].value)
    assert len(values) > 1  # the figures did move


@pytest.mark.parametrize("period", ["1D", "1M", "Maks."])
def test_one_quote_alone_is_enough_for_new_figures(live, monkeypatch, period):
    """Only the S&P 500 moved (it values nothing, so it is not among the valuation's quotes), only a currency, only
    one instrument."""
    quotes = base_quotes(live)
    store_quotes(live, quotes, datetime.now(UTC))
    state = page_state(live, period)
    before, _ = assert_view_is_right(live, state, monkeypatch)
    for ticker in (INTRADAY_TICKER, "USDPLN=X", "NVDA"):
        assert ticker in quotes
        price, currency = quotes[ticker]
        store_quotes(live, {ticker: (price * 1.01, currency)}, datetime.now(UTC))
        view, _ = assert_view_is_right(live, state, monkeypatch)
        if ticker != INTRADAY_TICKER:
            # To the złoty: "Wartość portfela" is rounded ("825,3 tys. zł"), so a small move may not show there.
            assert tile_of(view, "Wynik w okresie").value != tile_of(before, "Wynik w okresie").value
        elif period != "Maks.":  # the daily comparison is at closes; within the day the index moves live
            assert view.tiles[3].delta != before.tiles[3].delta
        before = view


def test_a_quote_the_shortcut_cannot_take_values_the_history_again(live, monkeypatch):
    """A live rate of a currency without NBP rates: `apply_live` refuses, so no kept history may be used (D-071)."""
    from ui import data

    monkeypatch.setattr(data, "apply_live", lambda *_: None)
    data._valuation.clear()
    quotes = base_quotes(live)
    store_quotes(live, moved(quotes, 11), datetime.now(UTC))
    try:
        assert not data.on_history(data.live_key(live)[0])
        assert_view_is_right(live, page_state(live, "Maks."), monkeypatch)
    finally:
        data._valuation.clear()


@pytest.fixture(scope="module")
def traded_today(live, tmp_path_factory):
    """A copy of the data in which one stock was bought today and another sold out, both for amounts not known yet: they
    are worth today's price and rate, so the flows of a part move with every quote (D-121)."""
    settings = Settings(data_dir=tmp_path_factory.mktemp("traded") / "data")
    shutil.copytree(live.data_dir, settings.data_dir)
    noon = f"{date.today()}T12:00:00+00:00"
    with closing(sqlite3.connect(settings.db_path)) as conn:
        bought, sold = conn.execute(
            "SELECT p.account_id, p.instrument_id FROM positions p JOIN instruments i ON i.id = p.instrument_id "
            "WHERE p.close_time IS NULL AND i.asset_class = 'stock' AND i.yahoo_ticker IS NOT NULL "
            "GROUP BY p.account_id, p.instrument_id ORDER BY i.xtb_symbol LIMIT 2").fetchall()
        conn.execute("INSERT INTO positions (account_id, position_id, instrument_id, side, volume, open_time, "
                     "open_price) VALUES (?, 'today', ?, 'BUY', 4, ?, 55)", (*bought, noon))
        conn.execute("UPDATE positions SET close_time = ?, close_price = 60, sale_value = NULL "
                     "WHERE close_time IS NULL AND account_id = ? AND instrument_id = ?", (noon, *sold))
        conn.commit()
    return settings


@pytest.mark.parametrize("period", ["1D", "1M", "Maks."])
@pytest.mark.parametrize("part", [STOCKS, CASH], ids=["stocks", "cash"])
def test_a_filter_on_a_day_with_trades(traded_today, monkeypatch, period, part):
    from ui.data import cached_valuation, live_key

    quotes = base_quotes(traded_today)
    store_quotes(traded_today, quotes, datetime.now(UTC))
    state = page_state(traded_today, period, part=part)
    flows = set()
    for seed in range(2):
        store_quotes(traded_today, moved(quotes, 70 + seed), datetime.now(UTC))
        assert_view_is_right(traded_today, state, monkeypatch)
        v = cached_valuation(live_key(traded_today)[0], part)
        flows.add(float(v.flows.loc[v.flows["date"] == state.end, "amount_pln"].sum()))
    assert len(flows) == 2  # today's flows did move with the quotes


def test_a_new_price_keeps_the_flows_of_a_filter(live, monkeypatch):
    """Without a trade today only the last day of the part is new: its flows are the kept ones."""
    from ui.data import cached_valuation, history_valuation, live_key

    from finance_analytics.portfolio import slicing

    counted, original = [], slicing.part_flows
    monkeypatch.setattr(slicing, "part_flows", lambda v: counted.append(1) or original(v))
    part = Slice(frozenset({"stock", "cash"}))  # not used elsewhere: nothing of it is kept yet
    values = set()
    for seed in range(3):
        store_quotes(live, moved(base_quotes(live), 80 + seed), datetime.now(UTC))
        key, _ = live_key(live)
        v = cached_valuation(key, part)
        values.add(float(v.total.iloc[-1]))
        assert v.flows is history_valuation(key, part).flows
    assert len(values) == 3 and len(counted) == 1


# ---------------------------------------------------------------------------------------- the "Dzisiaj" sparkline


def today_tile(view):
    return next(tile for tile in view.tiles if tile.label == "Dzisiaj")


def investments(settings, v: Valuation) -> tuple[Valuation, pd.Series, frozenset]:
    """The investments (D-102), their flows by date, and the aliases of the bank accounts."""
    banks = reports.bank_accounts(settings.db_path)
    invest = without_accounts(v, frozenset(banks["id"]))
    return invest, invest.flows.set_index("date")["amount_pln"].sort_index(), frozenset(banks["alias"])


@pytest.mark.parametrize("period, us", [("1D", False), ("1T", False), ("Maks.", False), ("Maks.", True)])
def test_the_today_sparkline_is_its_day_every_five_minutes(live, period, us):
    """D-117: in every period the tile's day as 1D draws it, as the result since the base close over that close and
    the day's flows; so it ends at the tile's percentage. Worked out here from the 5-minute values of the day."""
    from ui.data import cached_valuation, day_of, live_key, load_intraday
    from ui.portfolio_view import compute_headline, without_weekend

    now = datetime.now(UTC)
    store_quotes(live, moved(base_quotes(live), 31), now)  # a quote within the day, whatever the hour
    key, live_at = live_key(live)
    view = compute_headline(live, page_state(live, period, us=us), key, live_at, now)
    trend = today_tile(view).trend

    v = cached_valuation(key, WHOLE)
    invest, flows, banks = investments(live, v)
    window = day_of(v, by_us_session=us, now=now)
    rows = load_intraday(live, v, window).rows
    curve = rows[~rows["account"].isin(banks)].groupby("ts")["value_pln"].sum()
    capital = invest.total.asof(window.base) + flows[(flows.index > window.base) & (flows.index <= window.day)].sum()
    expected = without_weekend((curve - capital) / capital, window.day)
    assert len(expected) > 1
    assert trend == pytest.approx(expected.round(5).tolist(), abs=1e-9)
    tile = today_result(invest.total, flows, market_days(v), by_us_session=us, now=now)
    assert trend[-1] == pytest.approx(tile.change[1], abs=1e-5)
    assert "co 5 minut" in today_tile(view).series_note and "co 5 minut" in today_tile(view).help


def test_without_quotes_of_the_day_the_sparkline_keeps_the_sessions(live):
    """Offline before a fetch there are no 5-minute quotes of the day: the last month of sessions, as before D-117."""
    from ui.data import cached_valuation, live_key
    from ui.portfolio_view import compute_headline

    now = datetime.now(UTC)
    with closing(sqlite3.connect(live.db_path)) as conn:
        saved = conn.execute("SELECT ticker, ts, price FROM intraday_quotes").fetchall()
        conn.execute("DELETE FROM intraday_quotes")
        conn.commit()
    try:
        key, live_at = live_key(live)
        state = page_state(live, "Maks.")
        view = compute_headline(live, state, key, live_at, now)
    finally:
        with closing(sqlite3.connect(live.db_path)) as conn:
            conn.executemany("INSERT INTO intraday_quotes (ticker, ts, price) VALUES (?, ?, ?)", saved)
            conn.commit()
    v = cached_valuation(key, WHOLE)
    invest, flows, _ = investments(live, v)
    sessions = today_result(invest.total, flows, market_days(v), by_us_session=False, now=now).per_day
    assert today_tile(view).trend == sessions[sessions.index > state.end - pd.Timedelta(days=30)].round(5).tolist()
    assert "ostatni miesiąc" in today_tile(view).series_note


def test_a_session_after_a_weekend_leaves_the_weekend_out():
    """A US session counted from Friday's close (D-067): Saturday and Sunday would be most of a Monday sparkline."""
    from ui.portfolio_view import without_weekend

    moments = pd.date_range("2026-12-11 22:00", "2026-12-14 16:00", freq="5min", tz="Europe/Warsaw")  # Fri to Mon
    kept = without_weekend(pd.Series(1.0, index=moments), pd.Timestamp("2026-12-14")).index
    friday = pd.date_range("2026-12-11 22:00", "2026-12-12 00:00", freq="5min", tz="Europe/Warsaw")  # to its midnight
    monday = pd.date_range("2026-12-14 00:05", "2026-12-14 16:00", freq="5min", tz="Europe/Warsaw")
    assert kept.equals(friday.append(monday))
    # A day of its own on a weekend (calendar day, something moved on Saturday) keeps all of itself.
    saturday = pd.date_range("2026-12-12 00:00", "2026-12-13 00:00", freq="5min", tz="Europe/Warsaw")
    assert without_weekend(pd.Series(1.0, index=saturday), pd.Timestamp("2026-12-12")).index.equals(saturday)


# ---------------------------------------------------------------------------------- when nothing is computed again


# ------------------------------------------------------------------------------------ sparklines of longer periods


def test_a_daily_sparkline_has_every_weekday_and_a_long_one_every_week():
    from ui.data import daily_trend

    days = pd.date_range("2026-09-20", "2026-12-19", freq="D")  # Sunday to Saturday
    series = pd.Series(np.arange(len(days), dtype=float), index=days)
    series.iloc[10] = np.nan  # a Wednesday without a value
    quarter = daily_trend(series, 90)
    assert (quarter.index[0], quarter.index[-1]) == (days[0], days[-1])  # the start and today, weekend or not
    inner = quarter.index[1:-1]
    assert (inner.day_of_week < 5).all() and len(inner) == np.busday_count("2026-09-20", "2026-12-20") - 1
    pd.testing.assert_series_equal(quarter, series[quarter.index])
    long = pd.Series(np.arange(1096, dtype=float), index=pd.date_range("2023-12-20", periods=1096))
    assert len(daily_trend(long.iloc[-367:], 366)) > 260
    weekly, lowest = daily_trend(long, 1095), daily_trend(long, 1095, "min")
    assert len(weekly) == len(lowest) == 158 and weekly.iloc[-1] == long.iloc[-1] and (lowest < weekly).any()
    assert daily_trend(series.iloc[:0], 90).empty and len(daily_trend(series.iloc[:1], 0)) == 1


@pytest.mark.parametrize("period", ["3M", "YTD", "1R", "Maks."])
def test_the_sparklines_of_longer_periods_are_not_a_few_corners(live, period):
    """D-139: 3M used to have 14 points on a tile of 200 px, a year 13."""
    from ui.data import live_key
    from ui.portfolio_view import headline_view

    store_quotes(live, moved(base_quotes(live), 40), datetime.now(UTC))
    key, live_at = live_key(live)
    state = page_state(live, period)
    view = headline_view(live, state, key, live_at, datetime.now(UTC))
    days = (state.end - state.start).days
    weekdays = np.busday_count(state.start.date(), state.end.date())
    for label in ("Wartość portfela", "Wynik w okresie", "Czy pobiłeś giełdę?", "Wynik na walutach",
                  "Wpłacony kapitał", "Zysk do wpłat"):
        tile = tile_of(view, label)
        assert len(tile.trend) >= (weekdays - 1 if days <= 366 else days // 7), label
        shown = tile.series.dropna()
        assert tile.trend[-1] == pytest.approx(float(shown.iloc[-1]), abs=0.51 if tile.trend_kind == "money" else 1e-4)


def test_the_annual_rate_leaves_out_the_first_month(live):
    """A few days' result on a yearly basis would flatten the rest of the curve (D-139)."""
    from ui.data import cached_valuation, live_key
    from ui.portfolio_view import headline_view

    key, live_at = live_key(live)
    invested = investments(live, cached_valuation(key, WHOLE))[0].total
    month_after = invested.ne(0).idxmax() + pd.Timedelta(days=30)
    whole = tile_of(headline_view(live, page_state(live, "Maks."), key, live_at, datetime.now(UTC)),
                    "Rocznie od początku")
    assert month_after < whole.series.index[0] <= month_after + pd.Timedelta(days=7)
    assert "Bez pierwszego miesiąca" in whole.series_note
    quarter = tile_of(headline_view(live, page_state(live, "3M"), key, live_at, datetime.now(UTC)),
                      "Rocznie od początku")
    assert "Bez pierwszego miesiąca" not in quarter.series_note and len(quarter.trend) > 60


@pytest.fixture
def counted(live, monkeypatch):
    """The view of a state as the page asks for it, and how many times its figures were computed."""
    from ui import portfolio_view
    from ui.data import live_key

    store_quotes(live, base_quotes(live), datetime.now(UTC))
    counts = {"headline": 0, "positions": 0}
    for name in counts:
        original = getattr(portfolio_view, f"compute_{name}")

        def counting(*args, _name=name, _original=original):
            counts[_name] += 1
            return _original(*args)

        monkeypatch.setattr(portfolio_view, f"compute_{name}", counting)
    portfolio_view._headline.clear()
    portfolio_view._positions.clear()
    moment = datetime.now(UTC).replace(minute=2, second=0, microsecond=0)

    def draw(state, now=moment, live_at=None) -> tuple[int, int]:
        key, quoted = live_key(live)
        for name in counts:
            counts[name] = 0
        portfolio_view.headline_view(live, state, key, live_at or quoted, now)
        portfolio_view.positions_view(live, state, key, now)
        return counts["headline"], counts["positions"]

    return draw, moment


@pytest.mark.parametrize("period", PERIODS)
def test_a_redraw_without_a_new_price_computes_nothing(live, counted, period):
    draw, moment = counted
    state = page_state(live, period)
    assert draw(state) == (1, 1)
    for seconds in (1, 30, 150):  # within the same 5 minutes
        assert draw(state, moment + timedelta(seconds=seconds)) == (0, 0)
    store_quotes(live, base_quotes(live), datetime.now(UTC))  # the same prices again
    assert draw(state) == (0, 0)
    assert draw(state, moment + timedelta(minutes=5)) == (1, 1)  # the axes end "now"


def test_everything_the_figures_depend_on_is_in_the_key(live, counted):
    """A missing part of the key would show old numbers: each one alone must compute again."""
    draw, moment = counted
    state = page_state(live, "1D")
    assert draw(state) == (1, 1)
    later = datetime.now(UTC) + timedelta(minutes=7)
    yesterday = state.end - pd.Timedelta(days=1)
    for change in ({"real": True}, {"part": STOCKS}, {"by_us_session": True}, {"end": yesterday}):
        assert draw(dataclasses.replace(state, **change)) == (1, 1), change
    draw(state)  # only a few views are kept, and the changes above pushed this one out
    # The holdings table shows neither the period nor the theme's colours.
    for change in ({"period": "1M", "start": state.start - pd.Timedelta(days=30)}, {"mode": "dark"},
                   {"streaming": False}):
        assert draw(dataclasses.replace(state, **change)) == (1, 0), change
    assert draw(dataclasses.replace(state, streaming=False), live_at=later) == (1, 0)  # "ceny z 12:07"
    assert draw(state, live_at=later) == (0, 0)  # the stream does not show the time
    store_quotes(live, {"NVDA": (77.0, None)}, datetime.now(UTC))
    assert draw(state) == (1, 1)
    store_quotes(live, {INTRADAY_TICKER: (6123.0, "USD")}, datetime.now(UTC))
    assert draw(state) == (1, 0)  # the table has no S&P 500 in it
    assert draw(dataclasses.replace(state, period="Maks.", start=state.start - pd.Timedelta(days=300))) == (1, 0)


@pytest.mark.parametrize("period", ["1D", "Maks."])
def test_fetched_bars_show_at_once(live, counted, period):
    """Offline the bars come with a button (D-031): a fetch that only corrects a price counts too. In every period,
    as the sparkline of "Dzisiaj" is the day every 5 minutes (D-117)."""
    draw, _ = counted
    state = page_state(live, period)
    draw(state)

    class Bars:
        price = 61.0

        def bars(self, ticker, interval="5m"):
            hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
            return [(hour - timedelta(hours=2), self.price)]

    client = Bars()
    update_intraday(live, ["NVDA"], manual=True, client=client)
    assert draw(state) == (1, 0)
    client.price = 62.0
    update_intraday(live, ["NVDA"], manual=True, client=client)
    assert draw(state) == (1, 0)
    assert draw(state) == (0, 0)


def test_a_filter_of_bonds_or_cash_works_after_inflation(live):
    """A part without any purchase lots used to break "Po inflacji"."""
    from ui.data import live_key
    from ui.portfolio_view import headline_view, positions_view

    state = page_state(live, "1R", part=CASH, real=True)
    key, live_at = live_key(live)
    assert headline_view(live, state, key, live_at).tiles[0].value != "–"
    assert positions_view(live, state, key).empty


# ----------------------------------------------------------------------------------------------------- memory


def test_many_prices_keep_only_a_few_views_and_no_valuations(live):
    """With the stream the key changes every second: old views must go, and take their valuations with them."""
    from ui.data import live_key
    from ui.portfolio_view import Headline, headline_view, positions_view

    def alive() -> list:
        gc.collect()
        return [o for o in gc.get_objects() if isinstance(o, (Headline, Valuation))]

    # The caches are shared by the whole process: what the tests before this one left in them does not count. The list
    # keeps those objects alive, so their ids cannot go to new ones.
    earlier = alive()
    known = {id(o) for o in earlier}
    quotes = base_quotes(live)
    store_quotes(live, quotes, datetime.now(UTC))
    state = page_state(live, "1R")
    for seed in range(40):
        store_quotes(live, moved(quotes, 100 + seed), datetime.now(UTC))
        key, live_at = live_key(live)
        headline_view(live, state, key, live_at)
        positions_view(live, state, key)
    kept = [o for o in alive() if id(o) not in known]
    assert 1 <= sum(isinstance(o, Headline) for o in kept) <= 8
    # The history (2), the valuations (2) and the filtered ones of both (2 + 2).
    assert 1 <= sum(isinstance(o, Valuation) for o in kept) <= 8


# ------------------------------------------------------------------------------------------------------- the page


@pytest.mark.parametrize("period", PERIODS)
def test_portfel_redraws_on_the_fragments_own_timer(live, monkeypatch, period):
    """Not a full run: the fragments read the newest quotes themselves."""
    from ui.data import FULL_RUN

    monkeypatch.setenv(DATA_DIR_ENV, str(live.data_dir))
    quotes = base_quotes(live)
    at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
    at.session_state["period"], at.session_state[FULL_RUN] = period, False
    shown = set()
    for seed in (21, 22):
        store_quotes(live, moved(quotes, seed), datetime.now(UTC))
        at.run()
        assert not at.exception, at.exception
        shown.add(at.metric[0].value)
    assert len(shown) == 2


# ------------------------------------------------------------------------ the figures of a tile agree with each other


def tile_of(view, label: str):
    return next(tile for tile in view.tiles if tile.label == label)


@pytest.mark.parametrize("real", [False, True])
def test_between_two_us_sessions_1d_is_the_tiles_session(live, real):
    """D-124: at 10:00 "Dzisiaj" by US sessions still shows the last session. The result, its chart and the TWR of 1D
    are that session's too: this morning's prices belong to the next one."""
    from ui.data import cached_valuation, day_of, live_key, period_end
    from ui.portfolio_view import compute_headline

    store_quotes(live, moved(base_quotes(live), 41), datetime.now(UTC))
    now = datetime.now().astimezone().replace(hour=10, minute=0, second=0, microsecond=0).astimezone(UTC)
    key, live_at = live_key(live)
    v = cached_valuation(key, WHOLE)
    window = day_of(v, by_us_session=True, now=now)
    end = v.total.index[-1]
    assert window.last == window.day < end and period_end(end, window) == window.day
    assert period_end(end, None) == end and period_end(end, day_of(v, by_us_session=False, now=now)) == end
    state = dataclasses.replace(page_state(live, "1D", real=real, us=True), start=window.base)
    view = compute_headline(live, state, key, live_at, now)
    today, result = tile_of(view, "Dzisiaj"), tile_of(view, "Wynik w okresie")
    assert result.value == today.badges[0][0]
    assert float(result.series.iloc[-1]) == pytest.approx(today.badges[0][1], abs=0.01)
    assert result.delta.startswith(today.value.split(",")[0])
    invest, flows, _ = investments(live, v)
    if not real:
        inside = flows[(flows.index > window.base) & (flows.index <= window.day)].sum()
        assert today.badges[0][1] == pytest.approx(
            invest.total[window.day] - invest.total[window.base] - inside, abs=0.01)


@pytest.mark.parametrize("part", [WHOLE, STOCKS], ids=["whole", "stocks"])
def test_the_result_since_the_start_is_the_whole_profit(live, part):
    """D-126: "Maks." is the value less everything put in, the day of the first purchase included."""
    from ui.data import cached_valuation, live_key
    from ui.fmt import fmt_money
    from ui.portfolio_view import compute_headline

    store_quotes(live, moved(base_quotes(live), 43), datetime.now(UTC))
    key, live_at = live_key(live)
    view = compute_headline(live, page_state(live, "Maks.", part=part), key, live_at, datetime.now(UTC))
    invest, flows, _ = investments(live, cached_valuation(key, part))
    profit = float(invest.total.iloc[-1] - flows.sum())
    result = tile_of(view, "Wynik w okresie")
    assert result.value == fmt_money(profit, decimals=0, signed=True)
    assert float(result.series.iloc[-1]) == pytest.approx(profit)
    if part is STOCKS:  # bought at a price other than that day's close
        assert abs(float(result.series.iloc[0])) > 0.01


@pytest.mark.parametrize("real", [False, True])
def test_the_index_starts_with_the_first_deposit(live, real):
    """D-126: a part of the portfolio first bought when the S&P 500 is known already. Its line starts with the money
    paid, so its result starts at zero, and the two results are as far apart as the tile says."""
    from ui.data import cached_valuation, live_key
    from ui.portfolio_view import INDEX_NAME, compute_headline

    store_quotes(live, moved(base_quotes(live), 59), datetime.now(UTC))
    key, live_at = live_key(live)
    lots = cached_valuation(key, WHOLE).lots
    first = lots[lots["asset_class"] == "stock"].groupby("symbol")["open_date"].min()
    late = Slice(symbols=frozenset(first[first > "2024-10-07"].index[:1]))
    assert late.symbols
    view = compute_headline(live, page_state(live, "Maks.", part=late, real=real), key, live_at, datetime.now(UTC))
    result, gap = tile_of(view, "Wynik w okresie").series, tile_of(view, "Czy pobiłeś giełdę?").series
    index = next(trace for trace in view.draw("Wynik", True).data if trace.name == INDEX_NAME)
    assert abs(float(result.iloc[0])) > 0.01  # bought at a price other than that day's close
    assert float(index.y[0]) == pytest.approx(0, abs=0.01)
    assert float(gap.iloc[0]) == pytest.approx(float(result.iloc[0]), abs=0.01)
    assert float(result[gap.index[-1]] - index.y[-1]) == pytest.approx(float(gap.iloc[-1]), abs=0.01)


def amounts(tile) -> dict[str, float]:
    """The amounts in the tooltip of "Czy pobiłeś giełdę?" (D-169)."""
    found = {}
    for name, label in (("own", "Ty"), ("index", "S&P 500 w Twoich walutach"), ("gap", "Różnica")):
        text = re.search(rf"{label}: ([+−-]?[\d\s]+)\szł", tile.help).group(1)
        found[name] = float(re.sub(r"\s", "", text).replace("−", "-"))
    return found


@pytest.mark.parametrize("period", PERIODS)
@pytest.mark.parametrize("part, real, us", [(WHOLE, False, False), (WHOLE, True, True), (STOCKS, False, False)])
def test_the_gap_to_the_market_adds_up_with_the_result(live, period, part, real, us):
    """D-169: the result in the period less the S&P 500's is the gap, the tile's only amount, and the two lines on the
    chart are as far apart."""
    from ui.data import live_key
    from ui.portfolio_view import INDEX_NAME, compute_headline

    store_quotes(live, moved(base_quotes(live), 61), datetime.now(UTC))
    key, live_at = live_key(live)
    view = compute_headline(live, page_state(live, period, part=part, real=real, us=us), key, live_at,
                            datetime.now(UTC))
    tile, result = tile_of(view, "Czy pobiłeś giełdę?"), tile_of(view, "Wynik w okresie")
    shown = amounts(tile)
    assert shown["own"] - shown["index"] == shown["gap"]
    assert not tile.badges and tile.delta.startswith("+") == (shown["gap"] > 0)
    assert tile.value == ("Tak" if shown["gap"] > 0 else "Nie")
    from ui.fmt import fmt_money
    assert result.value == fmt_money(shown["own"], decimals=0, signed=True)
    lines = view.draw("Wynik", True).data
    index = next(trace for trace in lines if trace.name == INDEX_NAME)
    assert float(index.y[-1]) == pytest.approx(shown["index"], abs=1.01)


def test_a_comparison_that_ends_before_today_says_so_under_the_amounts(live, monkeypatch):
    """Without quotes of the index it ends at its last close (D-080). The user's result is then the one of that day,
    not the live one of "Wynik w okresie" on the next tile, so the reader must see the day next to it."""
    from ui import portfolio_view
    from ui.data import live_key, load_index_to_now
    from ui.fmt import fmt_date

    store_quotes(live, moved(base_quotes(live), 71), datetime.now(UTC))
    key, live_at = live_key(live)
    state = page_state(live, "1R")

    def closed_yesterday(*args, **kwargs):
        known = load_index_to_now(*args, **kwargs)
        return dataclasses.replace(known, level=known.level.where(known.level.index < known.level.index[-1]))

    complete = tile_of(portfolio_view.compute_headline(live, state, key, live_at, datetime.now(UTC)),
                       "Czy pobiłeś giełdę?")
    assert "Stan na" not in complete.help
    monkeypatch.setattr(portfolio_view, "load_index_to_now", closed_yesterday)
    view = portfolio_view.compute_headline(live, state, key, live_at, datetime.now(UTC))
    tile, result = tile_of(view, "Czy pobiłeś giełdę?"), tile_of(view, "Wynik w okresie").series
    yesterday = state.end - pd.Timedelta(days=1)
    assert tile.series.index[-1] == yesterday
    amounts_part, explanation = tile.help.split("Sprawdza", 1)
    assert f"Stan na {fmt_date(yesterday)}, ostatni dzień z notowaniem indeksu" in amounts_part
    assert amounts(tile)["own"] == pytest.approx(float(result[yesterday]), abs=0.51)


@pytest.fixture
def before_the_close(live, tmp_path):
    """The same data before Yahoo gives the total-return close of the newest session: its closes end a session
    earlier, and the price index has quotes up to now."""
    from finance_analytics.market.hours import last_opened_session, previous_trading_day

    settings = Settings(data_dir=tmp_path / "data")
    shutil.copytree(live.data_dir, settings.data_dir)
    closed = previous_trading_day(last_opened_session(datetime.now(UTC)))
    with closing(sqlite3.connect(settings.db_path)) as conn:
        conn.execute("DELETE FROM prices WHERE ticker = ? AND date > ?", (BENCHMARK_TICKER, closed.isoformat()))
        conn.commit()
    store_quotes(settings, moved(base_quotes(settings), 73), datetime.now(UTC))
    return settings


@pytest.mark.parametrize("period", ["3M", "YTD", "1R", "Maks."])
def test_longer_periods_follow_the_market_up_to_now(before_the_close, period):
    """D-167: the comparison ends where "Wynik w okresie" does, so its amounts start from the number on that tile, and
    a new quote of the S&P 500 alone moves it."""
    from ui.data import live_key
    from ui.fmt import fmt_money
    from ui.portfolio_view import headline_view

    settings, shown = before_the_close, []
    for price in (6000.0, 6300.0):
        store_quotes(settings, {INTRADAY_TICKER: (price, "USD")}, datetime.now(UTC))
        key, live_at = live_key(settings)
        state = page_state(settings, period)
        view = headline_view(settings, state, key, live_at, datetime.now(UTC))
        tile, result = tile_of(view, "Czy pobiłeś giełdę?"), tile_of(view, "Wynik w okresie")
        shown.append(amounts(tile))
        assert tile.series.index[-1] == state.end and "Stan na" not in tile.help and "bez dywidend" in tile.help
        assert result.value == fmt_money(shown[-1]["own"], decimals=0, signed=True)
        assert shown[-1]["own"] - shown[-1]["index"] == shown[-1]["gap"]
    assert shown[0]["own"] == shown[1]["own"] and shown[0]["index"] < shown[1]["index"]


@pytest.mark.parametrize("period", ["1T", "1M", "1R"])
def test_offline_the_index_does_not_follow_quotes_the_holdings_do_not(before_the_close, period):
    """Quotes of today can be saved offline too (fetched on request, or left from earlier that day), but they do not
    value the holdings, so the index does not take them either and the tile names its last day."""
    from ui.data import live_key
    from ui.portfolio_view import headline_view

    settings, shown = before_the_close, []
    save_preferences(settings, Preferences(network="offline"))
    with closing(sqlite3.connect(settings.db_path)) as conn:  # the last update came before today's prices
        conn.execute("DELETE FROM prices WHERE date >= ?", (date.today().isoformat(),))
        conn.execute("DELETE FROM fx_rates WHERE date >= ?", (date.today().isoformat(),))
        conn.commit()
    for price in (6000.0, 6300.0):
        store_quotes(settings, {INTRADAY_TICKER: (price, "USD")}, datetime.now(UTC))
        key, live_at = live_key(settings)
        view = headline_view(settings, page_state(settings, period), key, live_at, datetime.now(UTC))
        shown.append(tile_of(view, "Czy pobiłeś giełdę?"))
    assert amounts(shown[0]) == amounts(shown[1])
    if period == "1R":
        assert all("Stan na" in tile.help and "bez dywidend (" not in tile.help for tile in shown)


def test_the_market_result_is_the_deposits_in_the_index_and_the_same_currencies(live):
    """D-169, by hand: day by day the money in the index grows like the index in dollars and by the return the
    portfolio's currencies gave that day; every deposit joins it on its day."""
    from ui.data import cached_valuation, live_key
    from ui.portfolio_view import compute_headline, gains

    store_quotes(live, moved(base_quotes(live), 67), datetime.now(UTC))
    key, live_at = live_key(live)
    v = cached_valuation(key, WHOLE)
    invest, flows, _ = investments(live, v)
    with closing(sqlite3.connect(live.db_path)) as conn:
        closes = pd.read_sql("SELECT date, close FROM prices WHERE ticker = ? ORDER BY date", conn,
                             params=(BENCHMARK_TICKER,), parse_dates=["date"]).set_index("date")["close"]
    level, currency = closes.reindex(invest.total.index, method="ffill"), gains(invest).sources["fx"]
    paid = flows.groupby(level=0).sum()  # several deposits on one day, also on the first
    worth = float(paid[invest.total.index[0]])
    for before, day in zip(invest.total.index, invest.total.index[1:], strict=False):
        worth *= level[day] / level[before] * (1 + currency.get(day, 0.0) / invest.total[before])
        worth += paid.get(day, 0.0)
    shown = amounts(tile_of(compute_headline(live, page_state(live, "Maks."), key, live_at, datetime.now(UTC)),
                            "Czy pobiłeś giełdę?"))
    assert shown["index"] == pytest.approx(worth - flows.sum(), abs=1.01)
    assert shown["own"] == pytest.approx(invest.total.iloc[-1] - flows.sum(), abs=0.51)


@pytest.mark.parametrize("period", ["1T", "1M", "1R"])
def test_a_move_of_the_dollar_is_on_both_sides(live, period):
    """D-169: with the dollar 2 % up on the last day the S&P 500 gains what the portfolio's currencies do, so the gap
    only moves by the same 2 % at most."""
    from ui.data import live_key
    from ui.portfolio_view import compute_headline

    quotes, shown, currencies = base_quotes(live), [], []
    for factor in (1.0, 1.02):
        store_quotes(live, quotes | {"USDPLN=X": (quotes["USDPLN=X"][0] * factor, "PLN")}, datetime.now(UTC))
        key, live_at = live_key(live)
        view = compute_headline(live, page_state(live, period), key, live_at, datetime.now(UTC))
        shown.append(amounts(tile_of(view, "Czy pobiłeś giełdę?")))
        currencies.append(float(tile_of(view, "Wynik na walutach").series.iloc[-1]))
    before, after = shown
    assert currencies[1] - currencies[0] > 100
    assert after["own"] - before["own"] == pytest.approx(currencies[1] - currencies[0], abs=2.01)
    assert abs(after["gap"] - before["gap"]) <= 0.02 * abs(before["gap"]) + 2.01


@pytest.mark.parametrize("period", ["1T", "1M"])
def test_beating_the_market_every_hour_is_the_same_after_inflation(live, period):
    """D-127: the index is nominal, so both sides are compared in nominal złoty and the gap is restated afterwards. The
    last day's złoty is today's, so the final gap and both returns do not depend on "Po inflacji"."""
    from ui.data import live_key
    from ui.portfolio_view import compute_headline

    store_quotes(live, moved(base_quotes(live), 47), datetime.now(UTC))
    key, live_at = live_key(live)
    shown = {}
    for real in (False, True):
        view = compute_headline(live, page_state(live, period, real=real), key, live_at, datetime.now(UTC))
        assert not view.hours_missing
        tile = tile_of(view, "Czy pobiłeś giełdę?")
        shown[real] = (tile.value, tile.delta, re.search(r"bez walut: Ty .*%, S&P 500 .*%", tile.help).group(0))
    assert shown[True] == shown[False]


def test_the_enlarged_charts_end_at_the_shown_day(live):
    """The "1D" of an enlarged chart (D-076) holds what was held at the end of the day it shows, so only the deposits
    up to that day are taken off (D-124)."""
    from ui.data import cached_valuation, day_of, live_key
    from ui.portfolio_view import compute_headline

    store_quotes(live, moved(base_quotes(live), 53), datetime.now(UTC))
    key, live_at = live_key(live)
    now = datetime.now(UTC)
    view = compute_headline(live, page_state(live, "Maks.", us=True), key, live_at, now)
    v = cached_valuation(key, WHOLE)
    invest, flows, _ = investments(live, v)
    day = day_of(v, by_us_session=True, now=now).day
    curve = tile_of(view, "Wynik w okresie").series_today()
    assert float(curve.iloc[-1]) == pytest.approx(invest.total[day] - flows[flows.index <= day].sum(), abs=0.01)
    paid = tile_of(view, "Wpłacony kapitał").series_today()
    assert paid.nunique() == 1 and float(paid.iloc[0]) == pytest.approx(flows[flows.index <= day].sum())
