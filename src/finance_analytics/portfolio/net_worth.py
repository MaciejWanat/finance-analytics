"""Net worth, day by day: the portfolio plus the other assets minus debts (R-022, D-143, D-144).

`load_wealth` reads SQLite; `value_net_worth` and `explain_change` are pure functions of their inputs. Everything is
in PLN and counts only the user's share of an item.

Which days an item is held, and what it is worth on them:
- an asset from `since` (or its first amount) to the day before `until`; an amount dated on `until` is the price it was
  sold for and counts on the last day held, so the gap to the previous value is a change of valuation, not money saved;
- a debt from its first balance, or from the first day of the asset it is linked to when that is earlier. A repaid debt
  keeps its rows, with the amount 0;
- an amount holds until the next one, and the first one is carried back to the first day; the rate is the last NBP one
  on or before the day, or the first one before it (as `valuation._fx_table`).

An item valued from public prices (D-145, D-146) follows the same rules: `with_appraisals` puts the amounts worked out
in `appraisal.py` in place of the ones typed in.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Collection, Mapping
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from finance_analytics.portfolio.returns import opening_capital
from finance_analytics.portfolio.slicing import without_accounts
from finance_analytics.portfolio.valuation import NO_RATES, Valuation

if TYPE_CHECKING:
    from finance_analytics.portfolio.appraisal import Appraisal

# The part of the net worth each kind of asset belongs to; "portfolio" and "debt" are parts of their own.
GROUPS = {
    "flat": "property", "house": "property", "garage": "property", "premises": "property",
    "plot": "land", "farmland": "land", "car": "car", "gold": "gold", "pension": "pension", "other": "other",
}
PORTFOLIO, DEBT = "portfolio", "debt"
GROUP_ORDER = (PORTFOLIO, "property", "land", "car", "gold", "pension", "other", DEBT)

DAILY_COLUMNS = ["date", "item_id", "name", "side", "kind", "group", "currency", "amount", "fx", "value_pln",
                 "carried"]


@dataclass
class WealthInputs:
    items: pd.DataFrame  # id, side ('asset' | 'debt'), name, kind (None for a debt), currency, share (0-1],
    #                      since, until (datetime64, NaT when not set), linked_id (a debt's asset or None),
    #                      method ('manual' | 'auto') and what the automatic valuation needs, None or NaN when not
    #                      set: county, place (codes), area (m2), soil, grams, make, model, year, yearly_loss
    amounts: pd.DataFrame  # item_id, date (datetime64), amount: the whole item, in its currency
    fx: pd.DataFrame  # currency, date (datetime64), mid: NBP rates of the items' currencies


@dataclass(frozen=True)
class NetWorth:
    """All series are floats on one calendar: every day from the first anything is owned to the last day."""

    daily: pd.DataFrame  # DAILY_COLUMNS, one row per item and day it is held. `amount`: the whole item; `value_pln`:
    #                      the user's share in PLN, positive for debts too; `carried`: the day is before the item's
    #                      first amount, whose value is carried back
    portfolio: pd.Series
    assets: pd.Series  # the portfolio included
    debts: pd.Series  # positive
    net: pd.Series  # assets - debts
    warnings: list[str] = field(default_factory=list)  # Polish

    def by_group(self) -> pd.DataFrame:
        """Value per part, day x group in GROUP_ORDER, only the parts that ever had a value; debts negative, so a row
        sums to the net worth."""
        calendar = self.net.index
        table = np.zeros((len(GROUP_ORDER), len(calendar)))
        cells = pd.Index(GROUP_ORDER).get_indexer(self.daily["group"]), calendar.get_indexer(self.daily["date"])
        np.add.at(table, cells, self.daily["value_pln"].to_numpy(dtype=float))
        table[GROUP_ORDER.index(PORTFOLIO)] = self.portfolio
        table[GROUP_ORDER.index(DEBT)] *= -1
        return pd.DataFrame({group: values for group, values in zip(GROUP_ORDER, table, strict=True) if values.any()},
                            index=calendar)


@dataclass(frozen=True)
class Change:
    """Where the change of the net worth in a period came from; the four parts add up to `total` exactly (D-143)."""

    total: float
    investments: float  # the result of the investments, as on Portfel (D-103, D-126)
    valuations: float  # property, land, cars, gold… worth more or less; currencies of bank accounts and debts
    repaid: float  # debt repaid
    rest: float  # money saved (+) or spent (-); new borrowing counts here, against what it paid for


# ------------------------------------------------------------------------------------------- load

ITEM_COLUMNS = ["id", "side", "name", "kind", "currency", "share", "since", "until", "linked_id", "method", "county",
                "place", "area", "soil", "grams", "make", "model", "year", "yearly_loss"]
TEXT_COLUMNS = ["kind", "linked_id", "county", "place", "soil", "make", "model"]
NUMBER_COLUMNS = ["share", "area", "grams", "year", "yearly_loss"]
AMOUNT_COLUMNS = ["item_id", "date", "amount"]


def load_wealth(db_path: Path) -> WealthInputs:
    """The items in the order of assets.yaml, their amounts and rates; all empty when the database predates them."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            items = pd.read_sql_query(f"SELECT {', '.join(ITEM_COLUMNS)} FROM wealth_items ORDER BY rowid", conn)
            amounts = pd.read_sql_query(
                f"SELECT {', '.join(AMOUNT_COLUMNS)} FROM wealth_amounts ORDER BY item_id, date", conn)
            fx = pd.read_sql_query("SELECT currency, date, mid FROM fx_rates WHERE currency IN "
                                   "(SELECT currency FROM wealth_items) ORDER BY currency, date", conn)
        except (sqlite3.OperationalError, pd.errors.DatabaseError):
            items, amounts = pd.DataFrame(columns=ITEM_COLUMNS), pd.DataFrame(columns=AMOUNT_COLUMNS)
            fx = pd.DataFrame(columns=["currency", "date", "mid"])
    for frame, columns in ((items, ["since", "until"]), (amounts, ["date"]), (fx, ["date"])):
        for column in columns:
            frame[column] = pd.to_datetime(frame[column])
    for column in TEXT_COLUMNS:  # None, not NaN
        items[column] = items[column].astype(object).where(items[column].notna(), None)
    return WealthInputs(items.astype(dict.fromkeys(NUMBER_COLUMNS, float)), amounts.astype({"amount": float}),
                        fx.astype({"mid": float}))


def wealth_version(db_path: Path) -> tuple:
    """Cheap fingerprint of the items and amounts, for UI caching next to `valuation.data_version`."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            rows = [conn.execute(f"SELECT {', '.join(ITEM_COLUMNS)} FROM wealth_items ORDER BY rowid").fetchall(),
                    conn.execute(f"SELECT {', '.join(AMOUNT_COLUMNS)} FROM wealth_amounts ORDER BY id").fetchall()]
        except sqlite3.OperationalError:
            return ()
    # The content itself: a corrected date or share changes neither the number of rows nor their sum.
    return (len(rows[0]), len(rows[1]), hashlib.sha256(repr(rows).encode()).hexdigest())


def with_appraisals(inputs: WealthInputs, appraisals: Mapping[str, Appraisal]) -> WealthInputs:
    """The inputs with the appraised amounts of the items that have them. An item that could not be valued keeps the
    amounts typed in, so it is not dropped from the net worth without a word."""
    valued = {item_id: a.steps for item_id, a in appraisals.items() if not a.steps.empty}
    if not valued:
        return inputs
    kept = inputs.amounts[~inputs.amounts["item_id"].isin(list(valued))]
    steps = [frame.assign(item_id=item_id)[AMOUNT_COLUMNS] for item_id, frame in valued.items()]
    return replace(inputs, amounts=pd.concat([kept, *steps] if len(kept) else steps, ignore_index=True))


# ------------------------------------------------------------------------------------------ value


def _days(dates) -> np.ndarray:
    """Dates as whole days since 1970."""
    return pd.DatetimeIndex(dates).to_numpy().astype("datetime64[D]").astype(np.int64)


def _by_day(frame: pd.DataFrame, key: str, value: str) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """(days, values) of every `key`, oldest first."""
    frame = frame.sort_values("date", kind="stable")
    days, values = _days(frame["date"]), frame[value].to_numpy(dtype=float)
    return {name: (days[rows], values[rows]) for name, rows in frame.groupby(key).indices.items()}


def _on_days(steps: tuple[np.ndarray, np.ndarray], days: np.ndarray) -> np.ndarray:
    """The last value on or before each day; before the first one, the first one."""
    dates, values = steps
    return values[np.maximum(np.searchsorted(dates, days, side="right") - 1, 0)]


def value_net_worth(inputs: WealthInputs, portfolio: pd.Series, end: date) -> NetWorth:
    """`portfolio`: its daily value (`Valuation.total`), empty when there is none."""
    last = pd.Timestamp(end).normalize()
    last_day = int(_days([last])[0])
    nothing = (np.array([], dtype=np.int64), np.array([]))
    amounts, rates = _by_day(inputs.amounts, "item_id", "amount"), _by_day(inputs.fx, "currency", "mid")
    items = inputs.items.sort_values("side", kind="stable", ignore_index=True)  # assets first: debts look them up
    warnings: list[str] = []
    first_days: dict[str, int] = {}  # of the assets on the chart
    held = []  # per item: its row in `items`, the days, and the amount, rate and `carried` of each
    for row, item in enumerate(items.itertuples(index=False)):
        dates, values = amounts.get(item.id, nothing)
        dates, values = dates[dates <= last_day], values[dates <= last_day]
        final = last_day
        if item.side == "asset" and pd.notna(item.until):
            sold = int(_days([item.until])[0])
            final = min(last_day, sold - 1)
            # The price on the day of the sale; 0 there only says that nothing is left.
            counts = (dates < sold) | ((dates == sold) & (values > 0))
            dates, values = dates[counts], values[counts]
        if not len(dates):
            warnings.append(f"{item.name}: brak {'salda' if item.side == 'debt' else 'wartości'}, "
                            "więc nie liczy się do majątku")
            continue
        if item.currency != "PLN" and item.currency not in rates:
            warnings.append(f"{NO_RATES} {item.currency}: „{item.name}” nie liczy się do majątku")
            continue
        known = first = int(dates[0])
        if item.side == "debt":
            first = min(first, first_days.get(item.linked_id, first))
        elif pd.notna(item.since):
            first = int(_days([item.since])[0])
        days = np.arange(first, final + 1)
        if not len(days):
            warnings.append(f"{item.name}: brak dni między „mam od” a „sprzedane”, więc nie liczy się do majątku")
            continue
        if item.side == "asset":
            first_days[item.id] = first
        rate = np.ones(len(days)) if item.currency == "PLN" else _on_days(rates[item.currency], days)
        held.append((row, days, _on_days((np.minimum(dates, final), values), days), rate, days < known))

    portfolio = portfolio[portfolio.index <= last]
    starts = [int(days[0]) for _, days, *_ in held] + ([int(_days(portfolio.index[:1])[0])] if len(portfolio) else [])
    if starts:
        calendar = pd.date_range(pd.Timestamp(min(starts), unit="D"), last, freq="D", name="date")
    else:
        calendar = pd.DatetimeIndex([], name="date")
    portfolio = portfolio.astype(float).reindex(calendar).ffill().fillna(0.0).rename(None)
    assets, debts = portfolio.to_numpy(copy=True), np.zeros(len(calendar))
    for row, days, amount, rate, _ in held:
        at = int(days[0]) - min(starts)
        side = debts if items.at[row, "side"] == "debt" else assets
        side[at:at + len(days)] += amount * rate * items.at[row, "share"]
    return NetWorth(_daily(items, held, calendar), portfolio, pd.Series(assets, calendar), pd.Series(debts, calendar),
                    pd.Series(assets - debts, calendar), warnings)


def _daily(items: pd.DataFrame, held: list, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """`NetWorth.daily`: item by item, each one's days in order."""
    if not held:
        return pd.DataFrame(columns=DAILY_COLUMNS).astype(
            {"date": calendar.dtype, "amount": float, "fx": float, "value_pln": float, "carried": bool})
    rows, days, amount, fx, carried = zip(*held, strict=True)
    row = np.repeat(rows, [len(d) for d in days])
    amount, fx = np.concatenate(amount), np.concatenate(fx)
    groups = [DEBT if side == "debt" else GROUPS.get(kind, "other")
              for side, kind in zip(items["side"], items["kind"], strict=True)]
    names = items.assign(group=groups).rename(columns={"id": "item_id"})
    daily = names[["item_id", "name", "side", "kind", "group", "currency"]].iloc[row].reset_index(drop=True)
    return daily.assign(
        date=calendar[np.concatenate(days) - _days(calendar[:1])[0]], amount=amount, fx=fx,
        value_pln=amount * fx * items["share"].to_numpy(dtype=float)[row], carried=np.concatenate(carried),
    )[DAILY_COLUMNS]


# ----------------------------------------------------------------------------------------- change


def _balance(v: Valuation, accounts: list[str], day: pd.Timestamp) -> float:
    """What the accounts are worth at the close of `day`; 0 before their first day."""
    rows = v.daily[v.daily["date"] == min(day, v.total.index[-1])]
    return float(rows.loc[rows["account_id"].isin(accounts), "value_pln"].sum())


def _paid_in(flows: pd.Series, start: pd.Timestamp, end: pd.Timestamp) -> float:
    return float(flows[(flows.index > start) & (flows.index <= end)].sum())


def explain_change(nw: NetWorth, v: Valuation, bank_ids: Collection[str], start: pd.Timestamp, end: pd.Timestamp
                   ) -> Change:
    """From the close of `start` to the close of `end`. `bank_ids`: accounts of kind `bank` (D-102).

    `v`: the valuation whose total is in `nw`. A start before anything was owned is the first day, as in
    `period_start`. A period that reaches the first day of the investments has their result since the first deposit
    (`opening_capital`, D-126); when it starts on that very day, `total` is measured from that deposit too."""
    if nw.net.empty:
        return Change(0.0, 0.0, 0.0, 0.0, 0.0)
    start = max(pd.Timestamp(start).normalize(), nw.net.index[0])
    end = max(min(pd.Timestamp(end).normalize(), nw.net.index[-1]), start)
    total = float(nw.net[end] - nw.net[start])
    investments = valuations = repaid = rest = 0.0

    if not v.daily.empty:
        banks = list(bank_ids)
        invested = without_accounts(v, banks)
        if not invested.daily.empty and end >= invested.total.index[0]:
            values, flows = invested.total, invested.flows.set_index("date")["amount_pln"]
            began = values.index[0]
            base = max(start, began)
            opening = opening_capital(values, flows, base)
            if start < began:
                rest += opening  # the first money put in
            elif start == began:
                total += float(values.iloc[0]) - opening
            added = _paid_in(flows, base, end)
            investments = float(values.asof(end)) - opening - added
            rest += added
        moved = _paid_in(v.flows[v.flows["account_id"].isin(banks)].set_index("date")["amount_pln"], start, end)
        valuations += _balance(v, banks, end) - _balance(v, banks, start) - moved  # what the rates did
        rest += moved

    daily = nw.daily  # item by item, day by day
    inside = ((daily["date"] >= start) & (daily["date"] <= end)).to_numpy()
    if not inside.any():
        return Change(total, investments, valuations, repaid, rest)
    day, amount, fx, value = (daily[column].to_numpy()[inside] for column in ("date", "amount", "fx", "value_pln"))
    item = pd.factorize(daily["item_id"])[0][inside]
    debt = (daily["side"] == "debt").to_numpy()[inside]
    same = item[1:] == item[:-1]  # the row before is the same item the day before
    first, last = np.append(True, ~same), np.append(~same, True)  # of each item in the period
    appeared, gone = first & (day > start.to_datetime64()), last & (day < end.to_datetime64())
    # An asset is held without gaps, so its first and last day in the period say everything.
    valuations += float(value[last & ~debt].sum() - value[first & ~debt].sum())
    rest += float(value[appeared & ~debt].sum() - value[gone & ~debt].sum())
    # A debt: what changed the balance at the day's rate, and what the rate did to the balance before.
    own = value / fx  # the user's part of the balance, in its currency
    step = same & debt[1:]
    paid = np.where(step & (amount[1:] != amount[:-1]), own[:-1] - own[1:], 0.0) * fx[1:]
    repaid += float(paid[paid > 0].sum())
    rest += float(paid[paid < 0].sum() - value[appeared & debt].sum())
    valuations -= float((own[:-1] * (fx[1:] - fx[:-1]))[step].sum())
    return Change(total, investments, valuations, repaid, rest)
