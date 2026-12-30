"""Assets and debts of "Majątek" (D-144): assets.yaml, asset_values.csv, sync, reset and rates. Synthetic data only."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from finance_analytics import reports
from finance_analytics.config import APP_DIR, DATA_DIR_ENV, Settings
from finance_analytics.db import connect
from finance_analytics.market.update import needed_currencies, portfolio_start
from finance_analytics.sources import assets as files
from finance_analytics.sources.places import communes
from finance_analytics.sources.reset import ResetChoice, files_for, reset_data
from finance_analytics.sources.sync import sync

AMOUNTS = "item_id,date,amount,note\n"
TODAY = date(2026, 6, 1)


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data")


@pytest.fixture
def paths(settings):
    return files.assets_file(settings.config_dir), files.values_file(settings.manual_dir)


def write(path, text, encoding="utf-8"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)
    return path


def query(settings, sql):
    with closing(sqlite3.connect(settings.db_path)) as conn:
        return conn.execute(sql).fetchall()


# ------------------------------------------------------------------------------------------ items


def test_add_items_round_trip_with_unique_ids(paths):
    path, _ = paths
    flat = files.add_asset(path, " Mieszkanie w Łodzi ", "flat", share=Decimal("33.33"), since=date(2020, 1, 2),
                           note="spadek")
    car = files.add_asset(path, "yes", "car", currency="eur", share=Decimal(50))
    loan = files.add_debt(path, "Mieszkanie-w-Łodzi", asset_id=flat.id)  # another name, the same slug
    fine = files.add_debt(path, "???", share=Decimal("33.333333333333333333"))
    assert [flat.id, car.id, loan.id, fine.id] == ["mieszkanie-w-lodzi", "yes", "mieszkanie-w-lodzi-2", "dlug"]
    assert (flat.name, car.currency) == ("Mieszkanie w Łodzi", "EUR")
    loaded = files.load_items(path)
    assert loaded.errors == [] and loaded.assets == [flat, car] and loaded.debts == [loan, fine]
    text = path.read_text(encoding="utf-8")
    assert text.startswith("#") and "share: 33.33\n" in text and "share: 50\n" in text and "since: 2020-01-02" in text


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"name": "  "}, "nazwa nie może być pusta"),
    ({"name": "DOM"}, "już istnieje"),
    ({"name": "kredyt"}, "już istnieje"),  # assets and debts share the names
    ({"kind": "boat"}, "rodzaj 'boat' jest nieznany"),
    ({"currency": "SEK"}, "waluta 'SEK'"),
    ({"share": Decimal(0)}, "udział"),
    ({"share": Decimal("100.01")}, "udział"),
    ({"share": Decimal("NaN")}, "share"),
    ({"since": date.today() + timedelta(days=1)}, "w przyszłości"),
])
def test_add_asset_rejects(paths, kwargs, message):
    path, _ = paths
    files.add_asset(path, "Dom", "house")
    files.add_debt(path, "Kredyt")
    before = path.read_bytes()
    with pytest.raises(ValueError, match=message):
        files.add_asset(path, **{"name": "Auto", "kind": "car", **kwargs})
    assert path.read_bytes() == before


def test_add_debt_needs_a_known_asset(paths):
    with pytest.raises(ValueError, match="nie ma składnika"):
        files.add_debt(paths[0], "Kredyt", asset_id="nope")


def test_update_item(paths):
    path, _ = paths
    files.add_asset(path, "Dom", "house", since=date(2020, 1, 1), note="n")
    files.add_debt(path, "Kredyt", asset_id="dom")
    sold = files.update_item(path, "dom", until=date(2024, 5, 1), name="Dom")
    assert (sold.until, sold.note, sold.id) == (date(2024, 5, 1), "n", "dom")
    assert files.update_item(path, "kredyt", asset_id=None, share=Decimal(50)).asset_id is None
    before = path.read_bytes()
    for item_id, changes, message in [
        ("dom", {"until": date(2019, 1, 1)}, "przed datą nabycia"),
        ("dom", {"until": date.today() + timedelta(days=1)}, "w przyszłości"),
        ("dom", {"name": "kredyt"}, "już istnieje"),
        ("dom", {"id": "x"}, "nie można zmienić"),
        ("kredyt", {"kind": "car"}, "nie można zmienić"),
        ("kredyt", {"asset_id": "kredyt"}, "nie ma składnika"),
        ("nope", {"note": "x"}, "nie ma pozycji"),
    ]:
        with pytest.raises(ValueError, match=message):
            files.update_item(path, item_id, **changes)
    assert path.read_bytes() == before


def test_bad_entries_are_reported_and_the_file_is_never_rewritten(paths):
    path, values = paths
    write(path, """
assets:
- {id: dom, name: Dom, kind: house, currency: pln, note: }
- {id: dom, name: Drugi, kind: house}
- {id: auto, name: Auto, kind: rocket}
- {id: x, name: X, kind: car, since: 2024-01-02, until: 2024-01-01}
- {id: y, name: Y, kind: car, colour: red}
- zwykly tekst
debts:
- {id: kredyt, name: Kredyt, asset_id: auto}
""")
    loaded = files.load_items(path)
    assert [a.id for a in loaded.assets] == ["dom"] and loaded.assets[0].currency == "PLN"
    assert [(d.id, d.asset_id) for d in loaded.debts] == [("kredyt", None)]  # kept, only unlinked
    assert len(loaded.errors) == 6
    write(values, AMOUNTS + "dom,2024-01-01,1,\n")
    before = path.read_bytes(), values.read_bytes()
    for change in (lambda: files.add_asset(path, "Nowe", "car"), lambda: files.add_debt(path, "Nowy"),
                   lambda: files.update_item(path, "dom", note="x"), lambda: files.remove_item(path, values, "dom")):
        with pytest.raises(files.AssetsFileError):
            change()
    assert (path.read_bytes(), values.read_bytes()) == before


@pytest.mark.parametrize("text", [
    "assets: [", "- a list", "assets: 5", "assets: []\nassets: []\n", "asset: []\n",
    "assets:\n- {id: a, name: A, kind: car, since: 2024-13-01}\n",
])
def test_broken_file(paths, text):
    path, _ = paths
    write(path, text)
    loaded = files.load_items(path)
    assert loaded.assets == [] and len(loaded.errors) == 1
    with pytest.raises(files.AssetsFileError):
        files.add_asset(path, "Nowe", "car")
    assert path.read_text(encoding="utf-8") == text


def test_missing_and_empty_files(paths):
    path, values = paths
    assert files.load_items(path) == files.ItemsResult() and files.read_amounts(values, set()).errors == []
    write(path, "# nothing yet\n")
    assert files.load_items(path).errors == []


def test_remove_item_takes_its_amounts_and_unlinks_debts(paths):
    path, values = paths
    files.add_asset(path, "Dom", "house")
    files.add_debt(path, "Kredyt", asset_id="dom")
    write(values, "item_id;date;amount;note\ndom;2024-01-01;1;\nkredyt;2024-01-01;2;x\ndom;bad;?;\n")
    assert files.remove_item(path, values, "dom") == 2
    assert values.read_text(encoding="utf-8") == "item_id;date;amount;note\nkredyt;2024-01-01;2;x\n"
    loaded = files.load_items(path)
    assert loaded.assets == [] and loaded.debts[0].asset_id is None and loaded.errors == []
    with pytest.raises(ValueError, match="nie ma pozycji"):
        files.remove_item(path, values, "dom")


# ---------------------------------------------------------------------------------------- amounts


def test_parse_amounts_with_semicolons_bom_and_bad_rows(paths):
    _, path = paths
    write(path, "item_id;date;amount;note\n" + "\n".join([
        "dom;2026-01-05;800 000,50;operat",
        "dom;05.02.2026;0;",
        "dom;2026-01-05;1;",  # the same day
        "dom;2026-13-01;1;",
        "dom;2026-01-06;abc;",
        "dom;2026-01-06;-1;",
        "nope;2026-01-06;1;",
        ";2026-01-06;1;",
        "dom;2027-01-01;1;",
        ";;;",
    ]), encoding="utf-8-sig")
    result = files.read_amounts(path, {"dom"}, TODAY)
    assert [(a.row, a.day, a.amount, a.note) for a in result.amounts] == [
        (1, date(2026, 1, 5), Decimal("800000.50"), "operat"), (2, date(2026, 2, 5), Decimal(0), "")]
    for number, part in zip(range(3, 10), ["już w wierszu 1", "RRRR-MM-DD", "kwota 'abc' nie jest liczbą",
                                           "nie może być ujemna", "jest nieznana", "brak item_id",
                                           "w przyszłości"], strict=True):
        message = result.errors[number - 3]
        assert f"wiersz {number}" in message and part in message
    assert "brak kolumn" in files.parse_amounts("item_id,date\n", "x.csv", set()).errors[0]


def test_append_table_write_and_upload(paths):
    _, path = paths
    files.append_amount(path, "dom", date(2026, 1, 1), Decimal("100.5"), "a")
    result, fresh = files.merge_upload(path, AMOUNTS + "dom,2026-01-01,1,\ndom,2025-01-01,2,\n", "u.csv", {"dom"},
                                       TODAY)
    assert [a.day for a in fresh] == [date(2025, 1, 1)] and "już jest w pliku" in result.errors[0]
    clean, errors = files.check_table(
        [("dom", date(2026, 1, 1), 100.0, " x "), (None, None, 1, ""), ("dom", None, 1, ""),
         ("dom", date(2026, 1, 2), float("nan"), ""), ("dom", date(2026, 1, 1), 1, "")], {"dom"}, TODAY)
    assert clean == [("dom", date(2026, 1, 1), Decimal("100.0"), "x")] and len(errors) == 4
    files.write_amounts(path, [("dom", date(2026, 1, 1), Decimal(3), ""), ("dom", date(2025, 1, 1), Decimal(2), "")])
    assert path.read_text(encoding="utf-8") == AMOUNTS + "dom,2025-01-01,2,\ndom,2026-01-01,3,\n"


# ------------------------------------------------------------------------------- sync, reports, reset


def example(paths):
    path, values = paths
    files.add_asset(path, "Dom", "house", currency="EUR", share=Decimal(50), since=date(2010, 3, 1))
    files.add_asset(path, "Auto", "car", currency="CHF")  # no amount: needs no rates
    files.add_debt(path, "Kredyt", currency="USD", asset_id="dom")
    write(values, AMOUNTS + "dom,2024-01-01,100,a\nkredyt,2025-01-01,40,\nnope,2025-01-01,1,\n")


def test_sync_projects_items_amounts_and_issues(settings, paths):
    example(paths)
    result = sync(settings)
    assert result.rebuilt and len(result.errors) == 1
    assert sync(settings).rebuilt is False
    items = reports.wealth_items(settings.db_path).set_index("id")
    assert list(items.index) == ["auto", "dom", "kredyt"]
    assert items.loc["dom", "share"] == 0.5 and items.loc["dom", "since"] == pd.Timestamp("2010-03-01")
    assert items.loc["kredyt", "linked_id"] == "dom" and pd.isna(items.loc["kredyt", "kind"])
    assert pd.api.types.is_datetime64_any_dtype(items["until"])
    amounts = reports.wealth_amounts(settings.db_path)
    assert list(amounts.columns) == ["row_no", "item_id", "name", "side", "currency", "date", "amount", "note"]
    assert list(amounts["item_id"]) == ["dom", "kredyt"] and list(amounts["row_no"]) == [1, 2]
    issues = reports.wealth_issues(settings.db_path)
    assert len(issues) == 1 and "nope" in issues["message"][0]
    assert dict(query(settings, "SELECT path, kind FROM source_files WHERE path NOT LIKE 'resources/%'")) == {
        "config/assets.yaml": "config", "manual/asset_values.csv": "manual_assets"}
    assert sync(settings, force=True).rebuilt  # deleting linked rows is allowed by the foreign keys


def test_changes_of_either_file_rebuild(settings, paths):
    path, values = paths
    files.add_asset(path, "Dom", "house")
    assert sync(settings).rebuilt and not sync(settings).rebuilt  # only assets.yaml
    files.append_amount(values, "dom", date(2025, 1, 1), Decimal(1))
    assert sync(settings).rebuilt and not sync(settings).rebuilt
    write(path, "assets: [")
    broken = sync(settings)
    assert broken.rebuilt and len(broken.errors) == 2 and not sync(settings).rebuilt
    assert len(reports.wealth_issues(settings.db_path)) == 2
    path.unlink()  # only the values file
    assert sync(settings).rebuilt and not sync(settings).rebuilt
    assert reports.wealth_amounts(settings.db_path).empty


def test_reset(settings, paths):
    example(paths)
    sync(settings)
    path, values = paths
    assert files_for(settings, ResetChoice(manual=True, accounts=False)) == [values]
    assert path in files_for(settings, ResetChoice(manual=False, accounts=True))
    reset_data(settings, ResetChoice())
    assert not path.exists() and not values.exists()
    assert query(settings, "SELECT COUNT(*) FROM wealth_items") == [(0,)]


def test_currencies_from_the_first_day_an_item_is_valued(settings, paths):
    example(paths)
    sync(settings)
    with closing(connect(settings.db_path)) as conn:
        # The linked debt runs from the flat's first day; the car has no amount; the portfolio does not start.
        assert needed_currencies(conn, {}) == {"EUR": date(2010, 3, 1), "USD": date(2010, 3, 1)}
        assert portfolio_start(conn, {}) is None
    files.update_item(paths[0], "kredyt", asset_id=None)
    files.update_item(paths[0], "dom", since=date(2025, 1, 1))  # later than the first amount
    sync(settings)
    with closing(connect(settings.db_path)) as conn:
        assert needed_currencies(conn, {}) == {"EUR": date(2024, 1, 1), "USD": date(2025, 1, 1)}


def test_importy_page_shows_the_third_dataset(settings, paths, monkeypatch):
    example(paths)
    sync(settings)
    monkeypatch.setenv(DATA_DIR_ENV, str(settings.data_dir))
    at = AppTest.from_file(str(APP_DIR / "views" / "imports.py"), default_timeout=60).run()
    assert not at.exception
    assert "Majątek" in [tab.label for tab in at.tabs]


# ------------------------------------------------------------------------------------------ automatic valuation (D-145)


def add_auto(path, **changes):
    fields = {"name": "Mieszkanie", "kind": "flat", "since": date(2020, 1, 2), "method": "auto", "county": "1061",
              "area": Decimal("52.5"), **changes}
    return files.add_asset(path, **fields)


def test_an_automatic_flat_round_trips_and_is_synced(settings, paths):
    path, _ = paths
    flat = add_auto(path, place=sorted(communes("1061"))[0])
    other = files.add_asset(path, "Auto", "car")
    assert files.load_items(path).assets == [flat, other]
    text = path.read_text(encoding="utf-8").split("assets:\n", 1)[1]
    assert "county: '1061'" in text and "area: 52.5\n" in text
    assert text.count("method:") == 1 and text.count("county:") == 1  # entries by hand stay as they were
    assert sync(settings).errors == []
    assert query(settings, "SELECT id, method, county, place, area FROM wealth_items ORDER BY rowid") == [
        ("mieszkanie", "auto", "1061", flat.place, 52.5), ("auto", "manual", None, None, None)]


@pytest.mark.parametrize(("changes", "message"), [
    ({"kind": "pension"}, "nie da się wycenić automatycznie"),
    ({"currency": "EUR"}, "tylko w PLN"),
    ({"since": None}, "mam od"),
    ({"county": None}, "wybierz miasto lub powiat"),
    ({"county": "9999"}, "nie ma powiatu"),
    ({"area": None}, "wpisz metraż"),
    ({"area": Decimal("9.9")}, "od 10 do 400"),
    ({"area": Decimal(401)}, "od 10 do 400"),
    ({"place": "126104_9"}, "nie należy"),
    ({"place": "1061"}, "nie należy"),
])
def test_what_an_automatic_flat_needs(paths, changes, message):
    path, _ = paths
    with pytest.raises(ValueError, match=message):
        add_auto(path, **changes)
    assert not path.exists()


def test_switching_between_the_two_ways(paths):
    path, _ = paths
    files.add_asset(path, "Mieszkanie", "flat", since=date(2020, 1, 2))
    changed = files.update_item(path, "mieszkanie", method="auto", county="1061", area=Decimal(40), place="")
    assert (changed.method, changed.county, changed.area, changed.place) == ("auto", "1061", Decimal(40), None)
    with pytest.raises(ValueError, match="mam od"):
        files.update_item(path, "mieszkanie", since=None)
    back = files.update_item(path, "mieszkanie", method="manual", county=None, area=None)
    assert back.method == "manual"
    assert "county:" not in path.read_text(encoding="utf-8").split("assets:\n", 1)[1]


def test_an_unquoted_county_written_by_hand(paths):
    path, _ = paths
    entry = "- {{id: {0}, name: {0}, kind: flat, method: auto, county: {1}, area: 50, since: 2020-01-01}}\n"
    write(path, "assets:\n" + entry.format("a", "1061") + entry.format("b", "0201"))
    loaded = files.load_items(path)
    assert [a.county for a in loaded.assets] == ["1061"]
    assert len(loaded.errors) == 1 and "county" in loaded.errors[0]


AUTO = {
    "garage": {"county": "1061"},
    "premises": {"county": "1061", "area": Decimal(80)},
    "house": {"county": "1061"},
    "plot": {"county": "1061"},
    "farmland": {"county": "1061", "area": Decimal(12500), "soil": "medium"},
    "gold": {"grams": Decimal("62.2")},
    "car": {"make": "Marka", "model": "206", "year": 2019},
}


def add_kind(path, kind, **changes):
    fields = {"name": kind, "kind": kind, "since": date(2020, 1, 2), "method": "auto", **AUTO[kind], **changes}
    return files.add_asset(path, **fields)


def test_every_automatic_kind_round_trips_and_is_synced(settings, paths):
    path, _ = paths
    added = [add_kind(path, kind) for kind in AUTO]
    assert files.load_items(path).assets == added and files.load_items(path).errors == []
    assert sync(settings).errors == []
    rows = query(settings, "SELECT kind, county, area, soil, grams, make, model, year, yearly_loss FROM wealth_items "
                           "ORDER BY rowid")
    assert rows == [
        ("garage", "1061", None, None, None, None, None, None, None),
        ("premises", "1061", 80.0, None, None, None, None, None, None),
        ("house", "1061", None, None, None, None, None, None, None),
        ("plot", "1061", None, None, None, None, None, None, None),
        ("farmland", "1061", 12500.0, "medium", None, None, None, None, None),
        ("gold", None, None, None, 62.2, None, None, None, None),
        ("car", None, None, None, None, "Marka", "206", 2019, 0.12),  # the default loss, as a fraction
    ]


def test_the_loss_of_a_car_is_in_percent_in_the_file(settings, paths):
    path, _ = paths
    add_kind(path, "car", yearly_loss=Decimal("15.5"))
    assert "yearly_loss: 15.5\n" in path.read_text(encoding="utf-8")
    sync(settings)
    assert query(settings, "SELECT yearly_loss FROM wealth_items") == [(0.155,)]


def test_a_car_written_by_hand_with_a_numbered_model(paths):
    path, _ = paths
    write(path, "assets:\n- {id: a, name: A, kind: car, method: auto, make: Marka, model: 206, year: 2019, "
                "since: 2020-01-01}\n")
    loaded = files.load_items(path)
    assert loaded.errors == [] and loaded.assets[0].model == "206" and loaded.assets[0].yearly_loss is None


@pytest.mark.parametrize(("kind", "changes", "message"), [
    ("garage", {"county": None}, "wybierz miasto"),
    ("premises", {"area": None}, "wpisz metraż"),
    ("premises", {"area": Decimal(5001)}, "od 5 do 5000"),
    ("house", {"since": None}, "mam od"),
    ("farmland", {"area": None}, "wpisz powierzchnię"),
    ("farmland", {"area": Decimal(99)}, "od 0.01 do 1000 ha"),
    ("farmland", {"soil": "sand"}, "soil"),
    ("gold", {"grams": None}, "w gramach"),
    ("gold", {"grams": Decimal(0)}, "większa od 0"),
    ("gold", {"currency": "EUR"}, "tylko w PLN"),
    ("car", {"model": " "}, "markę i model"),
    ("car", {"year": None}, "rok produkcji"),
    ("car", {"year": 1800}, "rok produkcji"),
    ("car", {"yearly_loss": Decimal(100)}, "od 0 do 99"),
])
def test_what_each_kind_needs(paths, kind, changes, message):
    path, _ = paths
    with pytest.raises(ValueError, match=message):
        add_kind(path, kind, **changes)
    assert not path.exists()


# ------------------------------------------------------------------------ what belongs to a flat (D-170)


def test_the_extras_of_a_flat_round_trip_and_are_synced(settings, paths):
    path, _ = paths
    by_hand = files.add_asset(path, "Kawalerka", "flat", currency="EUR", parking=Decimal("9000.50"),
                              storage=Decimal(2000), storage_area=Decimal("3.5"))
    auto = add_auto(path, parking_places=2, storage=Decimal(12000))
    plain = files.add_asset(path, "Trzecie", "flat")
    assert files.load_items(path).assets == [by_hand, auto, plain] and files.load_items(path).errors == []
    assert [a.has_extras for a in (by_hand, auto, plain)] == [True, True, False]
    text = path.read_text(encoding="utf-8").split("assets:\n- ", 1)[1]
    assert "parking: 9000.5\n" in text and "parking_places: 2\n" in text and text.count("storage:") == 2
    assert text.count("storage_area: 3.5\n") == 1 and text.count("storage_area") == 1
    assert sync(settings).errors == []
    assert query(settings, "SELECT parking_places, parking, storage FROM wealth_items ORDER BY rowid") == [
        (None, 9000.5, 2000.0), (2, None, 12000.0), (None, None, None)]


def test_no_extras_are_written_as_0(paths):
    path, _ = paths
    flat = add_auto(path, parking_places=0, parking=Decimal(0), storage=Decimal(0), storage_area=Decimal(0))
    assert not flat.has_extras and "storage" not in path.read_text(encoding="utf-8").split("assets:\n- ", 1)[1]


@pytest.mark.parametrize(("changes", "message"), [
    ({"parking": Decimal(-1)}, "większa od zera"),
    ({"storage": Decimal(-1)}, "większa od zera"),
    ({"storage": Decimal(10) ** 12}, "mniejsza niż bilion"),
    ({"storage": Decimal("NaN")}, "storage"),
    ({"storage": Decimal(1), "storage_area": Decimal(-1)}, "metraż komórki musi być większy od zera"),
    ({"storage": Decimal(1), "storage_area": Decimal(101)}, "nie większy niż 100"),
    ({"storage_area": Decimal(4)}, "wpisz też wartość komórki"),
    ({"parking_places": 11}, "od 1 do 10"),
    ({"parking_places": -1}, "od 1 do 10"),
    ({"parking_places": 1, "parking": Decimal(1)}, "nie obie naraz"),
    ({"parking_places": 1, "method": "manual"}, "wpisz też wartość"),
])
def test_what_cannot_be_right_about_the_extras(paths, changes, message):
    path, _ = paths
    with pytest.raises(ValueError, match=message):
        add_auto(path, **changes)
    assert not path.exists()


def test_only_a_flat_has_extras(paths):
    path, _ = paths
    for extra in ({"parking": Decimal(1)}, {"storage": Decimal(1)}, {"storage_area": Decimal(1)}):
        with pytest.raises(ValueError, match="tylko do mieszkania"):
            files.add_asset(path, "Dom", "house", **extra)


def test_amounts_go_under_their_own_columns(tmp_path):
    """A file edited by hand may have its columns in any order, and more of them."""
    path = tmp_path / "asset_values.csv"
    path.write_text("date;skąd;item_id;amount\n2025-01-01;akt;dom;500000\n", encoding="utf-8")
    files.append_amount(path, "dom", date(2026, 1, 2), Decimal("520000"))
    assert path.read_text(encoding="utf-8").splitlines()[-1] == "2026-01-02;;dom;520000"
    read = files.read_amounts(path, {"dom"})
    assert not read.errors and [a.amount for a in read.amounts] == [500000, 520000]


def test_an_amount_after_the_sale_is_reported(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    path, values = files.assets_file(settings.config_dir), files.values_file(settings.manual_dir)
    path.parent.mkdir(parents=True)
    car = files.add_asset(path, "Auto", "car")
    debt = files.add_debt(path, "Kredyt")
    sold = date(2024, 5, 1)
    for item, day, amount in ((car, sold, 40_000), (car, date(2024, 6, 1), 40_000), (car, date(2024, 7, 1), 0),
                              (debt, date(2024, 6, 1), 1_000)):
        files.append_amount(values, item.id, day, Decimal(amount))
    sync(settings)
    assert reports.wealth_issues(settings.db_path).empty
    car = files.update_item(path, car.id, until=sold)
    sync(settings)
    # On the day of the sale it is the price, and 0 after it only says that nothing is left.
    assert reports.wealth_issues(settings.db_path)["message"].tolist() == [
        "Auto, 01.06.2024: kwota po dniu sprzedaży (01.05.2024) nie liczy się; cenę sprzedaży wpisz z datą sprzedaży."]
    assert files.late_problem(car, sold) is None and files.late_problem(debt, date(2030, 1, 1)) is None


def test_what_stops_adding_amounts(tmp_path):
    path = tmp_path / "asset_values.csv"
    assert files.values_problem(path) is None
    path.write_text("item_id,date,amount\n", encoding="utf-8")
    assert files.values_problem(path) is None
    path.write_text("item_id,date\n", encoding="utf-8")
    assert "brak kolumn ['amount']" in files.values_problem(path)
    path.write_bytes("item_id,date,amount,note\ndom,2026-01-01,1,działka\n".encode("cp1250"))
    assert "UTF-8" in files.values_problem(path)
