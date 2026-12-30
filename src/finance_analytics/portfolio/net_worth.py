"""Net worth, day by day: the portfolio plus the other assets minus debts (R-022, D-143, D-144).

`load_wealth` reads SQLite; `value_net_worth`, `gains` and `explain_change` are pure functions of their inputs.
Everything is in PLN and counts only the user's share of an item.

Which days an item is held, and what it is worth on them:
- an asset from `since` (or its first amount) to the day before `until`; an amount dated on `until` is the price it was
  sold for and counts on the last day held, so the gap to the previous value is a change of valuation, not money saved;
- a debt from its first balance, or from the first day of the asset it is linked to when that is earlier. A repaid debt
  keeps its rows, with the amount 0;
- an amount holds until the next one, and the first one is carried back to the first day; the rate is the last NBP one
  on or before the day, or the first one before it (as `valuation._fx_table`).

An item valued from public prices (D-145, D-146) follows the same rules: `with_appraisals` puts the amounts worked out
in `appraisal.py` in place of the ones typed in. It also adds the parking places and the storage room of a flat, which
are in none of its amounts (D-170).
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from finance_analytics.portfolio.valuation import NO_RATES
from finance_analytics.sources.assets import FINISHED_NOTE, SHELL_NOTE, UNDATED_NOTE

if TYPE_CHECKING:
    from finance_analytics.portfolio.appraisal import Appraisal

# The part of the net worth each kind of asset belongs to; "portfolio" and "debt" are parts of their own.
GROUPS = {
    "flat": "property", "house": "property", "garage": "property", "premises": "property",
    "plot": "land", "farmland": "land", "car": "car", "gold": "gold", "pension": "pension", "other": "other",
}
PORTFOLIO, DEBT = "portfolio", "debt"
GROUP_ORDER = (PORTFOLIO, "property", "land", "car", "gold", "pension", "other", DEBT)

FINISHING_COLUMNS = ["item_id", "shell_on", "shell", "finished_on", "finished", "cost", "dated"]
DAILY_COLUMNS = ["date", "item_id", "name", "side", "kind", "group", "currency", "amount", "fx", "value_pln",
                 "carried"]


@dataclass
class WealthInputs:
    items: pd.DataFrame  # id, side ('asset' | 'debt'), name, kind (None for a debt), currency, share (0-1],
    #                      since, until (datetime64, NaT when not set), linked_id (a debt's asset or None),
    #                      method ('manual' | 'auto') and what the automatic valuation needs, None or NaN when not
    #                      set: county, place (codes), area (m2), soil, grams, make, model, year, yearly_loss,
    #                      parking_places; of a flat also parking and storage: amounts in its currency, on top of
    #                      `amounts` (D-170)
    amounts: pd.DataFrame  # item_id, date (datetime64), amount: the whole item, in its currency
    fx: pd.DataFrame  # currency, date (datetime64), mid: NBP rates of the items' currencies
    finishing: pd.DataFrame = field(  # `finishing_costs` that `amounts` already have in them from the first day
        default_factory=lambda: pd.DataFrame(columns=FINISHING_COLUMNS))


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
    finishing: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=FINISHING_COLUMNS))  # of the inputs

    @property
    def things(self) -> pd.Series:
        """The assets without the portfolio: what was typed in on "Majątek"."""
        return self.assets - self.portfolio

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
    """Where the change of the things typed in, after their debts, came from; the parts add up to `total` exactly
    (D-163, D-164). The portfolio is not in it."""

    total: float
    valuations: float  # property, land, cars, gold… worth more or less while held; the rates of debts
    traded: float  # things that appeared (+) or were sold (-), at their whole value, less `finishing`
    repaid: float  # debt repaid (+)
    borrowed: float  # new debts and balances that grew (-)
    finishing: float = 0.0  # what finishing the flats that appeared cost (`finishing_costs`)


# ------------------------------------------------------------------------------------------- load

ITEM_COLUMNS = ["id", "side", "name", "kind", "currency", "share", "since", "until", "linked_id", "method", "county",
                "place", "area", "soil", "grams", "make", "model", "year", "yearly_loss", "parking_places", "parking",
                "storage"]
TEXT_COLUMNS = ["kind", "linked_id", "county", "place", "soil", "make", "model"]
TYPED_EXTRAS = ["parking", "storage"]
EXTRA_COLUMNS = ["parking_places", *TYPED_EXTRAS]
NUMBER_COLUMNS = ["share", "area", "grams", "year", "yearly_loss", *EXTRA_COLUMNS]
AMOUNT_COLUMNS = ["item_id", "date", "amount"]


def load_wealth(db_path: Path) -> WealthInputs:
    """The items in the order of assets.yaml, their amounts and rates; all empty when the database predates them."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            items = pd.read_sql_query(f"SELECT {', '.join(ITEM_COLUMNS)} FROM wealth_items ORDER BY rowid", conn)
            amounts = pd.read_sql_query(
                f"SELECT {', '.join(AMOUNT_COLUMNS)}, note FROM wealth_amounts ORDER BY item_id, date", conn)
            fx = pd.read_sql_query("SELECT currency, date, mid FROM fx_rates WHERE currency IN "
                                   "(SELECT currency FROM wealth_items) ORDER BY currency, date", conn)
        except (sqlite3.OperationalError, pd.errors.DatabaseError):
            items, amounts = pd.DataFrame(columns=ITEM_COLUMNS), pd.DataFrame(columns=[*AMOUNT_COLUMNS, "note"])
            fx = pd.DataFrame(columns=["currency", "date", "mid"])
    for frame, columns in ((items, ["since", "until"]), (amounts, ["date"]), (fx, ["date"])):
        for column in columns:
            frame[column] = pd.to_datetime(frame[column])
    for column in TEXT_COLUMNS:  # None, not NaN
        items[column] = items[column].astype(object).where(items[column].notna(), None)
    amounts = amounts.astype({"amount": float})
    assets = amounts["item_id"].isin(items.loc[items["side"] == "asset", "id"])
    inputs = WealthInputs(items.astype(dict.fromkeys(NUMBER_COLUMNS, float)), amounts[AMOUNT_COLUMNS],
                          fx.astype({"mid": float}))
    return bought_finished(inputs, finishing_costs(amounts[assets]))


def wealth_version(db_path: Path) -> tuple:
    """Cheap fingerprint of the items and amounts, for UI caching next to `valuation.data_version`."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            rows = [conn.execute(f"SELECT {', '.join(ITEM_COLUMNS)} FROM wealth_items ORDER BY rowid").fetchall(),
                    conn.execute(f"SELECT {', '.join([*AMOUNT_COLUMNS, 'note'])} FROM wealth_amounts "
                                 "ORDER BY id").fetchall()]
        except sqlite3.OperationalError:
            return ()
    # The content itself: a corrected date or share changes neither the number of rows nor their sum. The notes too, as
    # they tell what finishing a flat cost.
    return (len(rows[0]), len(rows[1]), hashlib.sha256(repr(rows).encode()).hexdigest())


def with_appraisals(inputs: WealthInputs, appraisals: Mapping[str, Appraisal]) -> WealthInputs:
    """The inputs with the appraised amounts of the items that have them, and with what belongs to a flat added to each
    of its amounts. An item that could not be valued keeps the amounts typed in, so it is not dropped from the net worth
    without a word."""
    valued = {item_id: a.steps for item_id, a in appraisals.items() if not a.steps.empty}
    items = inputs.items[inputs.items[EXTRA_COLUMNS].notna().any(axis=1)]
    if not valued and items.empty:
        return inputs
    parking = {item_id: a.parking.steps for item_id, a in appraisals.items() if a.parking is not None}
    amounts = _replaced(inputs.amounts, valued)
    own = _by_day(amounts, "item_id", "amount")
    return replace(inputs, amounts=_replaced(amounts, {
        item.id: _with_extras(own[item.id], typed_extras(item), parking.get(item.id))
        for item in items.itertuples(index=False) if item.id in own}))


def _replaced(amounts: pd.DataFrame, by_item: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    """`amounts` with other ones (date, amount) for these items."""
    if not by_item:
        return amounts
    kept = amounts[~amounts["item_id"].isin(list(by_item))]
    steps = [frame.assign(item_id=item_id)[AMOUNT_COLUMNS] for item_id, frame in by_item.items()]
    return pd.concat([kept, *steps] if len(kept) else steps, ignore_index=True)


def typed_extras(item) -> float:
    """The amounts typed in for the parking places and the storage room of a flat, 0 without any."""
    return sum(float(value) for value in (item.parking, item.storage) if pd.notna(value))


def _with_extras(own: tuple[np.ndarray, np.ndarray], typed: float, parking: pd.DataFrame | None) -> pd.DataFrame:
    """The amounts of a flat with what belongs to it: `typed` on every day, `parking` as its prices moved. The first day
    stays the one of the flat. An amount of 0 says that nothing is left, so nothing is added to it."""
    days, amounts = own
    more = np.full(len(days), typed)
    if parking is not None and not parking.empty:
        steps = _days(parking["date"]), parking["amount"].to_numpy(dtype=float)
        every = np.union1d(days, steps[0][steps[0] > days[0]])
        days, amounts, more = every, _on_days(own, every), typed + _on_days(steps, every)
    dates = pd.DatetimeIndex(days.astype("datetime64[D]").astype("datetime64[ns]"))
    return pd.DataFrame({"date": dates, "amount": np.where(amounts > 0, amounts + more, amounts)})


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
                    pd.Series(assets - debts, calendar), warnings, inputs.finishing)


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


def finishing_costs(amounts: pd.DataFrame) -> pd.DataFrame:
    """What finishing each flat bought from a developer cost: the value once finished less the developer's price, told
    by the notes of the two amounts. For the whole flat, in its currency; nothing for a flat with only one of them.

    `amounts`: item_id, date, amount, note. The result: FINISHING_COLUMNS; `dated`: `finished_on` is a day the user
    gave, not one the app put there (D-174)."""
    rows = []
    for item_id, own in amounts.sort_values("date", kind="stable").groupby("item_id", sort=False):
        note = own["note"].fillna("").str.strip()
        shell = own[note.str.startswith(SHELL_NOTE)].tail(1)
        if shell.empty:
            continue
        finished = own[note.str.startswith(FINISHED_NOTE) & (own["date"] > shell["date"].iloc[0])].head(1)
        if len(finished) and finished["amount"].iloc[0] > shell["amount"].iloc[0]:
            before, after = shell.iloc[0], finished.iloc[0]
            rows.append((item_id, before["date"], before["amount"], after["date"], after["amount"],
                         after["amount"] - before["amount"], not note[after.name].startswith(UNDATED_NOTE)))
    return pd.DataFrame(rows, columns=FINISHING_COLUMNS)


def bought_finished(inputs: WealthInputs, finishing: pd.DataFrame) -> WealthInputs:
    """The inputs with each flat bought from a developer as if it had been bought finished, for the price with the works
    (D-174): every value from before the works ended has their cost in it, and the day they ended means nothing. A flat
    sold by that day was sold unfinished."""
    if finishing.empty:
        return inputs
    sold = finishing["item_id"].map(inputs.items.set_index("id")["until"])
    finishing = finishing[~(sold <= finishing["finished_on"])]
    amounts = inputs.amounts
    for flat in finishing.itertuples(index=False):
        own = amounts["item_id"] == flat.item_id
        before = own & (amounts["date"] < flat.finished_on) & (amounts["amount"] > 0)
        amounts = amounts.assign(amount=amounts["amount"].where(~before, amounts["amount"] + flat.cost))[
            ~(own & (amounts["date"] == flat.finished_on))]
    return replace(inputs, amounts=amounts, finishing=finishing)


def gains(nw: NetWorth) -> pd.Series:
    """What the things typed in gained or lost since the first of them, on every day (D-171): how their values moved
    while they were held, and what the rates did to the debts in other currencies. Money spent on them or on the debts
    is no gain, and neither is the price of a thing sold. The difference between two days is `Change.valuations`."""
    daily, calendar = nw.daily, nw.net.index
    by_day = np.zeros(len(calendar))
    if not daily.empty:
        item, value, fx = (daily[column].to_numpy() for column in ("item_id", "value_pln", "fx"))
        debt = (daily["side"] == "debt").to_numpy()
        same = item[1:] == item[:-1]  # the row before is the same item the day before
        share = value / fx  # the user's part, in the currency of the item
        moved = np.where(debt[1:], share[:-1] * (fx[:-1] - fx[1:]), value[1:] - value[:-1])
        np.add.at(by_day, calendar.get_indexer(daily["date"])[1:][same], moved[same].astype(float))
    return pd.Series(by_day.cumsum(), index=calendar)


def explain_change(nw: NetWorth, start: pd.Timestamp, end: pd.Timestamp) -> Change:
    """Of `nw.things` less the debts, from the close of `start` to the close of `end`. A start before the first of them
    measures from nothing, so the first ones count as bought and borrowed."""
    if nw.net.empty:
        return Change(0.0, 0.0, 0.0, 0.0, 0.0)
    end = min(pd.Timestamp(end).normalize(), nw.net.index[-1])
    start = min(pd.Timestamp(start).normalize(), end)
    own = nw.things - nw.debts
    total = float(own[end] - (own[start] if start >= own.index[0] else 0.0)) if end >= own.index[0] else 0.0

    daily = nw.daily  # item by item, day by day
    inside = ((daily["date"] >= start) & (daily["date"] <= end)).to_numpy()
    if not inside.any():
        return Change(total, 0.0, 0.0, 0.0, 0.0)
    day, amount, fx, value = (daily[column].to_numpy()[inside] for column in ("date", "amount", "fx", "value_pln"))
    item = pd.factorize(daily["item_id"])[0][inside]
    debt = (daily["side"] == "debt").to_numpy()[inside]
    same = item[1:] == item[:-1]  # the row before is the same item the day before
    first, last = np.append(True, ~same), np.append(~same, True)  # of each item in the period
    appeared, gone = first & (day > start.to_datetime64()), last & (day < end.to_datetime64())
    # An asset is held without gaps, so its first and last day in the period say everything.
    traded = float(value[appeared & ~debt].sum() - value[gone & ~debt].sum())
    # The works are a part of what a flat from a developer was bought for, told apart from the rest.
    cost = dict(zip(nw.finishing["item_id"], nw.finishing["cost"], strict=True))
    bought = daily[inside][appeared & (amount > 0)]
    put_in = float((bought["item_id"].map(cost).astype(float) * bought["value_pln"] / bought["amount"]).sum())
    # A debt: what changed the balance, at the day's rate. What the rate did to the balance before is in `gains`.
    share = value / fx  # the user's part of the balance, in its currency
    step = same & debt[1:]
    paid = np.where(step & (amount[1:] != amount[:-1]), share[:-1] - share[1:], 0.0) * fx[1:]
    borrowed = float(paid[paid < 0].sum() - value[appeared & debt].sum())
    gained = gains(nw)
    valuations = float(gained[end] - (gained[start] if start >= gained.index[0] else 0.0))
    return Change(total, valuations, traded - put_in, float(paid[paid > 0].sum()), borrowed, put_in)
