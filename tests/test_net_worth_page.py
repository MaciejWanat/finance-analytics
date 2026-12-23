"""Smoke tests of the "Majątek" page on synthetic data directories (Streamlit AppTest, offline)."""

from __future__ import annotations

import base64
import json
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
TILES = ["Majątek netto", "Aktywa", "Długi", "Zmiana w okresie"]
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


def texts(elements) -> str:
    return " ".join(str(e.value) for e in elements)


def listed(at: AppTest):
    """The table of items: the dataframe with a "Rodzaj" column."""
    return next(d.value for d in at.dataframe if "Rodzaj" in d.value.columns).set_index("Nazwa")


def test_empty_then_add_a_flat_and_its_loan_through_the_forms(settings):
    at = run()
    assert "Nie ma jeszcze majątku do pokazania" in texts(at.markdown)
    assert not at.metric

    at.radio(key="asset_method_flat_0").set_value("manual").run()
    at.text_input(key="asset_name_0").input("Mieszkanie")
    button(at, "Dodaj składnik").click().run()
    assert any("Wpisz wartość" in e.value for e in at.error)
    assert not assets.assets_file(settings.config_dir).exists()  # nothing half saved

    at.radio(key="asset_method_flat_0").set_value("manual").run()
    at.text_input(key="asset_name_0").input("Mieszkanie")
    at.number_input(key="asset_value_0").set_value(800000.0)
    button(at, "Dodaj składnik").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    (flat,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    assert flat.kind == "flat"
    assert [m.label for m in at.metric] == TILES

    at.text_input(key="debt_name_1").input("Kredyt")
    at.selectbox(key="debt_linked_1").set_value(flat.id)
    at.number_input(key="debt_balance_1").set_value(500000.0)
    button(at, "Dodaj dług").click().run()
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
    assert [m.label for m in at.metric] == TILES
    assert list(listed(at).index) == ["Portfel"]


@pytest.mark.parametrize("period", ["1M", "3M", "YTD", "1R", "3L", "Maks."])
@pytest.mark.parametrize("view", ["Netto", "Skład"])
def test_every_period_and_both_views(settings, period, view):
    add_portfolio(settings)
    add_flat_with_loan(settings)
    at = run(wealth_period=period, wealth_view=view)
    assert [m.label for m in at.metric] == TILES
    assert [s.value for s in at.subheader][:4] == ["Skąd ta zmiana", "Majątek w czasie", "Z czego się składa",
                                                   "Składniki i długi"]
    assert "Portfel" in listed(at).index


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
    at = run()
    assert button(at, "Usuń składnik").disabled
    box = at.checkbox(key=f"wealth_remove_{flat.id}_0")
    assert "1\xa0kwotą" in box.label and "Kredyt" in box.label
    box.check().run()
    button(at, "Usuń składnik").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    items = assets.load_items(path)
    assert not items.assets and items.debts[0].asset_id is None
    assert "Mieszkanie" not in listed(at).index


def test_a_new_value_and_a_second_one_for_the_same_day(settings):
    add_flat_with_loan(settings)
    path = assets.values_file(settings.manual_dir)
    flat = assets.load_items(assets.assets_file(settings.config_dir)).assets[0]
    at = run()
    at.number_input(key="amount_value_0").set_value(850000.0)
    button(at, "Zapisz wartość").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert listed(at).loc["Mieszkanie", "Wartość (zł)"] == 850000

    at.number_input(key="amount_value_1").set_value(860000.0)
    button(at, "Zapisz wartość").click().run()
    assert any("już jest zapisana" in e.value for e in at.error)
    saved = assets.read_amounts(path, {flat.id, "kredyt"}).amounts
    assert sum(a.item_id == flat.id for a in saved) == 2


def test_changing_an_item(settings):
    add_flat_with_loan(settings)
    path = assets.assets_file(settings.config_dir)
    flat = assets.load_items(path).assets[0]
    at = run()
    at.text_input(key=f"change_name_{flat.id}_0").input("Dom rodzinny")
    at.number_input(key=f"change_share_{flat.id}_0").set_value(25.0)
    button(at, "Zapisz składnik").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    changed = assets.load_items(path).assets[0]
    assert (changed.name, changed.share) == ("Dom rodzinny", Decimal("25"))


def test_a_broken_items_file_shows_a_message(settings):
    add_portfolio(settings)
    assets.assets_file(settings.config_dir).write_text("assets: [\n", encoding="utf-8")
    sync(settings)
    at = run()
    assert "assets.yaml ma błędy" in texts(at.warning)
    at.selectbox(key="asset_kind_0").set_value("plot").run()
    at.text_input(key="asset_name_0").input("Działka")
    at.number_input(key="asset_value_0").set_value(1000.0)
    button(at, "Dodaj składnik").click().run()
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
    button(at, "Dodaj składnik").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]


def test_an_automatic_flat_through_the_form_waits_for_prices(settings):
    at = run()
    button(at, "Dodaj składnik").click().run()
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
    assert "Mediana (cena środkowa)" in told and "Łódź" in told and "w połowie przypadków" in told
    assert not at.warning, [w.value for w in at.warning]  # no reminder about old amounts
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
    assert "Twoja wartość 640\xa0000\xa0zł" in texts(at.markdown)


def test_switching_between_the_two_ways(settings):
    add_sales(settings)
    flat = add_auto_flat(settings)
    path = assets.assets_file(settings.config_dir)
    at = run()
    at.radio(key=f"change_method_{flat}_0").set_value("manual").run()
    button(at, "Zapisz składnik").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    changed = assets.load_items(path).assets[0]
    assert (changed.method, changed.county, changed.area) == ("manual", None, None)

    at.radio(key=f"change_method_{flat}_1").set_value("auto").run()
    at.selectbox(key=f"change_county_{flat}_1").set_value(COUNTY).run()
    at.number_input(key=f"change_area_{flat}_1").set_value(48.0)
    at.selectbox(key=f"change_place_{flat}_1_{COUNTY}").set_value(AREA)
    button(at, "Zapisz składnik").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    changed = assets.load_items(path).assets[0]
    assert (changed.method, changed.county, changed.area, changed.place) == ("auto", COUNTY, Decimal(48), AREA)
    assert "Zmyślona Okolica" in texts(at.markdown)


# ------------------------------------------------------------------------------------------ the other kinds (D-146)

CAR_URL = ("https://www.otomoto.pl/osobowe/skoda-marka/model-x/od-2019?search%5Bfilter_float_year%3Ato%5D=2019"
           "&search%5Bfilter_enum_damaged%5D=0&search%5Border%5D=created_at%3Adesc")


def choose(at: AppTest, kind: str, method: str | None = None) -> None:
    at.selectbox(key="asset_kind_0").set_value(kind).run()
    if method:
        at.radio(key=f"asset_method_{kind}_0").set_value(method).run()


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
        button(at, "Dodaj składnik").click().run()
        assert any("Wpisz wartość, którą znasz" in e.value for e in at.error)
        assert not assets.assets_file(settings.config_dir).exists()
        at.number_input(key="asset_known_0").set_value(100000.0)
        at.date_input(key="asset_known_day_0").set_value(TODAY - timedelta(days=200))
    button(at, "Dodaj składnik").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    (item,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    assert (item.kind, item.method) == (kind, "auto")
    assert {field: getattr(item, field) for field in expected} == expected
    if kind == "gold":
        assert not [n for n in at.number_input if n.key == "asset_known_0"]
    assert (CAR_URL in links(at)) == (kind == "car")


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
    at = run()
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

    amount = at.number_input(key=f"offers_amount_{car.id}_0")
    assert amount.value == 48300.0
    amount.set_value(45000.0)
    button(at, "Zapisz wartość auta").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    saved = assets.read_amounts(assets.values_file(settings.manual_dir), {car.id}).amounts
    assert (saved[-1].day, saved[-1].amount) == (TODAY, Decimal("45000.0"))
    assert saved[-1].note == "Otomoto: 32 oferty, cena środkowa 48 300 zł, połowa 39 800-59 200 zł"
    assert asked == [CAR]
    assert "Auto (wartość z" not in texts(at.caption)


def test_a_second_value_of_the_same_day_is_not_added(settings, asked):
    car = add_car(settings, known_days_ago=0)
    at = run()
    button(at, "Sprawdź ceny ofert").click().run()
    button(at, "Zapisz wartość auta").click().run()
    assert "już jest zapisana" in texts(at.error)
    assert len(assets.read_amounts(assets.values_file(settings.manual_dir), {car.id}).amounts) == 1


def test_a_refusal_is_told_and_changes_nothing(settings, monkeypatch):
    def refuse(car):
        raise offers.OffersError("Otomoto nie wpuszcza teraz programów.")

    monkeypatch.setattr(offers, "car_offers", refuse)
    car = add_car(settings)
    at = run()
    button(at, "Sprawdź ceny ofert").click().run()
    assert not at.exception, at.exception
    assert "nie wpuszcza teraz programów" in texts(at.warning)
    assert not button(at, "Sprawdź ceny ofert").disabled  # it can be tried again
    assert not [n for n in at.number_input if n.key == f"offers_amount_{car.id}_0"]
    assert CAR_URL in links(at)


def test_no_offers_for_a_sold_car_or_one_valued_by_hand(settings, asked):
    car = add_car(settings)
    assets.update_item(assets.assets_file(settings.config_dir), car.id, until=TODAY - timedelta(days=5))
    assets.add_asset(assets.assets_file(settings.config_dir), "Stare auto", "car")
    sync(settings)
    at = run()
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
    assert at.number_input(key="asset_known_0").value == 48300.0
    assert at.date_input(key="asset_known_day_0").value == TODAY
    assert not assets.assets_file(settings.config_dir).exists()

    button(at, "Dodaj składnik").click().run()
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
    at.number_input(key="asset_known_0").set_value(30000.0)
    button(at, "Dodaj składnik").click().run()
    (item,) = assets.load_items(assets.assets_file(settings.config_dir)).assets
    (saved,) = assets.read_amounts(assets.values_file(settings.manual_dir), {item.id}).amounts
    assert (item.model, saved.amount, saved.note) == ("Model Y", Decimal("30000.0"), "")


def test_a_car_switched_to_automatic_can_start_from_the_offers(settings, asked):
    path = assets.assets_file(settings.config_dir)
    car = assets.add_asset(path, "Auto", "car")
    sync(settings)
    at = run()
    at.radio(key=f"change_method_{car.id}_0").set_value("auto").run()
    key = f"{car.id}_0"
    at.text_input(key=f"change_make_{key}").input("Skoda Marka")
    at.text_input(key=f"change_model_{key}").input("Model X")
    at.number_input(key=f"change_year_{key}").set_value(2019)
    at.date_input(key=f"change_since_{key}").set_value(TODAY - timedelta(days=400))
    button(at, "Sprawdź ceny ofert").click().run()
    assert asked == [CAR] and at.number_input(key=f"change_known_{key}").value == 48300.0
    button(at, "Zapisz składnik").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    assert assets.load_items(path).assets[0].method == "auto"
    (saved,) = assets.read_amounts(assets.values_file(settings.manual_dir), {car.id}).amounts
    assert saved.amount == Decimal("48300.0") and saved.note.startswith("Otomoto:")


def test_switching_a_car_to_automatic_asks_for_a_known_value(settings):
    path = assets.assets_file(settings.config_dir)
    car = assets.add_asset(path, "Auto", "car")
    sync(settings)
    at = run()
    at.radio(key=f"change_method_{car.id}_0").set_value("auto").run()
    key = f"{car.id}_0"
    at.text_input(key=f"change_make_{key}").input("Marka")
    at.text_input(key=f"change_model_{key}").input("Model")
    at.number_input(key=f"change_year_{key}").set_value(2019)
    at.date_input(key=f"change_since_{key}").set_value(TODAY - timedelta(days=400))
    button(at, "Zapisz składnik").click().run()
    assert any("którą znasz" in e.value for e in at.error)
    assert assets.load_items(path).assets[0].method == "manual"

    at.number_input(key=f"change_known_{key}").set_value(80000.0)
    at.date_input(key=f"change_known_day_{key}").set_value(TODAY - timedelta(days=400))
    button(at, "Zapisz składnik").click().run()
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
    at = run()
    assert at.number_input(key=f"change_area_{field.id}_0").value == 1.2345
    button(at, "Zapisz składnik").click().run()
    assert "Nic się nie zmieniło" in texts(at.info)
    assert assets.load_items(path).assets[0] == field


def test_a_county_read_without_such_sales_is_not_asked_for_again(settings):
    add_sales(settings)
    path = assets.assets_file(settings.config_dir)
    assets.add_asset(path, "Garaż", "garage", since=TODAY - timedelta(days=400), method="auto", county=COUNTY)
    sync(settings)
    assert button(run(), "Pobierz ceny")

    with closing(connect(settings.db_path)) as conn, conn:
        cache.record(conn, "rcn", f"{COUNTY}:garage", date(2018, 1, 1), TODAY)  # read, and there were none
    at = run()
    assert not at.exception, at.exception
    assert not any(b.label == "Pobierz ceny" for b in at.button)
    assert "Nie ma jeszcze czego pokazać" in texts(at.markdown)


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
    assert at.text_input(key=f"change_name_{flat}_0")  # everything below the table is there
    settings.accounts_file.unlink()
    at = run()
    assert not at.warning and at.text_input(key=f"change_name_{flat}_0")
    assert "Nie ma jeszcze czego pokazać" in texts(at.markdown)  # no value of its own yet


def test_a_row_dated_in_the_future_locks_the_table(settings):
    """Saving replaces the whole file, so a row the table cannot show would be lost."""
    add_flat_with_loan(settings)
    with assets.values_file(settings.manual_dir).open("a", encoding="utf-8") as file:
        file.write(f"kredyt,{(TODAY + timedelta(days=30)).isoformat()},299000,z harmonogramu\n")
    at = run()
    assert "ma błędne wiersze" in texts(at.warning) and button(at, "Zapisz zmiany").disabled


def test_a_column_added_by_hand_locks_the_table(settings, monkeypatch):
    """Saving the table writes only the app's own columns (D-154)."""
    add_flat_with_loan(settings)
    values = assets.values_file(settings.manual_dir)
    lines = values.read_text(encoding="utf-8").splitlines()
    text = "\n".join([f"{lines[0]},źródło", *(f"{line},rzeczoznawca" for line in lines[1:])]) + "\n"
    values.write_text(text, encoding="utf-8")
    monkeypatch.setattr(st, "data_editor", lambda data, **_: data.assign(value=1.0))  # AppTest cannot type into it
    at = run()
    assert not at.exception and "nie pokazuje: „źródło”" in texts(at.warning)
    assert button(at, "Zapisz zmiany").disabled
    assert values.read_text(encoding="utf-8") == text


def test_a_values_file_in_another_encoding_stops_the_forms_before_anything_is_saved(settings):
    add_flat_with_loan(settings)
    values = assets.values_file(settings.manual_dir)
    values.write_bytes((values.read_text(encoding="utf-8") + "mieszkanie,2020-01-01,1,działka\n").encode("cp1250"))
    at = run()
    assert "nie jest zapisany w UTF-8" in texts(at.error)
    assert not any(b.label == "Dodaj składnik" for b in at.button)


def test_dates_and_shares_only_a_file_can_hold(settings):
    path = assets.assets_file(settings.config_dir)
    path.write_text("assets:\n- {id: dom, name: Dom, kind: house, share: 0.005, since: 1880-05-01, "
                    f"until: {(TODAY + timedelta(days=60)).isoformat()}}}\n", encoding="utf-8")
    assert not assets.load_items(path).errors
    at = run()
    assert at.date_input(key="change_until_dom_0").value == TODAY + timedelta(days=60)
    button(at, "Zapisz składnik").click().run()
    assert not at.exception and "Nic się nie zmieniło" in texts(at.info)


def test_zero_for_an_automatic_item_asks_for_the_day_of_sale(settings):
    add_sales(settings)
    flat = add_auto_flat(settings)
    at = run()
    at.number_input(key="amount_value_0").set_value(0.0)
    button(at, "Zapisz wartość").click().run()
    assert "„Sprzedane”" in texts(at.error)
    assert not assets.values_file(settings.manual_dir).exists()
    # Written by hand it is reported, not silently left out.
    assets.append_amount(assets.values_file(settings.manual_dir), flat, TODAY, Decimal(0))
    assert "kwota 0 zł nie liczy się" in texts(run().markdown)


def test_edits_of_a_file_changed_meanwhile_are_asked_for_again(settings):
    add_flat_with_loan(settings)
    at = run()
    round_, content, changed = at.session_state["wealth_edited"]
    assert not changed
    at.session_state["wealth_edited"] = (round_, content, True)  # AppTest cannot type into the table
    at.run()
    assert "zanim zapisano" not in texts(at.warning)
    at.session_state["wealth_edited"] = (round_, content, True)
    with assets.values_file(settings.manual_dir).open("a", encoding="utf-8") as file:
        file.write(f"mieszkanie,{TODAY.isoformat()},900000,\n")
    at.run()
    assert "zanim zapisano" in texts(at.warning)
    assert "zanim zapisano" not in texts(at.run().warning)
