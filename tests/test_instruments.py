"""Asset class of XTB instruments: name rule, user overrides, migration 0009 (D-040), crypto and migration 0015
(D-118); the US twin of an ETF: the same for D-113 and migration 0013; the class of the model portfolios: the same for
D-116 and migration 0014."""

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
    model_class,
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
        ("Physical Bitcoin", "ETC", "crypto"),
        ("CoinShares Physical Ethereum", "ETN", "crypto"),
        ("21Shares Solana Staking ETP", "ETF", "crypto"),
        ("Bitcoin Miners UCITS ETF", "ETF", "etf"),  # companies of the trade follow equity markets
        ("Crypto and Blockchain Innovators", "ETF", "etf"),
        ("Coinbase Global", "STOCK", "stock"),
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


@pytest.mark.parametrize("name", [None, "BITC", "CoinShares Physical"])
def test_a_note_on_bitcoin_known_by_its_symbol_whatever_its_name(name):
    for category in ("ETC", "ETN", "ETF", None):
        assert classify("BITC.DE", name, category) == "crypto"
    assert classify("BITC.DE", name, "ETC", {"BITC.DE": InstrumentOverride(asset_class="other")}) == "other"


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
    assert load_overrides(path) == {"ABC.DE": InstrumentOverride(asset_class="crypto")}
    path.write_text("instruments:\n  ABC.DE: {asset_class: real_estate}\n", encoding="utf-8")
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
        ("S&P 500 Banks UCITS ETF", None),  # one industry is not the index (D-132)
        ("MSCI World Real Estate UCITS ETF", None),
        ("MSCI World Defence UCITS ETF", None),
        ("Nasdaq-100 Biotechnology UCITS ETF", None),
        ("S&P 500 Buyback UCITS ETF", None),
        ("HSBC MSCI World UCITS ETF", "URTH"),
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
        assert migrate(conn) == [name for _, name, _ in available_migrations()[12:]]  # 0013, then any later ones
        assert conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0] == 0
    assert sync(settings).rebuilt  # nothing else changed, and the tables are full again
    assert _twins(settings)["SGLN.UK"] == "GLD"


# ------------------------------------------------------------------------- the class of the model portfolios (D-116)


def _model_class(name, category="ETF", symbol="ABCD.UK", overrides=None):
    return model_class(symbol, name, category, classify(symbol, name, category, overrides), overrides)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("S&P 500 UCITS ETF Acc", "equity_us"),
        ("S&P 500 Information Technology Sector UCITS ETF", "equity_us"),  # sectors keep their market
        ("S&P 500 Energy Sector UCITS ETF", "equity_us"),  # 'energy' makes a commodity only of a note
        ("NASDAQ 100 UCITS ETF", "equity_us"),
        ("MSCI USA UCITS ETF", "equity_us"),
        ("Global X S&P 500 Covered Call UCITS ETF", "equity_us"),  # a named index beats a general word
        ("Core MSCI World", "equity_developed"),
        ("MSCI World ex USA UCITS ETF", "equity_developed"),
        ("MSCI World Information Technology UCITS ETF", "equity_developed"),
        ("Core MSCI Europe UCITS ETF", "equity_developed"),
        ("Core EURO STOXX 50 UCITS ETF", "equity_developed"),
        ("Core DAX UCITS ETF", "equity_developed"),
        ("MSCI Japan UCITS ETF", "equity_developed"),
        ("FTSE 100 UCITS ETF", "equity_developed"),
        ("FTSE All-World UCITS ETF", "equity_global"),
        ("MSCI ACWI IMI UCITS ETF", "equity_global"),
        ("Prime All Country World UCITS ETF", "equity_global"),
        ("FTSE Global All Cap UCITS ETF", "equity_global"),
        ("Global Clean Energy UCITS ETF", "equity_global"),
        ("Core MSCI EM IMI", "equity_emerging"),
        ("FTSE Emerging Markets UCITS ETF", "equity_emerging"),
        ("MSCI EM ex China UCITS ETF", "equity_emerging"),
        ("MSCI China A UCITS ETF", "equity_emerging"),
        ("WIG20TR ETF", "equity_pl"),
        ("Beta ETF mWIG40TR", "equity_pl"),
        ("Gold Miners UCITS ETF", None),  # an equity fund that names no market
        ("S&P 500 2x Leveraged Daily Swap", None),
        ("S&P 500 Daily Inverse Swap", None),
        ("Beta ETF Nasdaq-100 2xShort", None),
        ("$ Treasury Bond 20+yr UCITS ETF", "bonds_us_long"),
        ("US Treasuries 20+ Year UCITS ETF", "bonds_us_long"),
        ("$ Treasury Bond 7-10yr UCITS ETF", "bonds_us_mid"),
        ("$ Treasury Bond 0-1yr UCITS ETF", "us_bills"),
        ("US Treasury Bill 0-3 Month UCITS ETF", "us_bills"),
        ("Core U.S. Aggregate Bond UCITS ETF", "bonds_us"),
        ("$ TIPS UCITS ETF", "bonds_us"),
        ("USD Corporate Bond UCITS ETF", "bonds_us"),
        ("$ Short Duration Corp Bond UCITS ETF", "bonds_us"),  # short duration is not a short fund
        ("Core Global Aggregate Bond UCITS ETF USD Hedged (Acc)", "bonds_global"),  # hedged to the dollar: not the US
        ("Core Euro Government Bond UCITS ETF", "bonds_global"),
        ("Euro Government Bond 0-1yr UCITS ETF", "bonds_global"),
        ("Emerging Markets Bond UCITS ETF", "bonds_global"),
        ("EUR Overnight Rate Swap UCITS ETF", "deposit"),
        ("Bloomberg Commodity UCITS ETF", "commodities"),
        (None, None),
    ],
)
def test_a_fund_gets_the_model_class_of_the_market_in_its_name(name, expected):
    assert _model_class(name) == expected


@pytest.mark.parametrize(
    ("name", "category", "expected"),
    [
        ("Physical Gold ETC", "ETC", "gold"),
        ("Xetra-Gold", "ETC", "gold"),
        ("Złoto fizyczne", "ETC", "gold"),
        ("Gold ETF", "ETF", "gold"),
        ("Physical Silver", "ETC", "commodities"),
        ("Physical Platinum", "ETN", "commodities"),
        ("Brent Crude Oil", "ETC", "commodities"),
        ("Natural Gas", "ETN", "commodities"),
        ("Physical Bitcoin", "ETC", "crypto"),
        ("Core Ethereum ETN", "ETN", "crypto"),
        ("Bitcoin 2x Daily Leveraged", "ETN", None),  # follows no market day by day
    ],
)
def test_metals_crypto_and_commodity_notes(name, category, expected):
    assert _model_class(name, category) == expected


@pytest.mark.parametrize(
    ("symbol", "name", "expected"),
    [
        ("NVDA.US", "NVIDIA", "equity_us"),
        ("ABX.US", "Barrick Gold", "equity_us"),  # single stocks are never metals by name
        ("CDR.PL", "CD Projekt", "equity_pl"),
        ("SAP.DE", "SAP", "equity_developed"),
        ("ASML.NL", "ASML Holding", "equity_developed"),
        ("SHEL.UK", "Shell", "equity_developed"),
        ("CEZ.CZ", "CEZ", None),  # an exchange the rules do not know
        ("NOSUFFIX", "No suffix", None),
    ],
)
def test_a_single_stock_gets_the_market_of_its_exchange(symbol, name, expected):
    assert _model_class(name, "STOCK", symbol) == expected


def test_a_fund_known_only_by_its_twin_and_the_users_word():
    assert _model_class("ETFBNDXPL", symbol="ETFBNDXPL.PL") == "equity_us"  # the export's name leaves out the index
    assert _model_class("Some Fund", symbol="ABC.DE", overrides={"ABC.DE": InstrumentOverride(twin="SPY")}) == (
        "equity_us")
    overrides = {"SGLN.UK": InstrumentOverride(model_class="commodities"),
                 "VUAA.UK": InstrumentOverride(model_class="none"),
                 "COIN.DE": InstrumentOverride(model_class="equity_global")}
    assert _model_class("Physical Gold ETC", "ETC", "SGLN.UK", overrides) == "commodities"
    assert _model_class("S&P 500 UCITS ETF Acc", symbol="VUAA.UK", overrides=overrides) is None
    assert _model_class("Physical Bitcoin", "ETC", "COIN.DE", overrides) == "equity_global"


def test_load_overrides_checks_the_model_class(tmp_path):
    path = tmp_path / "instruments.yaml"
    path.write_text("instruments:\n  ABC.DE: {model_class: edo}\n  DEF.UK: {model_class: none}\n", encoding="utf-8")
    assert {s: o.model_class for s, o in load_overrides(path).items()} == {"ABC.DE": "edo", "DEF.UK": "none"}
    path.write_text("instruments:\n  ABC.DE: {model_class: crypto}\n", encoding="utf-8")
    assert load_overrides(path)["ABC.DE"].model_class == "crypto"
    path.write_text("instruments:\n  ABC.DE: {model_class: real_estate}\n", encoding="utf-8")
    with pytest.raises(InstrumentsFileError, match="model_class"):
        load_overrides(path)


def _model_classes(settings) -> dict[str, str | None]:
    with closing(sqlite3.connect(settings.db_path)) as conn:
        return dict(conn.execute("SELECT xtb_symbol, model_class FROM instruments"))


def test_sync_stores_the_model_classes_and_migration_0014_refills_them(tmp_path, export):
    settings = Settings(data_dir=tmp_path / "data")
    import_xtb(export, settings)
    sync(settings)
    classes = _model_classes(settings)
    assert classes["VUAA.UK"] == "equity_us" and classes["NVDA.US"] == "equity_us"
    assert classes["IWDA.UK"] == "equity_developed" and classes["VWRA.UK"] == "equity_global"
    assert classes["EIMI.UK"] == "equity_emerging" and classes["SGLN.UK"] == "gold"

    instruments_file(settings.config_dir).write_text(
        "instruments:\n  IWDA.UK: {model_class: equity_global}\n  NVDA.US: {model_class: none}\n", encoding="utf-8")
    assert sync(settings).rebuilt
    assert _model_classes(settings)["IWDA.UK"] == "equity_global" and _model_classes(settings)["NVDA.US"] is None
    assert _twins(settings)["IWDA.UK"] == "URTH"  # its twin still comes from the rules

    with closing(connect(settings.db_path)) as conn:  # as a database from before D-116
        conn.execute("PRAGMA user_version = 13")
        conn.commit()
        assert migrate(conn) == [name for _, name, _ in available_migrations()[13:]]  # 0014, then any later ones
        assert conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0] == 0
    assert sync(settings).rebuilt
    assert _model_classes(settings)["IWDA.UK"] == "equity_global"


def test_sync_stores_crypto_and_migration_0015_refills_it(tmp_path, export):
    """The mock export has no crypto: the user's word makes its gold note one, which the database must accept."""
    settings = Settings(data_dir=tmp_path / "data")
    import_xtb(export, settings)
    instruments_file(settings.config_dir).parent.mkdir(parents=True, exist_ok=True)
    instruments_file(settings.config_dir).write_text("instruments:\n  SGLN.UK: {asset_class: crypto}\n",
                                                     encoding="utf-8")
    sync(settings)
    assert _classes(settings)["SGLN.UK"] == "crypto" and _model_classes(settings)["SGLN.UK"] == "crypto"

    with closing(connect(settings.db_path)) as conn:  # as a database from before D-118
        conn.execute("PRAGMA user_version = 14")
        conn.commit()
        assert migrate(conn) == [name for _, name, _ in available_migrations()[14:]]
        assert conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0] == 0
    assert sync(settings).rebuilt
    assert _classes(settings)["SGLN.UK"] == "crypto"
