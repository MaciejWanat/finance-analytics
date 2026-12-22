"""Formulas rewritten to be faster (D-111) against the plain ones they replaced, kept here as the reference. Synthetic
data only."""

from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from test_live_redraw import inputs  # noqa: F401  (a fixture)

from finance_analytics.portfolio import bonds as bond_math
from finance_analytics.portfolio import insights
from finance_analytics.portfolio.slicing import QTY_NOISE, _position_flows
from finance_analytics.portfolio.valuation import market_days, value_portfolio


@pytest.fixture(scope="module")
def v(inputs):  # noqa: F811
    return value_portfolio(*inputs)


def plain_position_flows(v, calendar) -> pd.DataFrame:
    pos = v.daily[v.daily["kind"] == "position"]
    keys = ["account_id", "symbol"]
    qty = pos.pivot_table(index="date", columns=keys, values="qty", aggfunc="sum").reindex(calendar).fillna(0.0)
    unit = pos.assign(unit=pos["value_pln"] / pos["qty"]).pivot_table(
        index="date", columns=keys, values="unit", aggfunc="mean").reindex(index=calendar, columns=qty.columns)
    tickers = v.lots.drop_duplicates("symbol").set_index("symbol")["ticker"]
    currencies = pos.drop_duplicates(keys, keep="last").set_index(keys)["currency"]
    for column in qty.columns:
        ticker, currency = tickers.get(column[1]), currencies.get(column)
        if ticker in v.prices.columns and currency in v.fx.columns:
            unit[column] = unit[column].fillna((v.prices[ticker] * v.fx[currency]).reindex(calendar))
    unit = unit.ffill()
    change = qty.diff()
    change.iloc[0] = qty.iloc[0]
    change = change.where(change.abs() > QTY_NOISE, 0.0)
    amounts = (change * unit).where(change != 0)
    amounts.index.name = "date"
    long = amounts.stack(keys, future_stack=True).rename("amount_pln").reset_index()
    return long[long["amount_pln"].notna() & (long["amount_pln"] != 0)]


def test_position_flows(v):
    order = ["date", "account_id", "symbol"]
    got = _position_flows(v, v.total.index).sort_values(order, ignore_index=True)
    want = plain_position_flows(v, v.total.index)[[*order, "amount_pln"]].sort_values(order, ignore_index=True)
    assert len(want) > 20 and (want["amount_pln"] < 0).any()  # sales too
    pd.testing.assert_frame_equal(got, want, check_dtype=False, rtol=1e-12)


def plain_purchases(v, start, end) -> dict[tuple, tuple]:
    """(account, position) -> (cost, value), one table per position."""
    bought = v.lots[(v.lots["open_date"] >= start) & (v.lots["open_date"] <= end)]
    bought = bought[~(bought["close_date"].notna() & (bought["close_date"] <= end) & insights._technical(bought))]
    base = bought["position_id"].astype(str).str.split("/").str[0]
    out = {}
    for key, group in bought.groupby([bought["account_id"], base]):
        value = 0.0
        for lot in group.itertuples(index=False):
            currency = v.currencies.get(lot.ticker, "PLN") if isinstance(lot.ticker, str) else None
            if pd.notna(lot.close_date) and lot.close_date <= end:
                value += insights._proceeds(lot, v.fx, currency)
            else:
                price, rate = insights._price_today(v, lot.ticker, end)
                value += float(lot.volume_adj) * price * rate
        if not math.isnan(value) and not group["cost_pln"].isna().any():
            out[key] = (float(group["cost_pln"].sum()), value)
    return out


@pytest.mark.parametrize("before_end", [0, 60])
def test_purchases(v, before_end):
    start, end = v.total.index[0], v.total.index[-1] - pd.Timedelta(days=before_end)
    got = insights.purchases(v, start, end, from_first_day=True)
    want = plain_purchases(v, start, end)
    assert len(got) == len(want) > 5
    assert np.allclose(sorted(zip(got["cost"], got["value"], strict=True)), sorted(want.values()), rtol=1e-12)
    assert got["result"].is_monotonic_decreasing


def test_bond_values_every_day(inputs):  # noqa: F811
    """Each day's value is `gross_value` of that day, for every kind of bond, with lots bought on the same day."""
    bonds = inputs[0].bonds
    params, market, end = bonds.params(), bonds.market(), date(2026, 11, 20)
    lots, kinds = [], set()
    for code, p in sorted(params.items()):
        year, month = bond_math.series_maturity_month(code)
        sale = bond_math.add_months(date(year, month, 1), -p.kind.term_months)
        if p.type in kinds or not date(2019, 1, 1) <= sale <= end - timedelta(days=400):
            continue
        kinds.add(p.type)
        lots += [("a", code, pd.Timestamp(sale.replace(day=day)), n) for day, n in ((3, 7), (3, 5), (19, 2))]
    assert len(kinds) >= 5
    frame = pd.DataFrame(lots, columns=["account_id", "series", "purchase_date", "quantity"])
    got = bond_math.value_lots(frame, params, market, end).daily.set_index(["series", "date"])
    for code in frame["series"].unique():
        expected: dict[pd.Timestamp, tuple[int, float]] = {}
        for lot in frame[frame["series"] == code].itertuples(index=False):
            bought = lot.purchase_date.date()
            periods = bond_math.schedule(params[code], bought, market, until=end)
            for n in range((end - bought).days + 1):
                day = bought + timedelta(days=n)
                value = bond_math.gross_value(params[code], periods, day)
                if value is not None:
                    quantity, total = expected.get(pd.Timestamp(day), (0, 0.0))
                    expected[pd.Timestamp(day)] = quantity + lot.quantity, total + float(value * lot.quantity)
        mine = got.loc[code]
        assert len(mine) == len(expected)
        assert np.allclose(mine["value"], [expected[day][1] for day in mine.index], rtol=1e-12), code
        assert mine["qty"].tolist() == [expected[day][0] for day in mine.index]


def test_costs_flows_and_income_at_the_rate_of_their_day(v, inputs):  # noqa: F811
    accounts = inputs[0].accounts.set_index("account_id")["currency"]
    for lot in v.lots.itertuples(index=False):
        rate = v.fx[lot.account_currency].asof(lot.open_date)
        assert lot.cost_pln == pytest.approx(lot.purchase_value * rate, nan_ok=True)
    ledger = inputs[0].ledger
    paid = ledger[ledger["type"].isin(["DIVIDEND", "WHT"])].dropna(subset=["symbol"])
    want = sum(row.amount * v.fx[accounts[row.account_id]].asof(row.date) for row in paid.itertuples(index=False))
    assert len(paid) and v.income["amount_pln"].sum() == pytest.approx(want)


def test_market_days(v):
    """Day by day: something held into the day, or bought on it, has a new price or rate (D-129)."""
    rows = v.daily[(v.daily["kind"] != "bond") & (v.daily["qty"] != 0)]
    tickers = v.lots.drop_duplicates("symbol").set_index("symbol")["ticker"]
    names = {day: set(group["symbol"].map(tickers).dropna()) | set(group["currency"]) - {"PLN"}
             for day, group in rows.groupby("date")}
    wide = pd.concat([v.prices, v.fx.drop(columns="PLN")], axis=1)
    moved = wide.diff().abs() > 0
    want = [day for day in wide.index
            if moved.loc[day, sorted(names.get(day, set()) | names.get(day - timedelta(days=1), set()))].any()]
    assert 0 < len(want) < int(moved.any(axis=1).sum())  # the days before the first position do not count
    pd.testing.assert_index_equal(market_days(v), pd.DatetimeIndex(want), check_names=False, exact=False)


def test_bond_inputs_still_offer_every_series(inputs):  # noqa: F811
    """The valuation reads only the series held; the pages that offer others still get them all."""
    assert len(inputs[0].bonds.params()) == len(inputs[0].bonds.series) > 100
