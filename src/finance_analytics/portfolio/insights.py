"""Sections B, C and D of "Co by było, gdyby…" (D-101): my decisions, costs and taxes, curiosities.

Pure functions of a valuation of the investments (D-102) and the data passed in. Amounts in PLN at the NBP mid rate
of the day, as the rest of the app values them; the tax estimates follow `portfolio.tax` (D-100).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from finance_analytics.portfolio import bonds as bond_math
from finance_analytics.portfolio import tax as tax_rules
from finance_analytics.portfolio.returns import twr_index

DAYS_PER_MONTH = 365.25 / 12


def _technical(lots: pd.DataFrame) -> pd.Series:
    """A close made only for a stock split: at its own open price, for its own purchase value (D-051)."""
    same_price = np.isclose(lots["close_price"].astype(float), lots["open_price"].astype(float))
    sale = lots["sale_value"].astype(float) if "sale_value" in lots else pd.Series(np.nan, index=lots.index)
    purchase = lots["purchase_value"].astype(float)
    same_value = sale.isna() | (purchase.abs() > 0) & ((sale / purchase - 1).abs() <= 1e-4)
    return same_price & same_value


def _rate(fx: pd.DataFrame, currency: str | None, day: pd.Timestamp) -> float:
    """The NBP rate valuing `day` (PLN per unit), as the valuation uses it."""
    if not currency or currency == "PLN":
        return 1.0
    if currency not in fx.columns:
        return float("nan")
    return float(fx[currency].asof(day)) if day >= fx.index[0] else float(fx[currency].dropna().iloc[0])


def _proceeds(lot, fx: pd.DataFrame, currency: str | None) -> float:
    """What a sale brought in PLN: the sale value in the account's currency at the rate of the sale day."""
    sale = getattr(lot, "sale_value", np.nan)
    if pd.notna(sale):
        return float(sale) * _rate(fx, getattr(lot, "account_currency", "PLN"), lot.close_date)
    return float(lot.close_price) * float(lot.volume) * _rate(fx, currency, lot.close_date)


def _price_today(v, ticker: str | None, end: pd.Timestamp) -> tuple[float, float]:
    """(price in its currency, PLN per unit of that currency) on `end`; NaN when unknown."""
    if not ticker or ticker not in v.prices.columns:
        return float("nan"), float("nan")
    currency = v.currencies.get(ticker, "PLN")
    return float(v.prices[ticker].asof(end)), _rate(v.fx, currency, end)


# ----------------------------------------------------------------------- B: my decisions

SALE_COLUMNS = ["date", "account", "symbol", "name", "quantity", "proceeds", "grown", "value_today", "dividends",
                "difference"]


def unsold(v, start: pd.Timestamp, end: pd.Timestamp, dividends: pd.DataFrame,
           wht_rates: dict[str, float]) -> pd.DataFrame:
    """"Gdybym niczego nie sprzedawał" (D-101): every sale in (`start`, `end`], one row each.

    The quantity sold valued on `end` at price and NBP rate, plus the dividends it would have received after the sale
    (`dividends`: Yahoo's per share, ticker/date/value, net of the withholding rate seen on that instrument's own
    dividends, `wht_rates`), against the proceeds grown by the investments' TWR from the sale day. `difference` > 0:
    keeping it would have earned more. A split's technical close is not a sale (D-051).
    """
    lots = v.lots
    if lots.empty:
        return pd.DataFrame(columns=SALE_COLUMNS)
    sold = lots[lots["close_date"].notna() & (lots["close_date"] > start) & (lots["close_date"] <= end)]
    sold = sold[~_technical(sold)] if not sold.empty else sold
    if sold.empty:
        return pd.DataFrame(columns=SALE_COLUMNS)
    flows = v.flows.groupby("date")["amount_pln"].sum()
    index = twr_index(v.total, flows)
    aliases = v.daily.drop_duplicates("account_id").set_index("account_id")["account"]
    rows = []
    for lot in sold.itertuples(index=False):
        currency = v.currencies.get(lot.ticker, "PLN") if isinstance(lot.ticker, str) else None
        proceeds = _proceeds(lot, v.fx, currency)
        growth = float(index.asof(end) / index.asof(lot.close_date)) if index.asof(lot.close_date) else 1.0
        price, rate = _price_today(v, lot.ticker, end)
        value = float(lot.volume_adj) * price * rate
        paid = dividends[(dividends["ticker"] == lot.ticker) & (dividends["date"] > lot.close_date)
                         & (dividends["date"] <= end)] if isinstance(lot.ticker, str) else dividends.iloc[0:0]
        keep = 1 - wht_rates.get(lot.symbol, 0.0)
        received = sum(float(row.value) * float(lot.volume_adj) * _rate(v.fx, currency, row.date) * keep
                       for row in paid.itertuples(index=False))
        rows.append((lot.close_date, aliases.get(lot.account_id, lot.account_id), lot.symbol, lot.name,
                     float(lot.volume_adj), proceeds, proceeds * growth, value, received,
                     value + received - proceeds * growth))
    return pd.DataFrame(rows, columns=SALE_COLUMNS).sort_values("date", ignore_index=True)


PURCHASE_COLUMNS = ["date", "account", "symbol", "name", "status", "cost", "value", "result", "pct"]


def purchases(v, start: pd.Timestamp, end: pd.Timestamp, *, from_first_day: bool = False) -> pd.DataFrame:
    """"Najlepszy i najgorszy zakup" (D-101): one row per XTB position bought in the period (orders filled in parts
    are one, D-048; the parts of a sale too, D-079). Its result runs to `end` or to its sale: value or proceeds less
    the cost, in PLN with the currency. Without dividends. Sorted from the best result."""
    lots = v.lots
    if lots.empty:
        return pd.DataFrame(columns=PURCHASE_COLUMNS)
    bought = lots[(lots["open_date"] >= start) if from_first_day else (lots["open_date"] > start)]
    bought = bought[bought["open_date"] <= end]
    if bought.empty:
        return pd.DataFrame(columns=PURCHASE_COLUMNS)
    closed = bought["close_date"].notna() & (bought["close_date"] <= end)
    bought = bought[~(closed & _technical(bought))]
    aliases = v.daily.drop_duplicates("account_id").set_index("account_id")["account"]
    base = bought["position_id"].astype(str).str.split("/").str[0] if "position_id" in bought else \
        pd.Series(range(len(bought)), index=bought.index).astype(str)
    groups: dict[tuple, list] = {}  # one pass over the lots: a table per position is slow to cut out (D-111)
    for key, lot in zip(zip(bought["account_id"], base, strict=True), bought.itertuples(index=False), strict=True):
        groups.setdefault(key, []).append(lot)
    today: dict = {}
    rows = []
    for (account, _), group in sorted(groups.items(), key=lambda item: item[0]):
        if any(pd.isna(lot.cost_pln) for lot in group):
            continue
        value, sold_on = 0.0, []
        for lot in group:
            currency = v.currencies.get(lot.ticker, "PLN") if isinstance(lot.ticker, str) else None
            if pd.notna(lot.close_date) and lot.close_date <= end:
                value += _proceeds(lot, v.fx, currency)
                sold_on.append(lot.close_date)
            else:
                if lot.ticker not in today:
                    today[lot.ticker] = _price_today(v, lot.ticker, end)
                price, rate = today[lot.ticker]
                value += float(lot.volume_adj) * price * rate
        if math.isnan(value):
            continue
        first = group[0]
        cost = float(sum(lot.cost_pln for lot in group))
        status = ("otwarta" if not sold_on else f"sprzedana {max(sold_on):%d.%m.%Y}" if len(sold_on) == len(group)
                  else "częściowo sprzedana")
        rows.append((first.open_date, aliases.get(account, account), first.symbol, first.name, status, cost,
                     value, value - cost, (value - cost) / cost if cost > 0 else np.nan))
    table = pd.DataFrame(rows, columns=PURCHASE_COLUMNS)
    return table.sort_values("result", ascending=False, ignore_index=True)


@dataclass(frozen=True)
class Timing:
    real: float  # the investments' value at the end
    even: float  # the same deposits in equal monthly amounts, at the same daily returns
    installments: int  # how many months the deposits were spread over
    deposited: float  # the deposits spread

    @property
    def difference(self) -> float:
        """> 0: equal installments would have given more, so the timing did not help."""
        return self.even - self.real


def timing(values: pd.Series, flows: pd.Series, start: pd.Timestamp, end: pd.Timestamp) -> Timing | None:
    """"Czy dobrze wybierałeś terminy wpłat?" (D-101): the period's deposits spread into equal amounts on the 1st of
    each of its months, at the investments' own daily returns (TWR); withdrawals stay on their days; below zero the
    money owed earns nothing (D-099). None without deposits or without a 1st of a month in the period."""
    flows = flows.groupby(level=0).sum()
    inside = flows[(flows.index > start) & (flows.index <= end)]
    deposited = float(inside[inside > 0].sum())
    days = values.index[(values.index > start) & (values.index <= end)]
    firsts = days[days.day == 1]
    if deposited <= 0 or firsts.empty:
        return None
    index = twr_index(values, flows)
    returns = (index / index.shift(1) - 1).reindex(days).fillna(0.0)
    moves = inside[inside < 0].reindex(days).fillna(0.0)
    moves.loc[firsts] += deposited / len(firsts)
    wealth = float(values.asof(start))
    for day in days:
        if wealth > 0:
            wealth *= 1 + float(returns[day])
        wealth += float(moves[day])
    return Timing(real=float(values.asof(end)), even=wealth, installments=len(firsts), deposited=deposited)


# ------------------------------------------------------------------------ C: costs and taxes

COST_KINDS = {
    "wht": "Podatek u źródła od dywidend",
    "interest_tax": "Podatek od odsetek od wolnych środków",
    "fee": "Opłaty (np. SEC fee)",
    "commission": "Prowizje",
    "bond_tax": "Podatek od odsetek z obligacji",
    "pit38": "PIT-38 od sprzedaży (szacunek)",
}


def costs(v, charges: pd.DataFrame, gains: pd.DataFrame, bond_lots: pd.DataFrame,
          params: dict[str, bond_math.SeriesParams], data: bond_math.MarketData, wrappers: dict[str, str | None],
          start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """"Ile oddałem w podatkach i opłatach?" (D-101): kind, date, amount (PLN, positive) in (`start`, `end`], one
    row per operation (the PIT-38 estimate on the last day of its year, or `end`).

    `charges`: the broker's WHT, INTEREST_TAX and FEE operations (`reports.charges`) at the D-1 rate; the commissions
    of the XTB positions (on the day of the purchase for an open one, of the sale for a sold one); the tax on bond
    interest paid out; the PIT-38 estimate on the sales of each tax year (`gains`, `tax.lot_gains`). Not counted: the
    Polish top-up on dividends and the currency conversion.
    """
    rate = tax_rules.RatesD1(v.fx)
    rows: list[tuple[str, pd.Timestamp, float]] = []
    accounts = set(v.daily["account_id"].unique())
    inside = charges[(charges["date"] > start) & (charges["date"] <= end) & charges["account_id"].isin(accounts)]
    kinds = {"WHT": "wht", "INTEREST_TAX": "interest_tax", "FEE": "fee"}
    for row in inside.itertuples(index=False):
        rows.append((kinds[row.type], row.date, -float(row.amount) * rate(row.currency, row.date)))
    if "commission" in v.lots:
        for lot in v.lots.dropna(subset=["commission"]).itertuples(index=False):
            day = lot.close_date if pd.notna(lot.close_date) else lot.open_date
            if start < day <= end and lot.commission:
                rows.append(("commission", day, abs(float(lot.commission)) * rate(lot.account_currency, day)))
    for lot in bond_lots.itertuples(index=False):
        p = params.get(lot.series)
        if p is None or lot.account_id not in accounts or tax_rules.wrapped(wrappers.get(lot.account_id)):
            continue
        purchase = pd.Timestamp(lot.purchase_date).date()
        for payment in bond_math.paid_out(p, purchase, data, end.date()):
            if payment.date > start.date():
                rows.append(("bond_tax", pd.Timestamp(payment.date),
                             float(bond_math.tax(payment.interest, int(lot.quantity), tax_free=False))))
    for year in tax_rules.realised_by_year(gains, start, end).itertuples(index=False):
        rows.append(("pit38", min(pd.Timestamp(int(year.year), 12, 31), end), float(year.tax_pln)))
    table = pd.DataFrame(rows, columns=["kind", "date", "amount"]).astype({"date": "datetime64[ns]", "amount": float})
    return table[table["amount"].abs() > 0.004].reset_index(drop=True)


@dataclass(frozen=True)
class WrapperSavings:
    realised: float  # 19 % of each year's net realised gain on IKE/IKZE
    dividends: float  # the Polish top-up on their dividends not paid (19 % less the withholding tax)
    unrealised: float = 0.0  # with "Na rękę": 19 % of the gain still held
    ikze_tax: float = 0.0  # with "Na rękę": the 10 % IKZE pays at withdrawal

    @property
    def total(self) -> float:
        return self.realised + self.dividends + self.unrealised - self.ikze_tax


def wrapper_savings(gains: pd.DataFrame, paid: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, *,
                    after_tax: bool = False, ikze_value: float = 0.0) -> WrapperSavings:
    """"Ile zaoszczędziłem dzięki IKE/IKZE?" (D-101): the tax not paid because the money was on IKE/IKZE.

    `gains`: `tax.lot_gains`; `paid`: `dividends.payments` (gross_pln, wht_pln, tax_wrapper). Without the PIT
    relief for IKZE deposits (outside the portfolio). Sales are netted by the year they settle in, as in the PIT-38
    estimate (`tax.realised_by_year`, D-110).
    """
    wrapped = gains[gains["wrapper"].map(tax_rules.wrapped)].dropna(subset=["gain_pln"])
    sold = wrapped[wrapped["realised"] & (wrapped["close_date"] > start) & (wrapped["close_date"] <= end)]
    year = sold["tax_year"] if "tax_year" in sold else sold["close_date"].dt.year
    realised = sum(tax_rules.pit38(g) for g in sold.groupby(year)["gain_pln"].sum())
    on_wrapped = paid[paid["tax_wrapper"].map(tax_rules.wrapped) & (paid["date"] > start) & (paid["date"] <= end)]
    top_up = float((tax_rules.BELKA * on_wrapped["gross_pln"] - on_wrapped["wht_pln"]).clip(lower=0).sum())
    if not after_tax:
        return WrapperSavings(realised, top_up)
    held = wrapped[~wrapped["realised"]]
    return WrapperSavings(realised, top_up, unrealised=tax_rules.pit38(float(held["gain_pln"].sum())),
                          ikze_tax=tax_rules.IKZE_RATE * max(0.0, ikze_value))


# ---------------------------------------------------------------------------- D: curiosities


def daily_results(values: pd.Series, flows: pd.Series) -> pd.DataFrame:
    """Per day: the result in PLN (change of value less the flows) and the TWR of the day."""
    flows = flows.groupby(level=0).sum().reindex(values.index).fillna(0.0)
    index = twr_index(values, flows)
    return pd.DataFrame({"result": values.diff() - flows, "twr": index / index.shift(1) - 1}).iloc[1:]


def longest_run(results: pd.Series) -> tuple[int, pd.Timestamp | None, pd.Timestamp | None]:
    """The longest run of days with a positive result: (days, first, last). `results` holds market days only."""
    best, first, last = 0, None, None
    count, since = 0, None
    for day, value in results.items():
        if value > 0:
            count, since = count + 1, since if count else day
            if count > best:
                best, first, last = count, since, day
        else:
            count = 0
    return best, first, last


def next_round_target(value: float, step: float = 100_000.0) -> float:
    """The next round amount above `value` (the next 100 000 zł)."""
    return (math.floor(max(value, 0.0) / step) + 1) * step


def average_monthly_deposit(flows: pd.Series, end: pd.Timestamp, months: int = 12) -> float:
    """The average net deposit per month over the last `months` months, or since the first one when that is later: a
    portfolio of three months is not averaged over a year (D-129)."""
    inside = flows[(flows.index > end - pd.DateOffset(months=months)) & (flows.index <= end)]
    if inside.empty:
        return 0.0
    history = (end - flows.index.min()).days / DAYS_PER_MONTH
    return float(inside.sum()) / min(months, max(1.0, history))


@dataclass(frozen=True)
class Projection:
    month: pd.Timestamp | None  # the first month the value reaches the target; None if not within the horizon
    months: int | None
    reached: bool  # already there


def projection(value: float, target: float, monthly: float, rate: float, today: pd.Timestamp,
               horizon_years: int = 100) -> Projection:
    """"Kiedy dojdę do X zł?" (D-101): arithmetic on assumptions, not a forecast. Every month the value grows by the
    annual `rate` (monthly compounding) and `monthly` is added."""
    if value >= target:
        return Projection(today.to_period("M").to_timestamp(), 0, True)
    growth = (1 + rate) ** (1 / 12) if rate > -1 else 0.0
    current = value
    for month in range(1, horizon_years * 12 + 1):
        current = current * growth + monthly
        if current >= target:
            return Projection((today.to_period("M") + month).to_timestamp(), month, False)
    return Projection(None, None, False)
