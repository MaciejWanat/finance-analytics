"""The portfolio against the S&P 500 (D-080, D-090, D-166): the shadow portfolio, the index in PLN and in its own
currency, and the split of the gap."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime

import pandas as pd
import pytest

from finance_analytics.db import migrate
from finance_analytics.market.update import with_benchmark
from finance_analytics.portfolio.benchmark import (
    BENCHMARK_TICKER,
    against_index,
    compare,
    day_against_index,
    index_in_own_currency,
    index_in_pln,
    index_to_now,
    rate_path,
)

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


# ------------------------------------------------------------------------- the gap in złoty and its two parts (D-166)


def against(total, index, dollar, fx=None, flows=NO_FLOWS):
    def daily(values):
        return pd.Series(values, index=DAYS, dtype=float)
    return against_index(daily(total), flows, daily(index), daily(dollar), DAYS[0],
                         fx_daily=daily(fx or [0.0] * 5), opening=float(total[0]))


def test_a_stronger_dollar_is_money_the_portfolio_did_not_make():
    """Nothing moved but the dollar, and nothing was held in it: the index would have earned that 10 %."""
    vs = against([1000] * 5, [100] * 5, [4.0, 4.1, 4.2, 4.3, 4.4])
    assert vs.last == pytest.approx(-100) and not vs.beaten
    assert vs.choice == pytest.approx(0) and vs.currency == pytest.approx(-100)
    assert vs.growth.iloc[-1] == pytest.approx(1.10)


def test_the_parts_can_have_opposite_signs_and_add_up():
    """Polish bonds +10 %, the S&P 500 +20 % in dollars, the dollar −10 %: 1100 zł against 1000 × 1.2 × 0.9."""
    vs = against([1000, 1000, 1000, 1000, 1100], [100, 100, 100, 100, 120], [4.0, 4.0, 4.0, 4.0, 3.6])
    assert vs.last == pytest.approx(20) and vs.beaten
    assert vs.choice == pytest.approx(1100 - 1200) and vs.currency == pytest.approx(120)
    assert vs.own_return == pytest.approx(0.10) and vs.index_return == pytest.approx(0.20)


def test_a_portfolio_in_dollars_has_no_currency_part():
    """1000 zł, then 500 zł more; stocks +5 % and the index +10 %, then the dollar +10 % on both."""
    vs = against([1000, 1500, 1575, 1732.5, 1732.5], [100, 100, 110, 110, 110], [4.0, 4.0, 4.0, 4.4, 4.4],
                 fx=[0, 0, 0, 157.5, 0], flows=pd.Series([500.0], index=[DAYS[1]]))
    assert vs.last == pytest.approx(1732.5 - 1500 * 1.1 * 1.1)
    assert vs.currency == pytest.approx(0) and vs.choice == pytest.approx(-82.5)


def test_no_dollar_rate_is_no_comparison():
    assert against([1000] * 5, [100] * 5, [float("nan")] * 5) is None


def test_restated_in_todays_zloty_the_parts_still_add_up():
    vs = against([1000, 1000, 1000, 1000, 1100], [100, 100, 100, 100, 120], [4.0, 4.0, 4.0, 4.0, 3.6])
    real = vs.restated(pd.Series([1.25, 1.2, 1.1, 1.05, 1.0], index=DAYS))
    assert (real.last, real.choice, real.currency) == pytest.approx((20, -100, 120))  # the last day's złoty is today's
    assert real.growth.iloc[0] == pytest.approx(1) and real.growth.iloc[-1] == pytest.approx(1.08 / 1.25)
    assert real.gap.iloc[1] == pytest.approx(vs.gap.iloc[1] * 1.2)


MOMENTS = pd.date_range("2026-12-11 00:00", periods=3, freq="h", tz="Europe/Warsaw")


def test_over_hours_the_index_is_bought_at_the_close_before():
    """D-097, D-166: 1000 zł at the close (NBP 4,00). By the first moment the dollar is 2 % up and the portfolio's own
    currencies 1 %; then the index gains 10 %. The gap starts at zero, with both lines, and ends at the true amount."""
    total = pd.Series([1010.0, 1010.0, 1010.0], index=MOMENTS)
    vs = against_index(total, pd.Series(0.0, index=MOMENTS), pd.Series([100.0, 100.0, 110.0], index=MOMENTS),
                       pd.Series(4.08, index=MOMENTS), MOMENTS[0], fx_daily=pd.Series(0.0, index=MOMENTS),
                       opening=1000.0, close=1000.0, dollar_close=4.0)
    assert vs.gap.iloc[0] == pytest.approx(0) and vs.last == pytest.approx(1010 - 1000 * 1.02 * 1.1)
    assert vs.choice == pytest.approx(1010 - 1010 * 1.1) and vs.currency == pytest.approx(-11)
    assert vs.growth.iloc[0] == pytest.approx(1) and vs.growth.iloc[-1] == pytest.approx(1.122)


def test_within_a_day_the_index_is_bought_at_the_close_before():
    """1000 zł at yesterday's close and 100 zł paid in today, which both hold all day; the dollar opens 2 % up, the
    index gains 1 % at the end."""
    quotes = pd.Series([100.0, 101.0], index=pd.DatetimeIndex(["2026-12-10 21:00", "2026-12-11 00:30"], tz="UTC"))
    curve = pd.Series([1110.0, 1110.0, 1120.0], index=MOMENTS)
    dollar, still = pd.Series(4.08, index=MOMENTS), pd.Series(0.0, index=MOMENTS)
    vs = day_against_index(curve, quotes, dollar, still, opening=1000.0, paid=100.0, dollar_close=4.0)
    assert vs.gap.tolist() == pytest.approx([-10, -10, 1120 - 1120 * 1.01])
    assert vs.choice == pytest.approx(1120 - 1110 * 1.01) and vs.currency == pytest.approx(-10.1)
    assert vs.growth.iloc[-1] == pytest.approx((1120 * 1.01 - 100) / 1000)
    assert vs.own_return == pytest.approx(1120 / 1110 - 1)
    assert day_against_index(curve, quotes, None, still, opening=1000.0, paid=0.0, dollar_close=4.0) is None


def test_the_dollar_moves_with_the_market_and_ends_at_the_rate_of_the_valuation():
    quotes = pd.Series([4.0, 4.2], index=pd.DatetimeIndex(["2026-12-10 23:30", "2026-12-11 00:30"], tz="UTC"))
    # 00:00, 01:00 and 02:00 in Warsaw are 23:00, 00:00 and 01:00 in UTC: before the first quote the next one known.
    assert rate_path(quotes, MOMENTS, 4.1).tolist() == pytest.approx([4.0 / 4.2 * 4.1, 4.0 / 4.2 * 4.1, 4.1])
    assert rate_path(pd.Series(dtype=float), MOMENTS, 4.1) is None
    assert rate_path(quotes, MOMENTS, float("nan")) is None


# ---------------------------------------------------------------------------- the index up to now, from quotes (D-167)

WEEK = pd.date_range("2026-12-14", "2026-12-20", freq="D")  # Monday to Sunday; US sessions from 14:30 to 21:00 UTC


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def level_at(now, closes, quotes, unconfirmed=()):
    """The level of each day of the week up to `now`. `closes`: day of December -> the total-return close; `quotes`:
    moment -> the price index, or None when the holdings have no live prices."""
    def lookup(ticker, moment):
        assert ticker == "^GSPC"
        return max(((seen, price) for seen, price in quotes.items() if seen <= moment), default=None)

    days = pd.date_range(WEEK[0], now.date(), freq="D")
    close = pd.Series(list(closes.values()), index=pd.DatetimeIndex([f"2026-12-{day}" for day in closes]), dtype=float)
    result = index_to_now(close, [pd.Timestamp(f"2026-12-{day}") for day in unconfirmed],
                          lookup if quotes is not None else None, days, now)
    return result.level.round(6).tolist(), result.quoted


def test_during_a_session_the_index_moves_with_its_quotes():
    level, quoted = level_at(at(16, 17), {14: 1000, 15: 1010}, {at(15, 21): 6000.0, at(16, 16, 58): 6060.0})
    assert level == [1000, 1010, pytest.approx(1010 * 1.01)] and quoted


def test_between_sessions_the_index_stands_at_its_last_close():
    # Wednesday morning, and Sunday: no session has opened since the last close, so nothing is missing.
    assert level_at(at(16, 10), {14: 1000, 15: 1010}, {at(15, 21): 6000.0}) == ([1000, 1010, 1010], False)
    week = {14: 1000, 15: 1010, 16: 1020, 17: 1030, 18: 1040}
    assert level_at(at(20, 12), week, {}) == ([1000, 1010, 1020, 1030, 1040, 1040, 1040], False)


def test_a_close_yahoo_has_not_given_yet_comes_from_the_quotes_of_that_session():
    level, quoted = level_at(at(16, 10), {14: 1000}, {at(14, 21): 6000.0, at(15, 20, 55): 6120.0})
    assert level == [1000, 1020, 1020] and quoted


def test_a_finished_session_known_only_in_part_ends_the_comparison():
    """The app was closed in the middle of Tuesday's session: its last quote is not Tuesday's close, and the holdings
    are not valued at it either."""
    level, quoted = level_at(at(16, 10), {14: 1000}, {at(14, 21): 6000.0, at(15, 17): 6120.0})
    assert level[0] == 1000 and pd.isna(level[1:]).all() and not quoted
    # On the day itself it counts, as the live prices of the holdings from that moment do.
    assert level_at(at(15, 21, 30), {14: 1000}, {at(14, 21): 6000.0, at(15, 17): 6120.0}) == ([1000, 1020], True)


def test_no_quote_of_the_open_session_ends_the_comparison_at_the_close():
    level, quoted = level_at(at(16, 17), {14: 1000, 15: 1010}, {at(15, 21): 6000.0})
    assert level[:2] == [1000, 1010] and pd.isna(level[2]) and not quoted


def test_without_live_prices_of_the_holdings_the_index_stays_at_its_closes():
    """Offline the holdings stand at their saved prices, so today's quotes of the index alone would not be fair."""
    level, quoted = level_at(at(16, 17), {14: 1000, 15: 1010}, None)
    assert level[:2] == [1000, 1010] and pd.isna(level[2]) and not quoted
    assert level_at(at(16, 10), {14: 1000, 15: 1010}, None) == ([1000, 1010, 1010], False)  # before the open


def test_a_close_fetched_during_the_session_gives_way_to_newer_quotes():
    """D-130: 1015 was the price at the time of the fetch. Without quotes it stands, as the prices fetched with it."""
    closes = {14: 1000, 15: 1010, 16: 1015}
    quotes = {at(15, 21): 6000.0, at(16, 18): 6120.0}
    assert level_at(at(16, 18), closes, quotes, unconfirmed=[16]) == ([1000, 1010, pytest.approx(1010 * 1.02)], True)
    assert level_at(at(16, 18), closes, {}, unconfirmed=[16]) == ([1000, 1010, 1015], False)
    assert level_at(at(16, 22), closes, quotes) == ([1000, 1010, 1015], False)  # final: the quotes are not needed
