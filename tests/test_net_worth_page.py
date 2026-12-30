"""Tests of the "Majątek" page on synthetic data directories (Streamlit AppTest, offline)."""

from __future__ import annotations

import base64
import json
import re
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from finance_analytics import reports
from finance_analytics.config import APP_DIR, DATA_DIR_ENV, Settings
from finance_analytics.db import connect, migrate
from finance_analytics.market import cache, offers
from finance_analytics.mock.assets import write_mock_assets
from finance_analytics.mock.property import write_mock_property
from finance_analytics.sources import assets
from finance_analytics.sources.accounts import add_bank_account
from finance_analytics.sources.cash import append_snapshot, cash_file
from finance_analytics.sources.places import communes
from finance_analytics.sources.sync import sync, wealth_changed

PAGE = str(APP_DIR / "views" / "net_worth.py")
TILES = ["Majątek netto", "Aktywa", "Długi", "Wartość majątku"]
THINGS, WHY = "Majątek bez portfela w czasie", "Skąd ta zmiana"
CARDS = ["Kupione i sprzedane", "Wykończenie", "Zmiana wycen", "Spłacone długi", "Nowe długi"]
NBSP = "\xa0"
TODAY = date.today()


@pytest.fixture
def settings(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data")
    monkeypatch.setenv(DATA_DIR_ENV, str(settings.data_dir))
    settings.config_dir.mkdir(parents=True)
    with closing(connect(settings.db_path)) as conn:
        migrate(conn)
    return settings


def add_portfolio(settings) -> None:
    """A bank balance is the simplest portfolio: it needs no prices and no rates."""
    account = add_bank_account(settings.accounts_file, "Konto", "PLN")
    append_snapshot(cash_file(settings.manual_dir), account.id, TODAY - timedelta(days=500), Decimal("10000"))
    sync(settings)


def add_flat_with_loan(settings, *, share: str = "100", age: int = 700, balance_age: int = 700) -> None:
    items = assets.assets_file(settings.config_dir)
    values = assets.values_file(settings.manual_dir)
    flat = assets.add_asset(items, "Mieszkanie", "flat", share=Decimal(share))
    assets.append_amount(values, flat.id, TODAY - timedelta(days=age), Decimal("800000"))
    loan = assets.add_debt(items, "Kredyt", share=Decimal(share), asset_id=flat.id)
    assets.append_amount(values, loan.id, TODAY - timedelta(days=balance_age), Decimal("500000"))
    sync(settings)


def run(**state) -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=60)
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    return at


def button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def add_button(at: AppTest):
    """The button that ends a form of the window "Dodaj"; the one on the page has the same label."""
    (found,) = (b for b in at.button if b.key and b.key.startswith("wealth_add_save_"))
    return found


def texts(elements) -> str:
    return " ".join(str(e.value) for e in elements)


def choose(at: AppTest, kind: str, method: str | None = None) -> None:
    """Click "Dodaj" and a type in its window."""
    at.button(key="wealth_add").click().run()
    at.button(key=f"wealth_add_{kind}").click().run()
    assert not at.exception, at.exception
    if method:
        at.radio(key=f"asset_method_{kind}_0").set_value(method).run()


def update(at: AppTest, item_id: str) -> AppTest:
    """Click "Zaktualizuj" and choose an item in its window."""
    at.button(key="wealth_update").click().run()
    at.selectbox(key="wealth_update_item").set_value(item_id).run()
    assert not at.exception, at.exception
    return at


def dialog_open(at: AppTest) -> bool:
    return bool(at.get("dialog"))


def listed(at: AppTest):
    """The table of items: the dataframe with a "Rodzaj" column."""
    return next(d.value for d in at.dataframe if "Rodzaj" in d.value.columns).set_index("Nazwa")


def test_empty_then_add_a_flat_and_its_loan_through_the_forms(settings):
    at = run()
    assert "Nie ma jeszcze majątku do pokazania" in texts(at.markdown)
    assert not at.metric

    choose(at, "flat", "manual")
    at.text_input(key="asset_name_0").input("Mieszkanie")
    add_button(at).click().run()
    assert any("Wpisz wartość" in e.value for e in at.error)
    assert not assets.assets_file(settings.config_dir).exists()  # nothing half saved

    assert at.text_input(key="asset_name_0").value == "Mieszkanie"  # nothing typed is lost
    at.text_input(key="asset_value_0").input("800000")
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    (flat,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    assert flat.kind == "flat"
    assert [m.label for m in at.metric] == TILES

    assert not dialog_open(at)
    choose(at, "debt")
    at.text_input(key="debt_name_1").input("Kredyt")
    at.selectbox(key="debt_linked_1").set_value(flat.id)
    at.text_input(key="debt_balance_1").input("500000")
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    (loan,) = assets.load_items(assets.assets_file(settings.config_dir)).debts
    assert loan.asset_id == flat.id
    rows = listed(at)
    assert rows.loc["Mieszkanie", "Wartość (zł)"] == 800000
    assert rows.loc["Kredyt", "Wartość (zł)"] == -500000
    assert rows.loc["Kredyt", "Na co"] == "Mieszkanie"
    assert "Portfel" not in rows.index


def test_a_portfolio_without_items(settings):
    add_portfolio(settings)
    at = run()
    assert [m.label for m in at.metric] == TILES[:3]  # nothing typed in here has gained or lost
    assert list(listed(at).index) == ["Portfel"]
    assert WHY not in [s.value for s in at.subheader]  # nothing typed in here


@pytest.mark.parametrize("period", ["1M", "3M", "YTD", "1R", "3L", "Maks."])
@pytest.mark.parametrize("view", ["Netto", "Skład"])
def test_every_period_and_both_views(settings, period, view):
    add_portfolio(settings)
    add_flat_with_loan(settings)
    at = run(wealth_period=period, wealth_view=view)
    assert [m.label for m in at.metric] == TILES
    assert [s.value for s in at.subheader][:5] == [THINGS, WHY, "Majątek w czasie",
                                                   "Z czego się składa", "Składniki i długi"]
    assert "Portfel" in listed(at).index


def charts(at: AppTest) -> list[dict[str, np.ndarray]]:
    """The values of every chart by the names of its series, in the order of the page."""
    specs = [json.loads(chart.proto.spec)["data"] for chart in at.get("plotly_chart")]
    return [{trace["name"]: numbers(trace["y"]) for trace in spec} for spec in specs if spec[0].get("name")]


def test_the_things_typed_in_have_a_chart_without_the_portfolio(settings):
    add_portfolio(settings)
    add_flat_with_loan(settings, age=400, balance_age=400)
    flat = assets.load_items(assets.assets_file(settings.config_dir)).assets[0]
    assets.append_amount(assets.values_file(settings.manual_dir), flat.id, TODAY - timedelta(days=10),
                         Decimal("830000"))
    sync(settings)
    at = run()
    things, whole = (chart for chart in charts(at) if len(next(iter(chart.values()))) > 200)
    assert list(things) == ["Wartość rzeczy", "Po odjęciu długów"] and list(whole) == ["Majątek netto"]
    # From the first day of the flat, not from the older bank account of 10 000 zł, which is only in the whole.
    assert len(things["Wartość rzeczy"]) == 401 < len(whole["Majątek netto"])
    assert (things["Wartość rzeczy"][0], things["Wartość rzeczy"][-1]) == (800_000, 830_000)
    assert (things["Po odjęciu długów"][0], things["Po odjęciu długów"][-1]) == (300_000, 330_000)
    assert whole["Majątek netto"][-1] == 340_000
    told = next(c.value for c in at.caption if "Dziś **" in c.value)
    assert "830" in told and "330" in told

    parts = charts(run(things_view="Skład"))
    bars = next(chart for chart in parts if "Nieruchomości" in chart)
    assert set(bars) == {"Nieruchomości", "Długi"}  # no "Portfel"
    assert (bars["Nieruchomości"][-1], bars["Długi"][-1]) == (830_000, -500_000)


def why(at: AppTest) -> dict[str, str]:
    """The cards of "Skąd ta zmiana" and the sum under them."""
    names = [m.value for m in at.markdown if m.value in CARDS]
    amounts = [re.sub(r"<[^>]+>", "", e.proto.body).replace(NBSP, " ") for e in at.get("html")
               if "font-size:1.6rem" in e.proto.body]
    total = next(c.value for c in at.caption if c.value.startswith("Razem, czyli"))
    return dict(zip(names, amounts, strict=True)) | {"Razem": total.rsplit("**", 2)[1].replace(NBSP, " ")}


def test_the_change_counts_only_what_was_typed_in_here(settings):
    """D-163: the bank account and its deposits are out, also from the period that starts with the flat."""
    add_portfolio(settings)  # 10 000 zł, older than the flat
    add_flat_with_loan(settings, age=400, balance_age=400)
    items, values = assets.assets_file(settings.config_dir), assets.values_file(settings.manual_dir)
    flat, loan = assets.load_items(items).assets[0], assets.load_items(items).debts[0]
    assets.append_amount(values, flat.id, TODAY - timedelta(days=10), Decimal("830000"))
    assets.append_amount(values, loan.id, TODAY - timedelta(days=10), Decimal("490000"))
    account = reports.bank_accounts(settings.db_path)["id"][0]
    append_snapshot(cash_file(settings.manual_dir), account, TODAY - timedelta(days=5), Decimal("110000"))
    sync(settings)
    at = run()
    assert why(at) == {"Zmiana wycen": "+30 000 zł", "Kupione i sprzedane": "800 000 zł",
                       "Spłacone długi": "+10 000 zł", "Nowe długi": "−500 000 zł", "Razem": "+340 000 zł"}
    assert why(run(wealth_period="1M")) == {
        "Zmiana wycen": "+30 000 zł", "Kupione i sprzedane": "0 zł", "Spłacone długi": "+10 000 zł",
        "Nowe długi": "0 zł", "Razem": "+40 000 zł"}
    # The tiles above still count everything.
    assert "450" in next(m.value for m in at.metric if m.label == "Majątek netto")


def test_the_change_without_debts_has_two_cards(settings):
    car = assets.add_asset(assets.assets_file(settings.config_dir), "Auto", "car")
    assets.append_amount(assets.values_file(settings.manual_dir), car.id, TODAY, Decimal("50000"))
    sync(settings)
    assert why(run()) == {"Zmiana wycen": "0 zł", "Kupione i sprzedane": "50 000 zł", "Razem": "+50 000 zł"}


def test_money_spent_has_a_colour_of_its_own_and_no_plus(settings):
    """D-171: only a gain is green."""
    from ui.theme import TOKENS

    add_flat_with_loan(settings, age=400, balance_age=400)
    flat = assets.load_items(assets.assets_file(settings.config_dir)).assets[0]
    assets.append_amount(assets.values_file(settings.manual_dir), flat.id, TODAY - timedelta(days=10),
                         Decimal("830000"))
    sync(settings)
    bought, valued, *_ = (e.proto.body.replace(NBSP, " ") for e in run().get("html")
                          if "font-size:1.6rem" in e.proto.body)
    assert f"color:{TOKENS['light'].spent}" in bought and ">800 000 zł<" in bought
    assert f"color:{TOKENS['light'].good}" in valued and ">+30 000 zł<" in valued


def gain(at: AppTest) -> str:
    return next(m.value for m in at.metric if m.label == "Wartość majątku").replace(NBSP, " ")


def test_the_tile_of_the_gain_leaves_out_the_portfolio_and_the_money_spent(settings):
    """D-171: the same amount as "Zmiana wycen" in every period."""
    add_portfolio(settings)
    add_flat_with_loan(settings, age=400, balance_age=400)
    items, values = assets.assets_file(settings.config_dir), assets.values_file(settings.manual_dir)
    flat = assets.load_items(items).assets[0]
    assets.append_amount(values, flat.id, TODAY - timedelta(days=60), Decimal("850000"))
    assets.append_amount(values, flat.id, TODAY - timedelta(days=10), Decimal("830000"))
    car = assets.add_asset(items, "Auto", "car")
    assets.append_amount(values, car.id, TODAY - timedelta(days=5), Decimal("50000"))
    account = reports.bank_accounts(settings.db_path)["id"][0]
    append_snapshot(cash_file(settings.manual_dir), account, TODAY - timedelta(days=5), Decimal("110000"))
    sync(settings)
    at = run()
    assert gain(at) == "+30 000 zł" and why(at)["Zmiana wycen"] == "+30 000 zł"
    at = run(wealth_period="1M")
    assert gain(at) == "−20 000 zł" and why(at)["Zmiana wycen"] == "−20 000 zł"
    assert why(at)["Kupione i sprzedane"] == "50 000 zł"


def test_the_tile_of_the_gain_on_the_first_day(settings):
    car = assets.add_asset(assets.assets_file(settings.config_dir), "Auto", "car")
    assets.append_amount(assets.values_file(settings.manual_dir), car.id, TODAY, Decimal("50000"))
    sync(settings)
    assert gain(run()) == "–"  # one day says nothing yet


def test_the_chart_of_things_only_where_it_says_something_new(settings):
    """Without debts one line is enough; without a portfolio, or without things, one chart is."""
    add_portfolio(settings)
    assert THINGS not in [s.value for s in run().subheader]
    car = assets.add_asset(assets.assets_file(settings.config_dir), "Auto", "car")
    values = assets.values_file(settings.manual_dir)
    assets.append_amount(values, car.id, TODAY, Decimal("50000"))
    sync(settings)
    at = run()
    assert THINGS in [s.value for s in at.subheader] and "co najmniej dwa dni" in texts(at.caption)
    assets.append_amount(values, car.id, TODAY - timedelta(days=30), Decimal("52000"))
    sync(settings)
    assert ["Wartość rzeczy"] in [list(chart) for chart in charts(run())]


def test_things_without_a_portfolio_have_one_chart(settings):
    add_flat_with_loan(settings)
    assert THINGS not in [s.value for s in run().subheader]


def test_a_share_under_100_counts_only_that_part(settings):
    add_flat_with_loan(settings, share="50")
    rows = listed(run())
    assert rows.loc["Mieszkanie", "Wartość (zł)"] == 400000
    assert rows.loc["Kredyt", "Wartość (zł)"] == -250000


def test_old_values_are_flagged(settings):
    add_flat_with_loan(settings, age=400, balance_age=120)
    at = run()
    rows = listed(at)
    assert rows.loc["Mieszkanie", "Status"] == "nieaktualne: 400 dni"
    assert rows.loc["Kredyt", "Status"] == "nieaktualne: 120 dni"
    warning = texts(at.warning)
    assert "Mieszkanie (400" in warning and "Kredyt (120" in warning


def test_recent_values_are_not_flagged_and_a_linked_debt_carried_back_is_explained(settings):
    add_flat_with_loan(settings, age=300, balance_age=10)
    at = run()
    assert not at.warning, [w.value for w in at.warning]
    assert "zawyżony" in texts(at.caption)


def test_a_sold_item_leaves_the_table(settings):
    add_flat_with_loan(settings)
    path = assets.assets_file(settings.config_dir)
    flat = assets.load_items(path).assets[0]
    assets.update_item(path, flat.id, until=TODAY - timedelta(days=30))
    sync(settings)
    at = run()
    rows = listed(at)
    assert "Mieszkanie" not in rows.index and "Kredyt" in rows.index
    assert "Sprzedane (poza tabelą): Mieszkanie" in texts(at.caption)


def test_removal_needs_the_confirmation(settings):
    add_flat_with_loan(settings)
    path = assets.assets_file(settings.config_dir)
    flat = assets.load_items(path).assets[0]
    at = update(run(), flat.id)
    assert button(at, "Usuń na stałe").disabled
    box = at.checkbox(key=f"wealth_remove_{flat.id}_0")
    assert "1\xa0kwotą" in box.label and "Kredyt" in box.label
    box.check().run()
    button(at, "Usuń na stałe").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    items = assets.load_items(path)
    assert not items.assets and items.debts[0].asset_id is None
    assert "Mieszkanie" not in listed(at).index


def test_a_new_value_and_a_second_one_for_the_same_day(settings):
    add_flat_with_loan(settings)
    path = assets.values_file(settings.manual_dir)
    flat = assets.load_items(assets.assets_file(settings.config_dir)).assets[0]
    at = update(run(), flat.id)
    at.text_input(key="amount_value_mieszkanie_0").input("850000")
    button(at, "Zapisz wartość").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert listed(at).loc["Mieszkanie", "Wartość (zł)"] == 850000
    assert not dialog_open(at)

    update(at, flat.id)
    at.text_input(key="amount_value_mieszkanie_1").input("860000")
    button(at, "Zapisz wartość").click().run()
    assert any("już jest zapisana" in e.value for e in at.error)
    saved = assets.read_amounts(path, {flat.id, "kredyt"}).amounts
    assert sum(a.item_id == flat.id for a in saved) == 2


def test_changing_an_item(settings):
    add_flat_with_loan(settings)
    path = assets.assets_file(settings.config_dir)
    flat = assets.load_items(path).assets[0]
    at = update(run(), flat.id)
    at.text_input(key=f"change_name_{flat.id}_0").input("Dom rodzinny")
    at.number_input(key=f"change_share_{flat.id}_0").set_value(25.0)
    button(at, "Zapisz dane").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    changed = assets.load_items(path).assets[0]
    assert (changed.name, changed.share) == ("Dom rodzinny", Decimal("25"))


def test_a_broken_items_file_shows_a_message(settings):
    add_portfolio(settings)
    assets.assets_file(settings.config_dir).write_text("assets: [\n", encoding="utf-8")
    sync(settings)
    at = run()
    assert "assets.yaml ma błędy" in texts(at.warning)
    choose(at, "plot")
    at.text_input(key="asset_name_0").input("Działka")
    at.text_input(key="asset_value_0").input("1000")
    add_button(at).click().run()
    assert not at.exception
    assert at.error  # the file is not overwritten
    assert assets.assets_file(settings.config_dir).read_text(encoding="utf-8") == "assets: [\n"


def add_demo(settings) -> None:
    write_mock_assets(assets.assets_file(settings.config_dir), assets.values_file(settings.manual_dir))
    sync(settings)
    write_mock_property(settings.db_path, TODAY)


def test_the_demo_items(settings):
    """The demo's items (mock values and prices only): a sold car, half a plot and a mortgage linked to the flat."""
    add_demo(settings)
    at = run(wealth_view="Skład")
    assert [m.label for m in at.metric] == TILES
    rows = listed(at)
    assert "Samochód (sprzedany)" not in rows.index
    assert rows.loc["Kredyt hipoteczny", "Na co"] == "Mieszkanie"
    assert rows.loc["Działka budowlana", "Wartość (zł)"] > 0
    assert rows.loc["Złoto fizyczne", "Skąd wartość"].startswith("cena NBP z ")
    assert (rows.loc["Złoto fizyczne", "Pewność"], rows.loc["Złoto fizyczne", "Zwykle między"]) == ("wysoka", "–")
    assert rows.loc["Samochód", "Skąd wartość"].startswith("indeks aut do ")
    assert rows.loc["Samochód", "Pewność"] == "niska"
    assert rows.loc["Garaż", "Skąd wartość"].startswith("ceny sprzedaży do ")
    told = texts(at.markdown)
    assert "g czystego złota razy cena NBP" in told and "ceny aut używanych" in told and "12% rocznie" in told
    assert "Mediana (cena środkowa) garaży" in told
    assert "miejsc w halach garażowych" in told and "Komórka lokatorska (4 m²): **12" in told  # of the first
    assert "z publicznych cen" in texts(at.caption) and "z cen sprzedaży:" not in texts(at.caption)
    assert "Samochód (sprzedany)" in texts(at.caption)


def test_the_bars_have_no_gaps_so_every_part_stands_on_the_others(settings):
    """Plotly starts a stack again at zero above a part without a value: the car once stood in front of the flat in
    the years before the gold was bought."""
    add_demo(settings)
    at = run(wealth_view="Skład")
    specs = [json.loads(chart.proto.spec) for chart in at.get("plotly_chart")]
    bars = next(spec["data"] for spec in specs if spec["data"][0]["type"] == "bar")
    heights = {bar["name"]: numbers(bar["y"]) for bar in bars}
    assert {"Nieruchomości", "Złoto", "Samochody", "Długi"} <= set(heights)
    assert all(np.isfinite(values).all() for values in heights.values())
    assert heights["Złoto"][0] == 0 and heights["Samochody"][0] == 52_000 and heights["Długi"].min() == -400_000


def numbers(values) -> np.ndarray:
    """A chart's values, which Plotly may write as base64."""
    if isinstance(values, dict):
        return np.frombuffer(base64.b64decode(values["bdata"]), dtype=values["dtype"]).astype(float)
    return np.array(values, dtype=float)


# ------------------------------------------------------------------------------------------ flats from sale prices

COUNTY = "1061"
DISTRICT = sorted(communes(COUNTY))[0]
AREA = f"{DISTRICT}.0001"
FLAT = "Mieszkanie"


def add_sales(settings) -> None:
    """Two years of made-up sales up to today: about 10 000 zł per m², 100 a month, half of them in one named area."""
    rng = np.random.default_rng(1)
    rows = []
    for month in pd.date_range(end=pd.Timestamp(TODAY), periods=24, freq="MS"):
        for number in range(100):
            area = float(rng.uniform(40, 65))
            price = area * 10_000 * float(rng.lognormal(0, 0.15))
            place = AREA if number % 2 else DISTRICT
            rows.append((COUNTY, "flat", month.date().isoformat(), round(price), round(area, 2), place, 0))
    with closing(connect(settings.db_path)) as conn, conn:
        conn.executemany("INSERT INTO property_sales (county, kind, date, price, area, place, object) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        conn.execute("INSERT INTO property_places (code, name) VALUES (?, ?)", (AREA, "Zmyślona Okolica"))
        cache.record(conn, "rcn", f"{COUNTY}:flat", date(2018, 1, 1), TODAY)


def add_auto_flat(settings, *, share: str = "100") -> str:
    path = assets.assets_file(settings.config_dir)
    flat = assets.add_asset(path, FLAT, "flat", share=Decimal(share), since=TODAY - timedelta(days=400),
                            method="auto", county=COUNTY, area=Decimal(50))
    sync(settings)
    return flat.id


def add_through_the_form(at: AppTest) -> None:
    at.selectbox(key="asset_county_0").set_value(COUNTY).run()
    at.text_input(key="asset_name_0").input(FLAT)
    at.number_input(key="asset_area_flat_0").set_value(50.0)
    at.date_input(key="asset_since_0").set_value(TODAY - timedelta(days=400))
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]


def test_an_automatic_flat_through_the_form_waits_for_prices(settings):
    at = run()
    choose(at, "flat")
    add_button(at).click().run()
    assert any("Wybierz miasto" in e.value for e in at.error)
    assert "tylko kod powiatu i rodzaj nieruchomości" in texts(at.caption)
    assert not any(b.label == "Pobierz ceny" for b in at.button)

    add_through_the_form(at)
    (flat,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    assert (flat.method, flat.county, flat.area, flat.place) == ("auto", COUNTY, Decimal(50), None)
    assert not assets.values_file(settings.manual_dir).exists()  # no value is asked for
    assert button(at, "Pobierz ceny")
    assert "Nie ma jeszcze czego pokazać" in texts(at.markdown)


def test_the_button_downloads_and_shows_what_went_wrong(settings, monkeypatch):
    calls = []

    def fake(given, *, manual=False, progress=None):
        calls.append(manual)
        progress("property", "Łódź", 0, 1)
        add_sales(given)
        return SimpleNamespace(errors={"Mediany GUS: Łódź": "limit zapytań"})

    add_auto_flat(settings)
    monkeypatch.setattr("finance_analytics.market.update.update_property_prices", fake)
    at = run()
    button(at, "Pobierz ceny").click().run()
    assert not at.exception, at.exception
    assert calls == [True]  # an explicit request, so offline too
    assert "Mediany GUS: Łódź: limit zapytań" in texts(at.warning)
    assert not any(b.label == "Pobierz ceny" for b in at.button)
    assert listed(at).loc[FLAT, "Wartość (zł)"] > 0


def test_an_automatic_flat_with_prices(settings):
    add_sales(settings)
    add_portfolio(settings)
    add_auto_flat(settings, share="50")
    at = run()
    row = listed(at).loc[FLAT]
    assert 200_000 < row["Wartość (zł)"] < 300_000  # half of about 500 000 zł
    assert row["Zwykle między"].endswith("tys.")
    assert row["Pewność"] in ("wysoka", "średnia", "niska")
    assert row["Skąd wartość"].startswith("ceny sprzedaży do ")
    assert row["Status"] == "aktualne"
    assert listed(at).loc["Portfel", "Skąd wartość"].startswith("portfel na ")
    assert "Na co" not in listed(at).columns
    assert "wartości oszacowane" in texts(at.caption)
    told = texts(at.markdown)
    assert "Mediana (cena środkowa)" in told and "Łódź" in told
    assert re.search(r"W połowie przypadków .* o mniej niż \d+%: tutaj to \d+-\d+ tys\. zł\.", told)
    assert re.search(r"W jednym na pięć .* o więcej niż \d+%: tutaj to poniżej \d+ albo powyżej \d+ tys\. zł\.", told)
    assert "Jak sprawdzana jest dokładność" in told and "środkową ceną innych" in told
    assert "Sprzedano je za 660 tys. zł" not in told  # the example is about a value of the user's own
    assert not at.warning, [w.value for w in at.warning]  # no reminder about old amounts
    update(at, "mieszkanie")
    options = at.selectbox(key=f"change_place_mieszkanie_0_{COUNTY}").options
    assert any("Zmyślona Okolica" in option for option in options)


def test_a_known_value_moves_with_the_prices(settings):
    add_sales(settings)
    flat = add_auto_flat(settings)
    assets.append_amount(assets.values_file(settings.manual_dir), flat, TODAY - timedelta(days=300),
                         Decimal("640000"))
    sync(settings)
    at = run()
    assert 600_000 < listed(at).loc[FLAT, "Wartość (zł)"] < 680_000  # the prices stand still
    told = texts(at.markdown)
    assert "Twoja wartość 640\xa0000\xa0zł" in told and "nie da się zmierzyć, jak bardzo wycena się myli" in told
    assert "Jak sprawdzana jest dokładność" not in told  # nothing was measured


def test_the_error_of_a_known_value_is_told_in_zloty(settings):
    """40 flats sold twice, one in four of them for three times the price: a wide error above 100 %."""
    add_sales(settings)
    days = [(TODAY - timedelta(days=days)).isoformat() for days in (600, 100)]
    with closing(connect(settings.db_path)) as conn, conn:
        conn.executemany(
            "INSERT INTO property_sales (county, kind, date, price, area, place, object) "
            "VALUES (?, 'flat', ?, ?, 50, ?, ?)",
            [(COUNTY, day, price, AREA, number + 1) for number in range(40)
             for day, price in zip(days, (500_000, 1_500_000 if number % 4 == 0 else 550_000), strict=True)],
        )
    flat = add_auto_flat(settings, share="50")
    assets.append_amount(assets.values_file(settings.manual_dir), flat, TODAY - timedelta(days=300), Decimal("640000"))
    sync(settings)
    at = run()
    assert not at.exception, at.exception
    told = texts(at.markdown)
    assert "Sprawdzone na 40 mieszkaniach sprzedanych dwa razy" in told and "Sprzedano je za 660 tys. zł" in told
    near = re.search(r"o mniej niż (\d+)%: tutaj to (\d+)-(\d+) tys\. zł\.", told)
    share, low, high = (int(number) for number in near.groups())
    middle = (low + high) / 2  # the whole flat, not the user's half
    assert 600 < middle < 680 and abs(middle * (1 + share / 100) - high) < 5
    assert re.search(r"o więcej niż \d{3}%: tutaj to powyżej [\d,]+ mln zł\.", told)  # nothing "below" zero


def test_switching_between_the_two_ways(settings):
    add_sales(settings)
    flat = add_auto_flat(settings)
    path = assets.assets_file(settings.config_dir)
    at = update(run(), flat)
    at.radio(key=f"change_method_{flat}_0").set_value("manual").run()
    button(at, "Zapisz dane").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    changed = assets.load_items(path).assets[0]
    assert (changed.method, changed.county, changed.area) == ("manual", None, None)

    update(at, flat)
    at.radio(key=f"change_method_{flat}_1").set_value("auto").run()
    at.selectbox(key=f"change_county_{flat}_1").set_value(COUNTY).run()
    at.number_input(key=f"change_area_{flat}_1").set_value(48.0)
    at.selectbox(key=f"change_place_{flat}_1_{COUNTY}").set_value(AREA)
    button(at, "Zapisz dane").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    changed = assets.load_items(path).assets[0]
    assert (changed.method, changed.county, changed.area, changed.place) == ("auto", COUNTY, Decimal(48), AREA)
    assert "Zmyślona Okolica" in texts(at.markdown)


# ------------------------------------------------------------------------------------------ the other kinds (D-146)

CAR_URL = ("https://www.otomoto.pl/osobowe/skoda-marka/model-x/od-2019?search%5Bfilter_float_year%3Ato%5D=2019"
           "&search%5Bfilter_enum_damaged%5D=0&search%5Border%5D=created_at%3Adesc")


def links(at: AppTest) -> list[str]:
    return [element.proto.url for element in at.get("link_button")]


@pytest.mark.parametrize(("kind", "method"), [
    ("flat", "auto"), ("house", "manual"), ("garage", "auto"), ("premises", "auto"), ("plot", "manual"),
    ("farmland", "auto"), ("car", "manual"), ("gold", "auto"),
])
def test_how_each_kind_is_valued_by_default(settings, kind, method):
    at = run()
    choose(at, kind)
    assert at.radio(key=f"asset_method_{kind}_0").value == method


@pytest.mark.parametrize("kind", ["pension", "other"])
def test_kinds_valued_by_hand_only(settings, kind):
    at = run()
    choose(at, kind)
    assert not [r for r in at.radio if r.label == "Jak wyceniać"]


def fill(at: AppTest, kind: str) -> dict:
    """The fields of one kind; returns what assets.yaml should then say."""
    suffix = f"{kind}_0"
    if kind != "gold" and kind != "car":
        at.selectbox(key="asset_county_0").set_value(COUNTY).run()  # first: it redraws the form
    at.text_input(key="asset_name_0").input(kind)
    at.date_input(key="asset_since_0").set_value(TODAY - timedelta(days=400))
    if kind == "premises":
        at.number_input(key=f"asset_area_{suffix}").set_value(80.0)
        return {"county": COUNTY, "area": Decimal(80)}
    if kind == "farmland":
        at.number_input(key=f"asset_area_{suffix}").set_value(2.5)
        at.selectbox(key=f"asset_soil_{suffix}").set_value("good")
        return {"county": COUNTY, "area": Decimal(25000), "soil": "good"}
    if kind == "gold":
        at.number_input(key=f"asset_grams_{suffix}").set_value(31.1)
        return {"grams": Decimal("31.1"), "county": None}
    if kind == "car":
        at.text_input(key=f"asset_make_{suffix}").input("Skoda Marka")
        at.text_input(key=f"asset_model_{suffix}").input("Model X")
        at.number_input(key=f"asset_year_{suffix}").set_value(2019)
        return {"make": "Skoda Marka", "model": "Model X", "year": 2019, "yearly_loss": Decimal(12), "county": None}
    return {"county": COUNTY, "area": None}


@pytest.mark.parametrize("kind", ["garage", "premises", "house", "plot", "farmland", "gold", "car"])
def test_adding_each_kind_to_be_valued_automatically(settings, kind):
    at = run()
    choose(at, kind, "auto")
    expected = fill(at, kind)
    required = kind in ("house", "plot", "car")
    if required:
        add_button(at).click().run()
        assert any("Wpisz wartość, którą znasz" in e.value for e in at.error)
        assert not assets.assets_file(settings.config_dir).exists()
        at.text_input(key="asset_known_0").input("100000")
        at.date_input(key="asset_known_day_0").set_value(TODAY - timedelta(days=200))
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    (item,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    assert (item.kind, item.method) == (kind, "auto")
    assert {field: getattr(item, field) for field in expected} == expected
    if kind == "gold":
        assert not [n for n in at.text_input if n.key == "asset_known_0"]
    (item,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    assert (CAR_URL in links(update(at, item.id))) == (kind == "car")


CAR = ("skoda-marka", "model-x", 2019)


def add_car(settings, *, known_days_ago: int = 400) -> assets.AssetConfig:
    car = assets.add_asset(assets.assets_file(settings.config_dir), "Auto", "car", since=TODAY - timedelta(days=400),
                           method="auto", make="Škoda Marka", model="Model X", year=2019)
    assets.append_amount(assets.values_file(settings.manual_dir), car.id, TODAY - timedelta(days=known_days_ago),
                         Decimal("80000"))
    sync(settings)
    return car


@pytest.fixture
def asked(monkeypatch) -> list[tuple]:
    """Every car the page asks Otomoto about; the answer is 32 of 192 offers around 48 300 zł."""
    calls = []

    def answer(car):
        calls.append(car)
        return offers.Offers(car, TODAY, 32, 192, 39750.0, 48312.5, 59224.25)

    monkeypatch.setattr(offers, "car_offers", answer)
    return calls


def test_offers_are_asked_for_only_by_a_click(settings, asked):
    car = add_car(settings)
    at = update(run(), car.id)
    at.run()
    assert asked == []  # neither opening the page nor drawing it again
    assert links(at) == [CAR_URL]
    assert "Kliknięcie wyśle do Otomoto markę, model i rok" in texts(at.caption)
    assert "Auto (wartość z" in texts(at.caption)  # older than half a year: worth a look

    button(at, "Sprawdź ceny ofert").click().run()
    assert not at.exception, at.exception
    assert asked == [CAR]
    told = texts(at.info).replace("\xa0", " ")
    assert "Cena środkowa: 48 300 zł" in told and "32 najnowsze oferty z 192" in told and "39 800-59 200 zł" in told
    assert "zwykle wyższe" in told
    saved = assets.read_amounts(assets.values_file(settings.manual_dir), {car.id}).amounts
    assert len(saved) == 1  # nothing is written before the user agrees

    amount = at.text_input(key=f"amount_value_{car.id}_0")
    assert amount.value == "48 300,00"
    amount.input("45000")
    button(at, "Zapisz wartość").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    saved = assets.read_amounts(assets.values_file(settings.manual_dir), {car.id}).amounts
    assert (saved[-1].day, saved[-1].amount) == (TODAY, Decimal("45000.0"))
    assert saved[-1].note == "Otomoto: 32 oferty, cena środkowa 48 300 zł, połowa 39 800-59 200 zł"
    assert asked == [CAR]
    assert "Auto (wartość z" not in texts(at.caption)


def test_a_second_value_of_the_same_day_is_not_added(settings, asked):
    car = add_car(settings, known_days_ago=0)
    at = update(run(), car.id)
    button(at, "Sprawdź ceny ofert").click().run()
    button(at, "Zapisz wartość").click().run()
    assert "już jest zapisana" in texts(at.error)
    assert len(assets.read_amounts(assets.values_file(settings.manual_dir), {car.id}).amounts) == 1


def test_a_refusal_is_told_and_changes_nothing(settings, monkeypatch):
    def refuse(car):
        raise offers.OffersError("Otomoto nie wpuszcza teraz programów.")

    monkeypatch.setattr(offers, "car_offers", refuse)
    car = add_car(settings)
    at = update(run(), car.id)
    button(at, "Sprawdź ceny ofert").click().run()
    assert not at.exception, at.exception
    assert "nie wpuszcza teraz programów" in texts(at.warning)
    assert not button(at, "Sprawdź ceny ofert").disabled  # it can be tried again
    assert at.text_input(key=f"amount_value_{car.id}_0").value == ""
    assert CAR_URL in links(at)


def test_no_offers_for_a_sold_car_or_one_valued_by_hand(settings, asked):
    car = add_car(settings)
    assets.update_item(assets.assets_file(settings.config_dir), car.id, until=TODAY - timedelta(days=5))
    by_hand = assets.add_asset(assets.assets_file(settings.config_dir), "Stare auto", "car")
    sync(settings)
    for item_id in (car.id, by_hand.id):
        at = update(run(), item_id)
        assert not any(b.label == "Sprawdź ceny ofert" for b in at.button) and links(at) == []


def test_a_new_car_can_start_from_the_offers(settings, asked):
    at = run()
    choose(at, "car", "auto")
    button(at, "Sprawdź ceny ofert").click().run()
    assert asked == [] and "Wpisz markę, model i rok" in texts(at.warning)

    fill(at, "car")
    button(at, "Sprawdź ceny ofert").click().run()
    assert not at.exception, at.exception
    assert asked == [CAR]
    assert at.text_input(key="asset_name_0").value == "car"  # what was typed stays
    assert at.text_input(key="asset_known_0").value == "48 300,00"
    assert at.date_input(key="asset_known_day_0").value == TODAY
    assert not assets.assets_file(settings.config_dir).exists()

    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    (item,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    (saved,) = assets.read_amounts(assets.values_file(settings.manual_dir), {item.id}).amounts
    assert (saved.day, saved.amount) == (TODAY, Decimal("48300.0")) and saved.note.startswith("Otomoto: 32 oferty")


def test_the_offers_of_another_model_do_not_stay(settings, asked):
    """Prices of one car must not be noted next to the value of another."""
    at = run()
    choose(at, "car", "auto")
    fill(at, "car")
    button(at, "Sprawdź ceny ofert").click().run()
    at.text_input(key="asset_model_car_0").input("Model Y")
    at.text_input(key="asset_known_0").input("30000")
    add_button(at).click().run()
    (item,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    (saved,) = assets.read_amounts(assets.values_file(settings.manual_dir), {item.id}).amounts
    assert (item.model, saved.amount, saved.note) == ("Model Y", Decimal("30000.0"), "")


def test_a_car_switched_to_automatic_can_start_from_the_offers(settings, asked):
    path = assets.assets_file(settings.config_dir)
    car = assets.add_asset(path, "Auto", "car")
    sync(settings)
    at = update(run(), car.id)
    at.radio(key=f"change_method_{car.id}_0").set_value("auto").run()
    key = f"{car.id}_0"
    at.text_input(key=f"change_make_{key}").input("Skoda Marka")
    at.text_input(key=f"change_model_{key}").input("Model X")
    at.number_input(key=f"change_year_{key}").set_value(2019)
    at.date_input(key=f"change_since_{key}").set_value(TODAY - timedelta(days=400))
    button(at, "Sprawdź ceny ofert").click().run()
    assert asked == [CAR] and at.text_input(key=f"change_known_{key}").value == "48 300,00"
    button(at, "Zapisz dane").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert assets.load_items(path).assets[0].method == "auto"
    (saved,) = assets.read_amounts(assets.values_file(settings.manual_dir), {car.id}).amounts
    assert saved.amount == Decimal("48300.0") and saved.note.startswith("Otomoto:")


def test_switching_a_car_to_automatic_asks_for_a_known_value(settings):
    path = assets.assets_file(settings.config_dir)
    car = assets.add_asset(path, "Auto", "car")
    sync(settings)
    at = update(run(), car.id)
    at.radio(key=f"change_method_{car.id}_0").set_value("auto").run()
    key = f"{car.id}_0"
    at.text_input(key=f"change_make_{key}").input("Marka")
    at.text_input(key=f"change_model_{key}").input("Model")
    at.number_input(key=f"change_year_{key}").set_value(2019)
    at.date_input(key=f"change_since_{key}").set_value(TODAY - timedelta(days=400))
    button(at, "Zapisz dane").click().run()
    assert any("którą znasz" in e.value for e in at.error)
    assert assets.load_items(path).assets[0].method == "manual"

    at.text_input(key=f"change_known_{key}").input("80000")
    at.date_input(key=f"change_known_day_{key}").set_value(TODAY - timedelta(days=400))
    button(at, "Zapisz dane").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    changed = assets.load_items(path).assets[0]
    assert (changed.method, changed.make, changed.year, changed.yearly_loss) == ("auto", "Marka", 2019, Decimal(12))
    saved = assets.read_amounts(assets.values_file(settings.manual_dir), {car.id}).amounts
    assert [a.amount for a in saved] == [Decimal("80000.0")]


def test_farmland_keeps_its_area_when_saved_again(settings):
    path = assets.assets_file(settings.config_dir)
    field = assets.add_asset(path, "Pole", "farmland", since=TODAY - timedelta(days=400), method="auto",
                             county=COUNTY, area=Decimal(12345))
    sync(settings)
    at = update(run(), field.id)
    assert at.number_input(key=f"change_area_{field.id}_0").value == 1.2345
    button(at, "Zapisz dane").click().run()
    assert "Nic się nie zmieniło" in texts(at.info)
    assert assets.load_items(path).assets[0] == field


def test_a_county_read_without_such_sales_is_not_asked_for_again(settings):
    add_sales(settings)
    path = assets.assets_file(settings.config_dir)
    assets.add_asset(path, "Garaż", "garage", since=TODAY - timedelta(days=400), method="auto", county=COUNTY)
    sync(settings)
    assert button(run(), "Pobierz ceny")

    with closing(connect(settings.db_path)) as conn, conn:
        for source, key in (("rcn", f"{COUNTY}:garage"), ("gus_bdl", COUNTY), ("eurostat", "dwellings")):
            cache.record(conn, source, key, date(2018, 1, 1), TODAY)  # read, and there were no garages
    at = run()
    assert not at.exception, at.exception
    assert not any(b.label == "Pobierz ceny" for b in at.button)
    assert "Nie ma jeszcze czego pokazać" in texts(at.markdown)


def test_a_flat_the_register_cannot_value_asks_for_the_prices_of_gus(settings):
    """The form downloads only the register: too few sales there must not be the last word (D-165)."""
    with closing(connect(settings.db_path)) as conn, conn:
        conn.executemany("INSERT INTO property_sales (county, kind, date, price, area, place, object) "
                         "VALUES (?, 'flat', ?, 500000, 50, ?, 0)",
                         [(COUNTY, (TODAY - timedelta(days=60)).isoformat(), DISTRICT)] * 3)
        cache.record(conn, "rcn", f"{COUNTY}:flat", date(2018, 1, 1), TODAY)
    add_auto_flat(settings)
    at = run()
    assert "Nie ma jeszcze czego pokazać" in texts(at.markdown)
    assert button(at, "Pobierz ceny") and f"Brakuje cen dla: {FLAT}" in texts(at.caption)

    quarters = pd.date_range(end=pd.Timestamp(TODAY) - pd.Timedelta(days=95), periods=24, freq="QE")
    with closing(connect(settings.db_path)) as conn, conn:
        conn.executemany("INSERT INTO price_series (series, date, value) VALUES (?, ?, ?)", [
            (f"gus:flat:{COUNTY}:{size}", day.date().isoformat(), 12_000) for day in quarters
            for size in ("all", "40-60")])
        for source, key in (("gus_bdl", COUNTY), ("eurostat", "dwellings")):
            cache.record(conn, source, key, date(2010, 1, 1), TODAY)
    at = run()
    assert not at.exception and not any(b.label == "Pobierz ceny" for b in at.button)
    assert listed(at).loc[FLAT, "Wartość (zł)"] == 600_000


def test_a_known_value_older_than_all_prices_before_any_download(settings):
    """It once stopped the page, buttons and all (D-165)."""
    at = run()
    choose(at, "house", "auto")
    at.selectbox(key="asset_county_0").set_value(COUNTY)
    at.text_input(key="asset_name_0").input("Dom")
    at.date_input(key="asset_since_0").set_value(date(1965, 5, 1))
    at.text_input(key="asset_known_0").input("1000")
    at.date_input(key="asset_known_day_0").set_value(date(1965, 5, 1))
    add_button(at).click().run()
    assert not at.exception and not at.error, at.exception
    at = run()
    assert button(at, "Pobierz ceny") and button(at, "Zaktualizuj")
    row = listed(at).loc["Dom"]  # as any known value that waits for prices
    assert (row["Wartość (zł)"], row["Status"]) == (1000, "ceny do pobrania")


# ------------------------------------------------------------------------------- saves that cannot be right (D-165)


@pytest.fixture
def locked_values(settings):
    """asset_values.csv as a spreadsheet leaves it on Windows: it can be read, not written. Call to let it go."""
    old = assets.add_asset(assets.assets_file(settings.config_dir), "Zegar", "other")
    path = assets.values_file(settings.manual_dir)
    assets.append_amount(path, old.id, TODAY - timedelta(days=10), Decimal(500))
    sync(settings)
    path.chmod(0o444)
    yield lambda: path.chmod(0o666)
    path.chmod(0o666)


def names(settings) -> list[str]:
    items = assets.load_items(assets.assets_file(settings.config_dir))
    return [item.name for item in (*items.assets, *items.debts)]


def amounts_of(settings, item_id: str) -> list[tuple]:
    found = assets.read_amounts(assets.values_file(settings.manual_dir), {item_id}).amounts
    return [(a.day, a.amount) for a in found]


@pytest.mark.parametrize(("kind", "method", "fields"), [
    ("house", "manual", {"asset_name_0": "Nowe", "asset_value_0": "900000"}),
    ("house", "auto", {"asset_name_0": "Nowe", "asset_known_0": "900000"}),
    ("debt", None, {"debt_name_0": "Nowe", "debt_balance_0": "900000"})])
def test_nothing_is_added_while_the_amounts_cannot_be_written(settings, locked_values, kind, method, fields):
    at = run()
    choose(at, kind, method)
    if method == "auto":
        at.selectbox(key="asset_county_0").set_value(COUNTY)
        at.date_input(key="asset_since_0").set_value(TODAY - timedelta(days=50))
        at.date_input(key="asset_known_day_0").set_value(TODAY - timedelta(days=50))
    for key, text in fields.items():
        at.text_input(key=key).input(text)
    add_button(at).click().run()
    assert not at.exception and "nie można teraz zapisać" in texts(at.error)
    assert names(settings) == ["Zegar"] and dialog_open(at)

    locked_values()  # closed in the spreadsheet: the same click again
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert names(settings) == ["Zegar", "Nowe"] and amounts_of(settings, "nowe")[0][1] == 900_000


def test_nothing_is_changed_while_the_amounts_cannot_be_written(settings, locked_values, monkeypatch):
    monkeypatch.setattr(st, "data_editor", lambda data, **_: data.assign(value=1.0))  # AppTest cannot type into it
    at = update(run(), "zegar")
    at.text_input(key="amount_value_zegar_0").input("700")
    at.text_input(key="change_name_zegar_0").input("Zegarek")
    at.checkbox(key="wealth_remove_zegar_0").check().run()
    for label in ("Zapisz wartość", "Zapisz zmiany", "Zapisz dane", "Usuń na stałe"):
        button(at, label).click().run()
        assert not at.exception and "nie można teraz zapisać" in texts(at.error), label
    assert names(settings) == ["Zegar"] and [amount for _, amount in amounts_of(settings, "zegar")] == [500]


def sold_thing(settings, sold: date) -> None:
    path = assets.assets_file(settings.config_dir)
    thing = assets.add_asset(path, "Auto", "other", since=TODAY - timedelta(days=300))
    assets.append_amount(assets.values_file(settings.manual_dir), thing.id, thing.since, Decimal(50_000))
    assets.add_asset(path, "Zegar", "other")
    assets.append_amount(assets.values_file(settings.manual_dir), "zegar", thing.since, Decimal(1))
    assets.update_item(path, thing.id, until=sold)
    sync(settings)


def test_the_price_of_a_sold_thing_gets_the_day_of_the_sale(settings):
    sold = TODAY - timedelta(days=50)
    sold_thing(settings, sold)
    at = update(run(), "auto")
    day = at.date_input(key="amount_day_auto_0")
    assert day.value == sold and f"Sprzedane {sold:%d.%m.%Y}" in texts(at.caption)
    assert update(run(), "zegar").date_input(key="amount_day_zegar_0").value == TODAY

    day.set_value(TODAY)
    at.text_input(key="amount_value_auto_0").input("40000")
    button(at, "Zapisz wartość").click().run()
    assert "Kwota po dniu sprzedaży" in texts(at.error) and len(amounts_of(settings, "auto")) == 1
    at.date_input(key="amount_day_auto_0").set_value(sold)
    button(at, "Zapisz wartość").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert amounts_of(settings, "auto")[-1] == (sold, 40_000)
    assert why(at)["Zmiana wycen"] == "−10 000 zł"


def test_a_day_of_sale_before_the_saved_amounts_is_told(settings):
    """The price typed first with today's date, and the day of the sale after it."""
    sold_thing(settings, TODAY)
    late = TODAY - timedelta(days=5)
    assets.append_amount(assets.values_file(settings.manual_dir), "auto", late, Decimal(40_000))
    at = update(run(), "auto")
    at.date_input(key="change_until_auto_0").set_value(TODAY - timedelta(days=50))
    button(at, "Zapisz dane").click().run()
    assert not at.exception and f"nie liczą się ({late:%d.%m.%Y})" in texts(at.success)
    assert "Auto, " in texts(at.markdown) and "nie liczy się; cenę sprzedaży" in texts(at.markdown)
    at = update(at, "auto")
    at.text_input(key="change_name_auto_1").input("Samochód")
    button(at, "Zapisz dane").click().run()
    assert "nie liczą się" not in texts(at.success)  # said once, then only in the notes


def test_a_known_value_on_the_day_of_a_saved_zero(settings):
    """The second amount of a day is skipped when the file is read, so it must not get there."""
    day = TODAY - timedelta(days=400)
    path = assets.assets_file(settings.config_dir)
    house = assets.add_asset(path, "Dom", "house", since=TODAY - timedelta(days=500))
    assets.append_amount(assets.values_file(settings.manual_dir), house.id, day, Decimal(0))
    sync(settings)
    at = update(run(), "dom")
    at.radio(key="change_method_dom_0").set_value("auto").run()
    at.selectbox(key="change_county_dom_0").set_value(COUNTY)
    at.text_input(key="change_known_dom_0").input("900000")
    at.date_input(key="change_known_day_dom_0").set_value(day)
    button(at, "Zapisz dane").click().run()
    assert "już jest zapisana" in texts(at.error)
    assert assets.load_items(path).assets[0].method == "manual" and len(amounts_of(settings, "dom")) == 1

    at.date_input(key="change_known_day_dom_0").set_value(day + timedelta(days=1))
    button(at, "Zapisz dane").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert assets.load_items(path).assets[0].method == "auto"
    assert amounts_of(settings, "dom")[-1] == (day + timedelta(days=1), 900_000)


def test_gold_waits_for_prices_that_reach_back_to_its_first_day(settings):
    path = assets.assets_file(settings.config_dir)
    gold = assets.add_asset(path, "Złoto", "gold", since=date(2015, 6, 1), method="auto", grams=Decimal(10))
    old = assets.add_asset(path, "Stare złoto", "gold", since=date(2001, 6, 1), method="auto", grams=Decimal(10))
    sync(settings)
    assert reports.wealth_without_prices(settings.db_path) == {gold.id, old.id}
    with closing(connect(settings.db_path)) as conn, conn:
        cache.record(conn, "nbp_gold", "XAU", date(2015, 5, 25), TODAY)
    assert reports.wealth_without_prices(settings.db_path) == {old.id}
    with closing(connect(settings.db_path)) as conn, conn:
        cache.record(conn, "nbp_gold", "XAU", date(2013, 1, 2), TODAY)  # NBP has none before
    assert reports.wealth_without_prices(settings.db_path) == set()


# ------------------------------------------------------------------------------------------ files edited by hand


def test_a_file_changed_by_hand_is_read_when_the_page_opens(settings):
    add_flat_with_loan(settings)
    with assets.values_file(settings.manual_dir).open("a", encoding="utf-8") as file:
        file.write(f"mieszkanie,{TODAY.isoformat()},900000,\n")
    assert wealth_changed(settings)
    assert listed(run()).loc["Mieszkanie", "Wartość (zł)"] == 900000
    assert not wealth_changed(settings)


def test_an_automatic_item_made_manual_by_hand(settings):
    add_sales(settings)
    flat = add_auto_flat(settings)
    path = assets.assets_file(settings.config_dir)
    text = path.read_text(encoding="utf-8")
    path.write_text("\n".join(line for line in text.splitlines() if "method" not in line and "county" not in line),
                    encoding="utf-8")
    assert not assets.load_items(path).errors
    # The files cannot be read in now, so the estimates are still those of before.
    settings.accounts_file.write_text("accounts: [", encoding="utf-8")
    at = run()
    assert "Nie udało się wczytać zmian z plików" in texts(at.warning)
    assert update(at, flat).text_input(key=f"change_name_{flat}_0")
    settings.accounts_file.unlink()
    at = run()
    assert not at.warning and update(at, flat).text_input(key=f"change_name_{flat}_0")
    assert "Nie ma jeszcze czego pokazać" in texts(at.markdown)  # no value of its own yet


def test_a_row_dated_in_the_future_locks_the_table(settings):
    """Saving replaces the whole file, so a row the table cannot show would be lost."""
    add_flat_with_loan(settings)
    with assets.values_file(settings.manual_dir).open("a", encoding="utf-8") as file:
        file.write(f"kredyt,{(TODAY + timedelta(days=30)).isoformat()},299000,z harmonogramu\n")
    at = update(run(), "mieszkanie")
    assert "ma błędne wiersze" in texts(at.warning) and button(at, "Zapisz zmiany").disabled


def test_a_column_added_by_hand_locks_the_table(settings, monkeypatch):
    """Saving the table writes only the app's own columns (D-154)."""
    add_flat_with_loan(settings)
    values = assets.values_file(settings.manual_dir)
    lines = values.read_text(encoding="utf-8").splitlines()
    text = "\n".join([f"{lines[0]},źródło", *(f"{line},rzeczoznawca" for line in lines[1:])]) + "\n"
    values.write_text(text, encoding="utf-8")
    monkeypatch.setattr(st, "data_editor", lambda data, **_: data.assign(value=1.0))  # AppTest cannot type into it
    at = update(run(), "mieszkanie")
    assert not at.exception and "nie pokazuje: „źródło”" in texts(at.warning)
    assert button(at, "Zapisz zmiany").disabled
    assert values.read_text(encoding="utf-8") == text


def test_a_values_file_in_another_encoding_stops_the_forms_before_anything_is_saved(settings):
    add_flat_with_loan(settings)
    values = assets.values_file(settings.manual_dir)
    values.write_bytes((values.read_text(encoding="utf-8") + "mieszkanie,2020-01-01,1,działka\n").encode("cp1250"))
    at = run()
    assert "nie jest zapisany w UTF-8" in texts(at.error)
    assert at.button(key="wealth_add").disabled and not any("Zapisz" in b.label for b in at.button)


def test_dates_and_shares_only_a_file_can_hold(settings):
    path = assets.assets_file(settings.config_dir)
    path.write_text("assets:\n- {id: dom, name: Dom, kind: house, share: 0.005, since: 1880-05-01, "
                    f"until: {(TODAY + timedelta(days=60)).isoformat()}}}\n", encoding="utf-8")
    assert not assets.load_items(path).errors
    at = update(run(), "dom")
    assert at.date_input(key="change_until_dom_0").value == TODAY + timedelta(days=60)
    button(at, "Zapisz dane").click().run()
    assert not at.exception and "Nic się nie zmieniło" in texts(at.info)


def test_zero_for_an_automatic_item_asks_for_the_day_of_sale(settings):
    add_sales(settings)
    flat = add_auto_flat(settings)
    at = update(run(), flat)
    at.text_input(key="amount_value_mieszkanie_0").input("0")
    button(at, "Zapisz wartość").click().run()
    assert "„Sprzedane”" in texts(at.error)
    assert not assets.values_file(settings.manual_dir).exists()
    # Written by hand it is reported, not silently left out.
    assets.append_amount(assets.values_file(settings.manual_dir), flat, TODAY, Decimal(0))
    assert "kwota 0 zł nie liczy się" in texts(run().markdown)


def test_edits_of_a_file_changed_meanwhile_are_asked_for_again(settings):
    add_flat_with_loan(settings)
    at = update(run(), "mieszkanie")
    round_, content, changed = at.session_state["wealth_mieszkanie_0_edited"]
    assert not changed
    at.session_state["wealth_mieszkanie_0_edited"] = (round_, content, True)  # AppTest cannot type into the table
    at.run()
    assert "zanim zapisano" not in texts(at.warning)
    at.session_state["wealth_mieszkanie_0_edited"] = (round_, content, True)
    with assets.values_file(settings.manual_dir).open("a", encoding="utf-8") as file:
        file.write(f"mieszkanie,{TODAY.isoformat()},900000,\n")
    at.run()
    assert "zanim zapisano" in texts(at.warning)
    assert "zanim zapisano" not in texts(at.run().warning)


# ------------------------------------------------------------------------------------- the window "Dodaj" (D-156)

MAIN = str(APP_DIR / "main.py")


def labels(at: AppTest) -> set[str]:
    """The labels of the fields in the window."""
    (window,) = at.get("dialog")
    fields = ("text_input", "number_input", "selectbox", "date_input", "radio")
    return {element.label for field in fields for element in window.get(field)}


COMMON = {"Jak wyceniać", "Nazwa", "Twój udział (%)", "Mam od"}
BY_HAND = {"Nazwa", "Twój udział (%)", "Waluta", "Mam od (opcjonalnie)", "Wartość dzisiaj (całość)", "Data wartości"}
COUNTY_FIELD, DAY = "Miasto lub powiat", "Z jakiego dnia jest ta wartość"
OPTIONAL = {"Znasz wartość? (opcjonalnie, całość)", DAY}
REQUIRED = {"Znana wartość (całość)", DAY}
PARKING, STORAGE = "Cena lub wartość miejsca parkingowego", "Cena lub wartość komórki"
STORAGE_SIZE = "Metraż komórki (m², opcjonalnie)"


@pytest.mark.parametrize(("kind", "title", "automatic"), [
    ("flat", "Dodaj mieszkanie",
     {COUNTY_FIELD, "Metraż (m²)", "Dzielnica lub okolica (opcjonalnie)", "Rynek", PARKING, STORAGE,
      STORAGE_SIZE, *OPTIONAL}),
    ("house", "Dodaj dom", {COUNTY_FIELD, *REQUIRED}),
    ("garage", "Dodaj garaż", {COUNTY_FIELD, *OPTIONAL}),
    ("premises", "Dodaj lokal", {COUNTY_FIELD, "Metraż (m²)", *OPTIONAL}),
    ("plot", "Dodaj działkę budowlaną", {COUNTY_FIELD, *REQUIRED}),
    ("farmland", "Dodaj ziemię rolną", {COUNTY_FIELD, "Powierzchnia (ha)", "Gleba (opcjonalnie)", *OPTIONAL}),
    ("car", "Dodaj samochód",
     {"Marka", "Model", "Rok produkcji", "Utrata wartości z wiekiem (% rocznie)", *REQUIRED}),
    ("gold", "Dodaj złoto fizyczne", {"Waga czystego złota (g)"}),
    ("pension", "Dodaj PPK, PPE lub OFE", None),
    ("other", "Dodaj coś innego", None),
    ("debt", "Dodaj kredyt lub pożyczkę", None),
])
def test_every_type_opens_its_own_form(settings, kind, title, automatic):
    at = run()
    choose(at, kind, automatic and "auto")
    assert title in texts(at.markdown)
    if automatic:
        assert labels(at) == COMMON | automatic
        at.radio(key=f"asset_method_{kind}_0").set_value("manual").run()
        of_a_flat = {"Rynek", PARKING, STORAGE, STORAGE_SIZE} if kind == "flat" else set()
        assert labels(at) == BY_HAND | {"Jak wyceniać"} | of_a_flat
    elif kind == "debt":
        assert labels(at) == {"Nazwa długu", "Na co jest ten dług", "Waluta", "Twój udział (%)",
                              "Saldo do spłaty (całość)", "Data salda"}
    else:
        assert labels(at) == BY_HAND


def test_the_window_shows_every_type_and_goes_back_to_them(settings):
    at = run()
    assert not dialog_open(at)
    at.button(key="wealth_add").click().run()
    (window,) = at.get("dialog")
    assert [b.label for b in window.get("button")] == [
        "Mieszkanie", "Dom", "Garaż", "Lokal", "Działka budowlana", "Ziemia rolna", "Samochód", "Złoto fizyczne",
        "PPK, PPE lub OFE", "Inne", "Kredyt lub pożyczka"]
    at.button(key="wealth_add_car").click().run()
    at.text_input(key="asset_name_0").input("Auto")
    button(at, "Zmień typ").click().run()
    assert dialog_open(at) and any(b.label == "Samochód" for b in at.button) and not labels(at)
    at.button(key="wealth_add_other").click().run()
    assert "Dodaj coś innego" in texts(at.markdown) and at.text_input(key="asset_name_1").value == ""


def test_closing_the_window(settings):
    """AppTest cannot click the X of a window, so its callback is called as Streamlit would."""
    from ui import wealth_forms

    at = run()
    choose(at, "other")
    at.text_input(key="asset_name_0").input("Rower").run()
    assert dialog_open(at) and at.session_state["dialog_open"]  # the automatic reruns of main.py wait
    state = {key: at.session_state[key] for key in ("page_dialog", "dialog_open")}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(st, "session_state", state)
        wealth_forms.close_window()
    assert state == {"dialog_open": False, "wealth_round": 1}
    del at.session_state["page_dialog"]
    at.run()
    assert not at.exception and not dialog_open(at)


def test_going_to_another_page_closes_the_window(settings):
    at = AppTest.from_file(MAIN, default_timeout=60).run()
    at.switch_page("views/net_worth.py").run()
    choose(at, "car")
    at.run()  # a full run of the app, such as after a change of the data
    assert dialog_open(at) and at.session_state["dialog_open"] and "Dodaj samochód" in texts(at.markdown)
    at.switch_page("views/settings.py").run()
    assert not dialog_open(at) and not at.session_state["dialog_open"]
    at.switch_page("views/net_worth.py").run()
    assert not at.exception and not dialog_open(at)


def test_a_tile_does_not_open_a_second_window(settings):
    add_flat_with_loan(settings)
    at = run()
    at.button(key="wealth_add").click().run()
    button(at, "Pełny wykres").click().run()
    assert not at.exception, at.exception
    assert len(at.get("dialog")) == 1 and "Co chcesz dodać?" in texts(at.markdown)


def test_amounts_are_grouped_and_saved_exactly(settings):
    at = run()
    choose(at, "other")
    at.text_input(key="asset_name_0").input("Obraz")
    at.text_input(key="asset_value_0").input("1234567,89").run()
    assert at.text_input(key="asset_value_0").value == "1 234 567,89"
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert not dialog_open(at) and "Dodano składnik „Obraz”" in texts(at.success)
    (saved,) = assets.read_amounts(assets.values_file(settings.manual_dir), {"obraz"}).amounts
    assert saved.amount == Decimal("1234567.89")


@pytest.mark.parametrize(("kind", "method", "field"), [
    ("other", None, "asset_value_0"), ("house", "auto", "asset_known_0"),
    ("garage", "auto", "asset_known_0"), ("debt", None, "debt_balance_0")])
def test_a_wrong_amount_stops_the_save_and_keeps_what_was_typed(settings, kind, method, field):
    at = run()
    choose(at, kind, method)
    if method:
        at.selectbox(key="asset_county_0").set_value(COUNTY)
        at.date_input(key="asset_since_0").set_value(TODAY)
    name = "debt_name_0" if kind == "debt" else "asset_name_0"
    at.text_input(key=name).input("Coś")
    at.text_input(key=field).input("700.000")
    add_button(at).click().run()
    assert not at.exception and "Niejednoznaczny zapis" in texts(at.error)
    assert dialog_open(at) and not assets.assets_file(settings.config_dir).exists()
    assert (at.text_input(key=name).value, at.text_input(key=field).value) == ("Coś", "700.000")


def test_a_wrong_new_value_is_not_saved(settings):
    add_flat_with_loan(settings)
    values = assets.values_file(settings.manual_dir)
    before = values.read_bytes()
    at = update(run(), "mieszkanie")
    at.text_input(key="amount_value_mieszkanie_0").input("12,345,6")
    button(at, "Zapisz wartość").click().run()
    assert "np. 1 234 567,89" in texts(at.error) and values.read_bytes() == before


def test_a_file_spoiled_while_a_form_is_open_stops_the_save(settings, monkeypatch):
    """A form redraws without the page, so it has to look at the file again itself (D-154)."""
    from ui import wealth_update

    add_flat_with_loan(settings)
    values = assets.values_file(settings.manual_dir)
    values.write_bytes((values.read_text(encoding="utf-8") + "mieszkanie,2020-01-01,1,działka\n").encode("cp1250"))
    before, shown = values.read_bytes(), []
    monkeypatch.setattr(wealth_update, "show_error", shown.append)
    wealth_update.save_amount(settings, "mieszkanie", TODAY, Decimal(5), "")
    assert "nie jest zapisany w UTF-8" in shown[0] and values.read_bytes() == before


def test_offers_in_the_window_leave_it_open(settings, asked):
    at = run()
    choose(at, "car", "auto")
    fill(at, "car")
    button(at, "Sprawdź ceny ofert").click().run()
    assert not at.exception and dialog_open(at) and asked == [CAR]
    assert (at.text_input(key="asset_make_car_0").value, at.number_input(key="asset_year_car_0").value) == (
        "Skoda Marka", 2019)
    add_button(at).click().run()
    assert not at.error and not dialog_open(at)


# ------------------------------------------------------------------------------- a flat from a developer (D-159)
BOUGHT, FINISHED = TODAY - timedelta(days=900), TODAY - timedelta(days=720)
DEVELOPER = {"Rynek", "Cena od dewelopera (całość)", "Data tej ceny (opcjonalnie)", "Stan mieszkania"}
AFTER = {"Cena z wykończeniem (całość)", "Od kiedy wykończone (opcjonalnie)"}


def developer_flat(settings, method: str) -> AppTest:
    """The form of a flat bought from a developer, filled up to its price."""
    at = run()
    choose(at, "flat", method)
    if method == "auto":
        at.selectbox(key="asset_county_0").set_value(COUNTY).run()
        at.number_input(key="asset_area_flat_0").set_value(50.0)
    at.text_input(key="asset_name_0").input(FLAT)
    at.date_input(key="asset_since_0").set_value(BOUGHT)
    at.radio(key="asset_market_0").set_value("primary").run()
    at.text_input(key="asset_developer_0").input("700000")
    return at


def saved_amounts(settings) -> list[tuple]:
    (flat,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    found = assets.read_amounts(assets.values_file(settings.manual_dir), {flat.id}).amounts
    return [(a.day, a.amount, a.note) for a in found]


@pytest.mark.parametrize("method", ["auto", "manual"])
def test_a_finished_flat_from_a_developer_gets_both_values(settings, method):
    at = developer_flat(settings, method)
    assert labels(at) >= DEVELOPER | AFTER
    assert not labels(at) & {"Znasz wartość? (opcjonalnie, całość)", "Wartość dzisiaj (całość)"}
    at.text_input(key="asset_finished_0").input("900000")
    at.date_input(key="asset_finished_day_0").set_value(FINISHED)
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert not dialog_open(at)
    assert saved_amounts(settings) == [(BOUGHT, Decimal(700000), "stan deweloperski"),
                                       (FINISHED, Decimal(900000), "z wykończeniem")]
    if method == "manual":
        assert listed(at).loc[FLAT, "Wartość (zł)"] == 900000


def test_the_day_a_flat_was_finished_is_optional(settings):
    """D-174: it changes nothing in the figures. An amount needs a day, and the page does not show one nobody gave."""
    at = developer_flat(settings, "manual")
    assert "Od kiedy wykończone (opcjonalnie)" in {d.label for d in at.date_input}
    at.text_input(key="asset_finished_0").input("900000")
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert saved_amounts(settings) == [
        (BOUGHT, Decimal(700000), "stan deweloperski"),
        (BOUGHT + timedelta(days=1), Decimal(900000), "z wykończeniem, bez daty")]
    assert listed(at).loc[FLAT, "Wartość (zł)"] == 900_000 and why(at)["Wykończenie"] == "200 000 zł"
    assert "czyli 900 000 zł z wykończeniem minus 700 000 zł" in texts(at.caption).replace(NBSP, " ")


def test_a_flat_priced_today_cannot_be_finished_yet(settings):
    at = developer_flat(settings, "manual")
    at.date_input(key="asset_developer_day_0").set_value(TODAY)
    at.text_input(key="asset_finished_0").input("900000")
    add_button(at).click().run()
    assert "Cena od dewelopera jest z dzisiaj" in texts(at.error)
    assert not assets.assets_file(settings.config_dir).exists()


def test_the_page_tells_what_finishing_a_flat_cost(settings):
    """D-164: in the form, in a card of its own and in a sentence that does not depend on the period."""
    at = developer_flat(settings, "manual")
    assert "Na wykończenie wychodzi" not in texts(at.caption)
    at.text_input(key="asset_finished_0").input("900000").run()
    assert "Na wykończenie wychodzi **200\xa0000\xa0zł**" in texts(at.caption)
    at.date_input(key="asset_finished_day_0").set_value(FINISHED)
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert why(at) == {"Kupione i sprzedane": "700 000 zł", "Wykończenie": "200 000 zł", "Zmiana wycen": "0 zł",
                       "Razem": "+900 000 zł"}
    told = f"wykończenie: **200 000 zł**, czyli 900 000 zł z wykończeniem ({FINISHED:%d.%m.%Y}) minus 700 000 zł"
    assert told in texts(at.caption).replace(NBSP, " ")
    at.segmented_control(key="wealth_period").set_value("1M").run()  # long after: the card is empty, the line stays
    assert why(at)["Wykończenie"] == "0 zł" and told in texts(at.caption).replace(NBSP, " ")


def test_a_flat_from_a_developer_counts_as_bought_finished(settings):
    """D-174: the whole price moves from the day of the purchase, and the page says so."""
    rows = [(COUNTY, "flat", month.date().isoformat(), 500_000 * 1.01 ** number, 50.0, AREA, 0)
            for number, month in enumerate(pd.date_range(end=pd.Timestamp(TODAY), periods=36, freq="MS"))
            for _ in range(100)]
    with closing(connect(settings.db_path)) as conn, conn:
        conn.executemany("INSERT INTO property_sales (county, kind, date, price, area, place, object) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        cache.record(conn, "rcn", f"{COUNTY}:flat", date(2018, 1, 1), TODAY)
    at = developer_flat(settings, "auto")
    at.text_input(key="asset_finished_0").input("900000")
    at.date_input(key="asset_finished_day_0").set_value(TODAY - timedelta(days=300))
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    told = texts(at.markdown).replace(NBSP, " ")
    assert "Podstawą jest cena razem z wykończeniem: 900 000 zł. Aplikacja liczy ją od " in told
    # About 1 % a month for some 28 months, whatever the day it was finished: the last months wait for sales.
    assert 900_000 * 1.01 ** 25 < listed(at).loc[FLAT, "Wartość (zł)"] < 900_000 * 1.01 ** 30
    assert gain(at).startswith("+") and "tys." in gain(at)
    assert why(at)["Wykończenie"] == "200 000 zł"


def test_a_flat_finished_later_is_marked_in_the_window(settings):
    items, values = assets.assets_file(settings.config_dir), assets.values_file(settings.manual_dir)
    flat = assets.add_asset(items, FLAT, "flat")
    assets.append_amount(values, flat.id, BOUGHT, Decimal(700000), assets.SHELL_NOTE)
    sync(settings)
    at = update(run(), flat.id)
    box = f"amount_finished_{flat.id}_0"
    at.text_input(key=f"amount_value_{flat.id}_0").input("200000")
    at.checkbox(key=box).check()
    button(at, "Zapisz wartość").click().run()
    assert "a nie sam koszt wykończenia" in texts(at.error) and len(saved_amounts(settings)) == 1
    at.text_input(key=f"amount_value_{flat.id}_0").input("950000")
    at.text_input(key=f"amount_note_{flat.id}_0").input("faktury")
    button(at, "Zapisz wartość").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert saved_amounts(settings)[-1] == (TODAY, Decimal(950000), "z wykończeniem, faktury")
    assert why(at)["Wykończenie"] == "250 000 zł"
    update(at, flat.id)  # asked once
    assert not [c for c in at.checkbox if c.key.startswith("amount_finished")]


def test_an_unfinished_flat_needs_only_the_price_of_the_developer(settings):
    at = developer_flat(settings, "auto")
    at.radio(key="asset_state_0").set_value("shell").run()
    assert not labels(at) & AFTER and "dopisz cenę razem z wykończeniem" in texts(at.caption)
    agreed = BOUGHT - timedelta(days=300)  # the price was agreed long before the flat was handed over
    at.date_input(key="asset_developer_day_0").set_value(agreed)
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert saved_amounts(settings) == [(agreed, Decimal(700000), "stan deweloperski")]


@pytest.mark.parametrize(("value", "day", "told"), [
    ("", None, "zaznacz „Stan deweloperski”"),
    ("300000", FINISHED, "a nie sam koszt wykończenia"),
    ("900000", BOUGHT, "musi być późniejsza"),
    ("900.000", FINISHED, "Niejednoznaczny zapis"),
])
def test_what_cannot_be_right_about_a_finished_flat_is_told_before_anything_is_saved(settings, value, day, told):
    at = developer_flat(settings, "auto")
    at.text_input(key="asset_finished_0").input(value)
    at.date_input(key="asset_finished_day_0").set_value(day)
    add_button(at).click().run()
    assert not at.exception and told in texts(at.error)
    assert dialog_open(at) and not assets.assets_file(settings.config_dir).exists()
    assert at.text_input(key="asset_developer_0").value == "700 000,00"


def test_the_price_of_the_developer_is_required(settings):
    at = developer_flat(settings, "auto")
    at.text_input(key="asset_developer_0").input("")
    at.radio(key="asset_state_0").set_value("shell").run()
    add_button(at).click().run()
    assert "Wpisz cenę od dewelopera" in texts(at.error) and not assets.assets_file(settings.config_dir).exists()


def test_a_flat_by_hand_without_any_date_is_not_saved(settings):
    at = developer_flat(settings, "manual")
    at.date_input(key="asset_since_0").set_value(None)
    at.radio(key="asset_state_0").set_value("shell").run()
    add_button(at).click().run()
    assert "i jej datę" in texts(at.error) and not assets.assets_file(settings.config_dir).exists()


# ------------------------------------------------------------------------------------ the window "Zaktualizuj" (D-158)
# ------------------------------------------------------------- a parking place and a storage room (D-170)


def add_places(settings) -> None:
    """Fifty made-up places in garage halls, all for 40 000 zł."""
    rows = [(COUNTY, "parking", (TODAY - timedelta(days=100 + number)).isoformat(), 40_000, None, DISTRICT, 0)
            for number in range(50)]
    with closing(connect(settings.db_path)) as conn, conn:
        conn.executemany("INSERT INTO property_sales (county, kind, date, price, area, place, object) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        cache.record(conn, "rcn", f"{COUNTY}:parking", date(2018, 1, 1), TODAY)


SAVE_PARKING, SAVE_STORAGE = "Zapisz miejsce parkingowe", "Zapisz komórkę"


def the_flat(settings) -> assets.AssetConfig:
    (flat,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    return flat


def test_a_flat_by_hand_with_a_parking_place_and_a_storage_room(settings):
    at = run()
    choose(at, "flat", "manual")
    at.text_input(key="asset_name_0").input(FLAT)
    at.text_input(key="asset_value_0").input("500000")
    at.text_input(key="asset_parking_0").input("45000")
    at.text_input(key="asset_storage_0").input("12 000")
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    flat = the_flat(settings)
    assert (flat.parking, flat.storage, flat.parking_places) == (45_000, 12_000, None)
    assert saved_amounts(settings)[0][1] == 500_000  # the amount of the flat alone
    assert listed(at).loc[FLAT, "Wartość (zł)"] == 557_000
    note = f"{FLAT}: w wartości jest też miejsce parkingowe 45 000 zł i komórka lokatorska 12 000 zł."
    assert note in texts(at.caption).replace(NBSP, " ")

    update(at, flat.id)
    assert "Kwota dotyczy samego mieszkania" in texts(at.caption)
    key = f"{flat.id}_1"
    assert at.text_input(key=f"change_parking_{key}").value == "45 000,00"
    at.text_input(key=f"change_parking_{key}").input("")  # an empty field: there is none
    button(at, SAVE_PARKING).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert (the_flat(settings).parking, the_flat(settings).storage) == (None, 12_000)
    assert listed(at).loc[FLAT, "Wartość (zł)"] == 512_000


def test_a_parking_place_valued_from_sales(settings):
    add_sales(settings)
    add_places(settings)
    at = run()
    choose(at, "flat")
    assert PARKING in labels(at) and "Ile miejsc" not in labels(at)  # the amount can be typed in at once (D-173)
    at.selectbox(key="asset_county_0").set_value(COUNTY).run()
    at.checkbox(key="asset_parking_sales_0").check().run()
    assert "Ile miejsc" in labels(at) and PARKING not in labels(at)
    at.number_input(key="asset_parking_places_0").set_value(2)
    at.text_input(key="asset_storage_0").input("12000")
    add_through_the_form(at)
    flat = the_flat(settings)
    assert (flat.parking_places, flat.parking, flat.storage) == (2, None, 12_000)

    row, told, notes = listed(at).loc[FLAT], texts(at.markdown), texts(at.caption)
    assert row["Status"] == "aktualne" and row["Zwykle między"] != "–"
    assert "2 miejsca parkingowe" in told.replace(NBSP, " ") and "halach garażowych, razy 2" in told
    assert "Komórka lokatorska: **12" in told and "Razem z mieszkaniem: **" in told
    whole = re.search(r"Razem z mieszkaniem: \*\*([0-9,]+)", told)[1].replace(",", ".")
    assert float(whole) * 1000 == pytest.approx(row["Wartość (zł)"], abs=60)
    assert "miejsce parkingowe" in notes and "komórka lokatorska" in notes

    update(at, flat.id)
    key = f"{flat.id}_1"
    assert at.checkbox(key=f"change_parking_sales_{key}").value
    assert at.number_input(key=f"change_parking_places_{key}").value == 2
    button(at, SAVE_PARKING).click().run()
    assert "Nic się nie zmieniło" in texts(at.info)
    at.checkbox(key=f"change_parking_sales_{key}").uncheck().run()
    at.text_input(key=f"change_parking_{key}").input("70000")
    button(at, SAVE_PARKING).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert (the_flat(settings).parking_places, the_flat(settings).parking) == (None, 70_000)
    assert listed(at).loc[FLAT, "Wartość (zł)"] < row["Wartość (zł)"]  # 70 000 for both and not 80 000


def test_a_parking_place_and_a_storage_room_are_added_to_a_flat_already_there(settings):
    """D-171, D-173: each in a tab of its own, so one can be saved without a word about the other."""
    add_flat_with_loan(settings)
    at = update(run(), "mieszkanie")
    at.text_input(key="change_parking_mieszkanie_0").input("dużo")
    button(at, SAVE_PARKING).click().run()
    assert "Wpisz kwotę" in texts(at.error) and not the_flat(settings).has_extras
    at.text_input(key="change_parking_mieszkanie_0").input("45000")
    button(at, SAVE_PARKING).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert not dialog_open(at) and "Zapisano miejsce parkingowe: „Mieszkanie”" in texts(at.success)
    assert (the_flat(settings).parking, the_flat(settings).storage) == (45_000, None)
    assert listed(at).loc["Mieszkanie", "Wartość (zł)"] == 845_000
    assert "jest też miejsce parkingowe 45 000 zł." in texts(at.caption).replace(NBSP, " ")

    update(at, "mieszkanie")
    at.text_input(key="change_storage_mieszkanie_1").input("12000")
    button(at, SAVE_STORAGE).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert "Zapisano komórkę: „Mieszkanie”" in texts(at.success)
    assert (the_flat(settings).parking, the_flat(settings).storage) == (45_000, 12_000)
    assert listed(at).loc["Mieszkanie", "Wartość (zł)"] == 857_000
    assert gain(at) == "0 zł"  # they count from the first day of the flat, so nothing was gained


def test_the_price_paid_for_a_parking_place_of_a_flat_valued_from_sales(settings):
    """D-173: the field is there from the start, without choosing anything first."""
    add_sales(settings)
    flat_id = add_auto_flat(settings)
    at = update(run(), flat_id)
    alone = listed(at).loc[FLAT, "Wartość (zł)"]
    assert not at.checkbox(key=f"change_parking_sales_{flat_id}_0").value
    at.text_input(key=f"change_parking_{flat_id}_0").input("45 000")
    button(at, SAVE_PARKING).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    flat = the_flat(settings)
    assert (flat.parking, flat.parking_places, flat.storage, flat.method) == (45_000, None, None, "auto")
    assert listed(at).loc[FLAT, "Wartość (zł)"] == pytest.approx(alone + 45_000)


def test_other_data_of_a_flat_leave_its_parking_place_alone(settings):
    add_sales(settings)
    add_places(settings)
    flat_id = add_auto_flat(settings)
    assets.update_item(assets.assets_file(settings.config_dir), flat_id, parking_places=2, storage=Decimal(9000))
    at = update(run(), flat_id)
    at.text_input(key=f"change_name_{flat_id}_0").input("Nowa nazwa")
    button(at, "Zapisz dane").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert (the_flat(settings).name, the_flat(settings).parking_places) == ("Nowa nazwa", 2)

    # By hand there are no sales to value it from: it goes, and the form says so before.
    update(at, flat_id)
    at.radio(key=f"change_method_{flat_id}_1").set_value("manual").run()
    assert "przestanie się doliczać" in texts(at.caption)
    button(at, "Zapisz dane").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert (the_flat(settings).parking_places, the_flat(settings).storage) == (None, 9000)


def test_a_parking_place_waits_for_its_prices(settings):
    add_sales(settings)
    flat_id = add_auto_flat(settings)
    alone = listed(run()).loc[FLAT, "Wartość (zł)"]
    assets.update_item(assets.assets_file(settings.config_dir), flat_id, parking_places=1)
    at = run()
    assert listed(at).loc[FLAT, "Wartość (zł)"] == alone and listed(at).loc[FLAT, "Status"] == "ceny do pobrania"
    assert "nie jest doliczone" in texts(at.caption) and "Pobierz ceny" in {b.label for b in at.button}
    assert "Miejsca parkingowego nie doliczono" in texts(at.markdown)


def test_a_wrong_amount_of_a_storage_room_stops_the_save(settings):
    at = run()
    choose(at, "flat", "manual")
    at.text_input(key="asset_name_0").input(FLAT)
    at.text_input(key="asset_value_0").input("500000")
    at.text_input(key="asset_storage_0").input("dużo")
    add_button(at).click().run()
    assert "Wpisz kwotę" in texts(at.error) and dialog_open(at)
    assert not assets.assets_file(settings.config_dir).exists()


def test_the_size_of_a_storage_room(settings):
    """D-172: shown next to its value, which it does not change; it can be emptied again."""
    add_sales(settings)
    at = run()
    choose(at, "flat")
    at.text_input(key="asset_storage_0").input("12000")
    at.number_input(key="asset_storage_area_0").set_value(4.0)
    add_through_the_form(at)
    assert (the_flat(settings).storage, the_flat(settings).storage_area) == (12_000, 4)
    told, value = texts(at.markdown).replace(NBSP, " "), listed(at).loc[FLAT, "Wartość (zł)"]
    assert "Komórka lokatorska (4 m²): **12 000 zł** (3 000 zł za m²), kwota wpisana i stała" in told
    assert "komórka lokatorska (4 m²) 12 000 zł" in texts(at.caption).replace(NBSP, " ")

    update(at, the_flat(settings).id)
    key = f"{the_flat(settings).id}_1"
    assert at.number_input(key=f"change_storage_area_{key}").value == 4
    at.text_input(key=f"change_storage_{key}").input("")
    button(at, SAVE_STORAGE).click().run()
    assert "Wpisz też wartość komórki" in texts(at.error) and dialog_open(at)
    assert the_flat(settings).storage == 12_000
    at.text_input(key=f"change_storage_{key}").input("12000")
    at.number_input(key=f"change_storage_area_{key}").set_value(None)
    button(at, SAVE_STORAGE).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert the_flat(settings).storage_area is None and listed(at).loc[FLAT, "Wartość (zł)"] == value
    assert "m²)" not in texts(at.caption)


def test_other_kinds_are_not_asked_about_parking(settings):
    at = run()
    choose(at, "house")
    assert not {PARKING, STORAGE} & labels(at)


def tabs(at: AppTest) -> list[str]:
    return [tab.label for tab in at.tabs]


def test_nothing_to_update_without_items(settings):
    add_portfolio(settings)
    at = run()
    assert not any(b.label == "Zaktualizuj" for b in at.button)


def test_the_window_has_everything_about_the_chosen_item(settings):
    add_flat_with_loan(settings)
    at = run()
    assert not any(b.label.startswith(("Zapisz", "Usuń")) for b in at.button)  # no form on the page itself
    at.button(key="wealth_update").click().run()
    assert dialog_open(at) and at.session_state["dialog_open"]
    assert at.selectbox(key="wealth_update_item").value is None and not tabs(at)
    at.selectbox(key="wealth_update_item").set_value("mieszkanie").run()
    assert tabs(at) == ["Nowa wartość", "Historia kwot", "Parking", "Komórka", "Dane", "Usuń"]
    at.selectbox(key="wealth_update_item").set_value("kredyt").run()
    assert tabs(at) == ["Nowe saldo", "Historia kwot", "Dane", "Usuń"]
    assert "500 000" in texts(at.caption).replace("\xa0", " ")  # the last balance

    at.text_input(key="amount_value_kredyt_0").input("480000")
    button(at, "Zapisz saldo").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert not dialog_open(at) and "Zapisano saldo „Kredyt”" in texts(at.success)
    assert listed(at).loc["Kredyt", "Wartość (zł)"] == -480000


def test_the_history_shows_one_item_and_keeps_the_amounts_of_the_others(settings, monkeypatch):
    add_flat_with_loan(settings)
    values = assets.values_file(settings.manual_dir)
    shown = []

    def typed(data, **_):  # AppTest cannot type into the table: one cell changed, one row added
        shown.append(data)
        new = {"item": None, "day": TODAY, "value": 900000.0, "notes": "po remoncie"}
        return pd.concat([data.assign(value=790000.0), pd.DataFrame([new])], ignore_index=True)

    monkeypatch.setattr(st, "data_editor", typed)
    at = update(run(), "mieszkanie")
    assert set(shown[-1]["item"]) == {"Mieszkanie"}
    button(at, "Zapisz zmiany").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    saved = assets.read_amounts(values, {"mieszkanie", "kredyt"}).amounts
    assert sorted((a.item_id, a.amount) for a in saved) == [
        ("kredyt", Decimal("500000")), ("mieszkanie", Decimal("790000")), ("mieszkanie", Decimal("900000"))]


def test_a_row_for_an_item_no_longer_there_locks_the_history_of_every_other(settings):
    """Saving writes the whole file, so a row the app cannot read would be lost, whichever item is open."""
    add_flat_with_loan(settings)
    with assets.values_file(settings.manual_dir).open("a", encoding="utf-8") as file:
        file.write(f"lodz,{TODAY.isoformat()},1000,\n")
    at = update(run(), "kredyt")
    assert "ma błędne wiersze" in texts(at.warning) and button(at, "Zapisz zmiany").disabled


def test_what_was_typed_stays_while_offers_are_checked(settings, asked):
    car = add_car(settings)
    at = update(run(), car.id)
    at.text_input(key=f"amount_note_{car.id}_0").input("po przeglądzie")
    button(at, "Sprawdź ceny ofert").click().run()
    assert dialog_open(at) and at.selectbox(key="wealth_update_item").value == car.id
    assert at.text_input(key=f"amount_note_{car.id}_0").value == "po przeglądzie"


# ------------------------------------------------------------------------------ areas while the form is filled (D-157)

RURAL = "1406"  # no city districts, so its areas come from the register
RURAL_AREA = f"{sorted(communes(RURAL))[0]}.0001"


@pytest.fixture
def area_calls(monkeypatch):
    """Stands in for the download; `calls.error` makes it fail."""
    calls = SimpleNamespace(made=[], error=None)

    def fake(settings, county, *, manual=False, **_):
        calls.made.append((county, manual))
        if calls.error:
            return SimpleNamespace(errors={"Ceny sprzedaży": calls.error})
        with closing(connect(settings.db_path)) as conn, conn:
            conn.executemany(
                "INSERT INTO property_sales (county, kind, date, price, area, place, object) "
                "VALUES (?, 'flat', ?, 500000, 50, ?, ?)",
                [(RURAL, (TODAY - timedelta(days=30)).isoformat(), RURAL_AREA, i) for i in range(20)])
            conn.execute("INSERT INTO property_places (code, name) VALUES (?, 'Zmyślona Okolica')", (RURAL_AREA,))
            cache.record(conn, "rcn", f"{RURAL}:flat", TODAY - timedelta(days=700), TODAY)
            cache.record(conn, "uldk", RURAL, TODAY, TODAY)
        return SimpleNamespace(errors={})

    monkeypatch.setattr("ui.wealth_forms.update_county_areas", fake)
    return calls


def online(settings) -> None:
    settings.preferences_file.write_text("network: online\n", encoding="utf-8")


def half_filled_flat(settings) -> AppTest:
    at = run()
    choose(at, "flat")
    at.text_input(key="asset_name_0").input("Moje")
    at.text_input(key="asset_known_0").input("700000")
    at.number_input(key="asset_area_flat_0").set_value(50.0)
    at.selectbox(key="asset_county_0").set_value(RURAL).run()
    assert not at.exception, at.exception
    return at


def area_options(at: AppTest, key: str = "asset_place_flat_0") -> str:
    return " ".join(at.selectbox(key=f"{key}_{RURAL}").options)


def assert_kept(at: AppTest) -> None:
    assert dialog_open(at)
    assert (at.text_input(key="asset_name_0").value, at.text_input(key="asset_known_0").value,
            at.number_input(key="asset_area_flat_0").value) == ("Moje", "700 000,00", 50.0)


def test_areas_appear_once_a_county_is_chosen_online(settings, area_calls):
    online(settings)
    at = half_filled_flat(settings)
    assert area_calls.made == [(RURAL, False)] and "Zmyślona Okolica" in area_options(at)
    assert_kept(at)
    at.run()
    assert len(area_calls.made) == 1 and not any("okolice" in b.label for b in at.button)


def test_areas_come_by_a_click_offline(settings, area_calls):
    at = half_filled_flat(settings)
    assert area_calls.made == [] and "Zmyślona" not in area_options(at)
    assert "Offline nic nie pobiera się samo. Z komputera wychodzą tylko kod województwa" in texts(at.caption)
    commune = sorted(communes(RURAL))[1]
    at.selectbox(key=f"asset_place_flat_0_{RURAL}").set_value(commune)
    button(at, "Pobierz okolice").click().run()
    assert not at.exception, at.exception
    assert area_calls.made == [(RURAL, True)] and "Zmyślona Okolica" in area_options(at)
    assert at.selectbox(key=f"asset_place_flat_0_{RURAL}").value == commune  # the choice made before stays
    assert_kept(at)


def test_a_failed_download_of_areas_is_tried_once_and_does_not_block_saving(settings, area_calls):
    online(settings)
    area_calls.error = "serwer nie odpowiada"
    at = half_filled_flat(settings)
    at.run()
    assert area_calls.made == [(RURAL, False)] and "serwer nie odpowiada. Możesz zapisać" in texts(at.warning)
    assert_kept(at)
    button(at, "Spróbuj ponownie").click().run()
    assert area_calls.made == [(RURAL, False), (RURAL, True)]
    at.text_input(key="asset_known_0").input("")
    at.date_input(key="asset_since_0").set_value(TODAY)
    add_button(at).click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    (flat,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    assert (flat.county, flat.place) == (RURAL, None)
    assert len(area_calls.made) == 2


def test_areas_do_not_wait_for_an_update_in_progress(settings, area_calls, monkeypatch):
    online(settings)
    monkeypatch.setattr("ui.wealth_forms.update_running", lambda: True)
    at = half_filled_flat(settings)
    assert area_calls.made == [] and "Trwa pobieranie cen" in texts(at.caption)
    monkeypatch.setattr("ui.wealth_forms.update_running", lambda: False)
    at.run()
    assert area_calls.made == [(RURAL, False)]


def test_areas_in_the_change_form(settings, area_calls):
    """Opening the page on a saved flat asks nothing by itself; choosing another county does."""
    online(settings)
    flat = assets.add_asset(assets.assets_file(settings.config_dir), FLAT, "flat", since=TODAY, method="auto",
                            county="1407", area=Decimal(50))
    sync(settings)
    at = update(run(), flat.id)
    assert area_calls.made == [] and any(b.label == "Pobierz okolice" for b in at.button)
    at.text_input(key=f"change_name_{flat.id}_0").input("Nowa nazwa")
    at.selectbox(key=f"change_county_{flat.id}_0").set_value(RURAL).run()
    assert area_calls.made == [(RURAL, False)]
    assert "Zmyślona Okolica" in area_options(at, f"change_place_{flat.id}_0")
    assert at.text_input(key=f"change_name_{flat.id}_0").value == "Nowa nazwa"


def test_the_buttons_and_the_message_stand_below_the_table(settings):
    """Most visits only look, so what changes things comes after the figures (D-158)."""
    add_flat_with_loan(settings)
    at = update(run(), "mieszkanie")
    at.text_input(key="amount_value_mieszkanie_0").input("850000")
    button(at, "Zapisz wartość").click().run()
    order = [getattr(e, "label", None) or str(getattr(e, "value", "")) for e in at.main]
    message = next(i for i, text in enumerate(order) if text.startswith("Zapisano wartość"))
    assert order.index("Składniki i długi") < message < order.index("Dodaj") < order.index("Zaktualizuj")
