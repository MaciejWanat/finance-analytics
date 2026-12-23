"""Smoke test of the "Obligacje" page on a synthetic data directory (Streamlit AppTest, offline)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from finance_analytics.config import APP_DIR, DATA_DIR_ENV, Settings
from finance_analytics.mock.bonds import write_mock_bonds
from finance_analytics.sources.bonds import bonds_file, read_lots
from finance_analytics.sources.sync import sync

PAGE = str(APP_DIR / "views" / "bonds.py")


@pytest.fixture
def settings(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data")
    monkeypatch.setenv(DATA_DIR_ENV, str(settings.data_dir))
    return settings


def test_empty_state_then_add_a_purchase(settings):
    code = f"EDO{date.today():%m}{(date.today().year + 10) % 100:02d}"  # the series on sale today
    # Declared by the user, so the test does not depend on the shipped file covering today's month.
    settings.config_dir.mkdir(parents=True)
    (settings.config_dir / "bond_series.yaml").write_text(
        f"series:\n  {code}:\n    first_rate: 5.0\n    margin: 2.0\n    early_fee: 3.0\n", encoding="utf-8")
    sync(settings)
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    assert any("Nie masz jeszcze obligacji" in m.value for m in at.markdown)
    at.text_input[0].input(code)
    at.number_input[0].set_value(3)
    at.button[0].click().run()
    assert not at.exception and not at.error
    (lot,) = read_lots(bonds_file(settings.manual_dir), {code}).lots
    assert (lot.series, lot.purchase_date, lot.quantity) == (code, date.today(), 3)


@pytest.mark.parametrize("with_cpi", [False, True])
def test_a_second_purchase_through_the_form(settings, with_cpi):
    """With a bond held, the form still knows every series, with and without results after inflation."""
    purchases = [("EDO0334", date(2024, 3, 12), 4), ("EDO0735", date(2025, 7, 8), 3)]
    sync(settings)
    if with_cpi:
        with closing(sqlite3.connect(settings.db_path)) as conn:  # 0.3 % a month, 3.7 % a year
            conn.executemany("INSERT INTO cpi_monthly (year, month, mom, yoy) VALUES (?, ?, 100.3, 103.7)",
                             [(year, month) for year in (2024, 2025) for month in range(1, 13)])
            conn.commit()
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    for number, (code, purchased, quantity) in enumerate(purchases, start=1):
        at.text_input[0].input(code)
        at.date_input[0].set_value(purchased)
        at.number_input[0].set_value(quantity)
        next(b for b in at.button if b.label == "Dodaj zakup").click().run()
        assert not at.exception and [e.value for e in at.error] == []
        lots = read_lots(bonds_file(settings.manual_dir), {code for code, _, _ in purchases}).lots
        assert [(lot.series, lot.purchase_date, lot.quantity) for lot in lots] == purchases[:number]
        assert any("Średnio od zakupu, po inflacji" in m.value for m in at.markdown) == with_cpi


def test_page_with_demo_bonds(settings):
    write_mock_bonds(bonds_file(settings.manual_dir))
    sync(settings)
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    assert [m.label for m in at.metric] == ["Wartość brutto", "Odsetki naliczone", "Do wypłaty dziś",
                                            "Średnie oprocentowanie"]
    assert "Twoje obligacje" in [s.value for s in at.subheader]


def test_market_page_offers_the_update_with_bonds_only(settings):
    # Regression (D-029): bonds need the CPI, so "Dane rynkowe" must not ask for a broker export first.
    write_mock_bonds(bonds_file(settings.manual_dir))
    sync(settings)
    at = AppTest.from_file(str(Path(PAGE).parents[1] / "main.py"), default_timeout=60).run()
    at.switch_page("views/market.py").run()  # through navigation: the page links to other pages
    assert not at.exception
    assert any(b.label == "Pobierz brakujące dane" for b in at.button)
