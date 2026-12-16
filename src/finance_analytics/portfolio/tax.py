"""Capital-gains tax estimates for "Co by było, gdyby…" (D-100, D-101): PIT-38, IKE/IKZE and gold.

Pure functions of their inputs. The app values everything before the capital-gains tax the investor settles in
PIT-38 (the tax withheld at source is already in the values); these functions estimate it:

- a regular account pays 19 % of the net gain: gains and losses of one tax year netted as one PIT-38, losses from
  earlier years not deducted;
- cost and revenue in PLN at the NBP mid rate of the last business day before the trade day (D-1); the commissions
  are part of the cost;
- IKE pays nothing; IKZE pays 10 % of the whole value at withdrawal (after age 65);
- physical gold is free of tax 6 months after the end of the month of purchase; sold earlier it is taxed at the
  scale, estimated here at its first rate, 12 % (D-105).

A sale belongs to the tax year in which it settles (D-110, `market.settlement`): one made in the last days of
December counts for the next year.

An estimate, not tax advice (as D-024): the trade day, not the settlement day, sets the rate.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from finance_analytics.market.settlement import tax_year_of

BELKA = 0.19  # Polish capital income tax
IKZE_RATE = 0.10  # the flat tax on an IKZE withdrawal after 65 (D-100)
SCALE_RATE = 0.12  # gold sold within 6 months goes into the annual income at the scale: its first rate (D-105)
GOLD_FREE_MONTHS = 6
IKE, IKZE = "IKE", "IKZE"


def wrapped(wrapper: str | None) -> bool:
    """IKE or IKZE: no capital-gains tax while the money stays in the account."""
    return wrapper in (IKE, IKZE)


def pit38(gains: float) -> float:
    """19 % of a year's net gain; a net loss pays nothing."""
    return BELKA * max(0.0, gains)


def gold_tax_free(purchase: pd.Timestamp, sale: pd.Timestamp) -> bool:
    """Physical gold: no tax once 6 months have passed from the end of the month of purchase."""
    free_from = (purchase.to_period("M") + GOLD_FREE_MONTHS).to_timestamp(how="end").normalize() + pd.Timedelta(days=1)
    return sale >= free_from


def rate_d1(fx: pd.DataFrame, currency: str | None, day: pd.Timestamp) -> float:
    """The NBP rate of the last business day before `day` (D-1), from a calendar x currency table carried forward
    (`Valuation.fx`). The day's own rate when nothing earlier is known; NaN when the currency has no rates."""
    return RatesD1(fx)(currency, day)


class RatesD1:
    """`rate_d1` for many lookups: each currency's rates are prepared once."""

    def __init__(self, fx: pd.DataFrame) -> None:
        self._series = {c: fx[c].dropna() for c in fx.columns}

    def __call__(self, currency: str | None, day: pd.Timestamp) -> float:
        if not currency or currency == "PLN":
            return 1.0
        series = self._series.get(currency)
        if series is None or series.empty:
            return float("nan")
        if day - pd.Timedelta(days=1) >= series.index[0]:
            return float(series.asof(day - pd.Timedelta(days=1)))
        return float(series.iloc[0])


# --------------------------------------------------------------------------------- XTB lots

LOT_COLUMNS = ["account_id", "symbol", "name", "open_date", "close_date", "volume", "cost_pln", "revenue_pln",
               "gain_pln", "realised", "wrapper", "position_id", "currency", "account_currency", "tax_year"]


def lot_gains(lots: pd.DataFrame, daily: pd.DataFrame, fx: pd.DataFrame, wrappers: dict[str, str | None],
              end: pd.Timestamp) -> pd.DataFrame:
    """Gain of every XTB lot for PIT-38: sold ones on their sale day, open ones as if sold on `end` (D-100).

    `lots`: `Valuation.lots` (account_currency, purchase_value, sale_value and commission in the account's currency,
    volume_adj). `daily`: `Valuation.daily`, for each open position's price and currency on `end`. Cost: purchase
    value at the D-1 rate of the opening day plus the commission; revenue: the sale value at the D-1 rate of the sale
    day, or the position's value on `end` (in the instrument's currency) at the D-1 rate of `end`. A lot without a
    purchase value takes the valuation's cost (the rate of its opening day). `tax_year`: the year the sale settles in
    (D-110); of an open lot, the year a sale on `end` would settle in.
    """
    if lots.empty:
        return pd.DataFrame(columns=LOT_COLUMNS)
    held = daily[(daily["date"] == end) & (daily["kind"] == "position")]
    price = held.groupby(["account_id", "symbol"])["price"].last()
    currency = daily[daily["kind"] == "position"].groupby("symbol")["currency"].last()
    rate = RatesD1(fx)
    rows = []
    for lot in lots.itertuples(index=False):
        account_ccy = getattr(lot, "account_currency", "PLN")
        commission = float(getattr(lot, "commission", 0.0) or 0.0)
        commission = 0.0 if np.isnan(commission) else abs(commission)
        open_rate = rate(account_ccy, lot.open_date)
        if pd.notna(lot.purchase_value):
            cost = (abs(float(lot.purchase_value)) + commission) * open_rate
        else:
            cost = float(lot.cost_pln) + commission * open_rate if pd.notna(lot.cost_pln) else np.nan
        realised = pd.notna(lot.close_date) and lot.close_date <= end
        if realised:
            sale_value = getattr(lot, "sale_value", np.nan)
            if pd.notna(sale_value):
                revenue = float(sale_value) * rate(account_ccy, lot.close_date)
            else:
                revenue = float(lot.close_price) * float(lot.volume_adj) * rate(currency.get(lot.symbol),
                                                                                lot.close_date)
        else:
            last = price.get((lot.account_id, lot.symbol), np.nan)
            revenue = float(last) * float(lot.volume_adj) * rate(currency.get(lot.symbol), end)
        rows.append((lot.account_id, lot.symbol, lot.name, lot.open_date, lot.close_date if realised else pd.NaT,
                     float(lot.volume_adj), cost, revenue, revenue - cost, realised, wrappers.get(lot.account_id),
                     getattr(lot, "position_id", None), currency.get(lot.symbol), account_ccy,
                     tax_year_of(lot.symbol, (lot.close_date if realised else end).date())))
    return pd.DataFrame(rows, columns=LOT_COLUMNS)


def realised_by_year(gains: pd.DataFrame, start: pd.Timestamp | None = None,
                     end: pd.Timestamp | None = None) -> pd.DataFrame:
    """PIT-38 estimate per tax year on the regular accounts: year, net gain of the sales in (`start`, `end`] that
    year, and the part of that year's tax they bring.

    The tax is netted over the whole calendar year, as in the return: a period that cuts a year in two takes the
    year's tax in proportion to its own gain (at most all of it, none for a loss). A gain in December of a year that
    ended at a loss pays no tax. The year is the one the sale settles in (`tax_year`, D-110)."""
    sold = gains[gains["realised"] & ~gains["wrapper"].map(wrapped)].dropna(subset=["gain_pln"])
    if sold.empty:
        return pd.DataFrame(columns=["year", "gain_pln", "tax_pln"])
    year_of = (sold["tax_year"] if "tax_year" in sold else sold["close_date"].dt.year).rename("year")
    whole = sold.groupby(year_of)["gain_pln"].sum()
    inside = pd.Series(True, index=sold.index)
    if start is not None:
        inside &= sold["close_date"] > start
    if end is not None:
        inside &= sold["close_date"] <= end
    if not inside.any():
        return pd.DataFrame(columns=["year", "gain_pln", "tax_pln"])
    part = sold[inside].groupby(year_of[inside])["gain_pln"].sum()
    taxes = [pit38(whole[y]) * min(1.0, max(0.0, g / whole[y])) if whole[y] > 0 else 0.0 for y, g in part.items()]
    return pd.DataFrame({"year": part.index.astype(int), "gain_pln": part.to_numpy(), "tax_pln": taxes})


@dataclass(frozen=True)
class Liquidation:
    """What selling everything on one day would cost in tax (D-100, "Na rękę")."""

    pit38: float  # 19 % of the net unrealised gain of the regular accounts
    bonds: float  # bonds: the early-redemption fee and the tax on their interest
    ikze: float  # 10 % of the IKZE accounts' value
    other: float = 0.0  # gold sold within 6 months, at the scale

    @property
    def total(self) -> float:
        return self.pit38 + self.bonds + self.ikze + self.other


def liquidation(gains: pd.DataFrame, account_values: pd.Series, wrappers: dict[str, str | None],
                bond_cost: pd.Series | None = None) -> Liquidation:
    """The tax of selling the portfolio on the day `gains` were computed for.

    `gains`: `lot_gains` (only open lots count); `account_values`: account_id -> value that day; `bond_cost`:
    account_id -> what an early redemption of its bonds takes (fee and tax), from `bonds.lot_status`.
    """
    open_lots = gains[~gains["realised"]].dropna(subset=["gain_pln"])
    regular = open_lots[~open_lots["wrapper"].map(wrapped)]
    bond_cost = bond_cost if bond_cost is not None else pd.Series(dtype=float)
    ikze_ids = [a for a, w in wrappers.items() if w == IKZE]
    ikze_value = sum(float(account_values.get(a, 0.0)) - float(bond_cost.get(a, 0.0)) for a in ikze_ids)
    return Liquidation(pit38=pit38(float(regular["gain_pln"].sum())), bonds=float(bond_cost.sum()),
                       ikze=IKZE_RATE * max(0.0, ikze_value))
