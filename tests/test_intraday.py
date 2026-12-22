"""The portfolio within one day, for the "1D" range (D-070), and every hour for "1T" and "1M" (D-097):
synthetic quotes, no network."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from test_valuation import FX, PRICES, D, lot, make_inputs

from finance_analytics.config import Settings
from finance_analytics.db import connect, migrate
from finance_analytics.market import intraday as market_intraday
from finance_analytics.market.hours import NEW_YORK
from finance_analytics.market.network import OfflineError
from finance_analytics.portfolio.intraday import (
    DayWindow,
    Span,
    by_us_day,
    day_total,
    day_window,
    intraday_values,
    moment_flows,
    moment_index,
    pinned,
    span_values,
    span_window,
)
from finance_analytics.portfolio.valuation import value_portfolio

DAY = D("2026-01-07")
LEDGER = [("usd", D("2026-01-05"), "DEPOSIT", 2000.0), ("usd", D("2026-01-05"), "BUY", -1000.0)]
WINDOW = DayWindow(DAY, D("2026-01-06"), datetime(2026, 1, 7, tzinfo=UTC), datetime(2026, 1, 8, tzinfo=UTC),
                   datetime(2026, 1, 8, tzinfo=UTC))


def quotes(rows) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=["ticker", "ts", "price"])
    frame["ts"] = pd.to_datetime(frame["ts"], utc=True)
    return frame.pivot_table(index="ts", columns="ticker", values="price", aggfunc="last")


QUOTES = quotes([
    ("NVDA", "2026-01-06 21:00", 105.0),  # the previous session's last price
    ("NVDA", "2026-01-07 15:00", 108.0),
    ("NVDA", "2026-01-07 20:55", 110.0),
    ("USDPLN=X", "2026-01-07 00:00", 4.0),
    ("USDPLN=X", "2026-01-07 20:00", 4.1),
])


def valuation():
    return value_portfolio(make_inputs(lots=[lot()], ledger=LEDGER, prices=PRICES, fx=FX), date(2026, 1, 7))


def at(series: pd.Series, moment: str) -> float:
    return float(series[series.index == pd.Timestamp(moment, tz="UTC")].iloc[0])


def test_the_last_point_is_the_daily_valuation():
    v = valuation()
    total = intraday_values(v, WINDOW, QUOTES).total
    assert total.iloc[-1] == pytest.approx(v.total[DAY])
    assert total.index[0] == pd.Timestamp("2026-01-07", tz="UTC") and len(total) == 24 * 12 + 1


def test_prices_and_rates_move_each_row_relative_to_the_end():
    v = valuation()
    total = intraday_values(v, WINDOW, QUOTES).total
    position, cash = 10 * 110 * 4.1, 1000 * 4.1  # the daily values at the end of the day
    # 10:00 UTC: NVDA still at the previous close (105), the rate at 4.0; cash moves with the rate only.
    expected = position * (105 / 110) * (4.0 / 4.1) + cash * (4.0 / 4.1)
    assert at(total, "2026-01-07 10:00") == pytest.approx(expected)
    expected = position * (108 / 110) * (4.0 / 4.1) + cash * (4.0 / 4.1)
    assert at(total, "2026-01-07 15:00") == pytest.approx(expected)


def test_the_day_total_alone_is_the_sum_of_the_rows():
    """`day_total` (the sparkline of "Dzisiaj", D-117): the same sum as the rows, without the accounts left out."""
    v = valuation()
    intra = intraday_values(v, WINDOW, QUOTES)
    pd.testing.assert_series_equal(day_total(v, WINDOW, QUOTES), intra.total, check_names=False, check_freq=False,
                                   check_index_type=False, rtol=1e-12)
    account = intra.rows["account"].iloc[0]
    assert day_total(v, WINDOW, QUOTES, leave_out=frozenset({account})).abs().max() == 0  # one account: nothing left
    assert day_total(v, WINDOW, pd.DataFrame()).nunique() == 1  # nothing known: flat
    before = DayWindow(D("2025-12-01"), D("2025-11-30"), WINDOW.start, WINDOW.end, WINDOW.until)
    assert day_total(v, before, QUOTES).empty  # nothing held that day


def test_currency_part_and_breakdown():
    intra = intraday_values(valuation(), WINDOW, QUOTES)
    # Rates alone: everything in USD went from 4.0 to 4.1 PLN.
    assert intra.fx_part.iloc[-1] == pytest.approx((10 * 110 + 1000) * 4.1 * (1 - 4.0 / 4.1))
    parts = intra.by("kind")
    assert set(parts.columns) == {"position", "cash"} and parts.iloc[-1].sum() == pytest.approx(intra.total.iloc[-1])


def test_split_into_prices_and_rates_since_the_window_start():
    split = intraday_values(valuation(), WINDOW, QUOTES).split()
    last = split.iloc[-1]
    assert last["price"] == pytest.approx((10 * 110 * 4.1 + 1000 * 4.1) / (10 * 105 * 4.1 + 1000 * 4.1) - 1)
    assert last["fx"] == pytest.approx(4.1 / 4.0 - 1)  # everything is in USD
    assert (1 + last["total"]) == pytest.approx((1 + last["price"]) * (1 + last["fx"]) * (1 + last["other"]))
    assert split.iloc[0].abs().max() == 0


def test_an_instrument_without_quotes_stays_flat_and_is_reported():
    v = valuation()
    intra = intraday_values(v, WINDOW, QUOTES.drop(columns="NVDA"))
    assert intra.missing == ["NVDA.US"]
    position = intra.rows[intra.rows["kind"] == "position"].set_index("ts")["value_pln"]
    assert position.iloc[0] == pytest.approx(10 * 110 * 4.1 * 4.0 / 4.1)  # only the rate moves it
    assert intraday_values(v, WINDOW, pd.DataFrame()).total.nunique() == 1  # nothing known: flat


def test_window_by_calendar_day_and_by_us_session():
    now = datetime(2026, 11, 18, 18, 0, tzinfo=UTC)
    calendar = day_window(D("2026-11-18"), by_us_session=False, now=now)
    assert calendar.base == D("2026-11-17") and calendar.start.hour == 0 and calendar.end == now.astimezone()
    assert calendar.until - calendar.start == timedelta(days=1)
    monday = day_window(D("2026-11-16"), by_us_session=True, now=now)
    assert monday.base == D("2026-11-13")  # Friday's session
    assert monday.start == datetime(2026, 11, 13, 16, 0, tzinfo=NEW_YORK)  # from its close
    # The result of a session ends with its day; by the calendar it runs to now (D-124).
    assert monday.last == D("2026-11-16") and calendar.last is None


def test_intraday_bars_are_stored_read_and_pruned(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    now = datetime(2026, 11, 18, 15, 0, tzinfo=UTC)

    class Bars:
        def bars(self, ticker, interval="5m"):
            return [(now - timedelta(minutes=10), 10.0), (now - timedelta(minutes=5), 11.0)]

    with pytest.raises(OfflineError):  # an automatic call needs online mode
        market_intraday.update_intraday(settings, ["NVDA"], client=Bars(), now=now)
    old = [("OLD", now - timedelta(days=41), 1.0),  # past 40 days: dropped
           ("FINE", now - timedelta(days=11, minutes=5), 1.0),  # past 10 days, 14:55: thinned out
           ("HALF", now - timedelta(days=11, minutes=30), 1.0)]  # past 10 days, 14:30: kept for 1T and 1M (D-097)
    with closing(connect(settings.db_path)) as conn:
        migrate(conn)
        market_intraday.store_bars(conn, old, now - timedelta(days=42))
    report = market_intraday.update_intraday(settings, ["NVDA"], manual=True, client=Bars(), now=now)
    assert report.tickers == 1 and report.rows == 2
    frame = market_intraday.read_intraday(settings.db_path, now - timedelta(hours=1), now)
    assert frame["NVDA"].dropna().tolist() == [10.0, 11.0]
    assert market_intraday.coverage(settings.db_path, now - timedelta(hours=1), now) is not None
    with closing(sqlite3.connect(settings.db_path)) as conn:
        left = {ticker for (ticker,) in conn.execute("SELECT ticker FROM intraday_quotes")}
    assert left == {"NVDA", "HALF"}


# ---------------------------------------------------------------------------------------------- 1T and 1M (D-097)
SPAN = Span(D("2026-01-05"), datetime(2026, 1, 6, tzinfo=UTC), datetime(2026, 1, 8, tzinfo=UTC))
HOURS = quotes([
    ("NVDA", "2026-01-06 14:00", 102.0),
    ("NVDA", "2026-01-06 20:00", 104.0),
    ("NVDA", "2026-01-07 15:00", 108.0),
    ("NVDA", "2026-01-07 20:00", 110.0),
    ("USDPLN=X", "2026-01-06 00:00", 4.05),
    ("USDPLN=X", "2026-01-06 12:00", 4.1),
    ("USDPLN=X", "2026-01-07 12:00", 4.2),
])


def test_span_ends_at_the_daily_valuation_and_is_continuous_over_midnight():
    v = valuation()
    total = span_values(v, SPAN, HOURS).total
    assert len(total) == 49 and total.index[0] == pd.Timestamp("2026-01-06", tz="UTC")
    assert total.iloc[-1] == pytest.approx(v.total[DAY])  # 10 × 110 × 4.1 + 1000 × 4.1
    # Midnight closes the 6th, 1:00 is the 7th with its own holdings and prices: no quote moved in between.
    assert at(total, "2026-01-07 00:00") == pytest.approx(at(total, "2026-01-07 01:00"))
    # Market prices and rates, the rate scaled so it is the valuation's NBP rate (4.1) at the end (4.2 there).
    assert at(total, "2026-01-07 00:00") == pytest.approx((10 * 104 + 1000) * 4.1 * 4.1 / 4.2)
    assert at(total, "2026-01-06 00:00") == pytest.approx((10 * 102 + 1000) * 4.1 * 4.05 / 4.2)  # 102: first quote


def test_span_moves_add_up_and_split_chains_them():
    intra = span_values(valuation(), SPAN, HOURS)
    sums = intra.rows.groupby("ts")[["value_pln", "px_move", "fx_move"]].sum()
    steps = sums["value_pln"].diff().iloc[1:]
    moves = (sums["px_move"] + sums["fx_move"]).iloc[1:]
    together = steps - moves  # each move holds the other factor at the end's level; the rest is "other"
    assert at(together, "2026-01-07 15:00") == pytest.approx(0.0)  # the rate is at its end level: price alone
    assert at(together, "2026-01-07 12:00") == pytest.approx(-10 * (110 - 104) * 4.1 * 0.1 / 4.2)  # price below
    assert intra.fx_part.iloc[-1] == pytest.approx(sums["fx_move"].sum())
    split = intra.split(pd.Series(dtype=float))
    last = split.iloc[-1]
    assert (1 + last["total"]) == pytest.approx((1 + last["price"]) * (1 + last["fx"]) * (1 + last["other"]))
    assert last["total"] == pytest.approx(intra.total.iloc[-1] / intra.total.iloc[0] - 1)  # no flows


def test_span_without_quotes_keeps_the_daily_values():
    v = valuation()
    intra = span_values(v, SPAN, HOURS.drop(columns="NVDA"))
    assert intra.missing == ["NVDA.US"]
    position = intra.rows[intra.rows["kind"] == "position"].set_index("ts")["value_pln"]
    assert at(position, "2026-01-08 00:00") == pytest.approx(10 * 110 * 4.1)
    assert at(position, "2026-01-07 00:00") == pytest.approx(10 * 100 * 4.1 * 4.1 / 4.2)  # the 6th's, its rate moving
    flat = span_values(v, SPAN, pd.DataFrame()).total
    assert flat.iloc[0] == pytest.approx(v.total[D("2026-01-05")]) and flat.iloc[-1] == pytest.approx(v.total[DAY])


def test_span_window_runs_from_the_day_after_the_base_to_now():
    now = datetime(2026, 11, 18, 15, 0, tzinfo=UTC)
    span = span_window(D("2026-11-11"), D("2026-11-18"), now)
    assert span.start.date() == date(2026, 11, 12) and span.start.hour == 0
    assert span.end == now.astimezone()
    past = span_window(D("2026-11-01"), D("2026-11-08"), now)
    assert past.end.date() == date(2026, 11, 9) and past.end.hour == 0  # a past period ends at its last midnight


def test_pinned_fades_the_gaps_out_over_time():
    moments = pd.date_range("2026-01-06", periods=3, freq="h", tz="UTC")
    series = pd.Series([10.0, 12.0, 11.0], index=moments)
    assert pinned(series, 9.0).tolist() == pytest.approx([9.0, 11.5, 11.0])
    assert pinned(series, 9.0, 15.0).tolist() == pytest.approx([9.0, 13.5, 15.0])
    assert pinned(series.iloc[:1], 5.0).tolist() == [10.0]  # one point: nothing to fade over


def test_flows_enter_at_the_first_moment_of_their_day():
    moments = pd.date_range("2026-01-06", "2026-01-08", freq="h", tz="UTC")
    flows = pd.Series([999.0, 100.0, 50.0], index=[D("2026-01-05"), D("2026-01-06"), D("2026-01-07")])
    placed = moment_flows(moments, flows)
    assert placed[placed != 0].to_dict() == {pd.Timestamp("2026-01-06 01:00", tz="UTC"): 100.0,
                                             pd.Timestamp("2026-01-07 01:00", tz="UTC"): 50.0}
    values = pd.Series(1000.0, index=moments)
    values[values.index >= pd.Timestamp("2026-01-06 01:00", tz="UTC")] += 100.0
    values[values.index >= pd.Timestamp("2026-01-07 01:00", tz="UTC")] += 50.0
    assert moment_index(values, flows).iloc[-1] == pytest.approx(1.0)  # the deposits alone are no return


def test_hourly_bars_end_at_the_next_start_or_now():
    starts = pd.DatetimeIndex(["2026-11-18 14:30", "2026-11-18 15:00", "2026-11-18 16:00", "2026-11-18 20:00"],
                              tz="UTC")
    ends = market_intraday.bar_ends(starts, timedelta(hours=1), datetime(2026, 11, 18, 20, 20, tzinfo=UTC))
    assert [f"{e:%H:%M}" for e in ends] == ["15:00", "16:00", "17:00", "20:20"]


def test_hourly_bars_never_replace_finer_ones_and_older_reads_are_coarse(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    now = datetime(2026, 11, 18, 15, 10, tzinfo=UTC)
    hour = now.replace(minute=0)

    class Bars:
        def bars(self, ticker, interval="5m"):
            if interval == "1h":
                return [(hour - timedelta(hours=1), 9.0), (hour, 99.0)]
            return [(hour, 10.0), (hour + timedelta(minutes=5), 11.0)]

    market_intraday.update_intraday(settings, ["NVDA"], manual=True, hourly=True, client=Bars(), now=now)
    frame = market_intraday.read_intraday(settings.db_path, hour - timedelta(hours=2), now)
    assert frame["NVDA"].dropna().tolist() == [9.0, 10.0, 11.0]  # 15:00 is the 5-minute bar's, not the hour's
    coarse = market_intraday.read_intraday(settings.db_path, hour - timedelta(hours=2), now, coarse_before=now)
    assert coarse["NVDA"].dropna().tolist() == [9.0, 10.0]  # 15:05 is not on the half hour
    assert market_intraday.version(settings.db_path, hour) == (1, (hour - timedelta(hours=1)).isoformat())
    # A fetch that only corrects a price (the same moments) is a new version too (D-111).
    market_intraday.update_intraday(settings, ["NVDA"], manual=True, hourly=True, client=Bars(), now=now)
    assert market_intraday.version(settings.db_path, hour)[0] == 2


def test_the_moment_of_the_us_close_holds_the_closing_price(tmp_path):
    """D-131: a 5-minute bar is saved at its start, so the one at 16:00 in New York is already the post-market's. The
    session's last bar takes its place: at 16:00, on Christmas Eve at 13:00, also when nothing traded after it."""
    def ny(text: str) -> datetime:
        return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK).astimezone(UTC)

    bars = [(ny(moment), price) for moment, price in (
        ("2026-12-22 15:50", 100.0), ("2026-12-22 15:55", 101.0),
        ("2026-12-22 16:00", 109.0), ("2026-12-22 16:05", 108.0),
        ("2026-12-23 15:40", 102.0),  # a fund that trades rarely
        ("2026-12-24 12:55", 103.0), ("2026-12-24 13:00", 111.0),
        ("2026-12-28 11:00", 104.0))]
    now = ny("2026-12-28 11:02")
    fixed = dict(market_intraday.with_us_close("VOO", bars, now))
    assert [fixed[ny(end)] for end in ("2026-12-22 16:00", "2026-12-23 16:00", "2026-12-24 13:00")] == [101, 102, 103]
    assert fixed[ny("2026-12-22 16:05")] == 108.0 and len(fixed) == len(bars) + 1  # the rest is as it was
    assert max(fixed) == ny("2026-12-28 11:00")  # a session still running has no close yet
    for other in ("^GSPC", "USDPLN=X", "VUAA.L"):
        assert market_intraday.with_us_close(other, bars, now) == bars

    class Bars:
        def bars(self, ticker, interval="5m"):
            return bars

    settings = Settings(data_dir=tmp_path / "data")
    market_intraday.update_intraday(settings, ["VOO"], manual=True, client=Bars(), now=now)
    with market_intraday.quote_lookup(settings.db_path) as lookup:
        assert lookup("VOO", ny("2026-12-22 16:00"))[1] == 101.0


# ------------------------------------------------------------------- the US post-market around midnight (D-133)
WARSAW = ZoneInfo("Europe/Warsaw")


def warsaw(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=WARSAW)


def frame(quotes: dict[str, dict[str, float]]) -> pd.DataFrame:
    return pd.DataFrame({ticker: pd.Series({pd.Timestamp(warsaw(t)).tz_convert("UTC"): p for t, p in points.items()})
                         for ticker, points in quotes.items()}).sort_index()


NIGHTS = {"NVDA": {"2026-01-06 21:55": 110.0, "2026-01-06 22:00": 110.0, "2026-01-07 01:00": 116.0,
                   "2026-01-07 10:00": 112.0, "2026-01-07 22:00": 120.0, "2026-01-07 23:30": 90.0,
                   "2026-01-08 01:30": 88.0}}


def test_a_finished_day_ends_at_the_us_close_on_its_curve():
    """The day is valued at the close, but the last quote before midnight was the post-market's: a fall after the
    close raised the whole curve of that day, and started the next one lower."""
    v = value_portfolio(make_inputs(lots=[lot()], prices=PRICES, fx=FX, ledger=LEDGER), DAY.date())
    start, end = warsaw("2026-01-07 00:00"), warsaw("2026-01-08 00:00")
    window = DayWindow(DAY, D("2026-01-06"), start, end, end)
    curve = intraday_values(v, window, by_us_day(frame(NIGHTS), end)).total
    shares = v.daily[(v.daily["date"] == DAY) & (v.daily["kind"] == "position")]["value_pln"].sum()
    rest = v.total[DAY] - shares
    assert curve.iloc[-1] == pytest.approx(v.total[DAY])
    assert curve[warsaw("2026-01-07 22:00")] == pytest.approx(v.total[DAY])
    assert curve[warsaw("2026-01-07 23:30")] == pytest.approx(rest + shares * 90 / 120)  # it was so that evening
    for moment in ("2026-01-07 00:00", "2026-01-07 01:30", "2026-01-07 09:55"):  # from the close of the day before
        assert curve[warsaw(moment)] == pytest.approx(rest + shares * 110 / 120), moment
    assert curve[warsaw("2026-01-07 10:00")] == pytest.approx(rest + shares * 112 / 120)


def test_us_prices_count_on_their_new_york_day():
    others = {"VUAA.L": {"2026-01-07 00:30": 70.0}, "USDPLN=X": {"2026-01-07 00:30": 4.0},
              "^GSPC": {"2026-01-07 00:30": 6000.0}}
    raw = frame({**NIGHTS, **others})
    before = raw.copy()
    counted = by_us_day(raw, warsaw("2026-01-08 09:00"))
    pd.testing.assert_frame_equal(raw, before)  # shared between redraws: never changed in place
    # Both midnights added, both nights' quotes gone.
    assert counted["NVDA"].dropna().tolist() == [110.0, 110.0, 110.0, 112.0, 120.0, 90.0, 120.0]
    assert counted["NVDA"][warsaw("2026-01-07 00:00")] == 110.0 and counted["NVDA"][warsaw("2026-01-08 00:00")] == 120.0
    for ticker, points in others.items():
        assert counted[ticker].dropna().tolist() == list(points.values())
    # That evening the post-market still counts, as in the live valuation; over a weekend Friday's close stays.
    evening = by_us_day(raw[raw.index <= warsaw("2026-01-07 23:40")], warsaw("2026-01-07 23:40"))
    assert evening["NVDA"].dropna().iloc[-1] == 90.0
    friday = frame({"NVDA": {"2026-01-09 22:00": 100.0, "2026-01-10 01:00": 95.0}})
    assert by_us_day(friday, warsaw("2026-01-12 09:00"))["NVDA"].dropna().tolist() == [100.0] * 4
    assert by_us_day(pd.DataFrame(), warsaw("2026-01-12 09:00")).empty
