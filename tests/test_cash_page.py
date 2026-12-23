"""Smoke test of the "Gotówka" page on a synthetic data directory (Streamlit AppTest, offline)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from finance_analytics.config import APP_DIR, DATA_DIR_ENV, Settings
from finance_analytics.db import connect, migrate
from finance_analytics.mock.cash import write_mock_cash
from finance_analytics.sources.accounts import add_bank_account, load_accounts
from finance_analytics.sources.cash import append_snapshot, cash_file, read_snapshots
from finance_analytics.sources.sync import cash_changed, sync

PAGE = str(APP_DIR / "views" / "cash.py")


@pytest.fixture
def settings(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data")
    monkeypatch.setenv(DATA_DIR_ENV, str(settings.data_dir))
    settings.config_dir.mkdir(parents=True)
    with closing(connect(settings.db_path)) as conn:
        migrate(conn)
    return settings


def test_empty_state_then_add_an_account_and_a_balance(settings):
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    assert any("Nie masz jeszcze kont bankowych" in m.value for m in at.markdown)
    at.text_input[0].input("Konto osobiste")
    at.button[0].click().run()
    assert not at.exception and not at.error
    (account,) = load_accounts(settings.accounts_file)
    assert (account.kind, account.currency, account.alias) == ("bank", "PLN", "Konto osobiste")
    assert any("Nie masz jeszcze zapisanych sald" in m.value for m in at.markdown)

    assert at.number_input[0].value is None  # empty field: typing starts from scratch, not after 0.00
    next(b for b in at.button if b.label == "Zapisz saldo").click().run()
    assert any("Wpisz saldo" in e.value for e in at.error)
    assert not cash_file(settings.manual_dir).exists()

    at.number_input[0].set_value(2500.5)
    next(b for b in at.button if b.label == "Zapisz saldo").click().run()
    assert not at.exception and not at.error, [e.value for e in at.error]
    (snapshot,) = read_snapshots(cash_file(settings.manual_dir), {account.id: "bank"}).snapshots
    assert (snapshot.day, snapshot.balance) == (date.today(), Decimal("2500.5"))
    assert [m.label for m in at.metric] == ["Gotówka razem", "Konta bankowe", "Ostatnia aktualizacja"]

    # The saved balances are an editable table (D-053); saving is tested in test_cash.py.
    assert any(b.label == "Zapisz zmiany" and b.disabled for b in at.button)


def test_page_with_demo_balances_flags_stale_ones(settings):
    write_mock_cash(settings.accounts_file, cash_file(settings.manual_dir))
    sync(settings)
    with closing(sqlite3.connect(settings.db_path)) as conn, conn:  # NBP rates the demo EUR account needs
        conn.execute("INSERT INTO fx_rates (currency, date, mid) VALUES ('EUR', '2024-01-02', 4.3)")
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    assert [m.label for m in at.metric] == ["Gotówka razem", "Konta bankowe", "Ostatnia aktualizacja"]
    assert "Twoje konta" in [s.value for s in at.subheader]
    assert "Podział na konta" in [s.value for s in at.subheader]
    assert any("starsze niż 30 dni" in w.value for w in at.warning)  # the demo's last balances are old


def test_recent_balance_is_not_stale(settings):
    account = add_bank_account(settings.accounts_file, "Konto", "PLN")
    append_snapshot(cash_file(settings.manual_dir), account.id, date.today() - timedelta(days=3), Decimal("10"))
    sync(settings)
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    assert not any("starsze niż" in w.value for w in at.warning)


def test_importy_page_offers_csv_export_and_import(settings):
    write_mock_cash(settings.accounts_file, cash_file(settings.manual_dir))
    sync(settings)
    at = AppTest.from_file(str(Path(PAGE).with_name("imports.py")), default_timeout=60).run()
    assert not at.exception
    assert any("Dane wpisywane ręcznie" in m.value for m in at.markdown)


def test_foreign_balance_without_nbp_rates_shows_a_warning_not_an_error(settings):
    # Regression (D-029): the only account is in EUR and no rate is cached; the page used to crash.
    account = add_bank_account(settings.accounts_file, "Konto EUR", "EUR")
    append_snapshot(cash_file(settings.manual_dir), account.id, date.today() - timedelta(days=3), Decimal("10"))
    sync(settings)
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    assert any("brakuje kursów NBP" in w.value for w in at.warning)


# ------------------------------------------------------------------------------------------ saved balances (D-152)


TODAY = date.today()


@pytest.fixture
def table(monkeypatch):
    """The editable table as the page draws it (`shown`); `edit` stands in for typing, which AppTest cannot do."""
    class Table:
        shown: pd.DataFrame | None = None
        disabled = False
        edit = None  # what the user makes of the table until the changes are saved

        def draw(self, data, *, key, disabled, **_):
            self.shown, self.disabled = data, disabled
            self.first_key = getattr(self, "first_key", key)
            return self.edit(data.copy()) if self.edit and key == self.first_key else data

    table = Table()
    monkeypatch.setattr(st, "data_editor", table.draw)
    return table


def two_balances(settings) -> Path:
    """One account with two balances, synced; returns the file."""
    path = cash_file(settings.manual_dir)
    account = add_bank_account(settings.accounts_file, "Konto", "PLN")
    append_snapshot(path, account.id, TODAY - timedelta(days=60), Decimal("100"), "pierwsze")
    append_snapshot(path, account.id, TODAY - timedelta(days=30), Decimal("200"))
    sync(settings)
    return path


def add_by_hand(path: Path, days: int, balance: str) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(f"bank-konto,{(TODAY + timedelta(days=days)).isoformat()},{balance},ręcznie\n")


def balances(path: Path) -> list[tuple[int, Decimal]]:
    """What the file holds: days from today and the balance."""
    return [((s.day - TODAY).days, s.balance) for s in read_snapshots(path, {"bank-konto": "bank"}).snapshots]


def first_balance_300(data: pd.DataFrame) -> pd.DataFrame:
    data.loc[0, "value"] = 300.0
    return data


def button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def warnings(at: AppTest) -> str:
    return " ".join(w.value for w in at.warning)


def test_a_row_added_by_hand_is_read_when_the_page_opens_and_survives_a_save(settings, table):
    path = two_balances(settings)
    add_by_hand(path, -1, "250")
    assert cash_changed(settings)
    table.edit = first_balance_300
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception and not cash_changed(settings)
    assert "250" in at.metric[0].value  # the figures come from the file too
    assert table.shown["value"].tolist() == [100, 200, 250]

    button(at, "Zapisz zmiany").click().run()
    assert not at.exception and not at.error
    assert at.success[0].value.replace("\xa0", " ") == "Zapisano salda: 3 wiersze."
    assert balances(path) == [(-60, 300), (-30, 200), (-1, 250)]


def test_a_row_dated_in_the_future_locks_the_table(settings, table):
    """The sync skips it, so the table cannot show it and saving would drop it."""
    path = two_balances(settings)
    add_by_hand(path, 30, "900")
    table.edit = first_balance_300
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    assert "ma błędne wiersze" in warnings(at)
    assert table.disabled and button(at, "Zapisz zmiany").disabled
    assert any("jest w przyszłości" in m.value for m in at.markdown)  # which row, at the bottom of the page
    assert balances(path) == [(-60, 100), (-30, 200), (30, 900)]


def test_a_column_added_by_hand_locks_the_table_but_not_the_form(settings, table):
    """Saving the table writes only the app's own columns (D-154)."""
    path = two_balances(settings)
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([f"{lines[0]},kategoria", *(f"{line},rezerwa" for line in lines[1:])]) + "\n",
                    encoding="utf-8")
    table.edit = first_balance_300
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    assert table.disabled and button(at, "Zapisz zmiany").disabled
    assert "nie pokazuje: „kategoria”" in warnings(at) and "błędne wiersze" not in warnings(at)

    at.number_input[0].set_value(400.0)
    button(at, "Zapisz saldo").click().run()
    assert not at.exception and not at.error
    assert balances(path) == [(-60, 100), (-30, 200), (0, 400)]
    text = path.read_text(encoding="utf-8")
    assert text.count("rezerwa") == 2 and text.startswith("account_id,date,balance,note,kategoria\n")


@pytest.mark.parametrize("days", [-1, 30])
def test_a_file_changed_before_the_click_is_not_overwritten(settings, table, days):
    path = two_balances(settings)
    table.edit = first_balance_300
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not button(at, "Zapisz zmiany").disabled
    add_by_hand(path, days, "250")
    button(at, "Zapisz zmiany").click().run()
    assert not at.exception and not at.success
    assert "Plik z saldami zmienił się, zanim zapisano" in warnings(at)
    assert balances(path) == [(-60, 100), (-30, 200), (days, 250)]
    assert "zanim zapisano" not in warnings(at.run())


def test_an_account_and_its_balance_added_by_hand(settings, table):
    path = two_balances(settings)
    text = settings.accounts_file.read_text(encoding="utf-8")
    # The same name and currency as the first account, which only a file edited by hand can have.
    settings.accounts_file.write_text(
        text + "- {id: bank-nowe, institution: bank, kind: bank, currency: PLN, alias: Konto}\n", encoding="utf-8")
    with path.open("a", encoding="utf-8") as file:
        file.write(f"bank-nowe,{TODAY.isoformat()},50,\n")
    table.edit = first_balance_300
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception and not table.disabled
    assert table.shown["item"].tolist() == ["Konto (PLN) (bank-konto)"] * 2 + ["Konto (PLN) (bank-nowe)"]
    button(at, "Zapisz zmiany").click().run()
    assert not at.exception and not at.error
    saved = read_snapshots(path, {"bank-konto": "bank", "bank-nowe": "bank"}).snapshots
    assert [(s.account_id, s.balance) for s in saved] == [("bank-konto", 300), ("bank-konto", 200), ("bank-nowe", 50)]


def test_files_that_cannot_be_read_in_leave_the_page_working(settings, table):
    path = two_balances(settings)
    settings.accounts_file.write_text("accounts: [", encoding="utf-8")
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    assert "Nie udało się wczytać zmian z plików" in warnings(at)
    assert table.shown["value"].tolist() == [100, 200] and balances(path) == [(-60, 100), (-30, 200)]
