"""What to sell before the year ends to pay less PIT-38 (R-019, D-109): "Optymalizacja podatkowa".

Pure functions of their inputs, on top of the lot gains of `portfolio.tax`. Only regular accounts: IKE and IKZE pay no
capital-gains tax, so a loss there is worth nothing in PIT-38.

The year's result N is the net gain of the sales that settle in it plus the result at other brokers. Losses of the five
years before it reduce a positive N, the oldest first. Then:

- tax is due: sell losing positions until the taxable gain is gone;
- no tax is due and the oldest loss is about to expire: sell winning positions up to that loss, so their gain is free
  of tax and their cost starts again from today's price;
- otherwise nothing needs selling: a loss of this year waits for the next five.

Never more than needed is sold: a sale stops at the share that closes the gap (D-112). An order for a number of shares
takes the oldest ones of the instrument on that account, so which position can be sold in part depends on the way to
sell:

- `CHOSEN`: XTB's mobile app also closes a position you point at, but only whole. So a position can be sold in part
  when every older one of the same instrument on the account is sold too; otherwise it goes whole.
- `FIFO`: only orders for a number of shares, so the sale runs from the oldest position on and may stop anywhere.

An estimate, not tax advice. Not modelled: the 50 % a year limit (a loss up to 5 mln zł may be deducted at once), the
solidarity levy, commissions above XTB's free turnover.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable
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
FRACTION = 1e-4  # the smallest part of a share XTB trades
SMALL = 10.0  # zł of tax: what a sale in whole shares leaves unused below this is not worth another order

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
    lots: tuple[Lot, ...]  # oldest first; one with `CHOSEN`
    converted: bool  # the account's currency is not the instrument's: buying back costs two conversions
    last_day: date  # the last session whose sales settle in the year
    possible: bool  # that session has not closed yet
    older: tuple[str, ...] = ()  # ids of the older positions an order for a number of shares would take first
    fractional: bool = False  # the instrument was bought in parts of a share, so it can be sold so

    @property
    def priced(self) -> bool:
        return all(math.isfinite(lot.gain) and math.isfinite(lot.value) for lot in self.lots)

    @property
    def volume(self) -> float:
        return sum(lot.volume for lot in self.lots)

    def divisible(self, sold: Collection[str]) -> bool:
        """Whether a part of it can be sold when the units `sold` are sold whole."""
        return all(i in sold for i in self.older)


@dataclass(frozen=True)
class Sale:
    unit: Unit
    volume: float
    value: float
    gain: float
    lots: int  # positions it touches

    @property
    def share(self) -> float:
        """The part of the unit that is sold, 1 for all of it."""
        return self.volume / self.unit.volume

    @property
    def partial(self) -> bool:
        return self.share < 1 - 1e-9

    @property
    def cost(self) -> float:
        """Selling and buying back: two currency conversions, or nothing."""
        return 2 * FX_COST * self.value if self.unit.converted else 0.0

    def ratio(self, sign: int) -> float:
        """Loss (or gain) per złoty sold: the higher, the less has to be sold."""
        return sign * self.gain / self.value if self.value > 0 else math.inf


def units(gains: pd.DataFrame, method: str, year: int, now: datetime) -> list[Unit]:
    """Everything held on regular accounts, as it can be sold with `method`; `gains`: `tax.lot_gains` of today.

    Positions of one day keep the order of `gains`, which is the order they were opened in.
    """
    held = gains[~gains["realised"].astype(bool) & ~gains["wrapper"].map(wrapped)].sort_values("open_date",
                                                                                              kind="stable")
    fractional = {r.symbol for r in held.itertuples(index=False) if not float(r.volume).is_integer()}
    groups: dict[str, list] = {}
    older: dict[str, tuple[str, ...]] = {}
    before: dict[tuple[str, str], list[str]] = {}
    for number, row in enumerate(held.itertuples(index=False)):
        if method == FIFO:
            key = f"{row.account_id}|{row.symbol}"
        else:
            key = f"{row.account_id}|{row.position_id if pd.notna(row.position_id) else number}"
            same = before.setdefault((row.account_id, row.symbol), [])
            older[key] = tuple(same)
            same.append(key)
        groups.setdefault(key, []).append(row)
    found = []
    for key, rows in groups.items():
        first = rows[0]
        found.append(Unit(
            id=key, account_id=first.account_id, symbol=first.symbol, name=first.name,
            lots=tuple(Lot(r.open_date, float(r.volume), float(r.revenue_pln), float(r.gain_pln)) for r in rows),
            converted=pd.notna(first.currency) and first.currency != first.account_currency,
            last_day=last_sale(first.symbol, year), possible=sale_possible(first.symbol, year, now),
            older=older.get(key, ()), fractional=first.symbol in fractional))
    return found


def _sign(direction: str) -> int:
    return -1 if direction == LOSSES else 1


def sell_all(unit: Unit) -> Sale:
    return Sale(unit, unit.volume, sum(lot.value for lot in unit.lots), sum(lot.gain for lot in unit.lots),
                len(unit.lots))


def sell(unit: Unit, direction: str, limit: float | None = None) -> Sale | None:
    """The sale of `unit` that brings the most loss (or gain); None when none brings any.

    It starts with the oldest shares and stops where the summed result is best, or sooner, as soon as it reaches
    `limit` (only for a unit that is `divisible`). There it stops at a whole share, or at XTB's smallest part of one
    when the instrument was bought in parts: the first that covers a loss, the last that keeps a gain within it.
    """
    sign = _sign(direction)
    if not unit.priced:
        return None
    best, running = None, (0.0, 0.0, 0.0)  # volume, value, gain of the lots before
    step = FRACTION if unit.fractional else 1.0
    for count, lot in enumerate(unit.lots, start=1):
        volume, value, gain = running
        after = (volume + lot.volume, value + lot.value, gain + lot.gain)
        if limit is not None and sign * after[2] > limit + EPS:
            steps = (volume + (limit - sign * gain) / (sign * lot.gain) * lot.volume) / step
            target = (math.ceil(steps - 1e-6) if direction == LOSSES else math.floor(steps + 1e-6)) * step
            part = min(1.0, (target - volume) / lot.volume)  # of this lot
            cut = Sale(unit, volume + part * lot.volume, value + part * lot.value, gain + part * lot.gain, count)
            return cut if part > 0 and sign * cut.gain > EPS else best
        running = after
        if sign * after[2] > EPS and (best is None or sign * after[2] > sign * best.gain + EPS):
            best = Sale(unit, *after, count)
    return best


def _worth(sale: Sale, direction: str, left: float) -> bool:
    return BELKA * min(_sign(direction) * sale.gain, left) > sale.cost + EPS


def propose(candidates: Iterable[Unit], direction: str, amount: float) -> list[str]:
    """Ids of the units to sell so that their losses (or gains) reach `amount` with as little selling as possible;
    `sales` says how much of each.

    The highest loss per złoty sold first; when that one would close the gap, the one that closes it with the least
    selling, in part where that is possible. A sale whose tax saving does not cover buying the position back is left
    out. Gains never go above `amount`: the rest of them would be taxed or use up losses that can wait.
    """
    if direction == NOTHING:
        return []
    sign = _sign(direction)
    pool = [u for u in candidates if u.possible]
    chosen: list[Sale] = []
    left = amount
    while left > EPS:
        taken = {s.unit.id: s.partial for s in chosen}
        gone = {i for i, partial in taken.items() if not partial}
        options = [s for s in (sell(u, direction, left if u.divisible(gone) else None)
                               for u in pool if u.id not in taken)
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
        if pick.partial and BELKA * left < SMALL:  # gains stop at the share before the limit
            break
    ids = [s.unit.id for s in chosen]
    if direction == LOSSES:
        return _needed(pool, ids, amount)
    while sum(s.gain for s in sales(pool, ids, direction, amount)) > amount + EPS:
        ids.pop()  # the last one left no room for a share of another
    return ids


def _needed(pool: list[Unit], ids: list[str], amount: float) -> list[str]:
    """`ids` without the losses a later pick made needless, as long as the others need not sell more for it."""
    mine = [u for u in pool if u.id in ids]
    plan = sales(mine, ids, LOSSES, amount)
    for sale in sorted(plan, key=lambda s: s.ratio(-1)):
        fewer = [i for i in ids if i != sale.unit.id]
        other = sales(mine, fewer, LOSSES, amount)
        if (-sum(s.gain for s in other) >= amount - EPS
                and sum(s.value for s in other) <= sum(s.value for s in plan) + EPS):
            ids, plan = fewer, other
    return ids


def sales(candidates: Iterable[Unit], picked: Iterable[str], direction: str, amount: float) -> list[Sale]:
    """The sales of the picked units, each no bigger than `amount` needs.

    Those that can only go whole count first, then the divisible ones cover what is left, the most loss per złoty
    first. A unit that cannot help (picked by hand) is sold whole, and what it adds to the tax is covered by the
    others; one picked by hand when nothing is left to cover is sold whole too.
    """
    sign = _sign(direction)
    wanted = set(picked)
    chosen = [u for u in candidates if u.id in wanted and u.priced]
    best = {u.id: sell(u, direction) for u in chosen} if direction != NOTHING else {}
    whole = [sell_all(u) for u in chosen if best.get(u.id) is None]
    useful = sorted((s for s in best.values() if s is not None), key=lambda s: -s.ratio(sign))
    total = sum(sign * s.gain for s in whole + useful)
    ids = {u.id for u in chosen}
    flexible: dict[tuple[str, str], list[Sale]] = {}
    for sale in useful:
        if sale.unit.divisible(ids):
            flexible.setdefault((sale.unit.account_id, sale.unit.symbol), []).append(sale)
    cut = set()  # one per instrument and account, as the older ones have to be gone
    for group in flexible.values():
        enough = [s for s in group if sign * s.gain > total - amount + EPS]
        last = enough[-1] if enough else max(group, key=lambda s: sign * s.gain)
        cut.add(last.unit.id)  # the least loss per złoty, if selling less of it alone takes the excess away
    left = amount - total + sum(sign * s.gain for s in useful if s.unit.id in cut)
    done = []
    for sale in useful:
        if sale.unit.id in cut:
            if left > EPS:
                sale = sell(sale.unit, direction, left) or sale
            left -= sign * sale.gain
        done.append(sale)
    return whole + done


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
    if sell(unit, direction) is None:
        return WRONG_SIGN
    sale = sell(unit, direction, amount if unit.divisible(()) else None)
    if sale is None or (direction == GAINS and sale.gain > amount + EPS):
        return TOO_BIG
    return NOT_NEEDED if _worth(sale, direction, amount) else TOO_COSTLY
