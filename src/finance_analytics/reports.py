"""Read-only queries over the projection tables, returned as DataFrames for the UI."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Sequence
from contextlib import closing
from datetime import date
from pathlib import Path

import pandas as pd

from finance_analytics.market import property as property_market
from finance_analytics.market.nbp import GOLD_FIRST_DAY, GOLD_KEY, GOLD_SOURCE
from finance_analytics.sources.places import counties, sort_key


def open_readonly(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)


def _query(db_path: Path, sql: str, params: tuple = ()) -> pd.DataFrame:
    with closing(open_readonly(db_path)) as conn:
        return pd.read_sql_query(sql, conn, params=params)


def accounts_overview(db_path: Path) -> pd.DataFrame:
    """One row per account: files, date range, operations, positions, cash balance."""
    return _query(
        db_path,
        """
        SELECT a.id, a.alias, a.currency, a.tax_wrapper, a.external_no,
               (SELECT COUNT(*) FROM source_files f WHERE f.account_id = a.id) AS files,
               (SELECT MIN(date_from) FROM source_files f WHERE f.account_id = a.id) AS date_from,
               (SELECT MAX(date_to) FROM source_files f WHERE f.account_id = a.id) AS date_to,
               (SELECT COUNT(*) FROM cash_ledger c WHERE c.account_id = a.id) AS operations,
               (SELECT COUNT(*) FROM positions p WHERE p.account_id = a.id AND p.close_time IS NULL) AS open_positions,
               (SELECT COUNT(*) FROM positions p WHERE p.account_id = a.id AND p.close_time IS NOT NULL)
                   AS closed_positions,
               (SELECT ROUND(COALESCE(SUM(amount), 0), 2) FROM cash_ledger c WHERE c.account_id = a.id) AS cash
        FROM accounts a
        ORDER BY a.alias
        """,
    )


def cash_ledger(db_path: Path, account_id: str) -> pd.DataFrame:
    df = _query(
        db_path,
        """
        SELECT c.ts, c.type, c.broker_type, i.xtb_symbol AS symbol, i.name, c.amount, c.comment, c.source_ref
        FROM cash_ledger c LEFT JOIN instruments i ON i.id = c.instrument_id
        WHERE c.account_id = ? ORDER BY c.ts DESC
        """,
        (account_id,),
    )
    df["ts"] = pd.to_datetime(df["ts"], format="ISO8601")
    return df


def positions(db_path: Path, account_id: str, *, open_only: bool) -> pd.DataFrame:
    condition = "p.close_time IS NULL" if open_only else "p.close_time IS NOT NULL"
    df = _query(
        db_path,
        f"""
        SELECT i.xtb_symbol AS symbol, i.name, i.asset_class, p.position_id, p.volume, p.open_time, p.open_price,
               p.close_time, p.close_price, p.purchase_value, p.sale_value
        FROM positions p JOIN instruments i ON i.id = p.instrument_id
        WHERE p.account_id = ? AND {condition}
        ORDER BY p.open_time DESC
        """,
        (account_id,),
    )
    for column in ("open_time", "close_time"):
        df[column] = pd.to_datetime(df[column], format="ISO8601")
    return df


def holdings(db_path: Path) -> pd.DataFrame:
    """Open volume per account and instrument (no prices yet)."""
    return _query(
        db_path,
        """
        SELECT a.alias AS account, i.xtb_symbol AS symbol, i.name, i.asset_class,
               ROUND(SUM(p.volume), 4) AS volume, COUNT(*) AS lots, ROUND(SUM(p.purchase_value), 2) AS cost,
               a.currency
        FROM positions p JOIN instruments i ON i.id = p.instrument_id JOIN accounts a ON a.id = p.account_id
        WHERE p.close_time IS NULL
        GROUP BY a.alias, i.xtb_symbol ORDER BY a.alias, i.xtb_symbol
        """,
    )


def filter_options(db_path: Path) -> pd.DataFrame:
    """What the portfolio filter offers (D-085): every instrument ever held and every bond series bought, with its
    asset class (symbol, name, asset_class); plus cash when there is any account with cash."""
    frame = _query(
        db_path,
        """
        SELECT DISTINCT i.xtb_symbol AS symbol, i.name, i.asset_class
        FROM positions p JOIN instruments i ON i.id = p.instrument_id
        UNION
        SELECT DISTINCT series, series, 'bond' FROM bond_lots
        UNION
        SELECT 'Gotówka', 'Gotówka', 'cash' WHERE EXISTS (SELECT 1 FROM cash_ledger)
            OR EXISTS (SELECT 1 FROM cash_snapshots)
        ORDER BY 1
        """,
    )
    return frame


def holds_us_listed(db_path: Path) -> bool:
    """Whether an open position is in a US-listed instrument (XTB symbol 'NVDA.US'), for the market clock."""
    with closing(open_readonly(db_path)) as conn:
        try:
            row = conn.execute(
                "SELECT 1 FROM positions p JOIN instruments i ON i.id = p.instrument_id "
                "WHERE p.close_time IS NULL AND i.xtb_symbol LIKE '%.US' LIMIT 1"
            ).fetchone()
        except sqlite3.OperationalError:  # tables not there yet
            return False
    return row is not None


def european_etfs(db_path: Path) -> pd.DataFrame:
    """Every instrument with a US twin, and every other ETF listed outside the US, ever held (D-113): symbol, name,
    ticker, currency (NULL before the first prices), twin (NULL without one), held (still open)."""
    return _query(
        db_path,
        """
        SELECT i.xtb_symbol AS symbol, i.name, i.yahoo_ticker AS ticker, t.currency, i.twin,
               MAX(p.close_time IS NULL) AS held
        FROM positions p JOIN instruments i ON i.id = p.instrument_id
        LEFT JOIN ticker_info t ON t.ticker = i.yahoo_ticker
        WHERE i.twin IS NOT NULL OR (i.category = 'ETF' AND i.xtb_symbol NOT LIKE '%.US')
        GROUP BY i.id ORDER BY i.xtb_symbol
        """,
    )


def saved_closes(db_path: Path, tickers: Sequence[str], since: date) -> pd.DataFrame:
    """The saved daily closes of `tickers` from `since` on: ticker, date, close, oldest first."""
    marks = ", ".join("?" * len(tickers))
    frame = _query(db_path, f"SELECT ticker, date, close FROM prices WHERE ticker IN ({marks}) AND date >= ? "
                            "ORDER BY date", (*tickers, since.isoformat()))
    frame["date"] = pd.to_datetime(frame["date"])
    return frame


def price_coverage(db_path: Path) -> pd.DataFrame:
    """Per instrument: Yahoo ticker, currency, cached range and the last download error."""
    return _query(
        db_path,
        """
        SELECT i.xtb_symbol AS symbol, i.yahoo_ticker AS ticker, i.name, t.currency, t.exchange,
               (SELECT MIN(date) FROM prices p WHERE p.ticker = i.yahoo_ticker) AS first,
               (SELECT MAX(date) FROM prices p WHERE p.ticker = i.yahoo_ticker) AS last,
               (SELECT COUNT(*) FROM prices p WHERE p.ticker = i.yahoo_ticker) AS days,
               (SELECT COUNT(*) FROM corporate_actions a WHERE a.ticker = i.yahoo_ticker AND a.kind = 'SPLIT')
                   AS splits,
               f.last_error AS error
        FROM instruments i
        LEFT JOIN ticker_info t ON t.ticker = i.yahoo_ticker
        LEFT JOIN fetch_log f ON f.source = 'yahoo' AND f.key = i.yahoo_ticker
        ORDER BY i.xtb_symbol
        """,
    )


def fx_coverage(db_path: Path) -> pd.DataFrame:
    return _query(
        db_path,
        """
        SELECT r.currency, MIN(r.date) AS first, MAX(r.date) AS last, COUNT(*) AS days,
               (SELECT mid FROM fx_rates x WHERE x.currency = r.currency ORDER BY date DESC LIMIT 1) AS latest,
               f.last_error AS error
        FROM fx_rates r LEFT JOIN fetch_log f ON f.source = 'nbp' AND f.key = r.currency
        GROUP BY r.currency ORDER BY r.currency
        """,
    )


def cpi_monthly(db_path: Path) -> pd.DataFrame:
    """Published CPI by month (index points): columns `month` (first day, Timestamp), `mom`, `yoy`.

    Empty when the table does not exist yet (database not migrated) or nothing was fetched.
    """
    try:
        df = _query(db_path, "SELECT year, month, mom, yoy FROM cpi_monthly WHERE mom IS NOT NULL ORDER BY year, month")
    except (sqlite3.OperationalError, pd.errors.DatabaseError):
        df = pd.DataFrame(columns=["year", "month", "mom", "yoy"])
    months = pd.to_datetime(dict(year=df["year"], month=df["month"], day=1))
    return pd.DataFrame({"month": months, "mom": df["mom"], "yoy": df["yoy"]})


def price_series(db_path: Path, ticker: str) -> pd.Series:
    df = _query(db_path, "SELECT date, close FROM prices WHERE ticker = ? ORDER BY date", (ticker,))
    return pd.Series(df["close"].to_numpy(), index=pd.to_datetime(df["date"]), name=ticker)


def unconfirmed_days(db_path: Path, ticker: str) -> pd.DatetimeIndex:
    """The days whose saved close of `ticker` is not Yahoo's final one (D-130)."""
    return pd.DatetimeIndex(_query(db_path, "SELECT date FROM unconfirmed_closes WHERE ticker = ?", (ticker,))["date"])


def fx_series(db_path: Path, currency: str) -> pd.Series:
    df = _query(db_path, "SELECT date, mid FROM fx_rates WHERE currency = ? ORDER BY date", (currency,))
    return pd.Series(df["mid"].to_numpy(), index=pd.to_datetime(df["date"]), name=currency)


def issues(db_path: Path) -> pd.DataFrame:
    return _query(db_path, "SELECT severity, account_id, message FROM import_issues ORDER BY severity, id")


def source_files(db_path: Path) -> pd.DataFrame:
    return _query(
        db_path,
        "SELECT path, account_id, date_from, date_to, rows_json, imported_at FROM source_files "
        "WHERE kind = 'xtb' ORDER BY account_id, date_to",
    )


# ------------------------------------------------------------------------------- bonds (D-026)


def bond_lots(db_path: Path) -> pd.DataFrame:
    """Every bond purchase from bonds.csv with its account and series type."""
    df = _query(
        db_path,
        """
        SELECT l.row_no, l.account_id, a.alias AS account, a.tax_wrapper, l.series, s.type, l.purchase_date,
               l.quantity, l.note
        FROM bond_lots l JOIN accounts a ON a.id = l.account_id LEFT JOIN bond_series s ON s.series = l.series
        ORDER BY l.purchase_date, l.series
        """,
    )
    df["purchase_date"] = pd.to_datetime(df["purchase_date"])
    return df


def bond_accounts(db_path: Path) -> pd.DataFrame:
    return _query(db_path, "SELECT id, alias, tax_wrapper FROM accounts WHERE kind = 'bonds' ORDER BY alias")


def bond_series(db_path: Path) -> pd.DataFrame:
    """Known series with their parameters, newest first."""
    return _query(
        db_path,
        "SELECT series, type, first_rate, margin, early_fee, origin FROM bond_series "
        "ORDER BY substr(series, 6, 2) || substr(series, 4, 2) DESC, series",
    )


def bond_issues(db_path: Path) -> pd.DataFrame:
    """Problems found in bonds.csv and bond_series.yaml."""
    return _query(
        db_path,
        """
        SELECT i.severity, i.message FROM import_issues i JOIN source_files f ON f.id = i.source_file_id
        WHERE f.kind = 'manual_bonds' OR f.path LIKE '%bond_series.yaml'
        ORDER BY i.id
        """,
    )


# -------------------------------------------------------------------------- cash at banks (D-027)


def account_kinds(db_path: Path) -> dict[str, str]:
    """Account id -> kind, for validating uploaded CSV files."""
    df = _query(db_path, "SELECT id, kind FROM accounts")
    return dict(zip(df["id"], df["kind"], strict=True))


def model_classes(db_path: Path) -> pd.DataFrame:
    """Every XTB instrument with its class of the model portfolios (D-116): symbol, name, model_class (None: none)."""
    return _query(db_path, "SELECT xtb_symbol AS symbol, name, model_class FROM instruments ORDER BY xtb_symbol")


def bank_accounts(db_path: Path) -> pd.DataFrame:
    return _query(db_path, "SELECT id, alias, institution, currency FROM accounts WHERE kind = 'bank' ORDER BY alias")


def cash_snapshots(db_path: Path) -> pd.DataFrame:
    """Every saved balance with its account, oldest first."""
    df = _query(
        db_path,
        """
        SELECT s.row_no, s.account_id, a.alias AS account, a.currency, s.date, s.balance, s.note
        FROM cash_snapshots s JOIN accounts a ON a.id = s.account_id
        ORDER BY s.date, a.alias
        """,
    )
    df["date"] = pd.to_datetime(df["date"])
    return df


def cash_issues(db_path: Path) -> pd.DataFrame:
    """Problems found in cash_balances.csv."""
    return _query(
        db_path,
        """
        SELECT i.severity, i.message FROM import_issues i JOIN source_files f ON f.id = i.source_file_id
        WHERE f.kind = 'manual_cash' ORDER BY i.id
        """,
    )


# ------------------------------------------------------------------------------ net worth (D-144)


def wealth_items(db_path: Path) -> pd.DataFrame:
    """Every asset and debt of "Majątek", assets first; share as a fraction, linked_id: a debt's asset."""
    df = _query(
        db_path,
        "SELECT id, side, name, kind, currency, share, since, until, linked_id, note FROM wealth_items "
        "ORDER BY side, name",
    )
    for column in ("since", "until"):
        df[column] = pd.to_datetime(df[column])
    return df


def wealth_amounts(db_path: Path) -> pd.DataFrame:
    """Every saved value of an asset and balance of a debt, for the whole item, oldest first."""
    df = _query(
        db_path,
        """
        SELECT a.row_no, a.item_id, w.name, w.side, w.currency, a.date, a.amount, a.note
        FROM wealth_amounts a JOIN wealth_items w ON w.id = a.item_id
        ORDER BY a.date, w.name
        """,
    )
    df["date"] = pd.to_datetime(df["date"])
    return df


def wealth_issues(db_path: Path) -> pd.DataFrame:
    """Problems found in assets.yaml and asset_values.csv."""
    return _query(
        db_path,
        """
        SELECT i.severity, i.message FROM import_issues i JOIN source_files f ON f.id = i.source_file_id
        WHERE f.kind = 'manual_assets' OR (f.kind = 'config' AND f.path = 'config/assets.yaml') ORDER BY i.id
        """,
    )


def _by_polish_name(df: pd.DataFrame, code: str) -> pd.DataFrame:
    """Sorted by name as a Polish reader expects ("Łęg" before "Zalesie"), then by code."""
    order = sorted(range(len(df)), key=lambda i: (sort_key(df["name"].iat[i]), df[code].iat[i]))
    return df.iloc[order].reset_index(drop=True)


def property_areas(db_path: Path, county: str) -> pd.DataFrame:
    """Cadastral areas the form can offer (D-145): at least 15 flats in the last 12 months of the county's data, and a
    name; columns code, name, flats, by name. Empty before the download. A "name" of digits only (Zakopane) is left
    out: nobody knows their district by its number."""
    try:
        df = _query(
            db_path,
            """
            SELECT s.place AS code, p.name, COUNT(*) AS flats
            FROM property_sales s JOIN property_places p ON p.code = s.place
            WHERE s.county = ? AND s.kind = 'flat' AND p.name GLOB '*[^0-9]*' AND s.date > (
                SELECT date(MAX(date), '-12 months') FROM property_sales WHERE county = ? AND kind = 'flat')
            GROUP BY s.place, p.name HAVING COUNT(*) >= 15
            """,
            (county, county),
        )
    except (sqlite3.OperationalError, pd.errors.DatabaseError):
        return pd.DataFrame(columns=["code", "name", "flats"])
    return _by_polish_name(df, "code")


def county_areas_ready(db_path: Path, county: str, *, today: date | None = None) -> bool:
    """Whether `property_areas` already has all it can have for a county, so `market.update.update_county_areas` would
    bring nothing new: its sales were read in the last 30 days, or the county has city districts instead."""
    try:
        with closing(open_readonly(db_path)) as conn:
            return property_market.county_areas_ready(conn, county, today or date.today())
    except sqlite3.OperationalError:
        return False


def property_coverage(db_path: Path) -> pd.DataFrame:
    """Sales of the register by county and kind: county, name, kind, first and last day, how many, the last error."""
    columns = ["county", "kind", "first", "last", "sales", "error"]
    try:
        df = _query(
            db_path,
            """
            WITH stored AS (
                SELECT county, kind, MIN(date) AS first, MAX(date) AS last, COUNT(*) AS sales
                FROM property_sales GROUP BY county, kind),
            asked AS (
                SELECT substr(key, 1, 4) AS county, substr(key, 6) AS kind, last_error AS error
                FROM fetch_log WHERE source = 'rcn')
            SELECT c.county, c.kind, s.first, s.last, COALESCE(s.sales, 0) AS sales, a.error
            FROM (SELECT county, kind FROM stored UNION SELECT county, kind FROM asked WHERE error IS NOT NULL) c
            LEFT JOIN stored s ON s.county = c.county AND s.kind = c.kind
            LEFT JOIN asked a ON a.county = c.county AND a.kind = c.kind
            """,
        )
    except (sqlite3.OperationalError, pd.errors.DatabaseError):
        df = pd.DataFrame(columns=columns)
    known = counties()
    df.insert(1, "name", [known[c].name if c in known else c for c in df["county"]])
    return _by_polish_name(df, "kind")


def wealth_without_prices(db_path: Path, lacking: Collection[str] = ()) -> set[str]:
    """Ids of the automatically valued items of "Majątek" whose prices were not downloaded yet; of gold, not as far back
    as it is held. A download that failed leaves only its error behind, so it does not count. One whose county was
    read but has no such sales is not among them: another download would bring nothing.

    `lacking`: items the prices so far do not value, or not for all the time. The form of a flat downloads only the
    register, so for these the medians of GUS and the index of Eurostat count as well (D-165)."""
    items = _query(db_path, "SELECT id, kind, county, since, parking_places FROM wealth_items "
                            "WHERE side = 'asset' AND method = 'auto'")
    read = {(r.source, r.key): r.date_from for r in
            _query(db_path, "SELECT source, key, date_from FROM fetch_log WHERE date_from <= date_to").itertuples()}
    first_gold = GOLD_FIRST_DAY.isoformat()

    def needed(kind: str, county: str | None, published: bool) -> list[tuple[str, str]]:
        if kind == "car":
            return [("eurostat", "used_cars")]
        if kind == "farmland":
            return [("rcn", f"{county}:{kind}"), ("gus_bdl", f"farmland:{(county or '')[:2]}")]
        flats = [("gus_bdl", county), ("eurostat", "dwellings")] if published and county in counties() else []
        return [("rcn", f"{county}:{kind}"), ("rcn", f"{county}:flat"), *flats]

    def missing(item) -> bool:
        if item.kind == "gold":
            return read.get((GOLD_SOURCE, GOLD_KEY), "9999") > max(item.since or first_gold, first_gold)
        keys = needed(item.kind, item.county, item.id in lacking)
        if item.kind == "flat" and pd.notna(item.parking_places):
            keys.append(("rcn", f"{item.county}:parking"))
        return any(key not in read for key in keys)

    return {item.id for item in items.itertuples(index=False) if missing(item)}


def property_series_coverage(db_path: Path) -> pd.DataFrame:
    """The published prices and indexes "Majątek" moves values with: name, first and last period, the last error."""
    try:
        stored = _query(db_path, "SELECT series, MIN(date) AS first, MAX(date) AS last FROM price_series "
                                 "GROUP BY series")
        asked = _query(db_path, "SELECT source, key, last_error FROM fetch_log WHERE source IN ('gus_bdl', 'eurostat') "
                                "AND last_error IS NOT NULL")
    except (sqlite3.OperationalError, pd.errors.DatabaseError):
        return pd.DataFrame(columns=["name", "first", "last", "error"])
    found: dict[str, dict] = {}

    def row(name: str) -> dict:
        return found.setdefault(name, {"name": name, "first": None, "last": None, "error": None})

    for series, first, last in stored.itertuples(index=False):
        entry = row(_series_name(series))
        entry["first"] = min(first, entry["first"] or first)
        entry["last"] = max(last, entry["last"] or last)
    for source, key, error in asked.itertuples(index=False):
        if source == "eurostat":
            series = f"eurostat:{key}"
        else:
            series = f"gus:{key}:" if key.startswith("farmland:") else f"gus:flat:{key}:"
        row(_series_name(series))["error"] = error
    df = pd.DataFrame(list(found.values()), columns=["name", "first", "last", "error"])
    return _by_polish_name(df, "name")


def _series_name(series: str) -> str:
    """'gus:flat:1261:all' -> "Ceny mieszkań za m²: Kraków (GUS)"."""
    if series == "eurostat:dwellings":
        return "Ceny mieszkań w Polsce (Eurostat)"
    if series == "eurostat:used_cars":
        return "Ceny samochodów używanych w Polsce (Eurostat)"
    _, what, code, *_ = series.split(":")
    if what == "farmland":
        region = next((c.region for c in counties().values() if c.code.startswith(code)), code)
        return f"Ceny gruntów rolnych: woj. {region} (GUS)"
    county = counties().get(code)
    return f"Ceny mieszkań za m²: {county.name if county else code} (GUS)"


def tax_wrappers(db_path: Path) -> dict[str, str | None]:
    """Account id -> IKE, IKZE or None (D-100)."""
    df = _query(db_path, "SELECT id, tax_wrapper FROM accounts")
    return {a: (w if isinstance(w, str) and w else None) for a, w in zip(df["id"], df["tax_wrapper"], strict=True)}


def charges(db_path: Path) -> pd.DataFrame:
    """Taxes and fees withheld by the broker (D-101): withholding tax on dividends, the tax on free-funds interest
    and fees such as the SEC fee, in the account's currency (negative amounts)."""
    df = _query(
        db_path,
        """
        SELECT c.account_id, a.currency, substr(c.ts, 1, 10) AS date, c.type, c.broker_type, c.amount
        FROM cash_ledger c JOIN accounts a ON a.id = c.account_id
        WHERE c.type IN ('WHT', 'INTEREST_TAX', 'FEE')
        """,
    )
    df["date"] = pd.to_datetime(df["date"])
    return df


def dividend_actions(db_path: Path) -> pd.DataFrame:
    """Dividends per share from Yahoo (ticker, date, value in the price currency), for "Gdybym niczego nie
    sprzedawał" (D-101). Empty before the first market update."""
    df = _query(db_path, "SELECT ticker, date, value FROM corporate_actions WHERE kind = 'DIVIDEND'")
    df["date"] = pd.to_datetime(df["date"])
    return df
