"""Return metrics on hand-computed examples."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from finance_analytics.portfolio import returns
from finance_analytics.portfolio.returns import (
    annualize,
    daily_returns,
    drawdown,
    monthly_returns,
    opening_capital,
    period_return,
    period_xirr,
    returns_for,
    twr_index,
    xirr,
    xirr_curve,
)

D = pd.Timestamp


def series(values: dict[str, float]) -> pd.Series:
    return pd.Series(list(values.values()), index=pd.to_datetime(list(values)))


# Deposit 1000 on day 1; +10% by day 2; deposit 1000 more on day 3 (no market move);
# +10% by day 4. TWR = 1.1 * 1.0 * 1.1 - 1 = 21%, whatever the timing of deposits.
VALUES = series({"2026-01-01": 1000, "2026-01-02": 1100, "2026-01-03": 2100, "2026-01-04": 2310})
FLOWS = series({"2026-01-01": 1000, "2026-01-03": 1000})


def test_daily_returns_and_twr_ignore_deposits():
    r = daily_returns(VALUES, FLOWS)
    assert r.tolist() == pytest.approx([0.0, 0.1, 0.0, 0.1])
    assert twr_index(VALUES, FLOWS).iloc[-1] == pytest.approx(1.21)
    assert period_return(twr_index(VALUES, FLOWS), D("2026-01-01"), D("2026-01-04")) == pytest.approx(0.21)
    # From day 2's close: only the day-4 gain counts.
    assert period_return(twr_index(VALUES, FLOWS), D("2026-01-02"), D("2026-01-04")) == pytest.approx(0.10)


def test_withdrawal_is_not_a_loss():
    values = series({"2026-01-01": 1000, "2026-01-02": 500})
    flows = series({"2026-01-01": 1000, "2026-01-02": -500})
    assert twr_index(values, flows).iloc[-1] == pytest.approx(1.0)


def test_a_withdrawal_leaves_at_the_end_of_its_day():
    """D-122: selling everything for 1050 after a close of 1000 is +5%, not −100% (nothing left at the close)."""
    values = series({"2026-01-01": 1000, "2026-01-02": 0, "2026-01-03": 0})
    flows = series({"2026-01-01": 1000, "2026-01-02": -1050})
    assert daily_returns(values, flows).tolist() == pytest.approx([0.0, 0.05, 0.0])
    # Part of it: 1100 at the close plus the 500 taken out, over the 1000 at risk.
    part = daily_returns(series({"2026-01-01": 1000, "2026-01-02": 1100}),
                         series({"2026-01-01": 1000, "2026-01-02": -500}))
    assert part.iloc[-1] == pytest.approx(0.6)


def test_xirr_known_cases():
    assert xirr([(date(2025, 1, 1), -1000), (date(2026, 1, 1), 1100)]) == pytest.approx(0.0998, abs=1e-3)
    # Excel's documented XIRR example: about 37.34%.
    flows = [(date(2008, 1, 1), -10000), (date(2008, 3, 1), 2750), (date(2008, 10, 30), 4250),
             (date(2009, 2, 15), 3250), (date(2009, 4, 1), 2750)]
    assert xirr(flows) == pytest.approx(0.3734, abs=1e-3)
    assert xirr([(date(2025, 1, 1), -1000), (date(2026, 1, 1), 500)]) == pytest.approx(-0.5, abs=1e-3)
    assert xirr([(date(2025, 1, 1), 1000)]) is None
    assert xirr([(date(2025, 1, 1), 1000), (date(2026, 1, 1), 1000)]) is None


def test_annualize_only_for_a_year_or_more():
    assert annualize(0.21, 30) is None
    assert annualize(0.21, 730) == pytest.approx(1.21 ** (365.25 / 730) - 1)


def test_drawdown_peak_trough_recovery():
    index = series({"2026-01-01": 1.0, "2026-01-02": 1.2, "2026-01-03": 0.9, "2026-01-04": 1.0,
                    "2026-01-05": 1.25})
    dd = drawdown(index)
    assert dd.max_drawdown == pytest.approx(0.9 / 1.2 - 1)
    assert (dd.peak, dd.trough, dd.recovered) == (D("2026-01-02"), D("2026-01-03"), D("2026-01-05"))
    assert dd.current == 0.0
    flat = drawdown(series({"2026-01-01": 1.0, "2026-01-02": 1.1}))
    assert flat.max_drawdown == 0.0 and flat.trough is None


def test_monthly_returns_grid():
    days = pd.date_range("2025-11-01", "2026-02-28", freq="D")
    index = pd.Series(1.0, index=days)
    index[index.index >= "2025-12-01"] = 1.1  # +10% in December
    index[index.index >= "2026-02-01"] = 0.99  # -10% in February
    grid = monthly_returns(index)
    assert grid.loc[2025, 12] == pytest.approx(0.10) and grid.loc[2026, 1] == pytest.approx(0.0)
    assert grid.loc[2026, 2] == pytest.approx(-0.10)
    assert grid.loc[2026, "year"] == pytest.approx(0.99 / 1.1 - 1)
    assert pd.isna(grid.loc[2026, 3])


def test_returns_for_window():
    result = returns_for(VALUES, FLOWS, D("2026-01-01"), D("2026-01-04"))
    assert result.twr == pytest.approx(0.21) and result.twr_annual is None
    assert result.index.iloc[-1] == pytest.approx(1.21)
    assert result.xirr is None  # annual rates are not reported for windows under a year


def test_xirr_differs_from_twr_when_timing_matters():
    # 1000 in, -20% in year one; 10000 more in, +20% in year two.
    values = series({"2024-01-01": 1000, "2025-01-01": 800, "2025-01-02": 10800, "2026-01-02": 12960})
    flows = series({"2024-01-01": 1000, "2025-01-02": 10000})
    result = returns_for(values, flows, D("2024-01-01"), D("2026-01-02"))
    assert result.twr == pytest.approx(0.8 * 1.2 - 1)  # -4%: the investments lost overall
    assert result.xirr > 0.15  # but most money came in before the good year: the saver gained


def test_underwater_is_the_lowest_profit_relative_to_deposits():
    """D-049, the user's example: 1000 PLN in, 800 at the lowest, 1200 today -> -20 %."""
    from finance_analytics.portfolio.returns import underwater

    days = pd.date_range("2026-01-01", periods=5, freq="D")
    values = pd.Series([1000.0, 900.0, 800.0, 1100.0, 1200.0], index=days)
    contributed = pd.Series([1000.0] * 5, index=days)
    uw = underwater(values, contributed)
    assert uw.worst == pytest.approx(-0.2) and uw.day == days[2] and uw.profit == pytest.approx(-200)
    assert uw.current == pytest.approx(0.2)
    # A later deposit raises the bar: 1000 + 1000 in, value 1500 -> -25 %.
    more = underwater(pd.Series([1000.0, 1500.0], index=days[:2]), pd.Series([1000.0, 2000.0], index=days[:2]))
    assert more.worst == pytest.approx(-0.25)
    # Never below the deposits: the lowest ratio is positive.
    assert underwater(values + 500, contributed).worst == pytest.approx(0.3)
    # From a start day on, and nothing before the first deposit.
    assert underwater(values, contributed, start=days[3]).worst == pytest.approx(0.1)
    assert underwater(values, pd.Series(0.0, index=days)).worst is None


def test_rounding_noise_is_not_capital():
    """D-062: a deposit and a withdrawal that cancel on day one leave 1e-13, not money at risk."""
    from finance_analytics.portfolio.returns import daily_returns, twr_index, underwater

    days = pd.date_range("2020-01-06", periods=3, freq="D")
    values = pd.Series([0.0, 1000.0, 1100.0], index=days)
    noise = 1e-13
    flows = pd.Series([noise, 1000.0], index=[days[0], days[1]])
    assert daily_returns(values, flows).iloc[0] == 0.0  # not -100 %
    assert twr_index(values, flows).iloc[-1] == pytest.approx(1.1)
    contributed = flows.reindex(days, fill_value=0.0).cumsum()
    uw = underwater(values, contributed)
    assert uw.worst == pytest.approx(0.0) and uw.current == pytest.approx(0.1)  # day one is not -100 %


def test_change_since_the_previous_close_ignores_deposits():
    """D-063: today's result is the value change minus today's deposit; the % is the TWR of the day."""
    from finance_analytics.portfolio.returns import change_since

    amount, pct = change_since(VALUES, FLOWS, D("2026-01-03"))
    assert amount == pytest.approx(210.0) and pct == pytest.approx(0.10)
    # Day 3: the 1000 deposit is not a gain.
    amount, pct = change_since(VALUES.loc[:"2026-01-03"], FLOWS, D("2026-01-02"))
    assert amount == pytest.approx(0.0) and pct == pytest.approx(0.0)
    # Over a weekend-like span (two days back) both days count.
    amount, pct = change_since(VALUES, FLOWS, D("2026-01-02"))
    assert amount == pytest.approx(210.0) and pct == pytest.approx(0.10)
    # No close before the first day: nothing to compare with.
    assert change_since(VALUES, FLOWS, D("2025-12-31")) is None


def test_position_result_trend_is_value_minus_the_cost_held_that_day():
    """D-054: a purchase raises value and cost together, so the result line does not jump; a sale lowers both."""
    from finance_analytics.portfolio.returns import position_result_trends

    days = pd.date_range("2026-01-01", "2026-01-05")
    value = [100.0, 110.0, 230.0, 240.0, 130.0]  # a second lot bought on the 3rd, the first sold on the 5th
    daily = pd.DataFrame({"date": days, "account_id": "a1", "account": "XTB", "kind": "position", "symbol": "X.US",
                          "value_pln": value})
    lots = pd.DataFrame({"account_id": ["a1", "a1"], "symbol": ["X.US", "X.US"],
                         "open_date": [pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-03")],
                         "close_date": [pd.Timestamp("2026-01-05"), pd.NaT], "cost_pln": [100.0, 115.0]})
    trends = position_result_trends(daily, lots, days[-1])
    assert trends == {("XTB", "X.US"): [0.0, 10.0, 15.0, 25.0, 15.0]}
    assert position_result_trends(daily, lots, days[-1], days=2)[("XTB", "X.US")] == [25.0, 15.0]


def test_xirr_curve_covers_the_whole_period():
    """D-084: the tile's curve: XIRR from the period start to each week, from the first week on."""
    days = pd.date_range("2024-01-01", "2026-01-01", freq="D")
    values = pd.Series(1000 * 1.10 ** ((days - days[0]).days / 365.25), index=days)  # +10% a year, no flows
    curve = xirr_curve(values, pd.Series(dtype=float, index=pd.DatetimeIndex([])), days[0])
    assert curve.index[0] <= D("2024-01-07") and curve.index[-1] <= days[-1]
    assert curve.to_numpy() == pytest.approx(0.10, abs=1e-6)
    empty = xirr_curve(values, pd.Series(dtype=float), days[-1])  # nothing after the start
    assert empty.empty and isinstance(empty.index, pd.DatetimeIndex)  # still comparable with dates ("1R" crash)
    assert empty[empty.index < D("2026-01-01")].empty


def test_xirr_curve_since_a_later_day_keeps_the_rate_from_the_start():
    """D-095: the rate from the first day, seen only over the last weeks: the same rates, fewer points."""
    days = pd.date_range("2024-01-01", "2026-01-01", freq="D")
    values = pd.Series(1000 * 1.10 ** ((days - days[0]).days / 365.25), index=days)
    flows = pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    whole = xirr_curve(values, flows, days[0], "D")
    recent = xirr_curve(values, flows, days[0], "D", since=D("2025-12-01"))
    assert recent.index[0] == D("2025-12-02") and recent.index[-1] == days[-1]
    pd.testing.assert_series_equal(recent, whole[whole.index > D("2025-12-01")])


def one_by_one(values: pd.Series, flows: pd.Series, start, freq: str, since=None) -> pd.Series:
    """`xirr_curve` the plain way: `period_xirr` for each day, without a rate where there is none."""
    after = values[values.index > (max(start, since) if since is not None else start)]
    ends = after.groupby(pd.Grouper(freq=freq)).tail(1).index
    rates = {end: period_xirr(values, flows.groupby(level=0).sum(), start, end) for end in ends}
    return pd.Series({day: rate for day, rate in rates.items() if rate is not None}, dtype=float)


def assert_same_curve(values: pd.Series, flows: pd.Series, start, freq: str = "D", since=None) -> pd.Series:
    curve, expected = xirr_curve(values, flows, start, freq, since), one_by_one(values, flows, start, freq, since)
    assert curve.index.tolist() == expected.index.tolist()  # the same days have no rate
    assert curve.tolist() == pytest.approx(expected.tolist(), rel=1e-9, abs=1e-9)
    return curve


@pytest.mark.parametrize("seed", range(30))
def test_xirr_curve_is_the_plain_solver_for_every_day(seed):
    """All days are solved together; on random values and flows the rates and the days without one are the same."""
    rnd = np.random.default_rng(seed)
    days = pd.date_range("2022-03-01", periods=int(rnd.integers(30, 700)))
    paid = np.zeros(len(days))
    when = np.sort(rnd.integers(0, len(days), int(rnd.integers(1, 40))))
    when[0] = 0 if seed % 2 else when[0]  # on the first day, or the history starts empty
    amounts = np.round(rnd.normal(800, 1500, len(when)), 2) * rnd.choice([0, 1, 1, 1], len(when))  # withdrawals, zeros
    np.add.at(paid, when, amounts)
    moves = np.exp(rnd.choice([-0.002, 0, 0.0005]) + rnd.choice([0.001, 0.01, 0.05]) * rnd.standard_normal(len(days)))
    values, held = np.zeros(len(days)), 0.0
    for i, move in enumerate(moves):
        held = max((held + paid[i]) * move, 0.0)
        values[i] = held
    series_of_values, flows = pd.Series(values, index=days), pd.Series(amounts, index=days[when])
    start = days[0] if seed % 3 else days[int(rnd.integers(0, len(days) - 5))]
    since = days[len(days) // 2] if seed % 4 == 0 else None
    for freq in ("W-FRI", "D"):
        assert_same_curve(series_of_values, flows, start, freq, since)


def test_xirr_curve_on_awkward_flows():
    days = pd.date_range("2024-01-01", periods=800)
    grown = pd.Series(1000 * 1.0003 ** np.arange(800), index=days)
    first_day = pd.Series([1000.0], index=[days[0]])
    none = first_day.iloc[:0]
    # One deposit, on the first day or before anything is worth something; two flows on the same day that cancel.
    assert len(assert_same_curve(grown, first_day, days[0])) == 799
    late = grown.where(grown.index >= days[100], 0.0)
    assert assert_same_curve(late, pd.Series([1000.0], index=[days[100]]), days[0]).index[0] > days[100]
    assert_same_curve(grown, pd.Series([1000.0, 500.0, -500.0], index=[days[0], days[50], days[50]]), days[0])
    # All flows on one day, later than the start.
    assert_same_curve(grown, pd.Series([700.0, 300.0], index=[days[0], days[0]]), days[0])
    assert_same_curve(grown, pd.Series([700.0, 300.0], index=[days[9], days[9]]), days[3])
    # A total loss, at once or withdrawn first: no rate after it, or the bisection's.
    lost = grown.where(grown.index < days[400], 0.0)
    assert assert_same_curve(lost, first_day, days[0]).index[-1] == days[399]
    assert len(assert_same_curve(lost, pd.Series([1000.0, -400.0], index=[days[0], days[300]]), days[0])) == 799
    # Nothing but money in, nothing but money out, nothing at all.
    assert assert_same_curve(grown * 0, first_day, days[0]).empty
    assert assert_same_curve(grown * 0, none, days[0]).empty
    assert_same_curve(grown, pd.Series([-50.0], index=[days[20]]), days[0])
    # A first day worth something else than was paid (D-126), a start before the history, a missing value.
    assert_same_curve(grown * 0.98, first_day, days[0])
    assert_same_curve(grown, first_day, days[0] - pd.Timedelta(days=5))
    assert_same_curve(grown.where(grown.index != days[5]), first_day, days[0])
    # Thousands of percent a year in the first days: beyond the common Newton steps, so solved one by one.
    jump = assert_same_curve(grown * np.where(np.arange(800) > 0, 1.05, 1.0), first_day, days[0])
    assert jump.iloc[0] > returns.XIRR_TOGETHER > jump.iloc[60] > 0


def test_xirr_curve_solves_ordinary_days_together(monkeypatch):
    """The point of `_period_xirrs`: the plain solver, slow for a long history, only where it is needed."""
    days = pd.date_range("2024-01-01", periods=600)
    values = pd.Series(1000 * 1.0002 ** np.arange(600), index=days)
    one_by_one_calls = []
    monkeypatch.setattr(returns, "period_xirr", lambda *args: one_by_one_calls.append(args))
    curve = xirr_curve(values, pd.Series([1000.0, 5.0], index=[days[0], days[90]]), days[0], "D")
    assert len(curve) == 599 and not one_by_one_calls


def test_xirr_of_a_short_period_is_put_on_a_yearly_basis():
    """D-084: a day or a month is annualised too, even far beyond the old ±1000% bracket."""
    assert xirr([(date(2026, 11, 18), -1000), (date(2026, 11, 19), 1008.4)]) == pytest.approx(
        1.0084 ** 365.25 - 1, rel=1e-6)
    assert xirr([(date(2026, 11, 18), -1000), (date(2026, 11, 19), 950)]) == pytest.approx(-1, abs=1e-6)
    assert xirr([(date(2026, 10, 19), -1000), (date(2026, 11, 19), 1040)]) == pytest.approx(
        1.04 ** (365.25 / 31) - 1, rel=1e-6)


def test_position_local_result_leaves_the_currency_out():
    """"Wynik %" per position: the instrument's move in its own currency, cost at the NBP rate of the opening day."""
    from finance_analytics.portfolio.returns import position_local_results

    days = pd.date_range("2026-01-01", "2026-01-03")
    fx = pd.DataFrame({"USD": [4.0, 4.0, 3.0], "PLN": 1.0}, index=days)
    daily = pd.DataFrame({
        "date": days[-1], "account_id": ["a1", "a1", "a2"], "account": ["XTB", "XTB", "PLN"], "kind": "position",
        "symbol": ["X.US", "X.US", "Y.PL"], "currency": ["USD", "USD", "PLN"],
        "value_local": [110.0, 110.0, 90.0], "value_pln": [330.0, 330.0, 90.0],
    })
    lots = pd.DataFrame({
        "account_id": ["a1", "a1", "a1", "a2"], "symbol": ["X.US", "X.US", "X.US", "Y.PL"],
        "open_date": [days[0], days[1], days[0], days[0]], "close_date": [pd.NaT, pd.NaT, days[1], pd.NaT],
        "cost_pln": [400.0, 400.0, 999.0, 100.0],  # 100 USD each at 4,00; the closed lot does not count
    })
    result = position_local_results(daily, lots, fx, days[-1])
    # 220 USD over 200 USD: +10 %, although in PLN (660 vs 800) it is a loss, because the dollar fell.
    assert result[("XTB", "X.US")] == pytest.approx(0.10)
    assert result[("PLN", "Y.PL")] == pytest.approx(-0.10)


def test_twr_zero_base_and_object_flows_do_not_raise():
    # value 0 -> positive -> 0, flows an empty object-dtype series (a slice without flows)
    idx = pd.date_range("2026-01-01", periods=5)
    values = pd.Series([0.0, 100.0, 110.0, 0.0, 0.0], index=idx)
    flows = pd.Series([], dtype=object)
    daily = daily_returns(values, flows)
    assert daily.notna().all() and (daily.abs() != float("inf")).all()
    assert twr_index(pd.Series(0.0, index=idx), flows).eq(1.0).all()


def test_a_period_from_the_first_day_starts_with_the_money_put_in():
    """D-126: 10 000 zł paid in, worth 9 950 zł at that day's close and 12 000 zł a year later: the profit is 2 000 zł
    and the annual rate is the one on 10 000 zł. A later start is measured from its close."""
    days = pd.date_range("2025-01-01", "2026-01-01", freq="D")
    values = pd.Series(9950.0, index=days)
    values.iloc[-1] = 12_000.0
    flows = pd.Series([10_000.0], index=[days[0]])
    assert opening_capital(values, flows, days[0]) == 10_000
    assert opening_capital(values, flows, days[1]) == 9950
    assert opening_capital(values, flows.iloc[:0], days[0]) == 9950  # no deposit: the close
    assert period_xirr(values, flows, days[0], days[-1]) == pytest.approx(1.2 ** (365.25 / 365) - 1, abs=1e-6)
    assert period_xirr(values, flows, days[1], days[-1]) == pytest.approx(
        (12_000 / 9950) ** (365.25 / 364) - 1, abs=1e-6)
