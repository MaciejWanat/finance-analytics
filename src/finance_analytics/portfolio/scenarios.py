"""Section A of "Co by było, gdyby…" (D-099, D-104): the same money in other investments.

One shadow portfolio per alternative. On its first day it holds the alternative worth the investments' value; every
later deposit buys it on its day and every withdrawal sells it. A withdrawal larger than the shadow sells all of it
and leaves the rest as a debt at 0 %, which later deposits repay first (D-099). Shadows are computed per account and
summed, so the IKE/IKZE rules of "Na rękę" apply to every alternative (D-100).

Alternatives:
- a price series in PLN (the S&P 500, MSCI World and WIG20TR at NBP rates, gold from NBP): units bought and sold at
  the day's close, FIFO lots for the tax;
- treasury bonds of one type: each deposit buys the series on sale in its month, in fractions of a bond; a withdrawal
  redeems the oldest lots early, with the fee and the tax of D-026; coupons and redemptions buy the current series of
  the same type at once;
- "Skarpeta": the money kept at 0 %.

An alternative whose data start later than the period starts on its first day with data, with the investments'
value that day (D-099, D-104). Pure functions; no database, no network.
"""

from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cached_property

import numpy as np
import pandas as pd

from finance_analytics.portfolio import bonds as bond_math
from finance_analytics.portfolio import tax as tax_rules
from finance_analytics.portfolio.benchmark import BENCHMARK_TICKER
from finance_analytics.portfolio.returns import MIN_CAPITAL

MSCI_WORLD_TICKER = "IWDA.L"  # iShares Core MSCI World, accumulating, USD (D-104)
WIG20TR_TICKER = "ETFBW20TR.WA"  # Beta ETF WIG20TR, PLN (D-104)
REFERENCE_TICKERS = (MSCI_WORLD_TICKER, WIG20TR_TICKER)  # fetched with the portfolio's tickers (market.update)
GOLD_TICKER = "XAU.NBP"  # the NBP gold price, PLN per 1 g, kept in `prices` (market.nbp, D-104)
# The first day each series has at its source (D-104). A local series that starts more than a week after this and
# after the period's start lacks its older quotes: they were not downloaded yet (D-106).
LISTED = {
    BENCHMARK_TICKER: date(1988, 1, 4),
    MSCI_WORLD_TICKER: date(2009, 9, 25),
    WIG20TR_TICKER: date(2019, 1, 7),
    GOLD_TICKER: date(2013, 1, 2),
}
MISSING_AFTER = timedelta(days=7)  # weekends and holidays before the first quote are not a gap

PORTFOLIO, SP500, MSCI, WIG20TR, GOLD, BONDS, SOCK = "portfolio", "sp500", "msci", "wig20tr", "gold", "bonds", "sock"
LINES = (PORTFOLIO, SP500, MSCI, WIG20TR, GOLD, BONDS, SOCK)  # fixed order: each line keeps its colour (D-099)
REAL, AFTER_TAX = "real", "after_tax"  # "Rzeczywistość" and "Na rękę" (D-100)
EPS = 1e-9


@dataclass(frozen=True)
class Shadow:
    """One alternative from its first day: value per day (PLN), and at the end the tax of selling it (D-100)."""

    value: pd.Series
    tax: float = 0.0
    max_debt: float = 0.0  # the largest debt it ran into (0 when the money always sufficed)
    fx_daily: pd.Series | None = None  # the part of each day's change that came from the exchange rate (PLN)
    note: str | None = None
    history_missing: bool = False  # starts later because older quotes are not in the data, not because of the series
    # What one złoty put into it on its first day is worth, by day: its TWR is growth − 1 (D-141). None for the
    # portfolio, whose TWR comes from its own values and flows (`returns.twr_index`).
    growth: pd.Series | None = None

    @property
    def start(self) -> pd.Timestamp:
        return self.value.index[0]

    @property
    def end_value(self) -> float:
        """The value at the end, less the tax with "Na rękę"."""
        return float(self.value.iloc[-1]) - self.tax


# ------------------------------------------------------------------------------------ inputs


def account_values(daily: pd.DataFrame, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """calendar x account_id: each account's value (PLN) per day, zero where it held nothing."""
    wide = daily.pivot_table(index="date", columns="account_id", values="value_pln", aggfunc="sum")
    return wide.reindex(calendar).fillna(0.0)


def _events(flows: pd.DataFrame, calendar: pd.DatetimeIndex, start: pd.Timestamp) -> dict[str, list[tuple[int, float]]]:
    """account_id -> [(day index, net amount)] of the flows after `start`, one per day."""
    inside = flows[(flows["date"] > start) & (flows["date"] <= calendar[-1])]
    if inside.empty:
        return {}
    net = inside.groupby(["account_id", "date"])["amount_pln"].sum()
    out: dict[str, list[tuple[int, float]]] = {}
    for (account, day), amount in net.items():
        if abs(amount) > EPS:
            out.setdefault(account, []).append((calendar.get_loc(day), float(amount)))
    return out


def _start_values(values: pd.DataFrame, flows: pd.DataFrame, start: pd.Timestamp) -> dict[str, float]:
    """The money each account starts with: its value on `start`; on the first day of the history the money put in that
    day, as in the portfolio's own result (`returns.opening_capital`, D-126)."""
    row = values.loc[start]
    if start == values.index[0]:
        paid = flows[flows["date"] <= start].groupby("account_id")["amount_pln"].sum()
        if paid.sum() > MIN_CAPITAL:
            row = paid
    return {account: float(v) for account, v in row.items() if abs(v) > EPS}


def _accounts(start_values: dict[str, float], events: dict[str, list]) -> list[str]:
    return sorted(set(start_values) | set(events))


# -------------------------------------------------------------------------- priced shadows


@dataclass
class _Lot:
    units: float
    cost: float  # PLN paid for the units still held
    day: int  # calendar index of the purchase


def _priced_account(price: np.ndarray, first: int, start_value: float, events: list[tuple[int, float]]):
    """Units, debt and lots of one account's shadow. `price`: PLN per unit on every day from `first`."""
    n = len(price)
    units, debt = np.zeros(n), np.zeros(n)
    lots: deque[_Lot] = deque()
    held, owed, worst = 0.0, max(0.0, -start_value), max(0.0, -start_value)
    if start_value > EPS:
        held = start_value / price[first]
        lots.append(_Lot(held, start_value, first))
    current = first
    for i, amount in events:
        units[current:i], debt[current:i] = held, owed
        current = i
        p = price[i]
        if amount > 0:
            repay = min(owed, amount)
            owed -= repay
            rest = amount - repay
            if rest > EPS:
                held += rest / p
                lots.append(_Lot(rest / p, rest, i))
            continue
        wanted = -amount
        if wanted <= held * p + EPS:
            sell = min(held, wanted / p)
            held -= sell
            while sell > EPS and lots:  # FIFO: the oldest units are sold first
                lot = lots[0]
                part = min(lot.units, sell)
                lot.cost -= lot.cost * part / lot.units
                lot.units -= part
                sell -= part
                if lot.units <= EPS:
                    lots.popleft()
        else:
            owed += wanted - held * p
            held = 0.0
            lots.clear()
        worst = max(worst, owed)
    units[current:], debt[current:] = held, owed
    return units, debt, lots, worst


def priced_shadow(price: pd.Series, values: pd.DataFrame, flows: pd.DataFrame, wrappers: dict[str, str | None],
                  start: pd.Timestamp, *, taxes: str = REAL, fx: pd.Series | None = None,
                  gold: bool = False, listed: date | None = None) -> Shadow | None:
    """A shadow of an alternative with a price: `price` in PLN per unit on the calendar of `values` (carried
    forward). It starts on `start`, or on the first day with a price when that is later (with a note). None when
    there is no price at all up to the end.

    `values`: calendar x account_id (`account_values`); `flows`: date, account_id, amount_pln. `fx`: the PLN rate
    of the price's currency, for the part of the result that came from it. `gold`: taxed as physical gold (D-100).
    `listed`: the series' first day at its source; a later start than it is a gap in the data (`history_missing`).
    """
    calendar = values.index
    price = price.reindex(calendar).ffill()
    priced = price[(price.index >= start) & price.notna() & (price > 0)]
    if priced.empty:
        return None
    first_day = priced.index[0]
    expected = max(start, pd.Timestamp(listed)) if listed is not None else None
    missing = expected is not None and first_day > expected + MISSING_AFTER
    note = None if first_day <= start else (f"od {first_day:%d.%m.%Y}, brak starszych notowań w danych" if missing
                                            else f"od {first_day:%d.%m.%Y}, czyli od pierwszego notowania")
    window = calendar[calendar >= first_day]
    p = price.reindex(window).to_numpy()
    starts = _start_values(values, flows, first_day)
    events = {a: [(i - calendar.get_loc(first_day), x) for i, x in ev]
              for a, ev in _events(flows, calendar, first_day).items()}
    total_units, total_value = np.zeros(len(window)), np.zeros(len(window))
    gains, young_gains, ikze_value, worst = 0.0, 0.0, 0.0, 0.0
    end = window[-1]
    for account in _accounts(starts, events):
        units, debt, lots, owed = _priced_account(p, 0, starts.get(account, 0.0), events.get(account, []))
        total_units += units
        value = units * p - debt
        total_value += value
        worst = max(worst, owed)
        wrapper = wrappers.get(account)
        if wrapper == tax_rules.IKZE:
            ikze_value += max(0.0, float(value[-1]))
        elif not tax_rules.wrapped(wrapper):
            for lot in lots:
                gain = lot.units * p[-1] - lot.cost
                if not gold:
                    gains += gain
                elif not tax_rules.gold_tax_free(window[lot.day], end):
                    young_gains += gain
    tax = 0.0
    if taxes == AFTER_TAX:
        tax = (tax_rules.SCALE_RATE * max(0.0, young_gains) if gold else tax_rules.pit38(gains)) \
            + tax_rules.IKZE_RATE * ikze_value
    fx_daily = None
    if fx is not None:
        rate = fx.reindex(window).ffill().to_numpy()
        local = p / rate
        fx_daily = pd.Series(0.0, index=window)
        fx_daily.iloc[1:] = total_units[:-1] * local[1:] * np.diff(rate)
    return Shadow(pd.Series(total_value, index=window), tax=tax, max_debt=worst, fx_daily=fx_daily, note=note,
                  history_missing=missing, growth=pd.Series(p / p[0], index=window))


def sock(values: pd.DataFrame, flows: pd.DataFrame, start: pd.Timestamp) -> Shadow:
    """"Skarpeta": the money at 0 %, i.e. the start value plus the net flows; below zero it is the debt (D-099)."""
    calendar = values.index
    window = calendar[calendar >= start]
    inside = flows[(flows["date"] > start) & (flows["date"] <= calendar[-1])]
    added = inside.groupby("date")["amount_pln"].sum().reindex(window).fillna(0.0).cumsum()
    value = sum(_start_values(values, flows, start).values()) + added
    return Shadow(value.rename(None), max_debt=max(0.0, -float(value.min())), growth=pd.Series(1.0, index=window))


# ---------------------------------------------------------------------------- bond shadows


def series_code(kind: str, month: date) -> str:
    """The series of `kind` sold in `month`: its code carries the month of maturity (EDO sold 07.2026 = EDO0736)."""
    maturity = bond_math.add_months(date(month.year, month.month, 1), bond_math.TYPES[kind].term_months)
    return f"{kind}{maturity.month:02d}{maturity.year % 100:02d}"


def sale_month(series: str) -> date:
    year, month = bond_math.series_maturity_month(series)
    return bond_math.add_months(date(year, month, 1), -bond_math.TYPES[series[:3]].term_months)


def first_sale(kind: str, params: dict[str, bond_math.SeriesParams]) -> date | None:
    """The first month with a known series of `kind` (01.2019 for most, D-099)."""
    months = [sale_month(code) for code, p in params.items() if p.type == kind]
    return min(months) if months else None


@dataclass
class _BondLot:
    series: str
    params: bond_math.SeriesParams
    purchase: date
    first: int  # calendar index of the purchase
    periods: list[bond_math.Period]
    curve: np.ndarray  # value per bond from `first` to the day before maturity (or the end), unrounded
    payments: list[bond_math.Payment]
    qty: float = 0.0
    steps: list[tuple[int, float]] = field(default_factory=list)  # (index, quantity from that day)

    def set_qty(self, index: int, qty: float) -> None:
        self.qty = qty
        if self.steps and self.steps[-1][0] == index:
            self.steps[-1] = (index, qty)
        else:
            self.steps.append((index, qty))


def _curve(params: bond_math.SeriesParams, periods: list[bond_math.Period], end: date) -> np.ndarray:
    """Gross value per bond on every day from the purchase to the day before maturity or to `end` (D-026 rules,
    without the rounding to the grosz: the shadow holds fractions of a bond)."""
    kind = params.kind
    parts, base = [], 100.0
    for period in periods:
        last = min(period.end - timedelta(days=1), end)
        if last < period.start:
            break
        days = np.arange((last - period.start).days + 1, dtype=float)
        length = float(period.days)
        if params.maturity_interest is not None:
            parts.append(100.0 + float(params.maturity_interest) * days / length)
            continue
        step = float(period.rate) / 100 * kind.period_months / 12
        parts.append((100.0 if kind.coupon else base) * (1 + step * days / length))
        if not kind.coupon:
            base *= 1 + step
    return np.concatenate(parts) if parts else np.zeros(0)


class _BondBook:
    """The bond shadow of one account."""

    def __init__(self, kind: str, params: dict[str, bond_math.SeriesParams], data: bond_math.MarketData,
                 calendar: pd.DatetimeIndex, tax_free: bool) -> None:
        self.kind, self.params, self.data, self.calendar = kind, params, data, calendar
        self.days = calendar.date  # as dates once: a monthly coupon type asks for thousands of them
        self.end = self.days[-1]
        self.tax_free = tax_free
        self.lots: list[_BondLot] = []
        self.by_key: dict[tuple[str, date], _BondLot] = {}
        self.queue: list[tuple[int, int, int, _BondLot]] = []  # (index, payment no., sequence, lot)
        self.sequence = 0
        self.owed = self.worst = 0.0
        self.debt_steps: list[tuple[int, float]] = []  # (index, debt from that day)
        self.known = sorted((sale_month(c), c) for c, p in params.items() if p.type == kind)

    def _owe(self, index: int, owed: float) -> None:
        self.owed = owed
        self.worst = max(self.worst, owed)
        self.debt_steps.append((index, owed))

    def _series(self, day: date) -> str | None:
        """The series on sale in the month of `day`; after the last known one, that last one."""
        code = series_code(self.kind, day)
        if code in self.params:
            return code
        earlier = [c for month, c in self.known if month <= date(day.year, day.month, 1)]
        return earlier[-1] if earlier else None

    def _net(self, amount: float, interest: float) -> float:
        return amount - (0.0 if self.tax_free else float(bond_math.TAX_RATE) * max(0.0, interest))

    def buy(self, index: int, amount: float) -> None:
        repay = min(self.owed, amount)
        if repay > 0:
            self._owe(index, self.owed - repay)
        amount -= repay
        if amount <= EPS:
            return
        day = self.days[index]
        series = self._series(day)
        if series is None:
            raise ValueError(f"no {self.kind} series on sale in {day:%m.%Y}")
        lot = self.by_key.get((series, day))
        if lot is None:
            p = self.params[series]
            periods = bond_math.schedule(p, day, self.data, until=self.end)
            lot = _BondLot(series, p, day, index, periods, _curve(p, periods, self.end),
                           bond_math.payments(p, periods))
            self.by_key[(series, day)] = lot
            self.lots.append(lot)
            for number, payment in enumerate(lot.payments):
                if payment.date <= self.end:
                    self.sequence += 1
                    heapq.heappush(self.queue, ((payment.date - self.days[0]).days, number,
                                                self.sequence, lot))
        lot.set_qty(index, lot.qty + amount / 100.0)

    def _payment(self, index: int, number: int, lot: _BondLot) -> None:
        if lot.qty <= EPS:
            return
        payment = lot.payments[number]
        cash = lot.qty * self._net(float(payment.amount), float(payment.interest))
        if payment.final:
            lot.set_qty(index, 0.0)
        self.buy(index, cash)  # coupons and redemptions buy the current series at once (D-099)

    def early_net(self, lot: _BondLot, day: date) -> float:
        """What one bond of `lot` pays out when redeemed early on `day`, after the fee and the tax."""
        early = bond_math.early_redemption(lot.params, lot.periods, day)
        if early is None:
            return 0.0
        return self._net(float(early), float(early) - 100.0)

    def sell(self, index: int, wanted: float) -> None:
        day = self.days[index]
        for lot in self.lots:  # FIFO
            if wanted <= EPS:
                break
            if lot.qty <= EPS:
                continue
            per_bond = self.early_net(lot, day)
            if per_bond <= EPS:
                continue
            take = min(lot.qty, wanted / per_bond)
            lot.set_qty(index, lot.qty - take)
            wanted -= take * per_bond
        if wanted > EPS:
            self._owe(index, self.owed + wanted)

    def run(self, start_value: float, events: list[tuple[int, float]]) -> None:
        if start_value > EPS:
            self.buy(0, start_value)
        elif start_value < -EPS:
            self._owe(0, -start_value)
        flows = deque(events)
        while self.queue or flows:
            # Same day: coupons and redemptions arrive first, then the deposit or withdrawal.
            if self.queue and (not flows or self.queue[0][0] <= flows[0][0]):
                index, number, _, lot = heapq.heappop(self.queue)
                self._payment(index, number, lot)
                continue
            index, amount = flows.popleft()
            if amount > 0:
                self.buy(index, amount)
            else:
                self.sell(index, -amount)

    def values(self) -> tuple[np.ndarray, np.ndarray]:
        """(gross value, debt) per day."""
        n = len(self.calendar)
        value = np.zeros(n)
        for lot in self.lots:
            qty = np.zeros(len(lot.curve))
            for i, (index, amount) in enumerate(lot.steps):
                stop = lot.steps[i + 1][0] if i + 1 < len(lot.steps) else lot.first + len(lot.curve)
                qty[index - lot.first: stop - lot.first] = amount
            value[lot.first: lot.first + len(lot.curve)] += qty * lot.curve
        debt = np.zeros(n)
        for index, owed in self.debt_steps:
            debt[index:] = owed
        return value, debt

    def liquidation(self) -> float:
        """What the bonds held at the end pay out if all are redeemed early that day (fee and tax taken)."""
        return sum(lot.qty * self.early_net(lot, self.end) for lot in self.lots if lot.qty > EPS)


def bond_shadow(kind: str, params: dict[str, bond_math.SeriesParams], data: bond_math.MarketData,
                values: pd.DataFrame, flows: pd.DataFrame, wrappers: dict[str, str | None], start: pd.Timestamp, *,
                taxes: str = REAL) -> Shadow | None:
    """Treasury bonds of `kind` bought with the same money (D-099). Valued at their gross value as the app values
    bonds (D-026); with "Na rękę" the end value is what an early redemption of everything would pay (and 10 % less
    on IKZE). None without any series of the type."""
    first_month = first_sale(kind, params)
    if first_month is None:
        return None
    calendar = values.index
    first_day = max(start, pd.Timestamp(first_month))
    if first_day > calendar[-1]:
        return None
    note = None if first_day <= start else f"od {first_day:%d.%m.%Y}, pierwszej serii {kind} w danych"
    window = calendar[calendar >= first_day]
    starts = _start_values(values, flows, first_day)
    events = {a: [(i - calendar.get_loc(first_day), x) for i, x in ev]
              for a, ev in _events(flows, calendar, first_day).items()}
    total, worst, tax = np.zeros(len(window)), 0.0, 0.0
    held, owed, added = np.zeros(len(window)), np.zeros(len(window)), np.zeros(len(window))
    for account in _accounts(starts, events):
        wrapper = wrappers.get(account)
        book = _BondBook(kind, params, data, window, tax_free=tax_rules.wrapped(wrapper))
        book.run(starts.get(account, 0.0), events.get(account, []))
        gross, debt = book.values()
        value = gross - debt
        total += value
        held += gross
        owed += debt
        for i, amount in events.get(account, []):
            added[i] += amount
        worst = max(worst, book.worst)
        if taxes == AFTER_TAX:
            payout = book.liquidation() - book.owed
            if wrapper == tax_rules.IKZE:
                payout -= tax_rules.IKZE_RATE * max(0.0, payout)
            tax += float(value[-1]) - payout
    return Shadow(pd.Series(total, index=window), tax=tax, max_debt=worst, note=note,
                  growth=pd.Series(_bond_growth(held, owed, added), index=window))


def _bond_growth(held: np.ndarray, owed: np.ndarray, added: np.ndarray) -> np.ndarray:
    """What one złoty in the bonds on the first day is worth, by day (D-141): the daily change of the bonds held,
    without the money that came in or went out that day. `added`: the day's net flows; the part of a withdrawal that
    became debt, or of a deposit that repaid it, never touched the bonds. A flow buys or redeems at the day's own
    value, so it counts at the day's end. The fee and the tax of an early redemption are a loss. Flat while no bonds
    are held."""
    before = held[:-1]
    after = held[1:] - added[1:] - np.diff(owed)
    daily = np.ones(len(held))
    np.divide(after, before, out=daily[1:], where=before > MIN_CAPITAL)
    return daily.cumprod()



# ------------------------------------------------------------------------------ all lines


def price_in_pln(prices: pd.DataFrame, fx: pd.DataFrame, currencies: dict[str, str],
                 ticker: str) -> tuple[pd.Series, pd.Series | None] | None:
    """A ticker's close in PLN on the valuation's calendar, and the rate of its currency (None for PLN). None when it
    was never downloaded or its currency has no NBP rates."""
    if ticker not in prices.columns or prices[ticker].dropna().empty:
        return None
    currency = currencies.get(ticker, "PLN")
    if currency == "PLN":
        return prices[ticker], None
    if currency not in fx.columns:
        return None
    rate = fx[currency].reindex(prices.index)
    return prices[ticker] * rate, rate


def portfolio_tax(v, gains: pd.DataFrame, wrappers: dict[str, str | None], bond_lots: pd.DataFrame,
                  params: dict[str, bond_math.SeriesParams], data: bond_math.MarketData,
                  end: pd.Timestamp) -> tax_rules.Liquidation:
    """The tax of selling the investments `v` (a `Valuation`) on `end` (D-100): PIT-38 on the regular accounts' XTB
    positions (`gains`: `tax.lot_gains` on `end`), the early redemption of the bonds, 10 % of IKZE."""
    held = v.daily[v.daily["date"] == end].groupby("account_id")["value_pln"].sum()
    bond_cost: dict[str, float] = {}
    for lot in bond_lots.itertuples(index=False):
        p = params.get(lot.series)
        if p is None or lot.account_id not in held.index:
            continue
        status = bond_math.lot_status(p, pd.Timestamp(lot.purchase_date).date(), int(lot.quantity), end.date(), data,
                                      tax_free=tax_rules.wrapped(wrappers.get(lot.account_id)))
        if status is not None:
            cost = float(status.gross) * int(lot.quantity) - float(status.payout)
            bond_cost[lot.account_id] = bond_cost.get(lot.account_id, 0.0) + cost
    return tax_rules.liquidation(gains, held, wrappers, pd.Series(bond_cost, dtype=float))


def cumulative_return(shadow: Shadow, own: pd.Series, to_today: pd.Series | None = None) -> pd.Series:
    """The TWR of an alternative since the start of the period, by day (D-141).

    `own`: the portfolio's growth of one złoty over the period, from the period's first day. An alternative that
    starts later held the portfolio until then, so its line leaves the portfolio's at that day's return. `to_today`:
    what a złoty of each day is worth in today's złoty, for the real return.
    """
    growth = shadow.growth
    if to_today is not None:
        growth = growth * to_today.reindex(growth.index).to_numpy() / float(to_today.asof(shadow.start))
    if shadow.start > own.index[0]:
        growth = growth * float(own.asof(shadow.start))
    return growth - 1


@dataclass(frozen=True)
class Inputs:
    """What the lines are computed from (all of the investments, D-102). What no period, bond type or tax mode changes
    is worked out once, on first use. Shared by whoever asks: never change any of it in place."""

    v: object  # Valuation of the investments
    wrappers: dict[str, str | None]  # account_id -> IKE | IKZE | None
    bond_lots: pd.DataFrame  # the real bond lots (for the portfolio's own early redemption)
    params: dict[str, bond_math.SeriesParams]  # every known series
    data: bond_math.MarketData

    @cached_property
    def values(self) -> pd.DataFrame:
        return account_values(self.v.daily, self.v.total.index)

    @cached_property
    def fx_daily(self) -> pd.Series | None:
        """The part of each day's change that came from the exchange rates (PLN)."""
        from finance_analytics.portfolio.attribution import fx_pnl  # heavy; only here

        return fx_pnl(self.v).sum(axis=1) if not self.v.daily.empty else None

    @cached_property
    def gains(self) -> pd.DataFrame:
        """The gain of every XTB lot, open ones as if sold on the last day (D-100)."""
        return tax_rules.lot_gains(self.v.lots, self.v.daily, self.v.fx, self.wrappers, self.v.total.index[-1])


def lines(inputs: Inputs, start: pd.Timestamp, *, bond_kind: str = "EDO",
          taxes: str = REAL) -> dict[str, Shadow | None]:
    """Every line of section A for the period from `start` to the investments' last day. None: no data for it."""
    v = inputs.v
    total, values, flows = v.total, inputs.values, v.flows
    end = total.index[-1]
    out: dict[str, Shadow | None] = {}

    liquidation = portfolio_tax(v, inputs.gains, inputs.wrappers, inputs.bond_lots, inputs.params, inputs.data,
                                end) if taxes == AFTER_TAX else None
    fx_daily = inputs.fx_daily
    out[PORTFOLIO] = Shadow(total[total.index >= start], tax=liquidation.total if liquidation else 0.0,
                            fx_daily=fx_daily[fx_daily.index >= start] if fx_daily is not None else None)

    def priced(ticker: str, *, gold: bool = False) -> Shadow | None:
        series = price_in_pln(v.prices, v.fx, v.currencies, ticker)
        if series is None:
            return None
        price, rate = series
        return priced_shadow(price, values, flows, inputs.wrappers, start, taxes=taxes, fx=rate, gold=gold,
                             listed=LISTED.get(ticker))

    out[SP500] = priced(BENCHMARK_TICKER)
    out[MSCI] = priced(MSCI_WORLD_TICKER)
    out[WIG20TR] = priced(WIG20TR_TICKER)
    out[GOLD] = priced(GOLD_TICKER, gold=True)
    out[BONDS] = bond_shadow(bond_kind, inputs.params, inputs.data, values, flows, inputs.wrappers, start,
                             taxes=taxes)
    out[SOCK] = sock(values, flows, start)
    return out
