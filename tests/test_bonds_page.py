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
from finance_analytics.sources.sync import bonds_changed, sync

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


# ------------------------------------------------------------------------------- deleting a saved purchase (D-153)


@pytest.fixture
def path(settings) -> Path:
    """bonds.csv of the demo, synced: EDO0334, COI1128, ROR0226, EDO0735, COI0929 in rows 1 to 5."""
    path = write_mock_bonds(bonds_file(settings.manual_dir))
    sync(settings)
    return path


def saved_series(path: Path) -> list[str]:
    return [line.split(",")[1] for line in path.read_text(encoding="utf-8").splitlines()[1:]]


def third_row_to_the_top(path: Path) -> None:
    header, *rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
    rows.insert(0, rows.pop(2))
    path.write_text(header + "".join(rows), encoding="utf-8")


def button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def choose_row(at: AppTest, row: int) -> str:
    """Pick the row to delete; returns how the page names it."""
    box = next(s for s in at.selectbox if s.label == "Wiersz do usunięcia")
    label = next(option for option in box.options if option.startswith(f"wiersz {row}: "))
    box.select(row).run()
    return label


def assert_nothing_deleted(at: AppTest, path: Path, series: list[str]) -> None:
    assert not at.exception and not at.success
    assert saved_series(path) == series
    assert any("zmienił się, więc niczego nie usunięto" in w.value for w in at.warning)
    assert not any(b.label == "Tak, usuń" for b in at.button)  # the question is gone with the row it was about


def test_rows_moved_by_hand_are_read_before_the_list_is_shown(settings, path):
    third_row_to_the_top(path)
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception and not bonds_changed(settings)
    label = choose_row(at, 1)
    assert "ROR0226" in label
    button(at, "Usuń").click().run()
    assert any(label in w.value for w in at.warning)  # the question names the same purchase
    button(at, "Tak, usuń").click().run()
    assert not at.exception and not at.error
    assert [m.value for m in at.success] == [f"Usunięto {label}."]
    assert saved_series(path) == ["EDO0334", "COI1128", "EDO0735", "COI0929"]


def test_a_file_changed_before_the_confirmation_deletes_nothing(path):
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    choose_row(at, 1)
    button(at, "Usuń").click().run()
    third_row_to_the_top(path)
    button(at, "Tak, usuń").click().run()
    assert_nothing_deleted(at, path, ["ROR0226", "EDO0334", "COI1128", "EDO0735", "COI0929"])
    assert not any("niczego nie usunięto" in w.value for w in at.run().warning)  # said once


def test_a_file_changed_before_the_question_deletes_nothing(path):
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    choose_row(at, 1)
    third_row_to_the_top(path)
    button(at, "Usuń").click().run()
    assert_nothing_deleted(at, path, ["ROR0226", "EDO0334", "COI1128", "EDO0735", "COI0929"])


def test_a_form_sent_after_the_file_changed_is_not_swallowed(path):
    """The same run answers the form and says that the chosen row is gone."""
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    choose_row(at, 1)
    third_row_to_the_top(path)
    at.text_input[0].input("ABC")
    button(at, "Dodaj zakup").click().run()
    assert any("nie jest kodem serii" in e.value for e in at.error)
    assert_nothing_deleted(at, path, ["ROR0226", "EDO0334", "COI1128", "EDO0735", "COI0929"])


def test_every_purchase_removed_by_hand_before_the_confirmation(path):
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    choose_row(at, 1)
    button(at, "Usuń").click().run()
    path.write_text(path.read_text(encoding="utf-8").splitlines(keepends=True)[0], encoding="utf-8")
    button(at, "Tak, usuń").click().run()
    assert any("Nie masz jeszcze obligacji" in m.value for m in at.markdown)
    assert_nothing_deleted(at, path, [])


def test_files_that_cannot_be_read_in_delete_nothing_else(settings, path):
    """The sync fails, so the list is the old one: the row of the file is compared before it is deleted."""
    settings.accounts_file.write_text("accounts: [", encoding="utf-8")
    third_row_to_the_top(path)
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    assert any("Nie udało się wczytać zmian z plików" in w.value for w in at.warning)
    assert "EDO0334" in choose_row(at, 1)
    button(at, "Usuń").click().run()
    button(at, "Tak, usuń").click().run()
    assert_nothing_deleted(at, path, ["ROR0226", "EDO0334", "COI1128", "EDO0735", "COI0929"])


@pytest.mark.parametrize("name", ["manual/bonds.csv", "config/bond_series.yaml", "config/accounts.yaml"])
def test_an_edit_of_each_file_is_read_when_the_page_opens(settings, path, name):
    assert not bonds_changed(settings)
    with (settings.data_dir / name).open("a", encoding="utf-8") as file:
        file.write("series: {}\n" if name.endswith("series.yaml") else "\n")
    assert bonds_changed(settings)
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception and not bonds_changed(settings)


def test_the_same_purchase_on_two_accounts_is_named_with_its_account(settings, path):
    with path.open("a", encoding="utf-8") as file:
        file.write("ike-obligacje,EDO0334,2024-03-12,40,\n")
    sync(settings)
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    box = next(s for s in at.selectbox if s.label == "Wiersz do usunięcia")
    first, second = (o.split(": ", 1)[1] for o in box.options if "EDO0334" in o)
    assert first != second
