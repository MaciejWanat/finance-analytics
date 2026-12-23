"""Smoke tests of Portfel, Zwroty and Dywidendy with every period, "1D" included (D-070).

A synthetic data directory: the mock XTB export, made-up daily prices and NBP rates, and made-up 5-minute quotes
for today and hourly ones for the last five weeks. Offline (the default), so no page starts the live feed or
touches the network.
"""

from __future__ import annotations

import base64
import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from finance_analytics.config import APP_DIR, DATA_DIR_ENV, Settings
from finance_analytics.db import connect, migrate
from finance_analytics.market.intraday import store_bars
from finance_analytics.mock.xtb_export import write_mock_export
from finance_analytics.portfolio.returns import period_xirr, twr_index
from finance_analytics.portfolio.slicing import without_accounts
from finance_analytics.portfolio.valuation import load_inputs, value_portfolio
from finance_analytics.preferences import Preferences, load_preferences, save_preferences
from finance_analytics.sources.accounts import add_bank_account
from finance_analytics.sources.cash import append_snapshot, cash_file
from finance_analytics.sources.sync import import_xtb, sync

PAGES = {name: str(APP_DIR / "views" / f"{name}.py") for name in ("portfolio", "returns", "compare", "dividends")}
PERIOD_KEYS = {"portfolio": "period", "returns": "returns_period", "compare": "compare_period",
               "dividends": "dividends_period"}
RATES = {"USD": 4.0, "EUR": 4.3, "GBP": 5.0}


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    root = tmp_path_factory.mktemp("analysis")
    settings = Settings(data_dir=root / "data")
    write_mock_export(root / "export")
    import_xtb(root / "export", settings)
    # A bank account whose balance fell this week (spending): in the value, not in the deposits (D-102). Large, so
    # the annual rate with it, earning nothing, differs visibly from the investments' (D-103).
    bank = add_bank_account(settings.accounts_file, "Bank PLN", "PLN")
    append_snapshot(cash_file(settings.manual_dir), bank.id, date.today() - timedelta(days=100), Decimal("500000"))
    append_snapshot(cash_file(settings.manual_dir), bank.id, date.today() - timedelta(days=3), Decimal("499500"))
    sync(settings)
    now = datetime.now(UTC)
    days = pd.date_range("2024-10-01", date.today(), freq="D")
    with closing(connect(settings.db_path)) as conn:
        migrate(conn)
        tickers = [r[0] for r in conn.execute("SELECT DISTINCT yahoo_ticker FROM instruments "
                                              "WHERE yahoo_ticker IS NOT NULL")]
        currency = {t: "GBP" if t == "SGLN.L" else "USD" for t in tickers}
        conn.executemany("INSERT OR REPLACE INTO ticker_info (ticker, currency, fetched_at) VALUES (?, ?, 'x')",
                         list(currency.items()))
        conn.executemany(
            "INSERT OR REPLACE INTO prices (ticker, date, close, currency) VALUES (?, ?, ?, ?)",
            [(t, f"{d:%Y-%m-%d}", 50.0 + i * 0.05 + n, currency[t]) for n, t in enumerate(tickers)
             for i, d in enumerate(days)],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO fx_rates (currency, date, mid) VALUES (?, ?, ?)",
            [(c, f"{d:%Y-%m-%d}", mid) for c, mid in RATES.items() for d in days],
        )
        conn.executemany(  # 0.3 % a month, 3.7 % a year
            "INSERT OR REPLACE INTO cpi_monthly (year, month, mom, yoy) VALUES (?, ?, 100.3, 103.7)",
            [(d.year, d.month) for d in pd.date_range("2024-01-01", date.today(), freq="MS")],
        )
        bars = [(t, now - timedelta(minutes=m), 60.0 + m / 100) for t in tickers for m in (5, 30, 90)]
        bars += [(f"{c}PLN=X", now - timedelta(minutes=m), mid) for c, mid in RATES.items() for m in (5, 90)]
        store_bars(conn, bars, now)
        hour = now.replace(minute=0, second=0, microsecond=0)  # hourly bars for 1T and 1M (D-097)
        hours = [(t, hour - timedelta(hours=h), 58.0 + h / 1000) for t in tickers for h in range(2, 24 * 35, 3)]
        hours += [(f"{c}PLN=X", hour - timedelta(hours=h), mid) for c, mid in RATES.items() for h in range(2, 840, 6)]
        store_bars(conn, hours, now, replace=False)
        conn.commit()
    return settings


@pytest.mark.parametrize("page", list(PAGES))
@pytest.mark.parametrize("period", ["1D", "1T", "1M", "Maks."])
def test_analysis_pages_render_every_period(data_dir, monkeypatch, page, period):
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES[page], default_timeout=90)
    at.session_state[PERIOD_KEYS[page]] = period
    at.run()
    assert not at.exception, at.exception
    assert not at.error


def test_one_day_on_portfel_shows_hours_and_the_previous_close(data_dir, monkeypatch):
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
    at.session_state["period"] = "1D"
    at.run()
    captions = " ".join(c.value for c in at.caption)
    assert "co 5 minut" in captions and "względem zamknięcia" in captions


@pytest.mark.parametrize("page", ["portfolio", "returns"])
def test_a_week_is_drawn_every_hour(data_dir, monkeypatch, page):
    """D-097: 1T from the hourly bars, the main chart and Zwroty's TWR every hour."""
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES[page], default_timeout=90)
    at.session_state[PERIOD_KEYS[page]] = "1T"
    at.run()
    assert not at.exception, at.exception
    assert any("co godzinę" in c.value for c in at.caption)
    assert not any(b.label == "Pobierz notowania godzinowe" for b in at.button)


def test_a_week_without_hourly_bars_offers_to_fetch_them(data_dir, monkeypatch):
    """Offline, the hourly bars come only on request (D-031): the days stay as they were, with a button."""
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    with closing(sqlite3.connect(data_dir.db_path)) as conn:
        saved = conn.execute("SELECT ticker, ts, price FROM intraday_quotes").fetchall()
        conn.execute("DELETE FROM intraday_quotes")
        conn.commit()
    try:
        at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
        at.session_state["period"] = "1T"
        at.run()
        assert not at.exception, at.exception
        assert any(b.label == "Pobierz notowania godzinowe" for b in at.button)
        assert not any("co godzinę" in c.value for c in at.caption if "Wynik" in c.value or "zysk" in c.value)
    finally:
        with closing(sqlite3.connect(data_dir.db_path)) as conn:
            conn.executemany("INSERT INTO intraday_quotes (ticker, ts, price) VALUES (?, ?, ?)", saved)
            conn.commit()


def test_one_day_on_zwroty_shows_the_composition_every_hour(data_dir, monkeypatch):
    """The composition over time moved from Portfel to Zwroty (D-092), with its hourly bars in 1D."""
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES["returns"], default_timeout=90)
    at.session_state["returns_period"] = "1D"
    at.session_state["returns_breakdown"] = "Instrument"
    at.run()
    assert not at.exception, at.exception
    assert any("Wartość na koniec każdej godziny" in c.value for c in at.caption)


@pytest.mark.parametrize("period", ["1D", "1M", "Maks."])
def test_portfel_main_chart_shows_the_result_or_the_value(data_dir, monkeypatch, period):
    """D-092: one main chart, "Wynik" by default; "Wartość" changes the heading, not the layout."""
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
    at.session_state["period"] = period
    at.run()
    assert not at.exception, at.exception
    headings = [h.value for h in at.subheader]
    assert any("Wynik w okresie" in h for h in headings) and not any("Wartość portfela" in h for h in headings)
    assert at.segmented_control(key="main_measure").value == "Wynik"
    at.segmented_control(key="main_measure").set_value("Wartość").run()
    assert not at.exception, at.exception
    assert any("Wartość portfela" in h.value for h in at.subheader)
    labels = [m.label for m in at.metric]
    assert labels[:8] == ["Wartość portfela", "Dzisiaj", "Wynik w okresie", "Czy pobiłeś giełdę?",  # D-092, D-095
                          "Wynik na walutach", "Wpłacony kapitał", "Zysk do wpłat", "Rocznie od początku"]


def test_portfel_annual_rate_is_from_the_first_day_in_every_period(data_dir, monkeypatch):
    """D-095: the XIRR tile is the rate since the first day, so a short period is never put on a yearly basis."""
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    shown = {}
    for period in ("1T", "Maks."):
        at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
        at.session_state["period"] = period
        at.run()
        assert not at.exception, at.exception
        tile = next(m for m in at.metric if m.label == "Rocznie od początku")
        shown[period] = tile.value
    assert shown["1T"] == shown["Maks."] and shown["1T"] != "–"


@pytest.mark.parametrize("period", ["1D", "1T", "Maks."])
def test_portfel_deposits_leave_out_the_bank_accounts(data_dir, monkeypatch, period):
    """D-102: a bank balance that fell (spending) is not money taken out of the investments."""
    from ui.fmt import fmt_money_compact, fmt_pct

    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
    at.session_state["period"] = period
    at.run()
    assert not at.exception, at.exception
    v = value_portfolio(load_inputs(data_dir.db_path), date.today())
    bank = v.flows["type"] == "BANK"
    assert bank.sum() == 2  # the first balance and the fall of 500 zł
    tile = next(m for m in at.metric if m.label == "Wpłacony kapitał")
    assert tile.value == fmt_money_compact(v.flows.loc[~bank, "amount_pln"].sum())
    week = v.flows[~bank & (v.flows["date"] > pd.Timestamp(date.today() - timedelta(days=7)))]
    if week.empty:  # no deposit into XTB this week: no "w okresie", the bank's −500 zł is not one
        assert period == "Maks." or not tile.delta
    # D-103: the value keeps the bank cash; the annual rate is the investments' alone.
    value = next(m for m in at.metric if m.label == "Wartość portfela")
    assert value.value == fmt_money_compact(v.total.iloc[-1])
    invested = without_accounts(v, set(v.flows.loc[bank, "account_id"]))
    total = invested.total.reindex(v.total.index, fill_value=0.0)
    rate = period_xirr(total, invested.flows.set_index("date")["amount_pln"].sort_index(), total.index[0],
                       total.index[-1])
    annual = next(m for m in at.metric if m.label == "Rocznie od początku")
    assert annual.value == fmt_pct(rate)
    whole = period_xirr(v.total, v.flows.set_index("date")["amount_pln"].sort_index(), total.index[0],
                        total.index[-1])
    assert fmt_pct(whole) != fmt_pct(rate)  # the bank's balance, earning nothing, would pull it down


def test_portfel_opens_on_the_last_period_chosen(data_dir, monkeypatch):
    """D-093: the period chosen on Portfel is saved in settings.yaml and is the next session's default."""
    from finance_analytics.preferences import load_preferences

    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    try:
        at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
        at.run()
        assert at.segmented_control(key="period").value == "Maks."
        at.segmented_control(key="period").set_value("1M").run()
        assert not at.exception, at.exception
        assert load_preferences(data_dir).period == "1M"
        again = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
        again.run()
        assert again.segmented_control(key="period").value == "1M"
    finally:
        data_dir.preferences_file.unlink(missing_ok=True)


def test_one_day_offline_without_quotes_offers_a_fetch(tmp_path, monkeypatch, data_dir):
    """Offline, the 1D quotes come only on request (D-031): no quotes for the day means a button, not a fetch."""
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    with closing(sqlite3.connect(data_dir.db_path)) as conn:
        saved = conn.execute("SELECT ticker, ts, price FROM intraday_quotes").fetchall()
        conn.execute("DELETE FROM intraday_quotes")
        conn.commit()
    try:
        at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
        at.session_state["period"] = "1D"
        at.run()
        assert not at.exception
        assert any(b.label == "Pobierz dzisiejsze notowania" for b in at.button)
    finally:
        with closing(sqlite3.connect(data_dir.db_path)) as conn:
            conn.executemany("INSERT INTO intraday_quotes (ticker, ts, price) VALUES (?, ?, ?)", saved)
            conn.commit()


def test_live_charts_use_the_in_place_component_when_static_serving_is_on(data_dir, monkeypatch):
    """D-072: with the app's static folder served, the value chart and the sparklines are the in-place component;
    without it (the AppTest default) they fall back to st.plotly_chart (the tests above)."""
    from streamlit import config

    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    previous = config.get_option("server.enableStaticServing")
    config.set_option("server.enableStaticServing", True)
    try:
        at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
        at.run()
    finally:
        config.set_option("server.enableStaticServing", previous)
    assert not at.exception, at.exception
    assert len(at.get("bidi_component")) >= 9  # eight sparklines and the main chart (D-092, D-095)
    assert len(at.get("plotly_chart")) == 0  # the allocation is no chart any more (D-096)


# ----------------------------------------------------------------------------- portfolio filter (D-085)


@pytest.mark.parametrize("classes, symbols", [(["stock"], []), (["etf", "stock"], []), ([], ["NOPE.US"]),
                                              (["cash"], [])])
def test_portfel_renders_with_the_filter(data_dir, monkeypatch, classes, symbols):
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
    at.session_state["filter_classes"], at.session_state["filter_symbols"] = classes, symbols
    at.run()
    assert not at.exception, at.exception
    assert not at.error


def test_a_filtered_portfel_names_the_filter_and_shows_the_index_line(data_dir, monkeypatch):
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
    at.session_state["filter_classes"] = ["stock"]
    at.session_state["sp500_line"] = True
    at.run()
    assert not at.exception, at.exception
    assert any(m.value == ["stock"] for m in at.multiselect)
    assert at.toggle(key="sp500_line") is not None


def test_an_unknown_instrument_drops_out_of_the_filter(data_dir, monkeypatch):
    """A filter left from other data (an instrument no longer offered) falls back to the whole portfolio."""
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES["portfolio"], default_timeout=90)
    at.session_state["filter_symbols"] = ["NOPE.US"]
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["filter_symbols"] == []
    assert not any("nie obejmuje niczego" in i.value for i in at.info)


@pytest.mark.parametrize("page", [p for p in PAGES if p != "portfolio"] + ["cash", "bonds"])
def test_other_pages_ignore_the_filter(data_dir, monkeypatch, page):
    """The filter belongs to Portfel only (D-087): a filter left in the session changes nothing elsewhere."""
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(str(APP_DIR / "views" / f"{page}.py"), default_timeout=90)
    at.session_state["filter_symbols"] = ["NOPE.US"]
    at.run()
    assert not at.exception, at.exception
    assert not any("nie obejmuje niczego" in i.value for i in at.info)
    assert not any("filtr" in c.value.lower() for c in at.caption)


@pytest.mark.parametrize("unit", ["TWR", "Wartość w zł"])
@pytest.mark.parametrize("period", ["1D", "1R"])
def test_porownanie_draws_every_chosen_series_with_its_row(data_dir, monkeypatch, unit, period):
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES["compare"], default_timeout=90)
    at.session_state["compare_period"] = period
    at.session_state["compare_unit"] = unit
    at.session_state["compare_series"] = ["portfolio", "sp500", "class:stock", "symbol:NVDA.US"]
    at.run()
    assert not at.exception, at.exception
    rows = at.dataframe[0].value
    assert rows["Linia"].tolist()[0] == "Cały portfel"
    assert len(rows) >= 3  # the S&P 500 only with its prices downloaded


def test_porownanie_starts_with_the_portfolio_and_the_classes_held(data_dir, monkeypatch):
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(PAGES["compare"], default_timeout=90).run()
    assert not at.exception, at.exception
    chosen = at.session_state["compare_series"]
    assert chosen[0] == "portfolio" and all(key.startswith("class:") for key in chosen[1:])
    assert len(at.session_state["compare_colors"]) == len(chosen)


# ------------------------------------------------------------------------------------- "Co by było, gdyby…"

WHAT_IF = str(APP_DIR / "views" / "what_if.py")


@pytest.mark.parametrize("period", ["1M", "1R", "Maks."])
@pytest.mark.parametrize("taxes", ["Rzeczywistość", "Na rękę"])
def test_what_if_renders_every_period_and_tax_mode(data_dir, monkeypatch, period, taxes):
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(WHAT_IF, default_timeout=120)
    at.session_state["whatif_period"] = period
    at.session_state["whatif_taxes"] = taxes
    if taxes == "Na rękę":  # the other choices of section A too
        at.session_state["whatif_unit"] = "Wartość"
        at.session_state["whatif_bond"] = "TOS"
    at.run()
    assert not at.exception, at.exception
    assert not at.error
    assert [h.value for h in at.subheader] == ["Gdybym zrobił inaczej", "Moje decyzje", "Koszty i podatki",
                                               "Ciekawostki"]


def test_what_if_ranks_every_line_and_the_portfolio_matches_its_result(data_dir, monkeypatch):
    """D-099: seven lines; the result of "Twój portfel" is the investments' result in the period (D-103), and the
    sock's is zero. The reference series and gold are made up for the test and removed after it."""
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    days = pd.date_range("2024-10-01", date.today(), freq="D")
    extra = [("^SP500TR", "USD"), ("ETFBW20TR.WA", "PLN"), ("XAU.NBP", "PLN")]
    with closing(sqlite3.connect(data_dir.db_path)) as conn:
        conn.executemany("INSERT OR REPLACE INTO ticker_info (ticker, currency, fetched_at) VALUES (?, ?, 'x')", extra)
        conn.executemany("INSERT OR REPLACE INTO prices (ticker, date, close, currency) VALUES (?, ?, ?, ?)",
                         [(t, f"{d:%Y-%m-%d}", 100.0 + i * 0.1, c) for t, c in extra for i, d in enumerate(days)])
        conn.commit()
    try:
        at = AppTest.from_file(WHAT_IF, default_timeout=120)
        at.session_state["whatif_period"] = "Maks."
        at.run()
        assert not at.exception, at.exception
        ranking = at.dataframe[0].value
        assert sorted(ranking["Linia"]) == sorted(["Twój portfel", "S&P 500", "MSCI World", "WIG20TR", "Złoto",
                                                    "Obligacje skarbowe", "Skarpeta"])
        assert ranking["Na koniec (zł)"].notna().all()
        v = value_portfolio(load_inputs(data_dir.db_path), date.today())
        invested = without_accounts(v, set(v.flows.loc[v.flows["type"] == "BANK", "account_id"]))
        total = invested.total
        flows = invested.flows.groupby("date")["amount_pln"].sum()
        expected = total.iloc[-1] - total.iloc[0] - flows[flows.index > total.index[0]].sum()
        mine = ranking.set_index("Linia")
        assert mine.loc["Twój portfel", "Wynik (zł)"] == pytest.approx(expected, abs=0.01)
        assert mine.loc["Skarpeta", "Wynik (zł)"] == pytest.approx(0, abs=0.01)

        def last_returns() -> dict[str, float]:
            """The last point of every line of the chart."""
            assert not at.exception, at.exception
            figure = json.loads(at.get("plotly_chart")[0].proto.spec)
            return {line["name"]: float(np.frombuffer(base64.b64decode(line["y"]["bdata"]), line["y"]["dtype"])[-1])
                    for line in figure["data"]}

        # "Zwrot %" (D-141): the portfolio's line ends at its TWR, the sock at 0 %, gold at the change of its price.
        at.segmented_control(key="whatif_unit").set_value("Zwrot %").run()
        ends = last_returns()
        assert set(ends) == set(ranking["Linia"])
        assert ends["Twój portfel"] == pytest.approx(twr_index(total, flows).iloc[-1] - 1, abs=1e-9)
        assert ends["Skarpeta"] == 0
        gold = pd.Series([100.0 + i * 0.1 for i in range(len(days))], index=days)
        assert ends["Złoto"] == pytest.approx(gold[total.index[-1]] / gold[total.index[0]] - 1, abs=1e-9)
        # "Po inflacji": the sock loses what inflation took.
        at.toggle(key="whatif_real").set_value(True).run()
        assert last_returns()["Skarpeta"] < 0
        real = at.dataframe[0].value.set_index("Linia")
        assert real.loc["Skarpeta", "Wynik (zł)"] < 0
    finally:
        with closing(sqlite3.connect(data_dir.db_path)) as conn:
            conn.execute("DELETE FROM prices WHERE ticker IN ('^SP500TR', 'ETFBW20TR.WA', 'XAU.NBP')")
            conn.execute("DELETE FROM ticker_info WHERE ticker IN ('^SP500TR', 'ETFBW20TR.WA', 'XAU.NBP')")
            conn.commit()


# ------------------------------------------------------------------------------------- "Optymalizacja podatkowa"

TAX_PLAN = str(APP_DIR / "views" / "tax_plan.py")


@pytest.fixture
def tax_page(data_dir, monkeypatch):
    """The page on synthetic data with the typed-in values of the test; the preferences are restored after it."""
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    file = data_dir.preferences_file
    before = file.read_text(encoding="utf-8") if file.exists() else None

    def run(other: float | None = None, losses: dict[int, float] | None = None, method: str = "Wskazane pozycje"):
        year = date.today().year
        none = dict.fromkeys(range(year - 5, year), 0.0)
        save_preferences(data_dir, Preferences(tax_other={} if other is None else {year: other},
                                               tax_losses={year: none | (losses or {})}))
        at = AppTest.from_file(TAX_PLAN, default_timeout=90)
        at.session_state["tax_method"] = method
        at.run()
        assert not at.exception, at.exception
        assert not at.error
        return at

    yield run
    if before is None:
        file.unlink(missing_ok=True)
    else:
        file.write_text(before, encoding="utf-8")


def bill(at) -> pd.DataFrame:
    return next(d.value for d in at.dataframe if "Pozycja" in d.value).set_index("Pozycja")


@pytest.mark.parametrize("method", ["Wskazane pozycje", "Od najstarszej (FIFO)"])
def test_tax_plan_taxes_the_year_and_lets_the_list_be_changed(tax_page, method):
    at = tax_page(other=50_000.0, method=method)
    assert [h.value for h in at.subheader] == ["Co sprzedać", f"Rachunek za {date.today().year}"]
    now = bill(at)["Teraz (zł)"]
    taxable = now["Wynik sprzedaży w XTB"] + now["Wynik u innych brokerów"]
    assert now["Podatek 19%"] == pytest.approx(0.19 * taxable, abs=0.01)
    assert bill(at)["Po sprzedaży (zł)"]["Podatek 19%"] <= now["Podatek 19%"]
    pick = at.multiselect[0]
    proposal = list(pick.value)
    if not pick.options:  # the last days of December: no market settles a sale this year any more
        return
    key = next(k for k in _unit_ids(at) if k not in proposal)
    at.multiselect[0].set_value([key]).run()
    assert not at.exception, at.exception
    assert list(at.multiselect[0].value) == [key]
    assert bill(at)["Po sprzedaży (zł)"]["Wynik sprzedaży w XTB"] != now["Wynik sprzedaży w XTB"]
    next(b for b in at.button if b.label == "Przywróć").click().run()
    assert not at.exception, at.exception
    assert list(at.multiselect[0].value) == proposal


def test_tax_plan_proposes_a_part_of_a_position_when_that_is_enough(tax_page):
    """A result of other brokers that half of the biggest loss covers: some of its shares, not the whole (D-112)."""
    at = tax_page(other=0.0)
    losing = [u for u in _units(at) if u.priced and u.divisible(()) and u.lots[0].gain < 0 and u.volume >= 3]
    if not losing:
        pytest.skip("the last days of December, or a synthetic market without losses")
    biggest = min(losing, key=lambda u: u.lots[0].gain)
    now = bill(at)["Teraz (zł)"]
    at = tax_page(other=-now["Wynik sprzedaży w XTB"] - biggest.lots[0].gain / 2)
    assert bill(at)["Po sprzedaży (zł)"]["Podatek 19%"] == 0
    table = next(d.value for d in at.dataframe if "Sztuk" in d.value)
    assert table["Sztuk"].str.fullmatch(r"[\d\xa0,]+( z [\d\xa0,]+)?").all()
    assert table["Sztuk"].str.contains(" z ").sum() == 1
    assert any("Sprzedaż części 1 pozycji" in c.value or "w tym 1 w części" in c.value for c in at.caption)


def _unit_ids(at) -> list[str]:
    """The ids behind the options of the list (the widget itself carries only their labels)."""
    return [u.id for u in _units(at)]


def _units(at) -> list:
    """What can still be sold this year, as the page sees it."""
    from finance_analytics import reports
    from finance_analytics.config import get_settings
    from finance_analytics.portfolio import tax, tax_plan

    settings = get_settings()
    v = value_portfolio(load_inputs(settings.db_path), date.today())
    gains = tax.lot_gains(v.lots, v.daily, v.fx, reports.tax_wrappers(settings.db_path), v.total.index[-1])
    method = tax_plan.CHOSEN if at.session_state["tax_method"] == "Wskazane pozycje" else tax_plan.FIFO
    return [u for u in tax_plan.units(gains, method, date.today().year, datetime.now(UTC)) if u.possible]


def test_tax_plan_in_a_year_of_loss_proposes_nothing(tax_page):
    at = tax_page(other=-900_000.0)
    assert bill(at)["Teraz (zł)"]["Podatek 19%"] == 0
    assert bill(at)["Teraz (zł)"]["Strata na kolejne lata"] > 0
    assert any("nic nie musisz sprzedawać" in c.value for c in at.caption)
    assert list(at.multiselect[0].value) == []


def test_tax_plan_saves_the_typed_values_for_this_year_only_and_resets_them(tax_page, data_dir):
    year = date.today().year
    at = tax_page(losses={year - 5: 800.0})
    at.number_input(key="tax_other_input").set_value(1234.0).run()
    at.number_input(key=f"tax_loss_{year - 2}").set_value(50.0).run()
    assert not at.exception, at.exception
    saved = load_preferences(data_dir)
    assert saved.tax_other == {year: 1234.0}
    assert saved.tax_losses[year][year - 2] == 50.0 and saved.tax_losses[year][year - 5] == 800.0
    assert bill(at)["Teraz (zł)"]["Wynik u innych brokerów"] == 1234.0
    next(b for b in at.button if b.label == "Przywróć z danych").click().run()
    assert not at.exception, at.exception
    saved = load_preferences(data_dir)
    assert saved.tax_other == {} and saved.tax_losses == {}
    assert at.number_input(key="tax_other_input").value == 0


def test_tax_plan_after_the_last_session_says_it_is_too_late(tax_page, monkeypatch):
    """The last days of December: no market can settle a sale this year any more."""
    monkeypatch.setattr("finance_analytics.portfolio.tax_plan.sale_possible", lambda symbol, year, now: False)
    at = tax_page(other=50_000.0)
    assert at.multiselect[0].options == [] and bill(at)["Po sprzedaży (zł)"]["Podatek 19%"] > 0
    assert "po terminie" in [m.value for m in at.metric]
    others = next(d.value for d in at.dataframe if "Dlaczego nie" in d.value)
    assert others["Dlaczego nie"].str.startswith("po terminie").all()


def test_tax_plan_without_a_regular_account_explains_itself(data_dir, tax_page):
    """Every account an IKE: nothing to lower."""
    with closing(sqlite3.connect(data_dir.db_path)) as conn:
        before = conn.execute("SELECT tax_wrapper, id FROM accounts").fetchall()
        conn.execute("UPDATE accounts SET tax_wrapper = 'IKE'")
        conn.commit()
    try:
        at = tax_page()
        assert not at.subheader and any("Nie ma czego optymalizować" in m.value for m in at.markdown)
    finally:
        with closing(sqlite3.connect(data_dir.db_path)) as conn:
            conn.executemany("UPDATE accounts SET tax_wrapper = ? WHERE id = ?", before)
            conn.commit()


# ------------------------------------------------------------------------------------------- "Portfele modelowe"

MODEL_PAGE = str(APP_DIR / "views" / "model_portfolios.py")


def model_page(data_dir, monkeypatch, **state) -> AppTest:
    monkeypatch.setenv(DATA_DIR_ENV, str(data_dir.data_dir))
    at = AppTest.from_file(MODEL_PAGE, default_timeout=90)
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    assert not at.error
    return at


def frame(at, column: str) -> pd.DataFrame:
    return next(d.value for d in at.dataframe if column in d.value)


def test_model_portfolios_starts_on_the_closest_model(data_dir, monkeypatch):
    at = model_page(data_dir, monkeypatch)
    assert [m.label for m in at.metric] == ["Najbliższy model", "Różnica z wybranym", "Do przesunięcia",
                                            "Do dokupienia"]
    ranking = frame(at, "Różnica w grupach")
    assert len(ranking) == 9 and list(ranking["Profil"]) == ["Ostrożne"] * 3 + ["Umiarkowane"] * 3 + ["Agresywne"] * 3
    assert all(part["Różnica w grupach"].is_monotonic_increasing for _, part in ranking.groupby("Profil"))
    closest = ranking.loc[ranking["Różnica w grupach"].idxmin(), "Model"]
    assert at.metric[0].value == closest
    from finance_analytics.sources.model_portfolios import load_models

    chosen = next(m for m in load_models(data_dir.config_dir).models if m.key == at.selectbox(key="model_choice").value)
    assert chosen.name == closest
    assert at.toggle(key="model_bank_cash").value  # bank cash counts unless switched off
    classes = frame(at, "Przesunięcie (zł)")
    assert abs(classes["Przesunięcie (zł)"].sum()) < 0.01  # what is sold is bought
    assert classes["Model"].sum() == pytest.approx(1.0)
    assert len(at.get("plotly_chart")) == 1


@pytest.mark.parametrize("model", ["akcje_globalne_100", "all_weather", "portfel_permanentny"])
def test_model_portfolios_splits_a_deposit_and_leaves_bank_cash_out_on_request(data_dir, monkeypatch, model):
    without = model_page(data_dir, monkeypatch, model_choice=model, model_deposit=10_000.0, model_bank_cash=False)
    table_without = frame(without, "Przesunięcie (zł)")
    assert table_without["Wpłata (zł)"].sum() == pytest.approx(10_000.0)
    with_bank = model_page(data_dir, monkeypatch, model_choice=model)
    added = frame(with_bank, "Przesunięcie (zł)")["Wartość (zł)"].sum() - table_without["Wartość (zł)"].sum()
    assert added == pytest.approx(499_500.0, abs=1.0)  # the bank balance of the fixture
    assert frame(with_bank, "Przesunięcie (zł)")["Wpłata (zł)"].sum() == 0


def test_model_portfolios_names_the_cash_a_model_lacks(data_dir, monkeypatch):
    """60/40 has no cash: the broker and bank cash is its own row "Gotówka (poza modelem)", sold whole by the shift."""
    at = model_page(data_dir, monkeypatch, model_choice="klasyk_60_40")
    classes = frame(at, "Przesunięcie (zł)").set_index("Klasa modelu")
    cash = classes.loc["Gotówka (poza modelem)"]
    assert cash["Model"] == 0 and cash["Przesunięcie (zł)"] == pytest.approx(-cash["Wartość (zł)"])
    assert cash["Wartość (zł)"] > 499_000  # the bank balance of the fixture counts by default
    assert "Poza modelem" not in classes.index and cash["Z Twoich klas"] == "Gotówka"
    # On the chart: plain "Gotówka" in the group "Poza modelem", with no bar of the model beside it.
    spec = json.loads(at.get("plotly_chart")[0].proto.spec)
    own_bars, model_bars = spec["data"]
    assert "Gotówka" in own_bars["y"] and "Gotówka" not in model_bars["y"]
    ticks = spec["layout"]["yaxis"]["ticktext"]
    assert any("Poza modelem" in t for t in ticks[:ticks.index("Gotówka")])


def test_model_portfolios_offers_the_users_own_model_and_names_a_broken_one(data_dir, monkeypatch):
    file = data_dir.config_dir / "model_portfolios.yaml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("models:\n  moj:\n    name: Mój portfel\n    weights: {equity_global: 70, edo: 30}\n"
                    "  zly:\n    name: Zły\n    weights: {equity_global: 50}\n", encoding="utf-8")
    try:
        at = model_page(data_dir, monkeypatch, model_choice="moj")
        assert at.selectbox(key="model_choice").value == "moj"
        assert "Mój portfel · Własne" in at.selectbox(key="model_choice").options
        assert "Mój portfel" in list(frame(at, "Różnica w grupach")["Model"])
        assert any("Zły" in w.value or "zly" in w.value for w in at.warning)
        assert list(frame(at, "Przesunięcie (zł)")["Klasa modelu"])[:2] == ["Akcje globalne", "EDO"]
    finally:
        file.unlink()
