"""Split the PLN return into stock prices, currencies and the rest (R-002, D-023).

Per instrument and day, with the quantity held overnight q_{t-1}, the price P (in the
instrument's currency) and the NBP rate X (PLN per unit):

    PLN gain = q·(P_t·X_t − P_{t-1}·X_{t-1})
             = q·(P_t − P_{t-1})·X_{t-1}      <- price effect ("akcje")
             + q·P_t·(X_t − X_{t-1})          <- currency effect ("waluty")

A position without a market price on a day counts at the price it is valued at then: the user's
own trades or the cost (D-052, D-128), so its currency effect is not lost.

Cash held in a foreign currency adds only a currency effect. Everything else that
changes the value without being a deposit (dividends, interest, taxes, fees, the gap
between a purchase price and that day's close) is "other".

Daily returns of the three parts multiply exactly into the daily TWR:

    (1 + r_PLN) = (1 + r_price) · (1 + r_fx) · (1 + r_other)

which, without "other", is the requested (1 + r_PLN) = (1 + r_local) · (1 + r_FX).
Chained over a window, the cumulative parts multiply into the window's TWR.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import pandas as pd

from finance_analytics.portfolio.returns import at_risk
from finance_analytics.portfolio.valuation import Valuation, symbol_tickers

PARTS = ("price", "fx", "other")


@dataclass(frozen=True)
class Attribution:
    daily: pd.DataFrame  # date x [price, fx, other, total]: daily returns
    cumulative: pd.DataFrame  # same columns, compounded over the window
    by_instrument: pd.DataFrame  # symbol, name, currency, pnl_price, pnl_fx, pnl_total, price_change, fx_change
    by_currency: pd.DataFrame  # currency, pnl_fx (positions + cash), fx_change


def _prices_used(v: Valuation, positions: pd.DataFrame, symbols: pd.Index) -> pd.DataFrame:
    """calendar x symbol: the market price, and where there is none the price the position is valued at (D-128), carried
    into the day it is sold."""
    calendar, tickers = v.total.index, symbol_tickers(v)
    nothing = pd.Series(float("nan"), index=v.prices.index)
    price = pd.DataFrame({s: v.prices[tickers[s]] if tickers.get(s) in v.prices.columns else nothing for s in symbols},
                         index=calendar)
    without = positions[~positions["priced"].to_numpy(dtype=bool)]
    if without.empty:
        return price
    sums = without.groupby(["symbol", "date"])[["value_local", "qty"]].sum(min_count=1)
    own = (sums["value_local"] / sums["qty"]).unstack("symbol").reindex(calendar).ffill()
    return price.fillna(own.reindex(columns=price.columns))


def _pnl_tables(v: Valuation) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict, pd.DataFrame, pd.DataFrame]:
    """Daily price and FX gains in PLN per symbol, FX gains on cash per currency, then what they come from: the
    currency of each symbol, the prices used (`_prices_used`) and the quantities."""
    calendar = v.total.index
    positions = v.daily[v.daily["kind"] == "position"]
    qty = positions.pivot_table(index="date", columns="symbol", values="qty", aggfunc="sum")
    qty = qty.reindex(calendar).fillna(0.0)
    symbol_currency = positions.drop_duplicates("symbol").set_index("symbol")["currency"].to_dict()

    price = _prices_used(v, positions, qty.columns)
    fx = pd.DataFrame(
        {s: v.fx[symbol_currency[s]] if symbol_currency.get(s) in v.fx.columns else 1.0 for s in qty.columns},
        index=calendar,
    )
    held = qty.shift(1).fillna(0.0)
    pnl_price = (held * (price - price.shift(1)) * fx.shift(1)).fillna(0.0)
    pnl_fx = (held * price * (fx - fx.shift(1))).fillna(0.0)

    cash = v.daily[v.daily["kind"] == "cash"].pivot_table(index="date", columns="currency", values="qty",
                                                         aggfunc="sum")
    cash = cash.reindex(calendar).fillna(0.0)
    cash_fx = pd.DataFrame(
        {c: cash[c].shift(1).fillna(0.0) * (v.fx[c] - v.fx[c].shift(1)) for c in cash.columns if c in v.fx.columns},
        index=calendar,
    ).fillna(0.0)
    return pnl_price, pnl_fx, cash_fx, symbol_currency, price, qty


def fx_pnl(v: Valuation) -> pd.DataFrame:
    """Daily currency gain or loss in PLN, date x currency, positions and foreign cash together (D-059).

    Per day: what was held overnight, valued in its own currency, times the change of the NBP rate.
    Summed from a purchase to today this is exactly "today's rate vs the rate on the purchase day";
    after a sale it keeps the realised part. PLN holdings add nothing.
    """
    _, pnl_fx, cash_fx, symbol_currency, _, _ = _pnl_tables(v)
    return _fx_by_currency(pnl_fx, cash_fx, symbol_currency)


def _fx_by_currency(pnl_fx: pd.DataFrame, cash_fx: pd.DataFrame, symbol_currency: dict) -> pd.DataFrame:
    by_currency = pnl_fx.T.groupby(pd.Series(symbol_currency)).sum().T if not pnl_fx.empty else pd.DataFrame(
        index=pnl_fx.index)
    combined = by_currency.add(cash_fx, fill_value=0.0).fillna(0.0)
    return combined.drop(columns=["PLN"], errors="ignore")


def daily_sources(v: Valuation) -> pd.DataFrame:
    """Daily PLN gain or loss by where it came from, date x [market, bonds, fx] (the "Dzisiaj" breakdown):
    - market: the price effect of every position (stocks, ETFs, metals), in its own currency at the previous day's
      NBP rate, so without the currency move;
    - bonds: the change of the treasury bonds' value minus their purchases and redemptions (the interest accrued);
    - fx: the currency effect of positions and foreign cash (`fx_pnl` summed over currencies).
    What none of them explains (dividends, fees, bank cash, a purchase price against that day's close) is left to
    the caller as the rest of the day's result.
    """
    pnl_price, pnl_fx, cash_fx, *_ = _pnl_tables(v)
    return _by_source(v, pnl_price, pnl_fx, cash_fx)


def _by_source(v: Valuation, pnl_price: pd.DataFrame, pnl_fx: pd.DataFrame, cash_fx: pd.DataFrame) -> pd.DataFrame:
    calendar = v.total.index
    bond_rows = v.daily[v.daily["kind"] == "bond"]
    bond_value = bond_rows.groupby("date")["value_pln"].sum().reindex(calendar, fill_value=0.0)
    bond_flows = (v.flows[v.flows["symbol"].isin(set(bond_rows["symbol"]))].groupby("date")["amount_pln"].sum()
                  .reindex(calendar, fill_value=0.0))
    return pd.DataFrame({
        "market": pnl_price.sum(axis=1).reindex(calendar),
        "bonds": bond_value - bond_value.shift(1, fill_value=0.0) - bond_flows,
        "fx": pnl_fx.sum(axis=1).reindex(calendar).add(cash_fx.sum(axis=1).reindex(calendar), fill_value=0.0),
    }, index=calendar).fillna(0.0)


@dataclass(frozen=True)
class Gains:
    """`fx_pnl` and `daily_sources` of one valuation, from one pass over its tables (`gains`).

    Live quotes change only the last day (`valuation.apply_live`, D-071), so a live redraw takes the gains of the
    history, computed once per data version, and works out just that day again (`with_last_day`, D-111)."""

    fx: pd.DataFrame  # as `fx_pnl`
    sources: pd.DataFrame  # as `daily_sources`
    # (ticker, currency, quantity, the prices used on the last two days) held into the last day
    held: tuple[tuple[str | None, str | None, float, tuple[float, float]], ...]
    cash: tuple[tuple[str, float], ...]  # (currency, balance) held into the last day
    columns: tuple[tuple, tuple]  # the tickers and currencies that had prices and rates

    def with_last_day(self, v: Valuation) -> Gains:
        """The gains of `v`: the same history with other prices and rates on its last day. Anything else that
        differs (another day, a ticker or a currency without history) is computed in full."""
        calendar = v.total.index
        if len(calendar) < 2 or not calendar.equals(self.fx.index) or self.columns != _columns(v):
            return gains(v)
        prices, rates = (frame.iloc[-2:].to_dict("list") for frame in (v.prices, v.fx))
        market, by_currency = 0.0, dict.fromkeys(self.fx.columns, 0.0)

        def add_fx(currency: str | None, amount: float) -> None:
            if currency in by_currency and amount == amount:  # not NaN: no rate that day, as in `_pnl_tables`
                by_currency[currency] += amount

        for ticker, currency, quantity, used in self.held:
            # The market price where there is one, as in `_prices_used`.
            price_0, price_1 = (p if p == p else own for p, own in zip(prices.get(ticker, used), used, strict=True))
            rate_0, rate_1 = rates.get(currency, (1.0, 1.0))
            gain = quantity * (price_1 - price_0) * rate_0
            market += gain if gain == gain else 0.0
            add_fx(currency, quantity * price_1 * (rate_1 - rate_0))
        for currency, balance in self.cash:
            if currency in rates:
                add_fx(currency, balance * (rates[currency][1] - rates[currency][0]))
        fx, sources = self.fx.copy(), self.sources.copy()
        if len(fx.columns):
            fx.iloc[-1] = [by_currency[c] for c in fx.columns]
        sources.iloc[-1, [sources.columns.get_loc("market"), sources.columns.get_loc("fx")]] = [
            market, sum(by_currency.values())]
        return replace(self, fx=fx, sources=sources)


def _columns(v: Valuation) -> tuple[tuple, tuple]:
    return tuple(v.prices.columns), tuple(v.fx.columns)


def gains(v: Valuation) -> Gains:
    """`fx_pnl` and `daily_sources` together: the price and currency tables are built once for both."""
    pnl_price, pnl_fx, cash_fx, symbol_currency, price, qty = _pnl_tables(v)
    before = qty.iloc[-2] if len(qty) > 1 else qty.iloc[:0].sum()
    tickers = symbol_tickers(v)
    cash = v.daily[(v.daily["kind"] == "cash") & (v.daily["date"] == v.total.index[-2])].groupby("currency")[
        "qty"].sum() if len(v.total) > 1 else pd.Series(dtype=float)
    return Gains(
        fx=_fx_by_currency(pnl_fx, cash_fx, symbol_currency),
        sources=_by_source(v, pnl_price, pnl_fx, cash_fx),
        held=tuple((tickers.get(symbol), symbol_currency.get(symbol), float(quantity),
                    (float(price[symbol].iloc[-2]), float(price[symbol].iloc[-1])))
                   for symbol, quantity in before.items() if quantity),
        cash=tuple((currency, float(balance)) for currency, balance in cash.items()),
        columns=_columns(v),
    )


def attribute(v: Valuation, start: pd.Timestamp, end: pd.Timestamp) -> Attribution:
    pnl_price, pnl_fx, cash_fx, symbol_currency, price, qty = _pnl_tables(v)
    values = v.total
    flows = v.flows.groupby("date")["amount_pln"].sum().reindex(values.index, fill_value=0.0)
    base, withdrawn = at_risk(values.shift(1).fillna(0.0), flows)  # as TWR (D-122)
    total = ((values + withdrawn) / base - 1).where(base > 0, 0.0)

    r_price = (pnl_price.sum(axis=1) / base).where(base > 0, 0.0)
    r_fx_add = ((pnl_fx.sum(axis=1) + cash_fx.sum(axis=1)) / base).where(base > 0, 0.0)
    r_fx = (1 + r_price + r_fx_add) / (1 + r_price) - 1
    r_other = (1 + total) / ((1 + r_price) * (1 + r_fx)) - 1
    daily = pd.DataFrame({"price": r_price, "fx": r_fx, "other": r_other, "total": total})

    window = (daily.index > start) & (daily.index <= end)
    cumulative = (1 + daily[window]).cumprod() - 1

    def window_sum(frame: pd.DataFrame) -> pd.Series:
        return frame[window].sum() if not frame.empty else pd.Series(dtype=float)

    price_sum, fx_sum = window_sum(pnl_price), window_sum(pnl_fx)
    rows = []
    for symbol in price_sum.index:
        if abs(price_sum[symbol]) < 0.005 and abs(fx_sum[symbol]) < 0.005:
            continue  # not held in the window
        currency = symbol_currency.get(symbol)
        series = price[symbol]
        # Changes are measured over the part of the window the instrument was actually held.
        held_days = qty.index[(qty[symbol] > 0) & (qty.index >= start) & (qty.index <= end)]
        since = max(start, held_days[0]) if len(held_days) else start
        until = min(end, held_days[-1] + pd.Timedelta(days=1)) if len(held_days) else end
        rows.append({
            "symbol": symbol,
            "currency": currency,
            "pnl_price": price_sum[symbol],
            "pnl_fx": fx_sum[symbol],
            "pnl_total": price_sum[symbol] + fx_sum[symbol],
            "price_change": series.asof(until) / series.asof(since) - 1 if series.asof(since) else None,
            "fx_change": (v.fx[currency].asof(until) / v.fx[currency].asof(since) - 1)
            if currency in v.fx.columns and currency != "PLN" else 0.0,
        })
    by_instrument = pd.DataFrame(rows, columns=["symbol", "currency", "pnl_price", "pnl_fx", "pnl_total",
                                                "price_change", "fx_change"])
    names = v.daily.drop_duplicates("symbol").set_index("symbol")["name"]
    by_instrument.insert(1, "name", by_instrument["symbol"].map(names))
    by_instrument = by_instrument.sort_values("pnl_total", ascending=False, ignore_index=True)

    fx_by_currency = by_instrument.groupby("currency")["pnl_fx"].sum().add(window_sum(cash_fx), fill_value=0.0)
    fx_by_currency = fx_by_currency.drop("PLN", errors="ignore")
    by_currency = pd.DataFrame({
        "currency": fx_by_currency.index,
        "pnl_fx": fx_by_currency.to_numpy(),
        "fx_change": [v.fx[c].asof(end) / v.fx[c].asof(start) - 1 if c in v.fx.columns else None
                      for c in fx_by_currency.index],  # None: no NBP rates for that currency yet
    })
    return Attribution(daily=daily, cumulative=cumulative, by_instrument=by_instrument, by_currency=by_currency)
