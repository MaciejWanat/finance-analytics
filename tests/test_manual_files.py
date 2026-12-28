"""The CSV files edited by hand: balances, bond purchases and values of "Majątek" (D-154). Synthetic data only."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from finance_analytics.config import APP_DIR, DATA_DIR_ENV, Settings
from finance_analytics.sources import assets, bonds, cash, manual_csv
from finance_analytics.sources import sync as sync_module
from finance_analytics.sources.accounts import add_bank_account
from finance_analytics.sources.sync import sync

TODAY = date.today()
SERIES = f"EDO{TODAY:%m}{(TODAY.year + 10) % 100:02d}"  # the series on sale today


def shifted(days: int) -> type[date]:
    """`date` of a computer whose today is `days` from the real one."""
    class Shifted(date):
        @classmethod
        def today(cls) -> date:
            return TODAY + timedelta(days=days)

    return Shifted


@pytest.fixture
def settings(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data")
    monkeypatch.setenv(DATA_DIR_ENV, str(settings.data_dir))
    settings.config_dir.mkdir(parents=True)
    settings.manual_dir.mkdir(parents=True)
    return settings


def balances(settings) -> tuple[Path, str]:
    """A bank account whose file has an old balance and one dated today; the file and its table in the database."""
    account = add_bank_account(settings.accounts_file, "Konto", "PLN")
    path = cash.cash_file(settings.manual_dir)
    cash.append_snapshot(path, account.id, TODAY - timedelta(days=40), Decimal(100))
    cash.append_snapshot(path, account.id, TODAY, Decimal(250))
    return path, "cash_snapshots"


def purchases(settings) -> tuple[Path, str]:
    """The same for bonds. Today's series is declared by hand, so the test does not depend on the shipped ones."""
    (settings.config_dir / "bond_series.yaml").write_text(
        f"series:\n  {SERIES}:\n    first_rate: 5.0\n    margin: 2.0\n    early_fee: 3.0\n", encoding="utf-8")
    path = bonds.bonds_file(settings.manual_dir)
    bonds.append_lot(path, "pko", "EDO0735", date(2025, 7, 8), 30)
    bonds.append_lot(path, "pko", SERIES, TODAY, 5)
    return path, "bond_lots"


def values(settings) -> tuple[Path, str]:
    """The same for a thing of "Majątek"."""
    item = assets.add_asset(assets.assets_file(settings.config_dir), "Obraz", "other")
    path = assets.values_file(settings.manual_dir)
    assets.append_amount(path, item.id, TODAY - timedelta(days=40), Decimal(1000))
    assets.append_amount(path, item.id, TODAY, Decimal(1500))
    return path, "wealth_amounts"


def count(settings, table: str) -> int:
    with closing(sqlite3.connect(settings.db_path)) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def open_page(name: str) -> AppTest:
    return AppTest.from_file(str(APP_DIR / "views" / name), default_timeout=60).run()


def to_cp1250(path: Path) -> bytes:
    """Save the file as a Polish Excel does, with a row that has Polish letters; returns what it holds now."""
    path.write_bytes((path.read_text(encoding="utf-8") + "x,żółty\n").encode("cp1250"))
    return path.read_bytes()


# ------------------------------------------------------------------------------------------ rows dated in the future


@pytest.mark.parametrize("make", [balances, purchases, values])
def test_a_row_dated_in_the_future_counts_from_its_day(settings, monkeypatch, make):
    _, table = make(settings)
    with monkeypatch.context() as yesterday:
        yesterday.setattr(sync_module, "date", shifted(-1))
        (error,) = sync(settings).errors
        assert "jest w przyszłości" in error
        assert not sync(settings).rebuilt  # its day has not come yet
    assert count(settings, table) == 1

    result = sync(settings)  # the file is the same, the day is not
    assert result.rebuilt and not result.errors
    assert (count(settings, table), count(settings, "import_issues")) == (2, 0)
    assert not sync(settings).rebuilt


def test_each_of_two_future_rows_counts_from_its_own_day(settings, monkeypatch):
    path, table = balances(settings)
    cash.append_snapshot(path, "bank-konto", TODAY + timedelta(days=1), Decimal(300))
    found = []
    for days in (-1, 0, 1):
        monkeypatch.setattr(sync_module, "date", shifted(days))
        assert sync(settings).rebuilt
        assert not sync(settings).rebuilt
        found.append((count(settings, table), count(settings, "import_issues")))
    assert found == [(1, 2), (2, 1), (3, 0)]


@pytest.mark.parametrize("page", ["cash.py", "portfolio.py"])
def test_any_page_opened_on_that_day_counts_the_row(settings, monkeypatch, page):
    balances(settings)
    with monkeypatch.context() as yesterday:
        yesterday.setattr(sync_module, "date", shifted(-1))
        sync(settings)
    at = open_page(page)
    assert not at.exception
    assert "250" in at.metric[0].value
    assert not any("w przyszłości" in m.value for m in at.markdown)


# ------------------------------------------------------------------------------------------ files not in UTF-8


@pytest.mark.parametrize("make", [balances, purchases, values])
def test_a_file_not_in_utf8_does_not_stop_the_sync(settings, make):
    path, table = make(settings)
    others = {"cash_snapshots": balances, "bond_lots": purchases, "wealth_amounts": values}
    del others[table]
    for fill in others.values():
        fill(settings)
    to_cp1250(path)
    (error,) = sync(settings).errors
    assert error == f"{path.name}: plik nie jest zapisany w UTF-8. Zapisz go jako CSV UTF-8."
    assert count(settings, table) == 0 and all(count(settings, other) == 2 for other in others)


def no_purchases(settings) -> tuple[Path, str]:
    """bonds.csv with a header only."""
    path, table = purchases(settings)
    path.write_text(manual_csv.template(bonds.LOT_COLUMNS), encoding="utf-8")
    return path, table


@pytest.mark.parametrize(("make", "page", "submit"), [
    (balances, "cash.py", "Zapisz saldo"), (no_purchases, "bonds.py", "Dodaj zakup")])
def test_the_forms_do_not_write_to_a_file_not_in_utf8(settings, make, page, submit):
    path, _ = make(settings)
    sync(settings)
    at = open_page(page)
    assert not at.exception and not at.error
    if page == "bonds.py":
        at.text_input[0].input(SERIES)
    else:
        at.date_input[0].set_value(TODAY - timedelta(days=3))
        at.number_input[0].set_value(77.0)
    content = to_cp1250(path)  # saved in the spreadsheet while the form was being filled in
    next(b for b in at.button if b.label == submit).click().run()
    assert not at.exception and not at.success
    assert "nie jest zapisany w UTF-8" in at.error[0].value
    assert not any(b.label == submit for b in at.button)
    assert path.read_bytes() == content


@pytest.mark.parametrize(("path", "columns"), [
    ("cash_balances.csv", cash.SNAPSHOT_COLUMNS), ("bonds.csv", bonds.LOT_COLUMNS),
    ("asset_values.csv", assets.AMOUNT_COLUMNS)])
def test_what_stops_adding_rows(tmp_path, path, columns):
    path = tmp_path / path
    assert manual_csv.file_problem(path, columns) is None  # no file yet
    path.write_text("", encoding="utf-8")
    assert manual_csv.file_problem(path, columns) is None
    path.write_text(";".join(reversed(columns[:-1])) + "\n", encoding="utf-8-sig")
    assert manual_csv.file_problem(path, columns) is None  # any order, and the note may be missing
    path.write_text(",".join(columns[1:]) + "\n", encoding="utf-8")
    assert f"brak kolumn ['{columns[0]}']" in manual_csv.file_problem(path, columns)
    path.write_bytes((",".join(columns) + "\nżółty\n").encode("cp1250"))
    assert "UTF-8" in manual_csv.file_problem(path, columns)


# ------------------------------------------------------------------------------------------ more columns than the app's


@pytest.mark.parametrize(("text", "extra"), [
    ("account_id,date,balance,note\nk,2026-01-05,1,a\n", []),
    ("date;balance;account_id\n2026-01-05;1;k\n", []),
    ("account_id,date,balance,note,,\nk,2026-01-05,1,a,,\n", []),  # empty columns that a spreadsheet left
    ("", []),
    ("account_id,date,balance,note,kategoria\nk,2026-01-05,1,a,\n", ["„kategoria”"]),
    ("skąd;account_id;date;balance\nx;k;2026-01-05;1\n", ["„skąd”"]),
    ("account_id,date,balance,note,\nk,2026-01-05,1,a,ważne\n", ["5. kolumna (bez nazwy)"]),
    ("account_id,date,balance,note\nk,2026-01-05,1,czynsz, prąd\n", ["5. kolumna (bez nazwy)"]),
    ("account_id,date,balance,note,note\nk,2026-01-05,1,a,b\n", ["„note”"]),
])
def test_what_a_rewritten_file_would_lose(tmp_path, text, extra):
    path = tmp_path / "cash_balances.csv"
    assert manual_csv.extra_columns(path, cash.SNAPSHOT_COLUMNS) == []
    path.write_text(text, encoding="utf-8")
    assert manual_csv.extra_columns(path, cash.SNAPSHOT_COLUMNS) == extra


@pytest.mark.parametrize(("text", "expected"), [
    ("account_id,date,balance\nk,2026-01-05,1\n",
     "account_id,date,balance,note\nk,2026-01-05,1\nk,2026-01-06,2,czynsz\n"),
    ("date;skąd;account_id;balance\n2026-01-05;x;k;1",  # another order, no line break at the end
     "date;skąd;account_id;balance;note\n2026-01-05;x;k;1\n2026-01-06;;k;2;czynsz\n"),
])
def test_a_note_adds_its_column_to_a_file_without_it(tmp_path, text, expected):
    """It used to go under no header: nobody read it, and the table was locked because of it (D-165)."""
    path = tmp_path / "cash_balances.csv"
    path.write_text(text, encoding="utf-8")
    cash.append_snapshot(path, "k", date(2026, 1, 6), Decimal(2))
    assert "note" not in path.read_text(encoding="utf-8")  # not without a need
    path.write_text(text, encoding="utf-8")
    cash.append_snapshot(path, "k", date(2026, 1, 6), Decimal(2), "czynsz")
    assert path.read_text(encoding="utf-8") == expected
    found = cash.read_snapshots(path, {"k": "bank"})
    assert not found.errors and [s.note for s in found.snapshots] == ["", "czynsz"]
    own = [column for column in manual_csv.extra_columns(path, cash.SNAPSHOT_COLUMNS) if column != "„skąd”"]
    assert own == []


# ----------------------------------------------------------------------------------------- files that cannot be written


def test_a_file_that_cannot_be_written_now(tmp_path):
    path = tmp_path / "asset_values.csv"
    assert manual_csv.lock_problem(path) is None  # it will be created
    path.write_text("item_id,date,amount\n", encoding="utf-8")
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert manual_csv.lock_problem(path) is None and (path.read_bytes(), path.stat().st_mtime_ns) == before
    path.chmod(0o444)
    try:
        assert "Pliku asset_values.csv nie można teraz zapisać" in manual_csv.lock_problem(path)
    finally:
        path.chmod(0o666)


@pytest.mark.parametrize("make", [balances, purchases, values])
def test_nothing_is_uploaded_to_a_file_without_a_column(settings, make):
    path, _ = make(settings)
    sync(settings)
    at = open_page("imports.py")
    uploads = len(at.get("file_uploader"))
    assert not at.exception and not at.error

    header, *rows = path.read_text(encoding="utf-8").splitlines()
    column = "purchase_date" if "purchase_date" in header else "date"
    path.write_text("\n".join([header.replace(column, "dzień"), *rows]) + "\n", encoding="utf-8")
    at = open_page("imports.py")
    assert not at.exception and len(at.get("file_uploader")) == uploads - 1
    assert f"{path.name}: brak kolumn ['{column}']" in at.error[0].value
