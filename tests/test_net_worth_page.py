"""Smoke tests of the "Majątek" page on synthetic data directories (Streamlit AppTest, offline)."""

from __future__ import annotations

import base64
import json
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from finance_analytics.config import APP_DIR, DATA_DIR_ENV, Settings
from finance_analytics.db import connect, migrate
from finance_analytics.mock.assets import write_mock_assets
from finance_analytics.sources import assets
from finance_analytics.sources.accounts import add_bank_account
from finance_analytics.sources.cash import append_snapshot, cash_file
from finance_analytics.sources.sync import sync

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

    at.text_input(key="asset_name_0").input("Mieszkanie")
    button(at, "Dodaj składnik").click().run()
    assert any("Wpisz wartość" in e.value for e in at.error)
    assert not assets.assets_file(settings.config_dir).exists()  # nothing half saved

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
    at.text_input(key="asset_name_0").input("Działka")
    at.number_input(key="asset_value_0").set_value(1000.0)
    button(at, "Dodaj składnik").click().run()
    assert not at.exception
    assert at.error  # the file is not overwritten
    assert assets.assets_file(settings.config_dir).read_text(encoding="utf-8") == "assets: [\n"


def test_the_demo_items(settings):
    """The demo's items (mock values only): a sold car, half a plot and a mortgage linked to the flat."""
    write_mock_assets(assets.assets_file(settings.config_dir), assets.values_file(settings.manual_dir))
    sync(settings)
    at = run(wealth_view="Skład")
    assert [m.label for m in at.metric] == TILES
    rows = listed(at)
    assert "Samochód (sprzedany)" not in rows.index
    assert rows.loc["Kredyt hipoteczny", "Na co"] == "Mieszkanie"
    assert rows.loc["Działka budowlana", "Wartość (zł)"] == 87500  # half of it
    assert "Samochód (sprzedany)" in texts(at.caption)


def test_the_bars_have_no_gaps_so_every_part_stands_on_the_others(settings):
    """Plotly starts a stack again at zero above a part without a value: the car once stood in front of the flat in
    the years before the gold was bought."""
    write_mock_assets(assets.assets_file(settings.config_dir), assets.values_file(settings.manual_dir))
    sync(settings)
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
