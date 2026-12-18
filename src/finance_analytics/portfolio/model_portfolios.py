"""Model portfolios (D-116): today's allocation against a model.

The 15 asset classes of the source calculator, plus crypto (D-118), overlap: a class can lie inside a wider one
(akcje USA inside rynki rozwinięte inside akcje globalne). `PARENT` gives the next wider class and `GROUP` the group
of five that ranks the models: the calculator's four and crypto, which none of its models holds. XTB instruments get
their class at sync (`sources.instruments.model_class`, stored in `instruments.model_class`); treasury bonds and cash
get it here, from the series and the kind of row.

Then, for a model:
- `map_to_model` counts each class held in the model's classes: in the nearest one that contains it, global equities
  split 90/10 into developed and emerging, otherwise approximately in the model's classes of the same group, or
  "Poza modelem";
- `group_distance` (it ranks the models) and `class_distance`: the part of the portfolio that would have to move;
- `gaps`: what is missing per class, as a shift (sell and buy), by buying only, and for a deposit of a given amount.

Pure functions of their inputs. Amounts in PLN, shares and weights as fractions.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pandas as pd

from finance_analytics.portfolio.bonds import TYPES as BOND_TYPES

if TYPE_CHECKING:
    from finance_analytics.sources.model_portfolios import ModelPortfolio

EQUITIES, BONDS, GOLD_COMMODITIES, CASH, CRYPTO = "equities", "bonds", "gold_commodities", "cash", "crypto"
GROUPS = (EQUITIES, BONDS, GOLD_COMMODITIES, CASH, CRYPTO)

# Class key -> its group, in the calculator's order, then crypto (D-118): a class and a group of its own.
GROUP: dict[str, str] = {
    "equity_global": EQUITIES,
    "equity_developed": EQUITIES,
    "equity_emerging": EQUITIES,
    "equity_us": EQUITIES,
    "equity_pl": EQUITIES,
    "bonds_global": BONDS,
    "bonds_us": BONDS,
    "bonds_us_long": BONDS,
    "bonds_us_mid": BONDS,
    "bonds_pl": BONDS,
    "edo": BONDS,
    "gold": GOLD_COMMODITIES,
    "commodities": GOLD_COMMODITIES,
    "deposit": CASH,
    "us_bills": CASH,
    "crypto": CRYPTO,
}
MODEL_CLASSES = tuple(GROUP)
# The next wider class; the widest class of a group, and a class that stands alone, have none.
PARENT: dict[str, str] = {
    "equity_developed": "equity_global",
    "equity_emerging": "equity_global",
    "equity_us": "equity_developed",
    "equity_pl": "equity_emerging",  # Poland is an emerging market by MSCI
    "bonds_us": "bonds_global",
    "bonds_us_long": "bonds_us",
    "bonds_us_mid": "bonds_us",
    "bonds_pl": "bonds_global",
    "edo": "bonds_global",
}
NO_CLASS = "none"  # the override that leaves an instrument without a class ("Bez klasy")
CASH_CLASS = "deposit"  # cash at the broker and at banks
UNCLASSED = "unclassed"  # a holding without a class ("Bez klasy"): always a difference
OUTSIDE = "outside"  # a holding of a group the model does not have ("Poza modelem")
OUTSIDE_PREFIX = f"{OUTSIDE}:"  # a row of `expand_outside`: "outside:<class held>"
# A wide class against a model with its narrower parts only: fixed shares, about MSCI ACWI.
LOOK_THROUGH = {"equity_global": {"equity_developed": 0.9, "equity_emerging": 0.1}}
# How a holding class was counted in a model's class (`Mapped.counted["how"]`).
HOW_CLASS, HOW_SPLIT, HOW_GROUP, HOW_OUTSIDE, HOW_UNCLASSED = "class", "split", "group", "outside", "unclassed"
EPS = 1e-9


def ancestors(model_class: str) -> list[str]:
    """The class itself, then each wider class up to the widest of its group."""
    chain = [model_class]
    while chain[-1] in PARENT:
        chain.append(PARENT[chain[-1]])
    return chain


def bond_class(series: str) -> str | None:
    """A retail treasury bond by the type in its series (D-026): indexed to inflation counts as EDO (the calculator
    itself counts the years before EDO on older four-year indexed bonds), fixed and floating ones as Polish bonds."""
    kind = BOND_TYPES.get(series[:3].upper())
    if kind is None:
        return None
    return "edo" if kind.index == "cpi" else "bonds_pl"


# ------------------------------------------------------------------------------------------ today's holdings


def classify_rows(rows: pd.DataFrame, instrument_classes: Mapping[str, str | None],
                  bank_accounts: frozenset[str] = frozenset(), *, bank_cash: bool = False) -> pd.DataFrame:
    """Today's valuation rows (`kind`, `account_id`, `symbol`, `value_pln`) with the class each counts in
    (`model_class`, UNCLASSED for none): an XTB position by `instrument_classes` (symbol -> class), a bond by its
    series, cash as a deposit. The bank accounts' cash is left out unless `bank_cash` (the models leave out the
    emergency fund, D-102); rows worth nothing are dropped."""
    if not bank_cash:
        rows = rows[~((rows["kind"] == "cash") & rows["account_id"].isin(bank_accounts))]
    rows = rows[rows["value_pln"].abs() > EPS]

    def one(kind: str, symbol: str) -> str | None:
        if kind == "cash":
            return CASH_CLASS
        if kind == "bond":
            return bond_class(symbol)
        return instrument_classes.get(symbol)

    classes = [one(kind, symbol) or UNCLASSED for kind, symbol in zip(rows["kind"], rows["symbol"], strict=True)]
    return rows.assign(model_class=classes)


def class_values(classified: pd.DataFrame) -> pd.Series:
    """PLN per class held, in the order of `MODEL_CLASSES`, then UNCLASSED."""
    sums = classified.groupby("model_class")["value_pln"].sum()
    order = [c for c in (*MODEL_CLASSES, UNCLASSED) if c in sums.index and abs(sums[c]) > EPS]
    return sums.reindex(order).astype(float).rename_axis("model_class")


# ---------------------------------------------------------------------------------------- against one model


@dataclass(frozen=True)
class Mapped:
    """The portfolio counted in a model's classes."""

    values: pd.Series  # PLN per model class in the model's order (0 when nothing counts in it), then OUTSIDE, UNCLASSED
    counted: pd.DataFrame  # holding_class, model_class, value_pln, how (HOW_*): how each class held was counted

    @property
    def total(self) -> float:
        return float(self.values.sum())


def _targets(holding: str, weights: Mapping[str, float]) -> list[tuple[str, float, str]]:
    """The model classes a class held counts in: (model class, share of the holding, how)."""
    if holding == UNCLASSED:
        return [(UNCLASSED, 1.0, HOW_UNCLASSED)]
    nearest = next((c for c in ancestors(holding) if c in weights), None)
    if nearest:
        return [(nearest, 1.0, HOW_CLASS)]
    split = LOOK_THROUGH.get(holding)
    if split and all(c in weights for c in split):
        return [(c, share, HOW_SPLIT) for c, share in split.items()]
    group = {c: w for c, w in weights.items() if GROUP[c] == GROUP[holding]}
    if group:
        total = sum(group.values())
        return [(c, w / total, HOW_GROUP) for c, w in group.items()]
    return [(OUTSIDE, 1.0, HOW_OUTSIDE)]


def map_to_model(values: pd.Series, weights: Mapping[str, float]) -> Mapped:
    """`values` (PLN per class held, `class_values`) counted in the classes of a model with these `weights`."""
    records = [(holding, target, float(value) * share, how)
               for holding, value in values.items() for target, share, how in _targets(str(holding), weights)]
    counted = pd.DataFrame(records, columns=["holding_class", "model_class", "value_pln", "how"])
    sums = counted.groupby("model_class")["value_pln"].sum()
    order = list(weights) + [c for c in (OUTSIDE, UNCLASSED) if c in sums.index]
    return Mapped(values=sums.reindex(order, fill_value=0.0).astype(float).rename_axis("model_class"), counted=counted)


def _distance(own: pd.Series, model: pd.Series) -> float:
    return float(0.5 * own.sub(model, fill_value=0.0).abs().sum())


def group_distance(values: pd.Series, weights: Mapping[str, float]) -> float:
    """The part of the portfolio that would have to move between the five groups (and out of "Bez klasy") to have
    the model's shares of them; NaN for a portfolio worth nothing."""
    total = float(values.sum())
    if total <= EPS:
        return math.nan
    own = values.groupby(lambda c: GROUP.get(c, c)).sum() / total  # UNCLASSED is a group of its own
    model = pd.Series(dict(weights), dtype=float).groupby(lambda c: GROUP[c]).sum()
    return _distance(own, model)


def class_distance(mapped: Mapped, weights: Mapping[str, float]) -> float:
    """The same over the model's classes, with OUTSIDE and UNCLASSED at 0 % in the model."""
    if mapped.total <= EPS:
        return math.nan
    return _distance(mapped.values / mapped.total, pd.Series(dict(weights), dtype=float))


def ranking(values: pd.Series, models: Sequence[ModelPortfolio]) -> pd.DataFrame:
    """Every model by its distance from the portfolio, closest first (then by the distance over its classes, then in
    the given order): key, name, profile, distance, class_distance."""
    rows = []
    for model in models:
        mapped = map_to_model(values, model.weights)
        rows.append((model.key, model.name, model.profile, group_distance(values, model.weights),
                     class_distance(mapped, model.weights)))
    frame = pd.DataFrame(rows, columns=["key", "name", "profile", "distance", "class_distance"])
    return frame.sort_values(["distance", "class_distance"], kind="stable").reset_index(drop=True)


def expand_outside(frame: pd.DataFrame, counted: pd.DataFrame) -> pd.DataFrame:
    """`frame`, one row per row of `Mapped.values` (e.g. `Gaps.table`), with its OUTSIDE row split into one row per
    class held that counted there, keyed `outside:<class>` in the order of `MODEL_CLASSES`: what the model lacks, by
    name (cash, gold…). Each new row is the OUTSIDE row scaled by that class's part of it, which is exact: the model
    holds none of it, so the share, the difference, the shift and the value follow the value, and buying and the
    deposit are 0."""
    if OUTSIDE not in frame.index:
        return frame
    parts = counted[counted["model_class"] == OUTSIDE].groupby("holding_class")["value_pln"].sum()
    parts = parts.reindex([c for c in MODEL_CLASSES if c in parts.index])
    whole = float(parts.sum())
    if abs(whole) <= EPS or len(parts) == 0:
        return frame
    row = frame.loc[OUTSIDE]
    split = pd.DataFrame([row * (float(v) / whole) for v in parts], index=[OUTSIDE_PREFIX + c for c in parts.index])
    at = list(frame.index).index(OUTSIDE)
    return pd.concat([frame.iloc[:at], split, frame.iloc[at + 1:]]).rename_axis(frame.index.name)


# ---------------------------------------------------------------------------------------- what is missing


@dataclass(frozen=True)
class Gaps:
    """What is missing to have the model, per row of `Mapped.values`."""

    table: pd.DataFrame  # value, share, target, diff (share - target), shift, buy, deposit; PLN and fractions
    total: float  # the portfolio's value
    buy_total: float  # what buying only costs
    from_cash: float  # the part of it the cash outside the model pays
    new_money: float  # the rest: money to add
    deposit: float  # the amount split in the `deposit` column


def gaps(mapped: Mapped, weights: Mapping[str, float], deposit: float = 0.0) -> Gaps:
    """What is missing to have the model, three ways:

    - `shift`: (model share - share) x value: sell what is over, buy what is under; the two sum to zero, and
      OUTSIDE and UNCLASSED are sold whole;
    - `buy`, buying only: the smallest total T of the model's classes at which nothing must be sold,
      T = max(value / model share), but at least what they hold plus the cash outside the model, which pays for the
      purchases first (cash is spent, not sold); buy model share x T - value. OUTSIDE and UNCLASSED stay;
    - `deposit`: an amount split in proportion to what each class lacks at the new total of the model's classes, so
      no class goes past its share (which brings the portfolio as close to the model as that amount can).
    """
    values = mapped.values
    total = mapped.total
    target = pd.Series(dict(weights), dtype=float).reindex(values.index, fill_value=0.0)
    share = values / total if total > EPS else values * math.nan
    held = values.reindex(list(weights)).clip(lower=0.0)
    w = target.reindex(list(weights))
    counted = mapped.counted
    idle = float(counted.loc[(counted["holding_class"] == CASH_CLASS) & (counted["model_class"] == OUTSIDE),
                             "value_pln"].sum())
    idle = max(idle, 0.0)
    level = max(float((held / w).max()), float(held.sum()) + idle)
    buy = (w * level - held).clip(lower=0.0).reindex(values.index, fill_value=0.0)
    new_total = float(held.sum()) + deposit
    lack = (w * new_total - held).clip(lower=0.0)
    split = deposit * lack / lack.sum() if deposit > 0 and lack.sum() > EPS else lack * 0.0
    table = pd.DataFrame({
        "value": values, "share": share, "target": target, "diff": share - target, "shift": target * total - values,
        "buy": buy, "deposit": split.reindex(values.index, fill_value=0.0),
    })
    buy_total = float(buy.sum())
    from_cash = min(idle, buy_total)
    return Gaps(table=table, total=total, buy_total=buy_total, from_cash=from_cash, new_money=buy_total - from_cash,
                deposit=deposit)
