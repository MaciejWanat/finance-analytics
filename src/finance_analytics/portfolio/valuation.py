"""Daily holdings and their value in PLN (D-004, D-008, D-009, D-019).

Pipeline, all on a calendar-day index from the first event to `end`:
1. quantity per (account, instrument): +volume on the day a lot opens, -volume on
   the day it closes (a lot closed on day d is not held at the end of d);
2. price per instrument: Yahoo close (split-adjusted), carried forward over days
   without trading;
3. FX: NBP mid rate, the last one published on or before the day (D-008);
4. cash per account: running sum of the cash ledger, in the account currency;
5. treasury bonds (D-026): gross value per (account, series) from `portfolio.bonds`, in PLN;
6. cash at banks (D-027): each balance snapshot holds until the next one; value = balance x NBP rate.

`load_inputs` reads SQLite; `value_portfolio` is a pure function of the inputs. `apply_live` puts live quotes on
the last day of a valuation made without them, so the history is computed once per data version (D-071).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cached_property
from pathlib import Path

import numpy as np
import pandas as pd

from finance_analytics.portfolio import bonds as bond_math

MODEL_VERSION = 12  # bump when Valuation's fields or rules change, so UI caches are not reused
SPLIT_TOLERANCE = 0.25  # how close open price / adjusted close must be to the split ratio
CASH_SYMBOL = "Gotówka"  # the symbol of cash rows, broker and bank alike
INCOME_COLUMNS = ["date", "account_id", "symbol", "amount_pln"]
NO_RATES = "Brak kursów NBP dla"  # start of the warning for a currency without rates (the UI checks for it)


@dataclass
class BondInputs:
    lots: pd.DataFrame  # account_id, series, purchase_date (datetime), quantity
    series: pd.DataFrame  # series, type, first_rate, margin, early_fee, maturity_interest (OTS)
    rates: pd.DataFrame  # series, period, rate: official rates of later interest periods
    cpi: pd.DataFrame  # year, month, yoy (index points, same month a year earlier = 100)
    reference: pd.DataFrame  # date_from, rate: NBP reference rate

    @classmethod
    def empty(cls) -> BondInputs:
        return cls(
            lots=pd.DataFrame(columns=["account_id", "series", "purchase_date", "quantity"]).astype(
                {"purchase_date": "datetime64[ns]"}),
            series=pd.DataFrame(columns=["series", "type", "first_rate", "margin", "early_fee",
                                         "maturity_interest"]),
            rates=pd.DataFrame(columns=["series", "period", "rate"]),
            cpi=pd.DataFrame(columns=["year", "month", "yoy"]),
            reference=pd.DataFrame(columns=["date_from", "rate"]),
        )

    def params(self) -> dict[str, bond_math.SeriesParams]:
        return bond_math.params_from_frame(self.series)

    def market(self) -> bond_math.MarketData:
        return bond_math.market_data(self.rates, self.cpi, self.reference)


@dataclass
class Inputs:
    lots: pd.DataFrame  # account_id, instrument_id, symbol, name, asset_class, ticker, volume, open_date,
    #                     close_date, open_price, close_price, purchase_value
    ledger: pd.DataFrame  # account_id, date, type, amount, symbol (of the instrument, for dividends; may be absent)
    accounts: pd.DataFrame  # account_id, alias, currency, tax_wrapper
    prices: pd.DataFrame  # ticker, date, close
    currencies: dict[str, str]  # ticker -> price currency
    fx: pd.DataFrame  # currency, date, mid
    splits: pd.DataFrame  # ticker, date, ratio
    bonds: BondInputs = field(default_factory=BondInputs.empty)
    cash_snapshots: pd.DataFrame = field(
        default_factory=lambda: pd.DataFrame({"account_id": pd.Series(dtype=object),
                                              "date": pd.Series(dtype="datetime64[ns]"),
                                              "balance": pd.Series(dtype=float)}))  # bank balances (D-027)


@dataclass
class Valuation:
    daily: pd.DataFrame  # long: date, account_id, account, kind, symbol, name, asset_class, currency,
    #                      qty, price, fx, value_local, value_pln, priced
    flows: pd.DataFrame  # external cash flows: date, account_id, amount, amount_pln, symbol (the row they go to:
    #                      a bond series, or CASH_SYMBOL for deposits, withdrawals and bank balances)
    lots: pd.DataFrame  # lots with cost_pln (FX on the opening day) and adjusted volume
    warnings: list[str] = field(default_factory=list)
    prices: pd.DataFrame = field(default_factory=pd.DataFrame)  # calendar x ticker, price currency (carried)
    fx: pd.DataFrame = field(default_factory=pd.DataFrame)  # calendar x currency, PLN per unit used for values
    currencies: dict[str, str] = field(default_factory=dict)  # ticker -> price currency
    cash_warnings: list[str] = field(default_factory=list)  # the subset about bank cash ("Gotówka" shows only these)
    # Net dividends (after withholding tax) as credited: date, account_id, symbol, amount_pln (NBP rate of the day).
    income: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=INCOME_COLUMNS))
    # The last day of the whole portfolio. A filtered part (D-085) may hold nothing at its end; its total still runs
    # to this day, at zero.
    last_day: pd.Timestamp | None = None

    @cached_property
    def total(self) -> pd.Series:
        """Value of everything per day; computed once per valuation (pages read it many times per run). Every day
        from the first row to `last_day`; a day without rows (a filtered part held nothing) is worth zero."""
        total = self.daily.groupby("date")["value_pln"].sum()
        if total.empty:
            return total
        end = max(total.index[-1], self.last_day) if self.last_day is not None else total.index[-1]
        total = total.reindex(pd.date_range(total.index[0], end, freq="D", name="date"), fill_value=0.0)
        return total


def market_days(v: Valuation) -> pd.DatetimeIndex:
    """Days on which the price or exchange rate of something held moved: trading sessions, and today with live quotes.

    Weekends, holidays and days whose quotes are not fetched yet carry the previous values, so they
    are not market days (D-063). Empty for a portfolio without prices or foreign currencies. The S&P 500, the other
    series followed for comparisons and what was sold do not count: their session is not the portfolio's (D-129).
    """
    frames = [(frame, column) for frame, column in ((v.prices, "symbol"), (v.fx, "currency")) if not frame.empty]
    if not frames:
        return pd.DatetimeIndex([])
    days = frames[0][0].index  # prices and rates are on the same calendar
    row = days.get_indexer(v.daily["date"])
    owned = (row >= 0) & (v.daily["qty"] != 0).to_numpy()  # an account's cash has a row every day, also at zero
    moved = np.zeros(len(days), dtype=bool)
    for frame, column in frames:
        # Which column of `frame` each row of `daily` follows, looked up once per name: this runs on every redraw.
        codes, names = pd.factorize(v.daily[column])
        if column == "symbol":
            tickers = symbol_tickers(v)
            names = [tickers.get(name) for name in names]  # none for bonds and cash
        at = np.append(frame.columns.get_indexer(pd.Index(names, dtype=object)), -1)[codes]
        known = owned & (at >= 0)
        held = np.zeros(frame.shape, dtype=bool)
        held[row[known], at[known]] = True
        held[1:] |= held[:-1].copy()  # held overnight and sold that day
        if "PLN" in frame.columns:
            held[:, frame.columns.get_loc("PLN")] = False
        steps = np.diff(frame.to_numpy(dtype=float), axis=0)
        moved[1:] |= ((np.abs(steps) > 0) & held[1:]).any(axis=1)  # NaN (no price yet) is not a move
    return pd.DatetimeIndex(days[moved])


# ------------------------------------------------------------------------- load


def load_inputs(db_path: Path) -> Inputs:
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        def q(sql: str) -> pd.DataFrame:
            return pd.read_sql_query(sql, conn)

        lots = q(
            """
            SELECT p.account_id, p.instrument_id, i.xtb_symbol AS symbol, i.name, i.asset_class,
                   i.yahoo_ticker AS ticker, p.volume, substr(p.open_time, 1, 10) AS open_date,
                   substr(p.close_time, 1, 10) AS close_date, p.open_price, p.close_price, p.purchase_value,
                   p.sale_value, p.commission, p.position_id
            FROM positions p JOIN instruments i ON i.id = p.instrument_id
            ORDER BY p.open_time, p.id
            """
        )
        ledger = q(
            "SELECT c.account_id, substr(c.ts, 1, 10) AS date, c.type, c.amount, i.xtb_symbol AS symbol "
            "FROM cash_ledger c LEFT JOIN instruments i ON i.id = c.instrument_id"
        )
        accounts = q("SELECT id AS account_id, alias, currency, tax_wrapper FROM accounts")
        prices = q("SELECT ticker, date, close FROM prices")
        currencies = dict(conn.execute("SELECT ticker, currency FROM ticker_info").fetchall())
        fx = q("SELECT currency, date, mid FROM fx_rates")
        splits = q("SELECT ticker, date, value AS ratio FROM corporate_actions WHERE kind = 'SPLIT'")
        bonds = _load_bonds(q)
        cash_snapshots = _load_cash_snapshots(q)
    for frame, columns in ((lots, ["open_date", "close_date"]), (ledger, ["date"]), (prices, ["date"]),
                           (fx, ["date"]), (splits, ["date"]), (cash_snapshots, ["date"])):
        for column in columns:
            frame[column] = pd.to_datetime(frame[column])
    return Inputs(lots, ledger, accounts, prices, currencies, fx, splits, bonds, cash_snapshots)


def load_bond_inputs(db_path: Path) -> BondInputs:
    """Every known bond series with its rates and the CPI, for the bond scenario of "Co by było, gdyby…" (D-099)."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        return _load_bonds(lambda sql: pd.read_sql_query(sql, conn))


def _load_bonds(q) -> BondInputs:
    """Bond tables (migration 0006) and the CPI; empty when the database predates them."""
    try:
        lots = q("SELECT account_id, series, purchase_date, quantity FROM bond_lots ORDER BY id")
        series = q("SELECT series, type, first_rate, margin, early_fee, maturity_interest FROM bond_series")
        rates = q("SELECT series, period, rate FROM bond_rates")
        reference = q("SELECT date_from, rate FROM bond_reference_rate ORDER BY date_from")
        cpi = q("SELECT year, month, yoy FROM cpi_monthly WHERE yoy IS NOT NULL")
    except (sqlite3.OperationalError, pd.errors.DatabaseError):
        return BondInputs.empty()
    lots["purchase_date"] = pd.to_datetime(lots["purchase_date"])
    return BondInputs(lots, series, rates, cpi, reference)


def _load_cash_snapshots(q) -> pd.DataFrame:
    """Bank balance snapshots (migration 0008); empty when the database predates them."""
    try:
        return q("SELECT account_id, date, balance FROM cash_snapshots ORDER BY account_id, date")
    except (sqlite3.OperationalError, pd.errors.DatabaseError):
        return pd.DataFrame({"account_id": pd.Series(dtype=object), "date": pd.Series(dtype=object),
                             "balance": pd.Series(dtype=float)})


# The market parts of `data_version` while an update is saving prices ticker by ticker, by database.
_held_market: dict[str, tuple] = {}
_MARKET_PARTS = (3, 6, 7, 8)  # cpi_monthly, prices, fx_rates, fetch_log


@contextmanager
def market_update(db_path: Path) -> Iterator[None]:
    """While it is open, `data_version` does not see the prices, rates and CPI being saved: a page open during an
    update would otherwise value the whole history again after every ticker, and show a half of the new day. They
    all count once it closes (D-111). Imports made meanwhile count at once."""
    version = data_version(db_path)
    _held_market[str(db_path)] = tuple(version[i] for i in _MARKET_PARTS)
    try:
        yield
    finally:
        _held_market.pop(str(db_path), None)


def data_version(db_path: Path) -> tuple:
    """Cheap fingerprint of everything the valuation reads, for UI caching."""
    held = _held_market.get(str(db_path))
    version = _data_version(db_path)
    if held is None:
        return version
    market = dict(zip(_MARKET_PARTS, held, strict=True))
    return tuple(market.get(i, part) for i, part in enumerate(version))


def _data_version(db_path: Path) -> tuple:
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        return conn.execute(
            """
            SELECT (SELECT MAX(imported_at) FROM source_files), (SELECT COUNT(*) FROM cash_ledger),
                   (SELECT COUNT(*) || '/' || COALESCE(SUM(quantity), 0) FROM bond_lots),
                   (SELECT COUNT(*) || MAX(year * 100 + month) FROM cpi_monthly),
                   (SELECT COUNT(*) || '/' || COALESCE(SUM(balance), 0) FROM cash_snapshots),
                   (SELECT COUNT(*) FROM positions), (SELECT COUNT(*) || MAX(date) FROM prices) || '/' ||
                   (SELECT COUNT(*) || '/' || COALESCE(SUM(close), 0) FROM unconfirmed_closes),
                   (SELECT COUNT(*) || MAX(date) FROM fx_rates), (SELECT MAX(fetched_at) FROM fetch_log),
                   (SELECT group_concat(alias) FROM accounts)
            """
        ).fetchone()


# ---------------------------------------------------------------------- compute


def _fx_table(fx: pd.DataFrame, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """PLN per unit, by day and currency; last published rate carried forward."""
    wide = fx.pivot_table(index="date", columns="currency", values="mid", aggfunc="last")
    full = wide.reindex(wide.index.union(calendar)).sort_index().ffill()
    table = full.reindex(calendar).bfill()  # only fills days before the very first rate
    table["PLN"] = 1.0
    return table


def rates_at(fx: pd.DataFrame, currencies: Iterable[str], days: Iterable) -> np.ndarray:
    """PLN per unit of each currency on each day (the two run in parallel): the last rate on or before the day, as
    `fx[currency].asof(day)`, but for all rows in one lookup (an `asof` per row costs about 0.1 ms, D-111). NaN for a
    currency without rates and for a day before the first one. `fx`: calendar x currency."""
    days = pd.DatetimeIndex(list(days))
    column = fx.columns.get_indexer(list(currencies))
    if fx.empty or not len(days):
        return np.full(len(days), np.nan)
    row = fx.index.searchsorted(days, side="right") - 1
    known = (row >= 0) & (column >= 0) & ~days.isna()
    return np.where(known, fx.ffill().to_numpy(dtype=float)[row, column], np.nan)


def _adjust_for_splits(lots: pd.DataFrame, inputs: Inputs, warnings: list[str]) -> pd.DataFrame:
    """Express lot volumes in today's share count when a split happened after opening (Q-001).

    Yahoo prices are split-adjusted backwards. If the broker kept the pre-split volume
    (open price ~ split ratio x adjusted close on the opening day), multiply the volume
    by the ratio; if it already adjusted the lot, leave it.
    """
    lots = lots.copy()
    lots["volume_adj"] = lots["volume"]
    if inputs.splits.empty:
        return lots
    for index, lot in lots.iterrows():
        later = inputs.splits[(inputs.splits["ticker"] == lot["ticker"]) & (inputs.splits["date"] > lot["open_date"])]
        if later.empty:
            continue
        ratio = float(np.prod(later["ratio"]))
        series = inputs.prices[inputs.prices["ticker"] == lot["ticker"]].set_index("date")["close"].sort_index()
        before = series[series.index <= lot["open_date"]]
        if before.empty:
            warnings.append(f"{lot['symbol']}: split po otwarciu pozycji, ale brakuje ceny, żeby go sprawdzić")
            continue
        observed = lot["open_price"] / before.iloc[-1]
        if abs(observed / ratio - 1) <= SPLIT_TOLERANCE:
            lots.at[index, "volume_adj"] = lot["volume"] * ratio
            warnings.append(
                f"{lot['symbol']}: {lot['volume']:g} szt. kupione przed splitem {ratio:g}:1 liczone jako "
                f"{lot['volume'] * ratio:g} szt. (Q-001)"
            )
    return lots


def _bond_rows(inputs: Inputs, lots: pd.DataFrame, calendar: pd.DatetimeIndex, end: date, accounts: pd.DataFrame,
               warnings: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Daily rows (one per account and series) and external flows of the treasury bonds."""
    if lots.empty:
        return pd.DataFrame(), pd.DataFrame()
    wrappers = accounts["tax_wrapper"] if "tax_wrapper" in accounts.columns else pd.Series(dtype=object)
    tax_free = {account for account, wrapper in wrappers.items() if wrapper in ("IKE", "IKZE")}
    series = inputs.bonds.series
    params = bond_math.params_from_frame(series[series["series"].isin(set(lots["series"]))])  # of hundreds shipped
    result = bond_math.value_lots(lots, params, inputs.bonds.market(), end, tax_free)
    warnings.extend(result.warnings)
    rows = result.daily[result.daily["date"].isin(calendar)]
    if rows.empty:
        return pd.DataFrame(), result.flows.rename(columns={"series": "symbol"}).assign(
            currency="PLN", amount_pln=result.flows["amount"])
    types = {code: p.type for code, p in params.items()}
    rows = rows.assign(
        kind="bond", symbol=rows["series"],
        name=[f"Obligacje {bond_math.TYPES[types[s]].name}" for s in rows["series"]],
        asset_class="bond", currency="PLN", price=rows["value"] / rows["qty"], fx=1.0,
        value_local=rows["value"], value_pln=rows["value"], priced=True,
    ).drop(columns=["series", "value"])
    flows = result.flows.rename(columns={"series": "symbol"}).assign(currency="PLN", amount_pln=result.flows["amount"])
    return rows, flows


def _bank_rows(snapshots: pd.DataFrame, accounts: pd.DataFrame, calendar: pd.DatetimeIndex,
               fx_value: pd.DataFrame, fx: pd.DataFrame, warnings: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Daily rows and external flows of the bank accounts (D-027).

    A balance holds from its snapshot until the next one; before the first snapshot the account does
    not exist. Every change of the balance (the first snapshot included) is an external flow: salary in,
    spending out. Rows are valued at the day's rate (live on the last day, like XTB cash); flows at NBP.
    """
    if snapshots.empty:
        return pd.DataFrame(), pd.DataFrame()
    frames, flow_frames = [], []
    for account_id, group in snapshots.groupby("account_id"):
        if account_id not in accounts.index:
            continue
        currency = accounts.loc[account_id, "currency"]
        if currency not in fx.columns:
            warnings.append(f"{NO_RATES} {currency}: wartości w tej walucie nie są wyceniane")
            continue
        steps = group.drop_duplicates("date", keep="last").set_index("date")["balance"].sort_index()
        balance = steps.reindex(steps.index.union(calendar)).ffill().reindex(calendar)
        balance = balance[balance.index >= steps.index[0]].round(2)
        rate = fx_value.loc[balance.index, currency].to_numpy()
        frame = pd.DataFrame({"date": balance.index, "account_id": account_id, "qty": balance.to_numpy(),
                              "price": 1.0, "currency": currency, "fx": rate})
        frame["value_local"] = frame["qty"]
        frame["value_pln"] = frame["value_local"] * frame["fx"]
        frames.append(frame)
        change = balance.diff()
        change.iloc[0] = balance.iloc[0]
        change = change[change != 0]
        flow_frames.append(pd.DataFrame({
            "account_id": account_id, "date": change.index, "type": "BANK", "amount": change.to_numpy(),
            "symbol": CASH_SYMBOL,
            "currency": currency, "amount_pln": change.to_numpy() * fx.loc[change.index, currency].to_numpy(),
        }))
    if not frames:
        return pd.DataFrame(), pd.DataFrame()
    rows = pd.concat(frames, ignore_index=True)
    rows = rows.assign(kind="cash", symbol=CASH_SYMBOL, name=CASH_SYMBOL, asset_class="cash", priced=True)
    return rows, pd.concat(flow_frames, ignore_index=True)


DAILY_COLUMNS = ["date", "account_id", "account", "kind", "symbol", "name", "asset_class", "currency", "qty",
                 "price", "fx", "value_local", "value_pln", "priced"]


# Price currency by XTB ticker suffix, for instruments Yahoo has no data (and so no currency) for.
SUFFIX_CURRENCY = {"US": "USD", "DE": "EUR", "PL": "PLN", "FR": "EUR", "NL": "EUR", "IT": "EUR", "ES": "EUR"}


def _trade_prices(lots: pd.DataFrame, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """Prices from the user's own trades, calendar x instrument_id, in the price currency (D-052).

    Open price on the opening day, close price on the closing day (both per today's share),
    straight lines in between, the last one carried on. Used only on days without a market price.
    """
    points = [
        (row.instrument_id, day, price * row.volume / row.volume_adj)
        for row in lots.itertuples(index=False)
        for day, price in ((row.open_date, row.open_price), (row.close_date, getattr(row, "close_price", None)))
        if pd.notna(day) and pd.notna(price) and price and row.volume_adj
    ]
    if not points:
        return pd.DataFrame(index=calendar)
    frame = pd.DataFrame(points, columns=["instrument_id", "date", "price"])
    wide = frame.pivot_table(index="date", columns="instrument_id", values="price", aggfunc="mean")
    wide = wide.reindex(wide.index.union(calendar)).sort_index()
    filled = wide.interpolate(method="time", limit_area="inside").ffill()
    return filled.where(wide.bfill().notna() | wide.ffill().notna()).reindex(calendar)


def _empty_valuation(lots: pd.DataFrame, warnings: list[str], cash_warnings: list[str] | None = None) -> Valuation:
    """Nothing to value up to `end` (no data yet, or nothing that can be valued): pages show a note."""
    return Valuation(daily=pd.DataFrame(columns=DAILY_COLUMNS),
                     flows=pd.DataFrame(columns=["date", "account_id", "type", "amount", "currency", "amount_pln"]),
                     lots=lots, warnings=sorted(set(warnings)), cash_warnings=sorted(set(cash_warnings or [])))


def value_portfolio(
    inputs: Inputs,
    end: date,
    *,
    live_prices: dict[str, float] | None = None,
    live_fx: dict[str, float] | None = None,
) -> Valuation:
    """Value every day up to `end`.

    `live_prices` (ticker -> price) and `live_fx` (currency -> PLN per unit) come from
    online mode (D-021) and replace the last day's price and rate for the *value* only.
    Costs and flows keep using NBP rates.
    """
    warnings: list[str] = []
    accounts = inputs.accounts.set_index("account_id")
    bond_lots = inputs.bonds.lots[inputs.bonds.lots["purchase_date"] <= pd.Timestamp(end)]
    snapshots = inputs.cash_snapshots[inputs.cash_snapshots["date"] <= pd.Timestamp(end)]
    starts = [frame[column].min() for frame, column in ((inputs.lots, "open_date"), (inputs.ledger, "date"),
                                                        (bond_lots, "purchase_date"), (snapshots, "date"))
              if not frame.empty]
    if not starts or min(starts) > pd.Timestamp(end):
        return _empty_valuation(inputs.lots, warnings)
    calendar = pd.date_range(min(starts), pd.Timestamp(end), freq="D")
    fx = _fx_table(inputs.fx, calendar)

    def rate(currency: str) -> pd.Series:
        if currency not in fx.columns:
            warnings.append(f"{NO_RATES} {currency}: wartości w tej walucie nie są wyceniane")
            return pd.Series(np.nan, index=calendar)
        return fx[currency]

    def in_pln(amounts, currencies, days) -> np.ndarray:
        """Each amount at the NBP rate of its day; NaN, and a warning, for a currency without rates."""
        amounts = np.asarray(amounts, dtype=float)
        currencies = pd.Series(list(currencies), dtype=object)
        for currency in currencies[~np.isnan(amounts)].unique():
            rate(currency)  # for its warning
        return amounts * rates_at(fx, currencies, days)

    # --- positions -----------------------------------------------------------------------------------
    lots = _adjust_for_splits(inputs.lots, inputs, warnings)
    lots["account_currency"] = lots["account_id"].map(accounts["currency"])
    lots["cost_pln"] = in_pln(lots["purchase_value"], lots["account_currency"], lots["open_date"])
    opening = lots[["open_date", "account_id", "instrument_id", "volume_adj"]].rename(columns={"open_date": "date"})
    closing_ = lots.dropna(subset=["close_date"])[["close_date", "account_id", "instrument_id", "volume_adj"]]
    closing_ = closing_.rename(columns={"close_date": "date"}).assign(volume_adj=lambda d: -d["volume_adj"])
    deltas = pd.concat([opening, closing_])
    qty = (
        deltas.pivot_table(index="date", columns=["account_id", "instrument_id"], values="volume_adj", aggfunc="sum")
        .reindex(calendar, fill_value=0.0)
        .fillna(0.0)
        .cumsum()
        .round(8)
    )
    qty.index.name = "date"
    held = qty.stack(["account_id", "instrument_id"]).rename("qty").reset_index()
    held = held[held["qty"] > 0]

    info = lots.drop_duplicates("instrument_id").set_index("instrument_id")[
        ["symbol", "name", "asset_class", "ticker"]
    ]
    held = held.join(info, on="instrument_id")

    prices = inputs.prices.pivot_table(index="date", columns="ticker", values="close", aggfunc="last")
    prices = prices.reindex(prices.index.union(calendar)).sort_index().ffill().reindex(calendar)
    for ticker, price in (live_prices or {}).items():
        prices.loc[calendar[-1], ticker] = price
    prices.index.name = "date"
    price_long = prices.stack().rename("price").reset_index()
    price_long.columns = ["date", "ticker", "price"]
    held = held.merge(price_long, on=["date", "ticker"], how="left")
    held["currency"] = held["ticker"].map(inputs.currencies).astype(object)  # may stay all-empty

    # Days without a market price: first the user's own trade prices (D-052), then cost.
    missing = held["price"].isna() | held["currency"].isna()
    if missing.any():
        trade = _trade_prices(lots, calendar)
        suffix_ccy = {
            row.instrument_id: (inputs.currencies.get(row.ticker)
                                or SUFFIX_CURRENCY.get(str(row.symbol).rsplit(".", 1)[-1]))
            for row in lots.drop_duplicates("instrument_id").itertuples(index=False)
        }
        idx = held.index[missing]
        from_trades = [
            (trade.at[day, inst] if inst in trade.columns else np.nan, suffix_ccy.get(inst))
            for day, inst in zip(held.loc[idx, "date"], held.loc[idx, "instrument_id"], strict=True)
        ]
        usable = [pd.notna(price) and ccy is not None for price, ccy in from_trades]
        by_trade = idx[usable]
        held.loc[by_trade, "price"] = [p for (p, _), ok in zip(from_trades, usable, strict=True) if ok]
        held.loc[by_trade, "currency"] = [c for (_, c), ok in zip(from_trades, usable, strict=True) if ok]
        for symbol in sorted(held.loc[by_trade, "symbol"].unique()):
            warnings.append(f"{symbol}: brak ceny rynkowej w części dni; wycena w te dni na podstawie cen Twoich "
                            "transakcji (zakup, sprzedaż i wartości pośrednie)")
        at_cost = idx[[not ok for ok in usable]]
        if len(at_cost):
            unit_cost = lots.groupby(["account_id", "instrument_id"]).apply(
                lambda g: g["purchase_value"].sum() / g["volume_adj"].sum(), include_groups=False
            )
            for symbol in sorted(held.loc[at_cost, "symbol"].unique()):
                warnings.append(f"{symbol}: brak ceny rynkowej w części dni; wycena w te dni po koszcie zakupu")
            keys = list(zip(held.loc[at_cost, "account_id"], held.loc[at_cost, "instrument_id"], strict=True))
            held.loc[at_cost, "price"] = [unit_cost.get(k, np.nan) for k in keys]
            held.loc[at_cost, "currency"] = held.loc[at_cost, "account_id"].map(accounts["currency"])
    held["priced"] = ~missing

    fx_value = fx.copy()  # rates used for values; today's may be a live market rate
    for currency, mid in (live_fx or {}).items():
        fx_value.loc[calendar[-1], currency] = mid
    fx_value.index.name = "date"
    fx_long = fx_value.stack().rename("fx").reset_index()
    fx_long.columns = ["date", "currency", "fx"]
    held = held.merge(fx_long, on=["date", "currency"], how="left")
    held["value_local"] = held["qty"] * held["price"]
    held["value_pln"] = held["value_local"] * held["fx"]
    held["kind"] = "position"

    # --- cash ----------------------------------------------------------------------------------------
    cash_frames = []
    if not inputs.ledger.empty:
        per_day = inputs.ledger.pivot_table(index="date", columns="account_id", values="amount", aggfunc="sum")
        balances = per_day.reindex(calendar, fill_value=0.0).fillna(0.0).cumsum().round(2)
        for account_id in balances.columns:
            currency = accounts.loc[account_id, "currency"]
            frame = pd.DataFrame({
                "date": calendar, "account_id": account_id, "qty": balances[account_id].to_numpy(),
                "price": 1.0, "currency": currency,
                "fx": fx_value[currency].to_numpy() if currency in fx_value.columns else rate(currency).to_numpy(),
            })
            frame["value_local"] = frame["qty"]
            frame["value_pln"] = frame["value_local"] * frame["fx"]
            cash_frames.append(frame)
    cash = pd.concat(cash_frames) if cash_frames else pd.DataFrame()
    if not cash.empty:
        cash = cash.assign(kind="cash", symbol=CASH_SYMBOL, name=CASH_SYMBOL, asset_class="cash", priced=True)

    # --- treasury bonds (D-026): gross value in PLN; purchases in, coupons and redemptions out ------------
    bond_rows, bond_flows = _bond_rows(inputs, bond_lots, calendar, end, accounts, warnings)

    # --- cash at banks (D-027) -------------------------------------------------------------------------
    cash_warnings: list[str] = []
    bank_rows, bank_flows = _bank_rows(snapshots, accounts, calendar, fx_value, fx, cash_warnings)
    warnings += cash_warnings

    parts = [frame for frame in (held, cash, bond_rows, bank_rows) if not frame.empty]
    if not parts:  # e.g. only balances in a currency without NBP rates, or only unknown bond series
        return _empty_valuation(lots, warnings, cash_warnings)
    daily = pd.concat(parts, ignore_index=True)
    daily["account"] = daily["account_id"].map(accounts["alias"])
    daily = daily[DAILY_COLUMNS].sort_values(["date", "account", "symbol"])

    # --- external flows (deposits and withdrawals), in PLN at the day's NBP rate ----------------------
    ledger_flows = inputs.ledger["type"].isin(["DEPOSIT", "WITHDRAWAL"]) & (inputs.ledger["date"] <= pd.Timestamp(end))
    flows = inputs.ledger[ledger_flows].copy()
    flows["symbol"] = CASH_SYMBOL
    flows["currency"] = flows["account_id"].map(accounts["currency"])
    flows["amount_pln"] = in_pln(flows["amount"], flows["currency"], flows["date"])
    extra = [frame for frame in (bond_flows, bank_flows) if not frame.empty]
    if extra:
        frames = [frame for frame in (flows, *extra) if not frame.empty]
        flows = pd.concat(frames, ignore_index=True).sort_values("date", kind="stable")
    # --- dividends, net of withholding tax, at the day's NBP rate (they move value from a position to cash) -
    paid = inputs.ledger["type"].isin(["DIVIDEND", "WHT"]) & (inputs.ledger["date"] <= pd.Timestamp(end))
    income = inputs.ledger[paid]
    if "symbol" in income.columns and not income.empty:
        income = (income.dropna(subset=["symbol"])
                  .groupby(["date", "account_id", "symbol"], as_index=False)["amount"].sum())
        income["amount_pln"] = in_pln(income["amount"], income["account_id"].map(accounts["currency"]), income["date"])
        income = income[INCOME_COLUMNS]
    else:
        income = pd.DataFrame(columns=INCOME_COLUMNS)
    return Valuation(daily=daily.reset_index(drop=True), flows=flows.reset_index(drop=True), lots=lots,
                     warnings=sorted(set(warnings)), prices=prices, fx=fx_value, currencies=dict(inputs.currencies),
                     cash_warnings=sorted(set(cash_warnings)), income=income.reset_index(drop=True),
                     last_day=calendar[-1])


def apply_live(
    v: Valuation, live_prices: dict[str, float] | None, live_fx: dict[str, float] | None
) -> Valuation | None:
    """`v` (valued without live quotes) with live prices and rates on its last day, as `value_portfolio` with them
    would give, number for number (D-071). Only the last day's rows change, so live redraws do not value the
    whole history again.

    Returns None when the shortcut could differ from a full valuation: a live rate for a currency without NBP
    rates, or a live price for a holding whose last day was valued without a market price (trade price or cost).
    The caller then runs `value_portfolio` with the quotes.
    """
    live_prices, live_fx = live_prices or {}, live_fx or {}
    if not live_prices and not live_fx:
        return v
    if v.daily.empty or v.fx.empty:
        return None
    if any(currency not in v.fx.columns for currency in live_fx):
        return None
    day = v.fx.index[-1]
    daily = v.daily
    rows = np.flatnonzero((daily["date"] == day).to_numpy())
    last = daily.iloc[rows].copy()  # a few dozen rows; the history is not touched (D-111)
    position = last["kind"] == "position"
    tickers = last["symbol"].map(symbol_tickers(v)) if position.any() else pd.Series(index=last.index, dtype=object)
    live_rows = position & tickers.isin(list(live_prices))
    if (~last.loc[live_rows, "priced"].astype(bool)).any():
        return None

    if live_rows.any():
        last.loc[live_rows, "price"] = tickers[live_rows].map(live_prices).astype(float)
        last.loc[live_rows, "value_local"] = last.loc[live_rows, "qty"] * last.loc[live_rows, "price"]
    fx_rows = last["kind"].isin(["position", "cash"]) & last["currency"].isin(list(live_fx))
    if fx_rows.any():
        last.loc[fx_rows, "fx"] = last.loc[fx_rows, "currency"].map(live_fx).astype(float)
    changed = live_rows | fx_rows
    last.loc[changed, "value_pln"] = last.loc[changed, "value_local"] * last.loc[changed, "fx"]
    columns = {}
    for column in ("price", "fx", "value_local", "value_pln"):
        columns[column] = daily[column].to_numpy(dtype=float, copy=True)
        columns[column][rows] = last[column].to_numpy(dtype=float)
    daily = daily.assign(**columns)

    return replace(v, daily=daily, prices=_with_last_row(v.prices, day, live_prices),
                   fx=_with_last_row(v.fx, day, live_fx))


def _with_last_row(table: pd.DataFrame, day: pd.Timestamp, values: dict[str, float]) -> pd.DataFrame:
    """A copy of `table` (calendar x name) with `values` on `day`; a new name gets its own column."""
    table = table.copy()
    known = [name for name in values if name in table.columns]
    if known:
        table.loc[day, known] = [values[name] for name in known]
    for name in values:
        if name not in table.columns:
            table.loc[day, name] = values[name]
    return table


def symbol_tickers(v: Valuation) -> dict[str, str]:
    """Symbol -> Yahoo ticker of the valued positions (from the lots)."""
    lots = v.lots.dropna(subset=["ticker"]) if "ticker" in v.lots.columns else v.lots.iloc[0:0]
    return dict(zip(lots["symbol"], lots["ticker"], strict=True))
