"""A part of the portfolio (D-085): only some asset classes or instruments, measured as a portfolio of its own.

The filter keeps the daily rows that match it, and replaces the external flows (deposits and withdrawals of whole
accounts) with the flows of the part itself. Every row group, one (account, symbol), gets its own flows:

- a position: a purchase is a deposit into it and a sale a withdrawal, worth what the account's cash paid or got
  (the lots' purchase and sale values, D-121), so the gap from the trade price to the day's close is the position's;
  where a lot's value is not known, the change of quantity at that day's price and rate; a dividend leaves it as a
  withdrawal (the money goes to the account's cash);
- a bond series: its own purchases, coupons and redemptions (D-026);
- broker cash: the account's deposits and withdrawals, minus what its positions bought, plus what they sold and
  paid out; bank cash: its balance changes (D-027).

Summed over every row group these are exactly the external flows of the whole portfolio, so TWR, XIRR, the period
result and the comparison with the S&P 500 work on a part unchanged, and a filter that keeps everything gives the
same numbers as no filter.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from finance_analytics.portfolio.valuation import CASH_SYMBOL, Valuation, apply_live, rates_at

FLOW_COLUMNS = ["date", "account_id", "symbol", "asset_class", "amount_pln"]
QTY_NOISE = 1e-9  # a change of quantity below this is rounding, not a trade


@dataclass(frozen=True)
class Slice:
    """What the filter keeps: asset classes OR-ed within, instruments OR-ed within, the two AND-ed. Empty: all."""

    classes: frozenset[str] = frozenset()
    symbols: frozenset[str] = frozenset()

    @property
    def active(self) -> bool:
        return bool(self.classes or self.symbols)

    def mask(self, frame: pd.DataFrame) -> pd.Series:
        """Rows of `frame` (with `symbol` and `asset_class`) that the filter keeps."""
        keep = pd.Series(True, index=frame.index)
        if self.classes:
            keep &= frame["asset_class"].isin(self.classes)
        if self.symbols:
            keep &= frame["symbol"].isin(self.symbols)
        return keep

    def keeps(self, symbol: str, asset_class: str) -> bool:
        return (not self.classes or asset_class in self.classes) and (not self.symbols or symbol in self.symbols)


def _asset_classes(v: Valuation) -> dict[str, str]:
    classes: dict[str, str] = {CASH_SYMBOL: "cash"}
    for frame in (v.lots, v.daily):
        if {"symbol", "asset_class"} <= set(frame.columns):
            classes.update(frame.drop_duplicates("symbol").set_index("symbol")["asset_class"].to_dict())
    return classes


def _position_flows(v: Valuation, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """Purchases (+) and sales (−) of every (account, symbol) position, at the day's unit value in PLN."""
    pos = v.daily[v.daily["kind"] == "position"]
    if pos.empty or calendar.empty:
        return pd.DataFrame(columns=["date", "account_id", "symbol", "amount_pln"])
    # Tables day x position as plain arrays: on a day with a trade, every new live price comes through here (D-111).
    groups = pos.groupby(["account_id", "symbol"], sort=True)
    column, day = groups.ngroup().to_numpy(), calendar.get_indexer(pos["date"])
    positions = groups["currency"].last().reset_index()  # one row per column
    held = pos["qty"].to_numpy(dtype=float)
    own = pos["value_pln"].to_numpy(dtype=float) / held
    qty, unit, known = (np.zeros((len(calendar), len(positions))) for _ in range(3))
    np.add.at(qty, (day, column), np.nan_to_num(held))
    np.add.at(unit, (day, column), np.nan_to_num(own))
    np.add.at(known, (day, column), ~np.isnan(own))
    unit = np.divide(unit, known, out=np.full_like(unit, np.nan), where=known > 0)
    change = np.diff(qty, axis=0, prepend=0.0)
    changed = np.abs(change) > QTY_NOISE
    # A sale that empties a position leaves no row on its day: take the market price and rate of that day, or else
    # the last unit value the position had.
    tickers = v.lots.drop_duplicates("symbol").set_index("symbol")["ticker"] if "ticker" in v.lots.columns else {}
    for c in np.flatnonzero((changed & np.isnan(unit)).any(axis=0)):
        ticker = tickers.get(positions.at[c, "symbol"]) if len(tickers) else None
        currency = positions.at[c, "currency"]
        values = pd.Series(unit[:, c], index=calendar)
        if ticker in v.prices.columns and currency in v.fx.columns:
            values = values.fillna((v.prices[ticker] * v.fx[currency]).reindex(calendar))
        unit[:, c] = values.ffill().to_numpy()
    rows, columns = np.nonzero(changed)
    amounts = change[rows, columns] * unit[rows, columns]
    flows = pd.DataFrame({
        "date": calendar[rows], "account_id": positions["account_id"].to_numpy()[columns],
        "symbol": positions["symbol"].to_numpy()[columns], "amount_pln": amounts,
    })
    return flows[flows["amount_pln"].notna() & (flows["amount_pln"] != 0)]


def _at_trade_amounts(v: Valuation, flows: pd.DataFrame) -> pd.DataFrame:
    """Replace a trade day's flow (change of quantity × the day's close) with what the account's cash really paid or
    got: the lots' purchase and sale values, in the account's currency at the rate the cash is valued at (D-121).

    The gap between the trade price (and its costs) and the day's close is then the position's result, and the
    account's cash keeps none of it: a nearly empty broker cash would turn it into returns of ±100%. The quantities
    come from the same lots, so a day's lots explain its whole change; when one of their values is not known (a
    purchase outside the exported range) the day stays at the close. A day trade (bought and sold the same day) has
    no flow, so its result stays in the cash."""
    lots = v.lots
    if flows.empty or "purchase_value" not in lots.columns:
        return flows
    currency = lots["account_currency"] if "account_currency" in lots.columns else pd.Series("PLN", index=lots.index)
    sale = lots["sale_value"] if "sale_value" in lots.columns else pd.Series(np.nan, index=lots.index)
    keys = ["account_id", "symbol"]
    opened = lots[keys].assign(date=lots["open_date"], value=lots["purchase_value"], currency=currency)
    closed = lots[keys].assign(date=lots["close_date"], value=-sale, currency=currency)
    trades = pd.concat([opened, closed], ignore_index=True).dropna(subset=["date"])
    trades["date"] = pd.to_datetime(trades["date"])
    trades = trades[trades["date"].isin(flows["date"])]
    if trades.empty:
        return flows
    trades["value_pln"] = trades["value"].astype(float) * rates_at(v.fx, trades["currency"], trades["date"])
    days = trades.groupby(["date", *keys])["value_pln"]
    by_day = days.sum().where(days.count() == days.size()).rename("trade_pln")
    flows = flows.join(by_day, on=["date", *keys])
    use = flows["trade_pln"].notna()
    flows.loc[use, "amount_pln"] = flows.loc[use, "trade_pln"]
    return flows.drop(columns="trade_pln")


def part_flows(v: Valuation) -> pd.DataFrame:
    """The flows of every row group of the portfolio (see the module docstring): date, account_id, symbol,
    asset_class, amount_pln. They sum to the portfolio's external flows."""
    calendar = v.total.index
    external = v.flows.assign(symbol=v.flows["symbol"].fillna(CASH_SYMBOL) if "symbol" in v.flows.columns
                              else CASH_SYMBOL)[["date", "account_id", "symbol", "amount_pln"]]
    trades = _at_trade_amounts(v, _position_flows(v, calendar))
    income = v.income[["date", "account_id", "symbol", "amount_pln"]]
    moves = pd.concat([trades, income.assign(amount_pln=-income["amount_pln"])], ignore_index=True)
    # What a position gains, the account's cash gives, and the other way round.
    cash_side = moves.assign(symbol=CASH_SYMBOL, amount_pln=-moves["amount_pln"])
    frames = [frame for frame in (external, moves, cash_side) if not frame.empty]
    if not frames:
        return pd.DataFrame(columns=FLOW_COLUMNS)
    flows = pd.concat(frames, ignore_index=True)
    flows["date"] = pd.to_datetime(flows["date"])
    flows = flows.groupby(["date", "account_id", "symbol"], as_index=False)["amount_pln"].sum()
    flows = flows[flows["amount_pln"].abs() > QTY_NOISE]
    classes = _asset_classes(v)
    # Only bond flows carry a symbol that may have no row left (a series redeemed before the first valued day).
    flows["asset_class"] = flows["symbol"].map(classes).fillna("bond")
    return flows[FLOW_COLUMNS].sort_values("date", kind="stable", ignore_index=True)


def without_accounts(v: Valuation, accounts: Collection[str]) -> Valuation:
    """`v` without the rows, flows and income of `accounts`; `v` itself when none of them is in it.

    For the bank accounts (D-102): their flows are their balance changes (D-027), so leaving out both the rows and the
    flows leaves the investments with their own deposits, value and result. The total still runs over every day of
    `v`, at zero where nothing is left."""
    if not accounts:
        return v
    daily = v.daily[~v.daily["account_id"].isin(accounts)]
    flows = v.flows[~v.flows["account_id"].isin(accounts)]
    income = v.income[~v.income["account_id"].isin(accounts)] if not v.income.empty else v.income
    if len(daily) == len(v.daily) and len(flows) == len(v.flows):
        return v
    last = v.total.index[-1] if not v.total.empty else v.last_day
    return replace(v, daily=daily.reset_index(drop=True), flows=flows.reset_index(drop=True),
                   income=income.reset_index(drop=True), last_day=last)


def slice_valuation(v: Valuation, part: Slice) -> Valuation:
    """The valuation of only what `part` keeps, with the part's own flows. `v` itself when the filter is off."""
    if not part.active:
        return v
    daily = v.daily[part.mask(v.daily)]
    flows = part_flows(v)
    flows = flows[part.mask(flows)]
    flows = flows.assign(amount=flows["amount_pln"], currency="PLN", type="PART").drop(columns="asset_class")
    lots = v.lots[part.mask(v.lots)] if {"symbol", "asset_class"} <= set(v.lots.columns) else v.lots
    classes = _asset_classes(v)
    income = v.income
    if not income.empty:
        income = income[part.mask(income.assign(asset_class=income["symbol"].map(classes)))]
    last = v.total.index[-1] if not v.total.empty else v.last_day
    return replace(v, daily=daily.reset_index(drop=True), flows=flows.reset_index(drop=True),
                   lots=lots.reset_index(drop=True), income=income.reset_index(drop=True), last_day=last)


def traded_on_last_day(v: Valuation) -> bool:
    """Whether anything was bought or sold on the last day of `v`. Only then do live quotes change the flows of its
    parts: a trade is worth that day's rate, and its price too where the amount is not known or a sale left no row."""
    if v.total.empty:
        return False
    return bool((v.lots[["open_date", "close_date"]] == v.total.index[-1]).to_numpy().any())


def slice_live(v: Valuation, part: Slice, history: Valuation, kept: Valuation, live_prices: dict[str, float],
               live_fx: dict[str, float]) -> Valuation:
    """`slice_valuation(v, part)` on every new live price, without the flows of the whole history again (D-111).

    `v`: the `history` with the quotes; `kept`: `slice_valuation(history, part)`. The quotes change only the last day of
    the rows, so they are put on the kept part instead. In full when the flows follow the quotes too
    (`traded_on_last_day`: of anything, as the cash of a trade is a flow of the account's cash), or when `v` is not the
    history with the quotes on its last day but a new valuation (`apply_live` refused)."""
    if v.lots is history.lots and not traded_on_last_day(history):
        live = apply_live(kept, live_prices, live_fx)
        if live is not None:
            return live
    return slice_valuation(v, part)
