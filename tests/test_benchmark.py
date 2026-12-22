"""The portfolio against the S&P 500 (D-080, D-090): the shadow portfolio, the index in PLN and in its own currency."""

from __future__ import annotations

import sqlite3
from datetime import date

import pandas as pd
import pytest

from finance_analytics.db import migrate
from finance_analytics.market.update import with_benchmark
from finance_analytics.portfolio.benchmark import BENCHMARK_TICKER, compare, index_in_own_currency, index_in_pln

DAYS = pd.date_range("2026-01-01", periods=5, freq="D")
NO_FLOWS = pd.Series(dtype=float)


def test_same_as_index_is_not_beating_it():
    index = pd.Series([100.0, 110.0, 99.0, 120.0, 130.0], index=DAYS)
    total = index * 10  # the portfolio is exactly the index
    vs = compare(total, NO_FLOWS, index, DAYS[0])
    assert vs.gap.abs().max() == pytest.approx(0)
    assert not vs.beaten
    assert vs.index_return == pytest.approx(0.30)


def test_currency_gain_is_not_beating_the_index():
    # EUR stocks flat in euro while EUR/PLN rises 10%; the S&P 500 flat in dollars. The PLN value rises only on the
    # rate, so with the currency taken out (D-090) the portfolio merely matched the index.
    usd_index = pd.Series(100.0, index=DAYS)
    total = pd.Series([1000.0, 1025.0, 1050.0, 1075.0, 1100.0], index=DAYS)
    fx = total.diff().fillna(0.0)  # the whole change is the currency effect
    vs = compare(total, NO_FLOWS, usd_index, DAYS[0], fx_daily=fx)
    assert vs.gap.abs().max() == pytest.approx(0)
    assert vs.shadow.iloc[-1] == pytest.approx(1100)  # the shadow got the same euro gain
    assert vs.own_return == pytest.approx(0) and vs.index_return == pytest.approx(0)
    assert not vs.beaten


def test_index_beats_a_portfolio_that_only_had_currency_luck():
    # Same portfolio, but the S&P 500 rose 5% in dollars: it wins although the PLN value rose more.
    usd_index = pd.Series([100.0, 101.0, 102.0, 104.0, 105.0], index=DAYS)
    total = pd.Series([1000.0, 1025.0, 1050.0, 1075.0, 1100.0], index=DAYS)
    vs = compare(total, NO_FLOWS, usd_index, DAYS[0], fx_daily=total.diff().fillna(0.0))
    assert vs.shadow.iloc[-1] == pytest.approx(1100 * 1.05)
    assert vs.gap.iloc[-1] == pytest.approx(1100 - 1155)
    assert not vs.beaten


def test_deposit_with_currency_mix_buys_at_its_close():
    usd_index = pd.Series([100.0, 100.0, 110.0, 110.0, 110.0], index=DAYS)
    total = pd.Series([1000.0, 1500.0, 1650.0, 1650.0, 1815.0], index=DAYS)
    flows = pd.Series([500.0], index=[DAYS[1]])
    fx = pd.Series([0.0, 0.0, 0.0, 0.0, 165.0], index=DAYS)  # +10% on the currency on the last day
    vs = compare(total, flows, usd_index, DAYS[0], fx_daily=fx)
    # 1000 + 500 deposited at 100, +10% index, then +10% currency: 1500 × 1.1 × 1.1.
    assert vs.shadow.iloc[-1] == pytest.approx(1815)
    assert vs.gap.iloc[-1] == pytest.approx(0)
    assert vs.own_return == pytest.approx(0.10)  # without the currency, only the 10% of day 2


def test_day_shadow_follows_the_index_and_the_portfolio_currencies():
    """D-091: within one day the shadow starts with the portfolio's first point and moves by the index since the
    window start and by the portfolio's FX part."""
    from finance_analytics.portfolio.benchmark import compare_day

    moments = pd.date_range("2026-12-11 00:00", periods=4, freq="5min", tz="Europe/Warsaw")
    quotes = pd.Series([100.0, 101.0], index=pd.DatetimeIndex(["2026-12-10 21:00", "2026-12-10 23:05"], tz="UTC"))
    curve = pd.Series([10_000.0, 10_050.0, 10_150.0, 10_300.0], index=moments)
    fx_part = pd.Series([0.0, 0.0, 100.0, 100.0], index=moments)  # +1% of 10 000 zł on currencies
    day = compare_day(curve, quotes, fx_part)
    # The index moved 100 -> 101 at 00:05 local; the currency +1% from 00:10.
    assert day.shadow.tolist() == pytest.approx([10_000.0, 10_100.0, 10_201.0, 10_201.0])
    assert day.index_return == pytest.approx(0.01)
    assert day.gap(curve).tolist() == pytest.approx([0.0, -50.0, -51.0, 99.0])
    assert compare_day(curve, pd.Series(dtype=float), fx_part) is None
    late = pd.Series([100.0], index=pd.DatetimeIndex(["2026-12-11 12:00"], tz="UTC"))
    assert compare_day(curve, late, fx_part) is None  # nothing known at the window start


def test_index_in_own_currency_carries_closes():
    close = pd.Series([100.0, 102.0], index=[DAYS[0], DAYS[2]])
    level = index_in_own_currency(close, DAYS)
    assert level.tolist()[:3] == [100.0, 100.0, 102.0]
    assert level.iloc[3:].isna().all()


def test_deposit_buys_the_index_on_its_day():
    index = pd.Series([100.0, 100.0, 200.0, 200.0, 200.0], index=DAYS)
    # 1000 zł at the start, 1000 zł more on day 2 (bought at 100); the portfolio stays in cash.
    total = pd.Series([1000.0, 2000.0, 2000.0, 2000.0, 2000.0], index=DAYS)
    flows = pd.Series([1000.0, 1000.0], index=[DAYS[0], DAYS[1]])
    vs = compare(total, flows, index, DAYS[0])
    # The shadow: 10 units, then 10 more at 100 -> 20 units at 200 = 4000 zł.
    assert vs.shadow.iloc[-1] == pytest.approx(4000)
    assert vs.gap.iloc[-1] == pytest.approx(-2000)
    assert not vs.beaten


def test_withdrawal_sells_the_index_and_beating_it():
    index = pd.Series([100.0, 100.0, 100.0, 100.0, 50.0], index=DAYS)
    total = pd.Series([1000.0, 1000.0, 500.0, 500.0, 500.0], index=DAYS)  # cash, 500 zł taken out on day 3
    flows = pd.Series([-500.0], index=[DAYS[2]])
    vs = compare(total, flows, index, DAYS[0])
    assert vs.shadow.iloc[-1] == pytest.approx(250)  # 5 units left, at 50
    assert vs.gap.iloc[-1] == pytest.approx(250)
    assert vs.beaten


def test_period_start_and_last_index_close():
    index = pd.Series([100.0, 100.0, 120.0, 150.0, float("nan")], index=DAYS)  # no close on the last day yet
    total = pd.Series([1.0, 500.0, 600.0, 700.0, 900.0], index=DAYS)
    vs = compare(total, NO_FLOWS, index, DAYS[1])
    assert list(vs.gap.index) == list(DAYS[1:4])  # from the period start, up to the last close
    assert vs.gap.iloc[-1] == pytest.approx(700 - 750)


def test_no_index_on_the_start_day_is_no_comparison():
    index = pd.Series([float("nan"), 100.0, 100.0, 100.0, 100.0], index=DAYS)
    assert compare(pd.Series(1.0, index=DAYS), NO_FLOWS, index, DAYS[0]) is None
    assert compare(pd.Series(1.0, index=DAYS), NO_FLOWS, pd.Series(float("nan"), index=DAYS), DAYS[0]) is None


def test_index_in_pln_carries_closes_and_rates_but_not_past_the_last_close():
    close = pd.Series([10.0, 12.0], index=pd.to_datetime(["2026-01-02", "2026-01-04"]))
    fx = pd.Series([4.0, 3.5], index=pd.to_datetime(["2026-01-01", "2026-01-03"]))
    level = index_in_pln(close, fx, DAYS)
    assert level.isna().tolist() == [True, False, False, False, True]
    assert level.iloc[1:4].tolist() == [40.0, 35.0, 42.0]


def test_benchmark_and_the_what_if_series_are_fetched_from_the_portfolio_first_day():
    conn = sqlite3.connect(":memory:")
    migrate(conn)
    assert with_benchmark(conn, {}) == {}  # no portfolio, nothing to compare
    conn.execute("INSERT INTO accounts (id, alias, institution, kind, currency) "
                 "VALUES ('bank', 'Konto', 'bank', 'bank', 'PLN')")
    conn.execute("INSERT INTO cash_snapshots (account_id, date, balance, row_no) VALUES ('bank', '2025-03-01', 1, 1)")
    needed = with_benchmark(conn, {"AAPL": date(2025, 5, 1), "IWDA.L": date(2025, 6, 1)})
    # The S&P 500 (D-080), MSCI World and WIG20TR (D-104) from the first day, even when one is also held later.
    assert needed == {"AAPL": date(2025, 5, 1), BENCHMARK_TICKER: date(2025, 3, 1), "IWDA.L": date(2025, 3, 1),
                      "ETFBW20TR.WA": date(2025, 3, 1)}


def test_shadow_growth_is_its_return_without_deposits():
    """D-092: the hover of the main chart gives the shadow's TWR, growth − 1, which a deposit does not move."""
    index = pd.Series([100.0, 100.0, 110.0, 110.0, 121.0], index=DAYS)
    total = pd.Series([1000.0, 2000.0, 2200.0, 2200.0, 2420.0], index=DAYS)
    vs = compare(total, pd.Series([1000.0], index=[DAYS[1]]), index, DAYS[0])
    assert (vs.growth - 1).tolist() == pytest.approx([0.0, 0.0, 0.10, 0.10, 0.21])


def test_the_first_deposit_starts_both_when_given():
    """D-126: 1000 zł paid in, worth 990 zł at the first close, then both rise 10 %: the 10 zł lost on the first day
    is part of the gap, as with any later deposit."""
    index = pd.Series([100.0, 110.0, 110.0, 110.0, 110.0], index=DAYS)
    total = pd.Series([990.0, 1089.0, 1089.0, 1089.0, 1089.0], index=DAYS)
    vs = compare(total, NO_FLOWS, index, DAYS[0], opening=1000.0)
    assert vs.shadow.tolist() == pytest.approx([1000, 1100, 1100, 1100, 1100])
    assert vs.gap.iloc[0] == pytest.approx(-10) and vs.gap.iloc[-1] == pytest.approx(-11)
    assert vs.own_return == pytest.approx(0.089) and vs.index_return == pytest.approx(0.10)
