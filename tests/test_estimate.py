""""Estymacja z USA" (D-113): European ETFs priced by their US twins after Europe closes. Hand-computed cases on made-up
quotes, then the page. No network, synthetic data."""

from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest
from test_analysis_pages import PAGES, data_dir  # noqa: F401  (a fixture)

from finance_analytics import reports
from finance_analytics.config import DATA_DIR_ENV, Settings
from finance_analytics.market.hours import EXCHANGES
from finance_analytics.market.intraday import quote_lookup, store_bars
from finance_analytics.market.live import live_symbols, read_live, store_quotes, update_twins
from finance_analytics.portfolio.estimate import (
    Twin,
    apply_factors,
    estimated_quotes,
    past_factors,
    price_factor,
    prices_now,
)
from finance_analytics.portfolio.intraday import by_us_day
from finance_analytics.portfolio.valuation import load_inputs, value_portfolio
from finance_analytics.preferences import Preferences, load_preferences, save_preferences
from finance_analytics.sources.instruments import is_hedged, us_twin

WARSAW = ZoneInfo("Europe/Warsaw")
LONDON, XETRA = EXCHANGES[1], EXCHANGES[2]
IN_EURO = Twin("ABCD.DE", "ABCD.DE", "EUR", "VOO")
HEDGED = Twin("ABCH.DE", "ABCH.DE", "EUR", "VOO", hedged=True)
IN_DOLLARS = Twin("VUAA.UK", "VUAA.L", "USD", "VOO")
IN_ZLOTY = Twin("ETFX.PL", "ETFX.WA", "PLN", "VOO")


def at(text: str) -> datetime:
    """'2026-12-15 17:30' in Warsaw."""
    return datetime.fromisoformat(text).replace(tzinfo=WARSAW)


def lookup_of(quotes: dict[str, dict[str, float]]):
    """Quotes as {ticker: {Warsaw time: price}} -> the last one at or before a moment."""
    table = {t: sorted((at(k), p) for k, p in points.items()) for t, points in quotes.items()}

    def lookup(ticker, moment):
        return next(((ts, p) for ts, p in reversed(table.get(ticker, [])) if ts <= moment), None)

    return lookup


def frame_of(quotes: dict[str, dict[str, float]]) -> pd.DataFrame:
    return pd.DataFrame({t: {pd.Timestamp(at(k)).tz_convert("UTC"): p for k, p in points.items()}
                         for t, points in quotes.items()}).sort_index()


# Tuesday 15 December 2026, an ordinary day: both closes in Europe at 17:30 in Warsaw, the US one at 22:00.
TUESDAY = {
    "VOO": {"2026-12-15 17:30": 600.0, "2026-12-15 20:00": 606.0, "2026-12-15 22:00": 612.0},
    "USDPLN=X": {"2026-12-15 17:30": 4.00, "2026-12-15 20:00": 4.008, "2026-12-15 22:00": 4.02},
    "EURPLN=X": {"2026-12-15 17:30": 4.30, "2026-12-15 20:00": 4.30, "2026-12-15 22:00": 4.343},
}


# ------------------------------------------------------------------------------------------------ the factor


def test_session_close_is_until_when_a_price_was_the_markets():
    assert XETRA.session_close(at("2026-12-15 12:00")) == at("2026-12-15 17:30")  # still ahead: in session
    assert XETRA.session_close(at("2026-12-15 17:30")) == at("2026-12-15 17:30")
    assert XETRA.session_close(at("2026-12-16 08:59")) == at("2026-12-15 17:30")
    assert XETRA.session_close(at("2026-12-13 12:00")) == at("2026-12-11 17:30")  # Sunday: Friday's
    assert XETRA.session_close(at("2026-12-27 12:00")) == at("2026-12-23 17:30")  # 24 to 26 December closed
    assert LONDON.session_close(at("2026-12-24 18:00")) == at("2026-12-24 13:30")  # half a day in London


def test_an_etf_in_euro_follows_its_twin_and_the_dollar_against_the_euro():
    """The twin +1,0 % and USD/PLN +0,2 % since the close, EUR/PLN unchanged: 1,01 x 1,002."""
    lookup = lookup_of(TUESDAY)
    seen, until = at("2026-12-15 17:30"), at("2026-12-15 20:00")
    assert price_factor(IN_EURO, seen, until, lookup) == pytest.approx(1.01 * 1.002)
    assert price_factor(IN_DOLLARS, seen, until, lookup) == pytest.approx(1.01)  # priced in dollars: no currency in it
    assert price_factor(HEDGED, seen, until, lookup) == pytest.approx(1.01)  # the dollar does not move it
    # At the US close the euro had gained 1 % against the złoty and the dollar 0,5 %.
    assert price_factor(IN_EURO, seen, at("2026-12-15 22:00"), lookup) == pytest.approx(1.02 * 1.005 / 1.01)
    # Warsaw closes at 17:00, half an hour earlier, and the fund is priced in złoty: the whole dollar move counts.
    earlier = lookup_of({"VOO": {"2026-12-15 17:00": 597.0, **TUESDAY["VOO"]},
                         "USDPLN=X": {"2026-12-15 17:00": 3.99, **TUESDAY["USDPLN=X"]}})
    assert price_factor(IN_ZLOTY, seen, until, earlier) == pytest.approx(606 / 597 * 4.008 / 3.99)


def test_in_session_and_without_quotes_the_real_price_stays():
    lookup = lookup_of(TUESDAY)
    assert price_factor(IN_EURO, at("2026-12-15 12:00"), at("2026-12-15 12:00"), lookup) == 1.0
    assert price_factor(IN_EURO, at("2026-12-15 17:30"), at("2026-12-15 20:00"), lookup_of({})) == 1.0
    # The twin's last quote before the close is from the day before: a guess from it would count that day's move.
    gap = {"VOO": {"2026-12-14 22:00": 590.0, "2026-12-15 20:00": 606.0}}
    assert price_factor(IN_EURO, at("2026-12-15 17:30"), at("2026-12-15 20:00"), lookup_of(gap)) == 1.0
    # Without the rates only the twin's move counts.
    assert price_factor(IN_EURO, at("2026-12-15 17:30"), at("2026-12-15 20:00"),
                        lookup_of({"VOO": TUESDAY["VOO"]})) == pytest.approx(1.01)


def test_a_warsaw_fund_hedged_to_the_zloty_follows_its_twin_without_the_dollar():
    """ETFBNDXPL: Warsaw closes at 17:00, and from then on only the Nasdaq-100 moves it."""
    symbol = "ETFBNDXPL.PL"
    fund = Twin(symbol, "ETFBNDXPL.WA", "PLN", us_twin(symbol, None, "ETF"), is_hedged(symbol, None))
    lookup = lookup_of({"QQQ": {"2026-12-15 17:00": 500.0, "2026-12-15 22:00": 510.0},
                        "USDPLN=X": {"2026-12-15 17:00": 4.0, "2026-12-15 22:00": 4.2}})
    seen = at("2026-12-15 16:55")
    assert price_factor(fund, seen, at("2026-12-15 22:00"), lookup) == pytest.approx(1.02)


# -------------------------------------------------------------------------------------------- past days and today


def test_past_days_take_the_evening_of_their_own_day():
    """Two US evenings of +2 % and −1 %. Wednesday's result is Wednesday's whole US day, not Tuesday's evening again."""
    quotes = {"VOO": {**TUESDAY["VOO"], "2026-12-16 17:30": 620.0, "2026-12-16 22:00": 613.8}}
    days = pd.date_range("2026-12-14", "2026-12-16", freq="D")
    factors = past_factors([IN_DOLLARS], days, {"VUAA.L": days}, WARSAW, lookup_of(quotes))
    assert factors.index.tolist() == [pd.Timestamp("2026-12-15"), pd.Timestamp("2026-12-16")]  # no quotes on Monday
    assert factors["VUAA.L"].tolist() == pytest.approx([1.02, 0.99])
    # The ETF closed at 100 on Tuesday and, following the index, at 100 x 620 / 600 on Wednesday.
    tuesday, wednesday = 100 * 1.02, 100 * 620 / 600 * 0.99
    assert wednesday / tuesday - 1 == pytest.approx(613.8 / 612.0 - 1)  # exactly the twin's close-to-close move


def test_a_weekend_adds_nothing_and_holidays_on_one_side_work():
    weekend = pd.date_range("2026-12-11", "2026-12-13", freq="D")
    friday = {"VOO": {"2026-12-11 17:30": 600.0, "2026-12-11 22:00": 606.0, "2026-12-12 01:00": 609.0}}
    closes = pd.DatetimeIndex(["2026-12-11"])
    factors = past_factors([IN_DOLLARS], weekend, {"VUAA.L": closes}, WARSAW, lookup_of(friday))
    # The same to the last digit, or a Sunday would look like a session.
    assert factors["VUAA.L"].tolist() == [factors["VUAA.L"].iloc[0]] * 3
    assert factors["VUAA.L"].iloc[0] == pytest.approx(1.01)  # the regular close, not the post-market
    # Thanksgiving: Europe trades, the US does not.
    thursday = pd.DatetimeIndex(["2026-11-26"])
    quotes = {"VOO": {"2026-11-25 17:30": 600.0, "2026-11-25 22:00": 606.0}}
    assert past_factors([IN_DOLLARS], thursday, {"VUAA.L": thursday}, WARSAW, lookup_of(quotes)).empty
    # 24 December: Xetra is closed all day, the US trades until 19:00 in Warsaw. The price is from the 23rd.
    eve = {"VOO": {"2026-12-23 17:30": 600.0, "2026-12-23 22:00": 606.0, "2026-12-24 19:00": 618.0}}
    factors = past_factors([HEDGED], pd.date_range("2026-12-23", "2026-12-24"),
                           {"ABCH.DE": pd.DatetimeIndex(["2026-12-23"])}, WARSAW, lookup_of(eve))
    assert factors["ABCH.DE"].tolist() == pytest.approx([1.01, 1.03])


def test_todays_price_is_real_in_session_and_estimated_after_it():
    last = {"VUAA.L": (pd.Timestamp("2026-12-14"), 99.0)}
    quotes = {"VUAA.L": {"2026-12-15 12:00": 100.0, "2026-12-15 17:30": 101.0}, "VOO": TUESDAY["VOO"]}
    noon = prices_now([IN_DOLLARS], at("2026-12-15 12:00"), {"VUAA.L": 100.25}, last, lookup_of(quotes))
    assert noon == {"VUAA.L": 100.25}  # exactly the live price
    # In the evening the last live quote may be the one from noon (the app was closed at 17:30): the newest saved price
    # of the day counts.
    evening = prices_now([IN_DOLLARS], at("2026-12-15 20:00"), {"VUAA.L": 100.25}, last, lookup_of(quotes))
    assert evening["VUAA.L"] == pytest.approx(101.0 * 1.01)


def test_before_the_open_the_estimate_is_yesterdays_until_the_us_trades_again():
    last = {"VUAA.L": (pd.Timestamp("2026-12-15"), 101.0)}
    lookup = lookup_of({"VOO": {**TUESDAY["VOO"], "2026-12-15 23:30": 615.0}})
    morning = prices_now([IN_DOLLARS], at("2026-12-16 08:00"), {}, last, lookup)
    assert morning["VUAA.L"] == pytest.approx(101.0 * 1.02)  # the US close; the post-market was yesterday's
    # Offline at noon with yesterday's data: the exchange is open, but the price is not from this session.
    assert prices_now([IN_DOLLARS], at("2026-12-16 12:00"), {}, last, lookup) == morning
    assert prices_now([IN_DOLLARS], at("2026-12-16 12:00"), {}, {}, lookup) == {}  # never priced


def test_quotes_within_the_day_follow_the_same_rule_as_single_moments():
    rng = np.random.default_rng(3)
    times = pd.date_range("2026-12-10 00:00", "2026-12-16 12:00", freq="30min", tz="UTC")
    frame = pd.DataFrame({t: base * np.exp(np.cumsum(rng.normal(0, 0.001, len(times))))
                          for t, base in {"VOO": 600, "USDPLN=X": 4, "EURPLN=X": 4.3, "ABCD.DE": 100, "VUAA.L": 110,
                                          "ABCH.DE": 90, "ETFX.WA": 70}.items()}, index=times)
    for twin in (IN_EURO, IN_DOLLARS, HEDGED, IN_ZLOTY):  # each exchange's own quotes only while it is open
        for day in {t.date() for t in times}:
            opens = datetime.combine(day, twin.exchange.opens, tzinfo=twin.exchange.tz)
            closes = datetime.combine(day, twin.exchange.closes(day), tzinfo=twin.exchange.tz)
            closed = (times < opens) | (times > closes) if twin.exchange.is_trading_day(day) else True
            mask = (times.date == day) & closed
            frame.loc[mask, twin.ticker] = np.nan
    before = frame.copy()
    result = estimated_quotes(frame, [IN_EURO, IN_DOLLARS, HEDGED, IN_ZLOTY])
    pd.testing.assert_frame_equal(frame, before)  # the frame is shared by every redraw

    def lookup(ticker, moment):
        known = frame[ticker].dropna()
        known = known[known.index <= moment]
        return (known.index[-1].to_pydatetime(), float(known.iloc[-1])) if len(known) else None

    moved = 0
    for twin in (IN_EURO, IN_DOLLARS, HEDGED, IN_ZLOTY):
        for moment in times[::7]:
            own = lookup(twin.ticker, moment)
            if own is None:
                continue
            want = own[1] * price_factor(twin, own[0], moment.to_pydatetime(), lookup)
            assert result.at[moment, twin.ticker] == pytest.approx(want, rel=1e-12), (twin.ticker, moment)
            moved += want != own[1]
    assert moved > 40
    assert result["VOO"].equals(frame["VOO"])


# --------------------------------------------------------------------------------------------------- the database


@pytest.fixture(scope="module")
def portfolio(data_dir, tmp_path_factory):  # noqa: F811
    """The pages' data directory online, with the twins quoted every half an hour for five weeks: the US gains 2 % from
    the European close to its own on every trading day."""
    settings = Settings(data_dir=tmp_path_factory.mktemp("estimate") / "data")
    shutil.copytree(data_dir.data_dir, settings.data_dir)
    now = datetime.now(UTC)
    with closing(sqlite3.connect(settings.db_path)) as conn:
        twins = [r[0] for r in conn.execute("SELECT DISTINCT twin FROM instruments WHERE twin IS NOT NULL")]
        start = now.replace(minute=0, second=0, microsecond=0) - timedelta(days=36)
        bars, level = [], 500.0
        for step in range(36 * 48 + 2):
            moment = start + timedelta(minutes=30 * step)
            clock = moment.astimezone(ZoneInfo("America/New_York"))
            if clock.weekday() < 5 and (11, 30) < (clock.hour, clock.minute) <= (16, 0):
                level *= 1.02 ** (1 / 9)
            if moment <= now:
                bars += [(twin, moment, level) for twin in twins]
        store_bars(conn, bars, now)
        conn.commit()
    save_preferences(settings, Preferences(network="online", live_source="stream", stream_seconds=1))
    return settings


def test_the_feed_follows_the_twins_but_they_value_nothing(portfolio):
    symbols = live_symbols(portfolio)
    assert {"VOO", "URTH", "USDPLN=X"} <= set(symbols) and symbols[-1] == "^GSPC"
    assert len(symbols) == len(set(symbols))
    store_quotes(portfolio, {"VOO": (640.0, "USD"), "VUAA.L": (70.0, "USD")}, datetime.now(UTC))
    prices, _, _ = read_live(portfolio.db_path)
    assert "VUAA.L" in prices and "VOO" not in prices
    with closing(sqlite3.connect(portfolio.db_path)) as conn:
        conn.execute("DELETE FROM live_quotes")
        conn.execute("DELETE FROM intraday_quotes WHERE ticker IN ('VOO', 'VUAA.L') AND price IN (640.0, 70.0)")
        conn.commit()


def test_the_twins_come_with_an_explicit_request_offline_too(tmp_path, data_dir):  # noqa: F811
    settings = Settings(data_dir=tmp_path / "data")
    shutil.copytree(data_dir.data_dir, settings.data_dir)  # offline, the default
    asked = []

    class Bars:
        def bars(self, ticker, interval="5m"):
            asked.append((ticker, interval))
            return [(datetime.now(UTC) - timedelta(hours=1), 600.0)]

    report = update_twins(settings, client=Bars())
    assert report.rows and {("VOO", "5m"), ("VOO", "1h"), ("USDPLN=X", "1h")} <= set(asked)
    with closing(sqlite3.connect(settings.db_path)) as conn:
        conn.execute("UPDATE instruments SET twin = NULL")
        conn.commit()
    assert update_twins(settings, client=None) is None  # nothing to ask for, so no request at all
    with closing(sqlite3.connect(settings.db_path)) as conn:  # but a day Yahoo's daily prices left out needs quotes too
        conn.execute("INSERT OR REPLACE INTO unconfirmed_closes (ticker, date, left_out) "
                     "VALUES ('IWDA.L', '2026-12-21', 1)")
        conn.commit()
    assert update_twins(settings, client=Bars()).rows


def test_the_etfs_of_the_portfolio_and_their_twins(portfolio):
    etfs = reports.european_etfs(portfolio.db_path).set_index("symbol")
    assert etfs.loc["VUAA.UK", "twin"] == "VOO" and etfs.loc["VUAA.UK", "currency"] == "USD"
    assert not any(symbol.endswith(".US") for symbol in etfs.index) and "SGLN.UK" not in etfs.index


# ------------------------------------------------------------------------------------------------- the valuation


def test_the_layer_changes_the_etfs_of_past_days_and_nothing_else(portfolio):
    v = value_portfolio(load_inputs(portfolio.db_path), date.today())
    before = v.daily.copy()
    day = v.total.index[-4]
    changed = apply_factors(v, pd.DataFrame({"VUAA.L": [1.02]}, index=[day]))
    pd.testing.assert_frame_equal(v.daily, before)  # shared with the real view
    etf = (v.daily["symbol"] == "VUAA.UK") & (v.daily["date"] == day)
    assert etf.any()
    for column in ("price", "value_local", "value_pln"):
        assert changed.daily.loc[etf, column].to_numpy() == pytest.approx(v.daily.loc[etf, column].to_numpy() * 1.02)
        assert changed.daily.loc[~etf, column].equals(v.daily.loc[~etf, column])
    assert changed.total[day] - v.total[day] == pytest.approx(0.02 * v.daily.loc[etf, "value_pln"].sum())
    assert changed.prices.at[day, "VUAA.L"] == pytest.approx(v.prices.at[day, "VUAA.L"] * 1.02)
    assert changed.lots is v.lots and changed.flows is v.flows


@pytest.mark.parametrize("period", ["1D", "1T", "1M", "Maks."])
@pytest.mark.parametrize("us", [False, True])
def test_the_estimated_page_is_what_estimating_everything_again_gives(portfolio, monkeypatch, period, us):
    """The kept history plus the last day (D-111), against a valuation of the whole history with the same prices."""
    from test_portfolio_view import assert_close, assert_same_headline, base_quotes, moved, page_state
    from ui import portfolio_view
    from ui.data import live_key
    from ui.portfolio_view import headline_view, positions_view

    store_quotes(portfolio, moved(base_quotes(portfolio), 5), datetime.now(UTC))
    state = page_state(portfolio, period, us=us)
    real, _ = live_key(portfolio)
    key, live_at = live_key(portfolio, estimate=True)
    assert key != real and key.history != real.history and len(key.estimate.factors) > 15
    now = datetime.now(UTC)
    view, table = headline_view(portfolio, state, key, live_at, now), positions_view(portfolio, state, key, now)

    prices, rates = (dict(part) for part in key.live)
    whole = apply_factors(value_portfolio(load_inputs(portfolio.db_path), key.today, live_prices=prices,
                                          live_fx=rates), key.estimate.factors)
    with monkeypatch.context() as patch:
        patch.setattr(portfolio_view, "cached_valuation", lambda *_: whole)
        patch.setattr(portfolio_view, "on_history", lambda *_: False)
        expected = portfolio_view.compute_headline(portfolio, state, key, live_at, now)
        expected_table = portfolio_view.compute_positions(state, key, now)
    assert_same_headline(view, expected)
    assert_close(table["trend"].tolist(), expected_table["trend"].tolist(), "trend")
    pd.testing.assert_frame_equal(table.drop(columns="trend"), expected_table.drop(columns="trend"), rtol=1e-9)

    # And reality, asked for next, is untouched by it.
    again = headline_view(portfolio, state, live_key(portfolio)[0], live_at, now)
    assert "szacowane" not in again.headings["Wynik"][1] and "szacowane" in view.headings["Wynik"][1]
    assert again.tiles[1].series is not None and not again.tiles[1].series.equals(view.tiles[1].series)


def test_a_us_evening_is_in_the_day_it_happened(portfolio):
    """The made-up US evenings gain 2 %: the estimated closes are that much above the real ones on US trading days."""
    from ui.data import live_key

    factors = live_key(portfolio, estimate=True)[0].estimate.factors["VUAA.L"]
    full = factors[[d for d in factors.index if EXCHANGES[0].is_trading_day(d.date())
                    and LONDON.is_trading_day(d.date()) and EXCHANGES[0].closes(d.date()).hour == 16
                    and LONDON.closes(d.date()).hour == 16]]
    assert len(full) > 10
    with quote_lookup(portfolio.db_path) as lookup:
        for day, factor in full.items():
            close = datetime.combine(day.date(), EXCHANGES[0].closes(day.date()), tzinfo=EXCHANGES[0].tz)
            since = LONDON.session_close(close)
            assert factor == pytest.approx(lookup("VOO", close)[1] / lookup("VOO", since)[1])
    assert full.median() == pytest.approx(1.02, abs=0.005)


# ------------------------------------------------------------------------------------------------------ the page


def open_page(settings, monkeypatch, **state) -> AppTest:
    monkeypatch.setenv(DATA_DIR_ENV, str(settings.data_dir))
    page = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
    for key, value in state.items():
        page.session_state[key] = value
    page.run()
    assert not page.exception, page.exception
    return page


def switch(page: AppTest):
    return next(t for t in page.toggle if t.label == "Estymacja z USA")


def test_the_switch_changes_the_page_and_back(portfolio, monkeypatch):
    from test_portfolio_view import base_quotes

    store_quotes(portfolio, base_quotes(portfolio), datetime.now(UTC))
    page = open_page(portfolio, monkeypatch, period="1M")
    toggle = switch(page)
    assert not toggle.disabled and toggle.value is False  # reality by default
    assert "VUAA.UK → VOO" in toggle.help and "IWDA.UK → URTH" in toggle.help
    tiles = [m.value for m in page.metric]
    captions = " ".join(c.value for c in page.caption)
    assert "szacowane" not in captions
    toggle.set_value(True).run()
    assert not page.exception, page.exception
    assert len(page.metric) == len(tiles)  # no new tile
    assert "szacowane z USA" in " ".join(c.value for c in page.caption)
    switch(page).set_value(False).run()
    assert [m.value for m in page.metric] == tiles


def test_the_switch_is_remembered(portfolio, monkeypatch):
    """D-115: the switch is saved in settings.yaml when changed, and the next session opens with it as it was left."""
    from test_portfolio_view import base_quotes

    store_quotes(portfolio, base_quotes(portfolio), datetime.now(UTC))
    before = load_preferences(portfolio)
    try:
        page = open_page(portfolio, monkeypatch, period="1M")
        switch(page).set_value(True).run()
        assert not page.exception, page.exception
        saved = load_preferences(portfolio)
        assert saved.us_estimate and saved.model_copy(update={"us_estimate": False}) == before  # nothing else
        again = open_page(portfolio, monkeypatch, period="1M")
        assert switch(again).value is True and "szacowane z USA" in " ".join(c.value for c in again.caption)
        switch(again).set_value(False).run()
        assert not load_preferences(portfolio).us_estimate
        assert switch(open_page(portfolio, monkeypatch, period="1M")).value is False
    finally:
        save_preferences(portfolio, before)


def test_without_twins_or_their_quotes_the_switch_says_why(tmp_path, data_dir, monkeypatch):  # noqa: F811
    settings = Settings(data_dir=tmp_path / "data")
    shutil.copytree(data_dir.data_dir, settings.data_dir)
    save_preferences(settings, Preferences(us_estimate=True))
    toggle = switch(open_page(settings, monkeypatch))
    assert toggle.disabled and "Pobierz brakujące dane" in toggle.help  # offline, the twins were never fetched
    # Off while it cannot work, and the choice saved on (D-115) waits for the quotes.
    assert toggle.value is False and load_preferences(settings).us_estimate
    with closing(sqlite3.connect(settings.db_path)) as conn:
        conn.execute("UPDATE instruments SET twin = NULL")
        conn.execute("UPDATE source_files SET imported_at = 'later'")
        conn.commit()
    toggle = switch(open_page(settings, monkeypatch))
    assert toggle.disabled and "instruments.yaml" in toggle.help


def test_the_nights_post_market_does_not_move_the_new_day():
    """D-125: a US price from 0:00 to 2:00 in Warsaw is still the day before's. On a Saturday it made a session of a
    day without one, and on a weekday it moved the ETF until the next US pre-market."""
    friday = {"VOO": {"2026-12-18 17:30": 600.0, "2026-12-18 22:00": 612.0, "2026-12-18 23:30": 610.0,
                      "2026-12-19 01:30": 606.0}}
    last = {"VUAA.L": (pd.Timestamp("2026-12-18"), 101.0)}
    for moment in ("2026-12-19 01:45", "2026-12-19 12:00", "2026-12-20 12:00", "2026-12-21 08:00"):
        assert prices_now([IN_DOLLARS], at(moment), {}, last, lookup_of(friday)) == pytest.approx(
            {"VUAA.L": 101.0 * 1.02}), moment
    # The next US pre-market, from 10:00 on Monday, counts before Europe's price of that day is known.
    friday["VOO"]["2026-12-21 10:05"] = 618.0
    monday = prices_now([IN_DOLLARS], at("2026-12-21 10:10"), {}, last, lookup_of(friday))
    assert monday["VUAA.L"] == pytest.approx(101.0 * 1.03)


def test_the_curves_follow_the_same_night_rule():
    """D-133: the last estimated quote of a night is the price of today's valuation, so the curve ends where it does."""
    quotes = {"VOO": {"2026-12-18 17:30": 600.0, "2026-12-18 22:00": 612.0, "2026-12-18 23:30": 610.0,
                      "2026-12-19 01:30": 606.0},
              "VUAA.L": {"2026-12-18 17:25": 101.0}}
    last = {"VUAA.L": (pd.Timestamp("2026-12-18"), 101.0)}
    for moment in ("2026-12-19 00:00", "2026-12-19 01:45", "2026-12-20 12:00"):
        saved = frame_of(quotes)
        curve = estimated_quotes(by_us_day(saved[saved.index <= at(moment)], at(moment)), [IN_DOLLARS])["VUAA.L"]
        now = prices_now([IN_DOLLARS], at(moment), {}, last, lookup_of(quotes))
        assert curve.dropna().iloc[-1] == pytest.approx(now["VUAA.L"]) == pytest.approx(101.0 * 1.02), moment


# London closes at 13:30 in Warsaw on Christmas Eve, two hours before the US opens, and next trades on the 29th. The
# twin does not trade in the pre-market: its last price before London's close is from the evening before.
CHRISTMAS = {
    "VOO": {"2026-12-23 22:00": 600.0, "2026-12-24 15:35": 606.0, "2026-12-24 19:00": 612.0, "2026-12-28 15:32": 615.0,
            "2026-12-28 22:00": 624.0},
    "VUAA.L": {"2026-12-23 17:30": 99.0, "2026-12-24 13:25": 100.0},
}


def test_after_an_early_close_the_twin_is_followed_from_the_us_open():
    """D-132: what the US did before its first price is not known and left out; its session counts."""
    lookup, close = lookup_of(CHRISTMAS), at("2026-12-24 13:25")
    assert price_factor(IN_DOLLARS, close, at("2026-12-24 15:00"), lookup) == 1.0  # the US has not opened
    assert price_factor(IN_DOLLARS, close, at("2026-12-24 15:33"), lookup) == 1.0  # nor has the twin traded
    assert price_factor(IN_DOLLARS, close, at("2026-12-24 19:00"), lookup) == pytest.approx(612 / 606)
    days = pd.date_range("2026-12-24", "2026-12-28")
    factors = past_factors([IN_DOLLARS], days, {"VUAA.L": days[:1]}, WARSAW, lookup)["VUAA.L"]
    assert factors.tolist() == pytest.approx([612 / 606] * 4 + [624 / 606])
    # With a price near 13:30 nothing changes: the twin is followed from there.
    early = {**CHRISTMAS, "VOO": {**CHRISTMAS["VOO"], "2026-12-24 13:20": 603.0}}
    assert price_factor(IN_DOLLARS, close, at("2026-12-24 19:00"), lookup_of(early)) == pytest.approx(612 / 603)
    # A first price hours after the open means that the quotes were not saved, not that nothing traded.
    late = {"VOO": {"2026-12-23 22:00": 600.0, "2026-12-24 18:00": 609.0, "2026-12-24 19:00": 612.0}}
    assert price_factor(IN_DOLLARS, close, at("2026-12-24 19:00"), lookup_of(late)) == 1.0


def test_the_curve_after_an_early_close_follows_the_same_rule():
    lookup, frame = lookup_of(CHRISTMAS), frame_of(CHRISTMAS)
    curve = estimated_quotes(frame, [IN_DOLLARS])["VUAA.L"].dropna()
    for moment, price in curve.items():
        seen, own = lookup("VUAA.L", moment.to_pydatetime())
        assert price == pytest.approx(own * price_factor(IN_DOLLARS, seen, moment.to_pydatetime(), lookup)), moment
    assert curve.iloc[-1] == pytest.approx(100 * 624 / 606)
