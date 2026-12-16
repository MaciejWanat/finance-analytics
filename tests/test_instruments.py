"""Asset class of XTB instruments: name rule, user overrides, migration 0009 (D-040); the US twin of an ETF: the same
for D-113 and migration 0013."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from finance_analytics.config import Settings
from finance_analytics.db import connect, migrate
from finance_analytics.db.migrate import available_migrations
from finance_analytics.mock.xtb_export import write_mock_export
from finance_analytics.sources.instruments import (
    InstrumentOverride,
    InstrumentsFileError,
    classify,
    instruments_file,
    is_hedged,
    is_precious_metal,
    load_overrides,
    us_twin,
)
from finance_analytics.sources.sync import import_xtb, sync


@pytest.mark.parametrize(
    ("name", "category", "expected"),
    [
        ("Physical Gold ETC", "ETC", "precious_metals"),
        ("Xetra-Gold", "ETC", "precious_metals"),
        ("Physical Silver", "ETC", "precious_metals"),
        ("Physical Platinum", "ETN", "precious_metals"),
        ("Gold Bullion Securities", "ETC", "precious_metals"),
        ("Złoto fizyczne", "ETC", "precious_metals"),
        ("Gold ETF", "ETF", "precious_metals"),  # a fund holding the metal counts as the metal
        ("Gold Miners UCITS ETF", "ETF", "etf"),  # mining companies stay equities
        ("Junior Gold Mining", "ETF", "etf"),
        ("Physical Bitcoin", "ETC", "other"),
        ("Brent Crude Oil", "ETC", "other"),
        ("Goldman Sachs", "STOCK", "stock"),
        ("Goldman Sachs Equity ETF", "ETF", "etf"),  # 'Gold' must be a whole word
        ("Barrick Gold", "STOCK", "stock"),  # single stocks are never metals by name
        ("S&P 500 UCITS ETF Acc", "ETF", "etf"),
        (None, "ETC", "other"),
    ],
)
def test_classify_by_category_and_name(name, category, expected):
    assert classify("X.DE", name, category) == expected


def test_override_wins_over_the_rules():
    overrides = {"COIN.DE": InstrumentOverride(asset_class="precious_metals"),
                 "SGLN.UK": InstrumentOverride(asset_class="other"), "OIL.DE": InstrumentOverride(twin="USO")}
    assert classify("SGLN.UK", "Physical Gold ETC", "ETC", overrides) == "other"
    assert classify("COIN.DE", "Physical Bitcoin", "ETC", overrides) == "precious_metals"
    assert classify("OIL.DE", "Brent Crude Oil", "ETC", overrides) == "other"  # only its twin is given
    assert not is_precious_metal("Physical Gold", "STOCK")


def test_load_overrides(tmp_path):
    path = tmp_path / "instruments.yaml"
    assert load_overrides(path) == {}
    path.write_text("instruments:\n  ABC.DE: {asset_class: precious_metals}\n", encoding="utf-8")
    assert load_overrides(path) == {"ABC.DE": InstrumentOverride(asset_class="precious_metals")}
    path.write_text("instruments:\n  ABC.DE: {twin: GLD}\n  DEF.UK: {twin: none}\n", encoding="utf-8")
    assert {s: o.twin for s, o in load_overrides(path).items()} == {"ABC.DE": "GLD", "DEF.UK": "none"}
    path.write_text("instruments:\n  ABC.DE: {twin: 'GLD; DROP'}\n", encoding="utf-8")
    with pytest.raises(InstrumentsFileError):
        load_overrides(path)
    path.write_text("instruments:\n  ABC.DE: {asset_class: crypto}\n", encoding="utf-8")
    with pytest.raises(InstrumentsFileError):
        load_overrides(path)


@pytest.fixture(scope="module")
def export(tmp_path_factory):
    root = tmp_path_factory.mktemp("export")
    write_mock_export(root)
    return root


def _classes(settings) -> dict[str, str]:
    with closing(sqlite3.connect(settings.db_path)) as conn:
        return dict(conn.execute("SELECT xtb_symbol, asset_class FROM instruments"))


def test_sync_classifies_the_mock_gold_etc_and_applies_overrides(tmp_path, export):
    settings = Settings(data_dir=tmp_path / "data")
    import_xtb(export, settings)
    sync(settings)
    classes = _classes(settings)
    assert classes["SGLN.UK"] == "precious_metals"
    assert classes["VUAA.UK"] == "etf" and classes["NVDA.US"] == "stock"

    path = instruments_file(settings.config_dir)
    path.write_text("instruments:\n  SGLN.UK: {asset_class: other}\n", encoding="utf-8")
    assert sync(settings).rebuilt  # the overrides file is part of the fingerprint
    assert _classes(settings)["SGLN.UK"] == "other"

    path.write_text("instruments: [oops]\n", encoding="utf-8")
    result = sync(settings)
    assert any("instruments.yaml" in e for e in result.errors)
    assert _classes(settings)["SGLN.UK"] == "precious_metals"  # broken file: rules only, import still works


def test_migration_0009_recreates_instruments_and_forces_a_rebuild(tmp_path, export):
    settings = Settings(data_dir=tmp_path / "data")
    import_xtb(export, settings)
    sync(settings)
    # Downgrade the instruments table to its 0008 shape and pretend 0009 never ran.
    with closing(connect(settings.db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0] > 0
        conn.execute("PRAGMA user_version = 8")
        conn.commit()
        assert migrate(conn)[0] == available_migrations()[8][1]  # 0009 first, then any later ones
        assert conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0] == 0
        conn.execute("INSERT INTO instruments (xtb_symbol, asset_class) VALUES ('T.DE', 'precious_metals')")
        conn.execute("DELETE FROM instruments")
        conn.commit()
    assert sync(settings).rebuilt
    assert _classes(settings)["SGLN.UK"] == "precious_metals"


# ------------------------------------------------------------------------------------------ the US twin (D-113)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("S&P 500 UCITS ETF Acc", "VOO"),
        ("Core S&P 500 UCITS ETF USD (Dist)", "VOO"),
        ("S&P 500 EUR Hedged UCITS ETF", "VOO"),  # the hedge only leaves the dollar out
        ("S&P 500 ESG UCITS ETF", "VOO"),
        ("S&P 500 Information Technology Sector UCITS ETF", "XLK"),
        ("S&P 500 Equal Weight UCITS ETF", "RSP"),
        ("S&P 500 Minimum Volatility UCITS ETF", None),
        ("S&P 500 Health Care Sector UCITS ETF", None),
        ("S&P 500 2x Leveraged Daily Swap", None),
        ("S&P 500 Daily Inverse Swap", None),
        ("NASDAQ 100 UCITS ETF", "QQQ"),
        ("Nasdaq-100 UCITS ETF", "QQQ"),
        ("Beta ETF Nasdaq-100 PLN-Hedged", "QQQ"),
        ("Beta ETF Nasdaq-100 2xShort", None),  # both spellings, with and without the space
        ("Beta ETF Nasdaq-100 2x Short", None),
        ("Beta ETF Nasdaq-100 3xLeveraged", None),
        ("MSCI World UCITS ETF", "URTH"),
        ("MSCI World ex USA UCITS ETF", None),
        ("MSCI World Small Cap UCITS ETF", None),
        ("MSCI World Information Technology UCITS ETF", None),
        ("MSCI World Quality Factor UCITS ETF", None),
        ("FTSE All-World UCITS ETF", "VT"),
        ("FTSE All-World High Dividend Yield UCITS ETF", None),
        ("MSCI ACWI UCITS ETF", "ACWI"),
        ("MSCI EM IMI UCITS ETF", "IEMG"),
        ("MSCI EM Asia UCITS ETF", None),
        ("FTSE Emerging Markets UCITS ETF", "VWO"),
        ("MSCI Europe UCITS ETF", None),
        ("WIG20TR ETF", None),
        (None, None),
    ],
)
def test_the_twin_comes_from_the_index_in_the_name(name, expected):
    assert us_twin("ABCD.UK", name, "ETF") == expected


@pytest.mark.parametrize(("symbol", "twin"), [("ETFBNDXPL.PL", "QQQ"), ("ETFBSPXPL.PL", "VOO")])
def test_warsaw_funds_hedged_to_the_zloty_are_known_by_their_symbol(symbol, twin):
    """The export's name may leave out the index or the hedge."""
    assert us_twin(symbol, symbol.removesuffix(".PL"), "ETF") == twin and is_hedged(symbol, None)
    assert us_twin(symbol, None, "ETF", {symbol: InstrumentOverride(twin="none")}) is None  # the user's word wins


@pytest.mark.parametrize(("name", "expected"), [
    ("S&P 500 EUR Hedged UCITS ETF", True), ("S&P 500 UCITS ETF (EUR-H)", True), ("S&P 500 UCITS ETF Acc", False),
    ("MSCI World UCITS ETF EUR (Acc)", False), (None, False)])
def test_a_hedged_fund_is_known_by_its_name(name, expected):
    assert is_hedged("ABCD.DE", name) is expected


def test_only_etfs_listed_outside_the_us_have_a_twin_unless_the_user_names_one():
    assert us_twin("VOO.US", "S&P 500 ETF", "ETF", {"VOO.US": InstrumentOverride(twin="SPY")}) is None
    assert us_twin("ABCD.DE", "S&P 500 Certificates", "STOCK") is None
    assert us_twin("SGLN.UK", "Physical Gold ETC", "ETC") is None
    overrides = {"SGLN.UK": InstrumentOverride(twin="gld"), "VUAA.UK": InstrumentOverride(twin="none"),
                 "IWDA.UK": InstrumentOverride(asset_class="other")}
    assert us_twin("SGLN.UK", "Physical Gold ETC", "ETC", overrides) == "GLD"
    assert us_twin("VUAA.UK", "S&P 500 UCITS ETF", "ETF", overrides) is None
    assert us_twin("IWDA.UK", "MSCI World UCITS ETF", "ETF", overrides) == "URTH"  # only its class is given


def _twins(settings) -> dict[str, str | None]:
    with closing(sqlite3.connect(settings.db_path)) as conn:
        return dict(conn.execute("SELECT xtb_symbol, twin FROM instruments"))


def test_sync_stores_the_twins_and_migration_0013_refills_them(tmp_path, export):
    settings = Settings(data_dir=tmp_path / "data")
    import_xtb(export, settings)
    sync(settings)
    twins = _twins(settings)
    assert twins["VUAA.UK"] == "VOO" and twins["IWDA.UK"] == "URTH"
    assert twins["NVDA.US"] is None and twins["SGLN.UK"] is None

    instruments_file(settings.config_dir).write_text(
        "instruments:\n  SGLN.UK: {twin: GLD}\n  VUAA.UK: {twin: none}\n", encoding="utf-8")
    assert sync(settings).rebuilt
    assert _twins(settings)["SGLN.UK"] == "GLD" and _twins(settings)["VUAA.UK"] is None
    assert _classes(settings)["SGLN.UK"] == "precious_metals"  # its class still comes from the rules

    with closing(connect(settings.db_path)) as conn:  # as a database from before D-113
        conn.execute("PRAGMA user_version = 12")
        conn.commit()
        assert migrate(conn) == [available_migrations()[12][1]]
        assert conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0] == 0
    assert sync(settings).rebuilt  # nothing else changed, and the tables are full again
    assert _twins(settings)["SGLN.UK"] == "GLD"
