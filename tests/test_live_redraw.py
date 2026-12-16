"""Live redraws of Portfel (D-111): what is computed once per data version and only finished with the newest quotes
must give what computing everything again would. No network, synthetic data."""

from __future__ import annotations

import random
from datetime import date

import numpy as np
import pandas as pd
import pytest

from finance_analytics.config import Settings
from finance_analytics.portfolio.attribution import Gains, _pnl_tables, gains
from finance_analytics.portfolio.returns import (
    local_results,
    position_local_costs,
    position_local_results,
    position_result_trends,
    result_trends,
)
from finance_analytics.portfolio.slicing import Slice, slice_valuation, without_accounts
from finance_analytics.portfolio.valuation import apply_live, load_inputs, rates_at, value_portfolio


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    """The mock export with bonds and bank accounts, valued with synthetic prices."""
    from conftest import go_online
    from test_market import TODAY, FakePriceClient, fake_nbp_get

    from finance_analytics.market import nbp
    from finance_analytics.market.update import update_market
    from finance_analytics.mock.bonds import write_mock_bonds
    from finance_analytics.mock.cash import write_mock_cash
    from finance_analytics.mock.xtb_export import write_mock_export
    from finance_analytics.sources.sync import import_xtb, sync

    folder = tmp_path_factory.mktemp("live")
    settings = Settings(data_dir=folder / "data")
    write_mock_export(folder / "export")
    import_xtb(folder / "export", settings)
    write_mock_bonds(settings.manual_dir / "bonds.csv")
    write_mock_cash(settings.accounts_file, settings.manual_dir / "cash_balances.csv")
    sync(settings)
    go_online(settings)
    update_market(settings, today=TODAY, price_client=FakePriceClient(),
                  fx_fetch=lambda c, s, e: nbp.fetch_rates(c, s, e, get=fake_nbp_get([])),
                  cpi_fetch=lambda: [(2026, 1, 100.0, 103.0)])
    return load_inputs(settings.db_path), TODAY


def quotes(base, seed: int) -> tuple[dict, dict]:
    rnd = random.Random(seed)
    prices = {t: float(p) * rnd.uniform(0.97, 1.03) for t, p in base.prices.iloc[-1].dropna().items()}
    rates = {c: float(r) * rnd.uniform(0.99, 1.01) for c, r in base.fx.iloc[-1].items() if c != "PLN"}
    return prices, rates


# ------------------------------------------------------------------ the formulas as they were before D-111


def old_fx_pnl(v) -> pd.DataFrame:
    _, pnl_fx, cash_fx, symbol_currency, _, _ = _pnl_tables(v)
    by_currency = pnl_fx.T.groupby(pd.Series(symbol_currency)).sum().T if not pnl_fx.empty else pd.DataFrame(
        index=v.total.index)
    return by_currency.add(cash_fx, fill_value=0.0).fillna(0.0).drop(columns=["PLN"], errors="ignore")


def old_daily_sources(v) -> pd.DataFrame:
    calendar = v.total.index
    pnl_price, pnl_fx, cash_fx, *_ = _pnl_tables(v)
    bond_rows = v.daily[v.daily["kind"] == "bond"]
    value = bond_rows.groupby("date")["value_pln"].sum().reindex(calendar, fill_value=0.0)
    flows = (v.flows[v.flows["symbol"].isin(set(bond_rows["symbol"]))].groupby("date")["amount_pln"].sum()
             .reindex(calendar, fill_value=0.0))
    return pd.DataFrame({
        "market": pnl_price.sum(axis=1).reindex(calendar),
        "bonds": value - value.shift(1, fill_value=0.0) - flows,
        "fx": pnl_fx.sum(axis=1).reindex(calendar).add(cash_fx.sum(axis=1).reindex(calendar), fill_value=0.0),
    }, index=calendar).fillna(0.0)


def old_local_results(daily, lots, fx, end) -> pd.Series:
    held = daily[(daily["date"] == end) & (daily["kind"] == "position")]
    keys = ["account", "symbol"]
    value, currency = held.groupby(keys)["value_local"].sum(), held.groupby(keys)["currency"].last()
    aliases = daily.drop_duplicates("account_id").set_index("account_id")["account"]
    costs: dict = {}
    for lot in lots[lots["close_date"].isna()].itertuples(index=False):
        key = (aliases.get(lot.account_id), lot.symbol)
        if key in currency.index:
            rate = 1.0 if currency[key] == "PLN" else fx[currency[key]].asof(lot.open_date)
            costs[key] = costs.get(key, 0.0) + lot.cost_pln / rate
    return pd.Series({key: value[key] / costs[key] - 1 for key in value.index})


def assert_same_gains(quick: Gains, v) -> None:
    pd.testing.assert_frame_equal(quick.fx, old_fx_pnl(v), rtol=1e-9, atol=1e-7, check_names=False)
    pd.testing.assert_frame_equal(quick.sources, old_daily_sources(v), rtol=1e-9, atol=1e-7, check_names=False)


# ------------------------------------------------------------------------------------------------ the tests


PARTS = {"whole": Slice(), "stocks": Slice(frozenset({"stock"})), "cash": Slice(frozenset({"cash"})),
         "bonds": Slice(frozenset({"bond"}))}


@pytest.mark.parametrize("part", PARTS.values(), ids=PARTS.keys())
def test_gains_of_the_last_day_match_computing_everything_again(inputs, part):
    data, today = inputs
    base = value_portfolio(data, today)
    banks = set(data.cash_snapshots["account_id"])
    assert banks and (base.daily["kind"] == "bond").any()
    history = gains(without_accounts(slice_valuation(base, part), banks))
    assert_same_gains(history, without_accounts(slice_valuation(base, part), banks))
    for seed in range(8):
        live = without_accounts(slice_valuation(apply_live(base, *quotes(base, seed)), part), banks)
        assert_same_gains(history.with_last_day(live), live)
    # The history is shared by every redraw, so it must come out untouched.
    assert_same_gains(history, without_accounts(slice_valuation(base, part), banks))


def test_gains_with_only_a_currency_or_only_a_price_moving(inputs):
    data, today = inputs
    base = value_portfolio(data, today)
    prices, rates = quotes(base, 1)
    for live_prices, live_fx in (({}, rates), (prices, {}), ({}, {}), (dict([next(iter(prices.items()))]), {})):
        live = apply_live(base, live_prices, live_fx)
        assert_same_gains(gains(base).with_last_day(live), live)


def test_gains_start_over_when_more_than_the_last_day_differs(inputs):
    data, today = inputs
    history = gains(value_portfolio(data, date.fromordinal(today.toordinal() - 1)))
    v = value_portfolio(data, today, live_fx={"NEW": 2.0})  # another day, and a currency without history
    assert_same_gains(history.with_last_day(v), v)
    assert_same_gains(gains(value_portfolio(data, today)).with_last_day(v), v)


def test_gains_of_a_first_day():
    from test_valuation import FX, PRICES, D, lot, make_inputs

    inputs = make_inputs(lots=[lot()], ledger=[("usd", D("2026-01-05"), "DEPOSIT", 2000.0)], prices=PRICES, fx=FX)
    v = value_portfolio(inputs, date(2026, 1, 5))
    one = gains(v).with_last_day(apply_live(v, {"NVDA": 120.0}, {"USD": 5.0}))
    assert len(one.sources) == 1 and one.sources.to_numpy().sum() == 0 and one.fx.to_numpy().sum() == 0


def test_results_and_trends_take_today_from_the_quotes(inputs):
    data, today = inputs
    base = value_portfolio(data, today)
    end = base.total.index[-1]
    costs, trends = position_local_costs(base.daily, base.lots, base.fx, end), result_trends(base.daily, base.lots, end)
    for seed in range(8):
        live = apply_live(base, *quotes(base, seed))
        rows = live.daily[(live.daily["date"] == end) & (live.daily["kind"] == "position")]
        held = rows.groupby(["account", "symbol"])
        quick = local_results(held["value_local"].sum(), costs)
        pd.testing.assert_series_equal(quick, old_local_results(live.daily, live.lots, live.fx, end), rtol=1e-12,
                                       check_names=False)
        pd.testing.assert_series_equal(quick, position_local_results(live.daily, live.lots, live.fx, end))
        today_values = held["value_pln"].sum()
        assert trends.with_today(today_values) == position_result_trends(live.daily, live.lots, end)
    assert trends.values == position_result_trends(base.daily, base.lots, end)  # shared, so left as it was


def test_rates_at_is_asof_for_many_rows():
    days = pd.date_range("2026-01-01", "2026-01-06")
    fx = pd.DataFrame({"USD": [np.nan, 4.0, np.nan, 4.2, 4.3, 4.4], "PLN": 1.0}, index=days)
    wanted = [("USD", days[0]), ("USD", days[2]), ("USD", pd.Timestamp("2026-02-01")), ("PLN", days[3]),
              ("CHF", days[3]), ("USD", pd.Timestamp("2025-12-01")), ("USD", pd.NaT)]
    got = rates_at(fx, [c for c, _ in wanted], [d for _, d in wanted])
    assert got == pytest.approx([np.nan, 4.0, 4.4, 1.0, np.nan, np.nan, np.nan], nan_ok=True)
    assert len(rates_at(fx, [], [])) == 0
    assert np.isnan(rates_at(pd.DataFrame(), ["USD"], [days[0]])).all()


# ------------------------------------------------------------------------------------------------ the charts


def test_sparkline_is_a_valid_figure():
    """Written as plain data for speed, so nothing but this test validates it."""
    import plotly.graph_objects as go
    from ui.charts import sparkline

    for water in (True, False):
        for values in ([1.0, -2.0, 3.0], [0.0, 0.0], [5.0, 6.0]):
            fig = go.Figure(sparkline(values, color="#2a78d6", mode="dark", water=water))
            assert list(fig.data[-1].y) == values and fig.layout.height == 56


def test_moments_are_drawn_at_their_local_time():
    """Plotly drops the offset of an aware date: the same clock time must come out without it."""
    import json

    import plotly.io
    from ui.charts import line_chart, result_chart

    hours = pd.date_range("2026-11-16 09:00", periods=48, freq="h", tz="Europe/Warsaw")
    series = pd.Series(np.arange(48.0), index=hours)
    for fig in (result_chart(series, mode="light"), line_chart(series.to_frame("a"), mode="light")):
        drawn = json.loads(plotly.io.to_json(fig))["data"][-1]["x"]
        assert drawn[0].startswith("2026-11-16T09:00:00") and "+" not in drawn[0]
