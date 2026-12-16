"""What to sell before the year ends to pay less PIT-38 (R-019, D-109): "Optymalizacja podatkowa".

Pure functions of their inputs, on top of the lot gains of `portfolio.tax`. Only regular accounts: IKE and IKZE pay no
capital-gains tax, so a loss there is worth nothing in PIT-38.

The year's result N is the net gain of the sales that settle in it plus the result at other brokers. Losses of the five
years before it reduce a positive N, the oldest first. Then:

- tax is due: sell losing positions until the taxable gain is gone;
- no tax is due and the oldest loss is about to expire: sell winning positions up to that loss, so their gain is free
  of tax and their cost starts again from today's price;
- otherwise nothing needs selling: a loss of this year waits for the next five.

Two ways to sell (`CHOSEN`, `FIFO`): XTB's mobile app closes a chosen position, whole; without a choice the oldest
shares of the instrument on that account go first.

An estimate, not tax advice. Not modelled: the 50 % a year limit (a loss up to 5 mln zł may be deducted at once), the
solidarity levy, commissions above XTB's free turnover.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime

import pandas as pd

from finance_analytics.market.settlement import last_sale, sale_possible
from finance_analytics.portfolio.tax import BELKA, pit38, wrapped

CHOSEN, FIFO = "chosen", "fifo"
LOSSES, GAINS, NOTHING = "losses", "gains", "nothing"  # what to look for (`need`)
LOSS_YEARS = 5  # a loss can be deducted in the five tax years after its own
FX_COST = 0.005  # XTB converts at its rate with 0.5 % on top, on the sale and again on the purchase
EPS = 0.005  # half a grosz

# Why a position is not in the proposal (`reason`).
LATE, NO_PRICE, WRONG_SIGN, TOO_COSTLY, TOO_BIG, NOT_NEEDED = (
    "late", "no_price", "wrong_sign", "too_costly", "too_big", "not_needed")


# --------------------------------------------------------------------------------- the tax year


def net_by_year(gains: pd.DataFrame) -> dict[int, float]:
    """Tax year -> net gain of the sales on regular accounts (`tax.lot_gains`)."""
    sold = gains[gains["realised"].astype(bool) & ~gains["wrapper"].map(wrapped)].dropna(subset=["gain_pln"])
    return {int(y): float(g) for y, g in sold.groupby("tax_year")["gain_pln"].sum().items()}


def carried_losses(by_year: dict[int, float], year: int) -> dict[int, float]:
    """What is left to deduct in `year` from the losses of each of the five years before it.

    Assumes every later gain was already reduced by the older losses, the oldest first and as much as possible.
    """
    left: dict[int, float] = {}
    for y in sorted(y for y in by_year if y < year):
        net = by_year[y]
        if net < 0:
            left[y] = -net
            continue
        for older in sorted(left):
            if y - older <= LOSS_YEARS:
                used = min(left[older], net)
                left[older] -= used
                net -= used
    return {y: round(left.get(y, 0.0), 2) for y in range(year - LOSS_YEARS, year)}


@dataclass(frozen=True)
class TaxYear:
    year: int
    realised: float  # net gain of the sales that settle in the year, regular accounts
    other: float = 0.0  # the result at other brokers, typed in
    losses: dict[int, float] = field(default_factory=dict)  # year of the loss -> what is left to deduct

    @property
    def net(self) -> float:
        return self.realised + self.other

    @property
    def expiring(self) -> float:
        """The loss that can be deducted this year for the last time."""
        return self.losses.get(self.year - LOSS_YEARS, 0.0)


@dataclass(frozen=True)
class Outcome:
    net: float  # the year's result, with the planned sales
    deducted: float  # older losses used
    taxable: float
    tax: float
    carried: float  # this year's loss and the older ones left for the next years
    lost: float  # the expiring loss nobody used

    @property
    def burden(self) -> float:
        """The tax, and the tax an expired loss would have saved later: what the sales are to make smaller."""
        return self.tax + BELKA * self.lost


def outcome(year: TaxYear, sold: float = 0.0) -> Outcome:
    """PIT-38 of the year when sales with a net gain of `sold` are added to it."""
    net = year.net + sold
    old = sum(year.losses.values())
    deducted = min(old, max(0.0, net))
    lost = max(0.0, year.expiring - deducted)  # the oldest loss is used first
    taxable = max(0.0, net - deducted)
    return Outcome(net=net, deducted=deducted, taxable=taxable, tax=pit38(taxable),
                   carried=max(0.0, -net) + old - deducted - lost, lost=lost)


def need(year: TaxYear) -> tuple[str, float]:
    """What to look for, and how much of it (zł): losses for the taxable gain, or gains for the expiring loss."""
    now = outcome(year)
    if now.taxable > EPS:
        return LOSSES, now.taxable
    if now.lost > EPS:
        return GAINS, year.expiring - year.net
    return NOTHING, 0.0


# --------------------------------------------------------------------------------- what can be sold


@dataclass(frozen=True)
class Lot:
    opened: pd.Timestamp
    volume: float
    value: float  # PLN
    gain: float  # PLN


@dataclass(frozen=True)
class Unit:
    """Something that can be sold: one position (`CHOSEN`), or an instrument on an account, oldest first (`FIFO`)."""

    id: str
    account_id: str
    symbol: str
    name: str
    lots: tuple[Lot, ...]  # oldest first
    converted: bool  # the account's currency is not the instrument's: buying back costs two conversions
    last_day: date  # the last session whose sales settle in the year
    possible: bool  # that session has not closed yet
    whole: bool  # sold as a whole (`CHOSEN`)

    @property
    def priced(self) -> bool:
        return all(math.isfinite(lot.gain) and math.isfinite(lot.value) for lot in self.lots)


@dataclass(frozen=True)
class Sale:
    unit: Unit
    volume: float
    value: float
    gain: float
    lots: int  # positions it touches
    partial: bool = False  # the last one only in part

    @property
    def cost(self) -> float:
        """Selling and buying back: two currency conversions, or nothing."""
        return 2 * FX_COST * self.value if self.unit.converted else 0.0

    def ratio(self, sign: int) -> float:
        """Loss (or gain) per złoty sold: the higher, the less has to be sold."""
        return sign * self.gain / self.value if self.value > 0 else math.inf


def units(gains: pd.DataFrame, method: str, year: int, now: datetime) -> list[Unit]:
    """Everything held on regular accounts, as it can be sold with `method`; `gains`: `tax.lot_gains` of today."""
    held = gains[~gains["realised"].astype(bool) & ~gains["wrapper"].map(wrapped)].sort_values("open_date",
                                                                                              kind="stable")
    groups: dict[str, list] = {}
    for number, row in enumerate(held.itertuples(index=False)):
        key = row.position_id if method == CHOSEN and pd.notna(row.position_id) else number
        groups.setdefault(f"{row.account_id}|{key if method == CHOSEN else row.symbol}", []).append(row)
    found = []
    for key, rows in groups.items():
        first = rows[0]
        found.append(Unit(
            id=key, account_id=first.account_id, symbol=first.symbol, name=first.name,
            lots=tuple(Lot(r.open_date, float(r.volume), float(r.revenue_pln), float(r.gain_pln)) for r in rows),
            converted=pd.notna(first.currency) and first.currency != first.account_currency,
            last_day=last_sale(first.symbol, year), possible=sale_possible(first.symbol, year, now),
            whole=method == CHOSEN))
    return found


def _sign(direction: str) -> int:
    return -1 if direction == LOSSES else 1


def sell_all(unit: Unit) -> Sale:
    return Sale(unit, sum(lot.volume for lot in unit.lots), sum(lot.value for lot in unit.lots),
                sum(lot.gain for lot in unit.lots), len(unit.lots))


def sell(unit: Unit, direction: str, limit: float | None = None) -> Sale | None:
    """The sale of `unit` that brings the most loss (or gain); None when none brings any.

    A position goes whole. With FIFO the sale may stop anywhere: at the oldest shares after which the summed result
    is best, or sooner, as soon as it reaches `limit`. Then the last position is sold in part, in whole shares when
    the instrument was only ever bought in whole shares.
    """
    sign = _sign(direction)
    if not unit.priced:
        return None
    if unit.whole:
        sale = sell_all(unit)
        return sale if sign * sale.gain > EPS else None
    best, running = None, (0.0, 0.0, 0.0)  # volume, value, gain of the lots before
    whole_shares = all(float(lot.volume).is_integer() for lot in unit.lots)
    for count, lot in enumerate(unit.lots, start=1):
        volume, value, gain = running
        after = (volume + lot.volume, value + lot.value, gain + lot.gain)
        if limit is not None and sign * after[2] > limit + EPS:
            part = (limit - sign * gain) / (sign * lot.gain)  # of this lot, to land on the limit
            if whole_shares:
                shares = part * lot.volume
                part = (math.ceil(shares - 1e-9) if direction == LOSSES else math.floor(shares + 1e-9)) / lot.volume
            cut = Sale(unit, volume + part * lot.volume, value + part * lot.value, gain + part * lot.gain, count,
                       partial=part < 1)
            return cut if part > 0 and sign * cut.gain > EPS else best
        running = after
        if sign * after[2] > EPS and (best is None or sign * after[2] > sign * best.gain + EPS):
            best = Sale(unit, *after, count)
    return best


def _worth(sale: Sale, direction: str, left: float) -> bool:
    return BELKA * min(_sign(direction) * sale.gain, left) > sale.cost + EPS


def propose(candidates: Iterable[Unit], direction: str, amount: float) -> list[str]:
    """Ids of the units to sell so that their losses (or gains) reach `amount` with as little selling as possible.

    The highest loss per złoty sold first; when that one would close the gap, the cheapest that closes it. A sale
    whose tax saving does not cover buying the position back is left out. Gains never go above `amount`: the rest of
    them would be taxed or use up losses that can wait.
    """
    if direction == NOTHING:
        return []
    sign = _sign(direction)
    pool = [u for u in candidates if u.possible]
    chosen: list[Sale] = []
    left = amount
    while left > EPS:
        taken = {s.unit.id for s in chosen}
        options = [s for s in (sell(u, direction, left) for u in pool if u.id not in taken)
                   if s is not None and _worth(s, direction, left)]
        if direction == GAINS:
            options = [s for s in options if s.gain <= left + EPS]
        if not options:
            break
        pick = max(options, key=lambda s: s.ratio(sign))
        if sign * pick.gain >= left - EPS:
            pick = min((s for s in options if sign * s.gain >= left - EPS), key=lambda s: s.value)
        chosen.append(pick)
        left -= sign * pick.gain
    for sale in sorted(chosen, key=lambda s: s.ratio(sign)):  # the last pick may have made an earlier one needless
        if sum(sign * s.gain for s in chosen if s is not sale) >= amount - EPS:
            chosen = [s for s in chosen if s is not sale]
    return [s.unit.id for s in chosen]


def sales(candidates: Iterable[Unit], picked: Iterable[str], direction: str, amount: float) -> list[Sale]:
    """The sales of the picked units. With FIFO each one stops when `amount` is reached; a unit that cannot help
    (picked by hand) is sold whole, and what it adds to the tax is covered by the others."""
    sign = _sign(direction)
    wanted = set(picked)
    chosen = [u for u in candidates if u.id in wanted and u.priced]
    best = {u.id: sell(u, direction) for u in chosen} if direction != NOTHING else {}
    done = [sell_all(u) for u in chosen if best.get(u.id) is None]
    left = amount - sum(sign * s.gain for s in done)
    useful = sorted((s for s in best.values() if s is not None), key=lambda s: -s.ratio(sign))
    for sale in useful:
        done.append((sell(sale.unit, direction, left) or sale) if left > EPS else sale)
        left -= sign * done[-1].gain
    return done


def savings(year: TaxYear, planned: Iterable[Sale]) -> list[float]:
    """What each sale takes off the burden, in their order, so the parts add up to the whole."""
    parts, sold, before = [], 0.0, outcome(year).burden
    for sale in planned:
        sold += sale.gain
        after = outcome(year, sold).burden
        parts.append(before - after)
        before = after
    return parts


def reason(unit: Unit, direction: str, amount: float) -> str:
    """Why `unit` is not in the proposal."""
    if not unit.priced:
        return NO_PRICE
    if not unit.possible:
        return LATE
    if direction == NOTHING:
        return NOT_NEEDED
    sale = sell(unit, direction, amount)
    if sale is None:
        return WRONG_SIGN
    if direction == GAINS and sale.gain > amount + EPS:
        return TOO_BIG
    return NOT_NEEDED if _worth(sale, direction, amount) else TOO_COSTLY
