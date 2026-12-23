"""Section A of "Co by było, gdyby…" (D-099, D-100, D-104) and the tax estimates: hand-computed cases."""

from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from test_analysis_pages import data_dir  # noqa: F401  (a fixture)
from test_live_redraw import inputs  # noqa: F401  (a fixture)

from finance_analytics.config import APP_DIR, DATA_DIR_ENV, Settings
from finance_analytics.portfolio import attribution, valuation
from finance_analytics.portfolio import bonds as B
from finance_analytics.portfolio import scenarios as S
from finance_analytics.portfolio import tax as T
from finance_analytics.sources import bonds as files

DAYS = pd.date_range("2025-01-01", "2025-01-10", freq="D")


def frame(start_values: dict[str, float], calendar=DAYS) -> pd.DataFrame:
    """calendar x account: the investments' value; only the first day matters to a shadow."""
    values = pd.DataFrame(0.0, index=calendar, columns=sorted(start_values))
    for account, value in start_values.items():
        values.loc[calendar[0], account] = value
    return values


def flows(*rows: tuple[str, str, float]) -> pd.DataFrame:
    return pd.DataFrame([(pd.Timestamp(d), a, x) for d, a, x in rows], columns=["date", "account_id", "amount_pln"])


NO_FLOWS = flows()


# --------------------------------------------------------------------------------- shadows


def test_a_shadow_runs_into_debt_and_repays_it_first():
    """1000 zł buys 100 units at 10. At 20 the shadow is worth 2000, so a 4000 withdrawal leaves 2000 owed; 500 repays
    part of it, 2500 repays the rest and buys 40 units at 25, worth 1200 at 30 (D-099)."""
    price = pd.Series([10, 10, 10, 20, 20, 20, 20, 25, 25, 30], index=DAYS, dtype=float)
    shadow = S.priced_shadow(price, frame({"A": 1000.0}), flows(("2025-01-04", "A", -4000.0),
                                                              ("2025-01-06", "A", 500.0),
                                                              ("2025-01-08", "A", 2500.0)), {}, DAYS[0])
    assert shadow.value.round(6).tolist() == [1000, 1000, 1000, -2000, -2000, -1500, -1500, 1000, 1000, 1200]
    assert shadow.max_debt == pytest.approx(2000) and shadow.note is None
    assert shadow.end_value == pytest.approx(1200)  # "Rzeczywistość": no tax


def test_a_line_whose_prices_start_later_starts_with_the_value_on_its_first_day():
    price = pd.Series([np.nan, np.nan, 10, 10, 20, 20, 20, 20, 20, 20], index=DAYS, dtype=float)
    values = frame({"A": 1000.0})
    values.loc[DAYS[2], "A"] = 1500.0  # the investments' value when the series starts
    shadow = S.priced_shadow(price, values, flows(("2025-01-02", "A", 500.0), ("2025-01-06", "A", 100.0)), {},
                             DAYS[0])
    assert shadow.start == DAYS[2] and shadow.note == "od 03.01.2025, czyli od pierwszego notowania"
    assert shadow.value.iloc[0] == 1500 and shadow.value.iloc[-1] == pytest.approx(3100)  # 150 u x 20 + 100
    assert not shadow.history_missing


def test_a_series_older_than_its_local_prices_lacks_history_rather_than_starts_later():
    """D-106: a fund listed in 2009 whose prices here begin on 13.01 misses its older quotes; one listed on that day
    simply starts then; a week of weekends and holidays before the first quote is no gap."""
    days = pd.date_range("2025-01-01", "2025-01-30", freq="D")
    price = pd.Series([np.nan] * 12 + [20.0] * 18, index=days)
    values, money = frame({"A": 1000.0}, days), flows()
    gap = S.priced_shadow(price, values, money, {}, days[0], listed=date(2009, 9, 25))
    assert gap.history_missing and gap.note == "od 13.01.2025, brak starszych notowań w danych"
    later = S.priced_shadow(price, values, money, {}, days[0], listed=date(2025, 1, 13))
    assert not later.history_missing and later.note == "od 13.01.2025, czyli od pierwszego notowania"
    week = pd.Series([np.nan] * 7 + [20.0] * 23, index=days)
    assert not S.priced_shadow(week, values, money, {}, days[0], listed=date(2009, 9, 25)).history_missing


def test_sock_is_the_start_value_plus_the_net_flows():
    shadow = S.sock(frame({"A": 1000.0, "B": 200.0}), flows(("2025-01-03", "A", 500.0), ("2025-01-05", "B", -2000.0)),
                    DAYS[0])
    assert shadow.value.tolist() == [1200, 1200, 1700, 1700, -300, -300, -300, -300, -300, -300]
    assert shadow.max_debt == 300


def test_a_shadow_in_dollars_reports_the_currency_part():
    """10 units of a 100 USD asset; on one day the dollar goes from 4.00 to 4.20 and the asset to 110: 620 zł more,
    of which 10 x 110 x 0.20 = 220 zł came from the rate (D-099)."""
    usd = pd.Series([4.0] * 5 + [4.2] * 5, index=DAYS)
    local = pd.Series([100.0] * 5 + [110.0] * 5, index=DAYS)
    shadow = S.priced_shadow(local * usd, frame({"A": 4000.0}), NO_FLOWS, {}, DAYS[0], fx=usd)
    assert shadow.value.iloc[-1] == pytest.approx(10 * 110 * 4.2)
    assert shadow.fx_daily.sum() == pytest.approx(10 * 110 * 0.2)  # the move of the day valued at the new price


# ------------------------------------------------------------------------------------ taxes


def test_after_tax_nets_gains_and_losses_across_regular_accounts_and_spares_ike():
    """10 -> 30 -> 15 zł. A's 100 units bought at 10 gain 500; B's 20 units bought at 30 lose 300: 19 % of the net
    200. IKE's gain pays nothing (D-100)."""
    price = pd.Series([10.0] * 3 + [30.0] * 3 + [15.0] * 4, index=DAYS)
    values = frame({"A": 1000.0, "IKE": 5000.0})
    shadow = S.priced_shadow(price, values, flows(("2025-01-04", "B", 600.0)), {"IKE": "IKE"}, DAYS[0],
                             taxes=S.AFTER_TAX)
    assert shadow.value.iloc[-1] == pytest.approx(1500 + 300 + 7500)
    assert shadow.tax == pytest.approx(0.19 * 200)
    real = S.priced_shadow(price, values, flows(("2025-01-04", "B", 600.0)), {"IKE": "IKE"}, DAYS[0])
    assert real.tax == 0 and real.end_value == pytest.approx(9300)


def test_a_sale_takes_the_oldest_units_first():
    """100 units at 10, 100 at 20; selling 100 at 20 leaves the ones bought at 20: no gain at 20."""
    price = pd.Series([10.0] * 5 + [20.0] * 5, index=DAYS)
    moves = flows(("2025-01-06", "A", 2000.0), ("2025-01-08", "A", -2000.0))
    shadow = S.priced_shadow(price, frame({"A": 1000.0}), moves, {}, DAYS[0], taxes=S.AFTER_TAX)
    assert shadow.value.iloc[-1] == pytest.approx(2000) and shadow.tax == pytest.approx(0)


def test_ikze_worth_50000_pays_out_45000():
    price = pd.Series(10.0, index=DAYS)
    shadow = S.priced_shadow(price, frame({"Z": 50000.0}), NO_FLOWS, {"Z": "IKZE"}, DAYS[0], taxes=S.AFTER_TAX)
    assert shadow.end_value == pytest.approx(45000)


def test_gold_is_free_of_tax_6_months_after_the_end_of_the_month_of_purchase():
    assert not T.gold_tax_free(pd.Timestamp("2025-01-15"), pd.Timestamp("2025-07-31"))
    assert T.gold_tax_free(pd.Timestamp("2025-01-15"), pd.Timestamp("2025-08-01"))
    days = pd.date_range("2025-01-15", "2025-07-31", freq="D")
    price = pd.Series(np.linspace(300, 400, len(days)), index=days)
    young = S.priced_shadow(price, frame({"A": 3000.0}, days), NO_FLOWS, {}, days[0], taxes=S.AFTER_TAX, gold=True)
    assert young.tax == pytest.approx(T.SCALE_RATE * 1000)  # 10 g from 300 to 400 zł
    days = pd.date_range("2025-01-15", "2025-08-01", freq="D")
    price = pd.Series(np.linspace(300, 400, len(days)), index=days)
    old = S.priced_shadow(price, frame({"A": 3000.0}, days), NO_FLOWS, {}, days[0], taxes=S.AFTER_TAX, gold=True)
    assert old.tax == 0


def test_a_usd_lot_is_taxed_at_the_d_minus_1_rates_with_the_commission_in_the_cost():
    """Bought Monday 10.03 for 100 USD + 1 USD commission at Friday's 4.00; sold Monday 02.06 for 150 USD at Friday's
    3.80: cost 404, revenue 570, gain 166 zł."""
    calendar = pd.date_range("2025-03-01", "2025-06-30", freq="D")
    fx = pd.DataFrame({"USD": 4.0}, index=calendar)
    fx.loc["2025-03-10":, "USD"] = 4.5  # the trade day's own rate is not used
    fx.loc["2025-05-30":, "USD"] = 3.8
    fx.loc["2025-06-02":, "USD"] = 3.0
    lots = pd.DataFrame([{
        "account_id": "A", "symbol": "X.US", "name": "X", "open_date": pd.Timestamp("2025-03-10"),
        "close_date": pd.Timestamp("2025-06-02"), "volume": 1.0, "volume_adj": 1.0, "open_price": 100.0,
        "close_price": 150.0, "purchase_value": 100.0, "sale_value": 150.0, "commission": -1.0, "cost_pln": 450.0,
        "account_currency": "USD",
    }])
    daily = pd.DataFrame(columns=["date", "account_id", "kind", "symbol", "price", "currency"])
    gains = T.lot_gains(lots, daily, fx, {}, pd.Timestamp("2025-06-30"))
    row = gains.iloc[0]
    assert row["cost_pln"] == pytest.approx(404) and row["revenue_pln"] == pytest.approx(570)
    assert row["gain_pln"] == pytest.approx(166) and row["realised"]
    years = T.realised_by_year(gains)
    assert years.to_dict("records") == [{"year": 2025, "gain_pln": pytest.approx(166),
                                         "tax_pln": pytest.approx(0.19 * 166)}]


def test_pit38_nets_a_gain_and_a_loss_of_one_year():
    gains = pd.DataFrame({
        "close_date": pd.to_datetime(["2025-02-01", "2025-09-01", "2026-01-05"]),
        "gain_pln": [1000.0, -1500.0, 300.0], "realised": True, "wrapper": [None, None, "IKE"],
    })
    years = T.realised_by_year(gains)
    assert years["year"].tolist() == [2025] and years["tax_pln"].tolist() == [0.0]  # a net loss pays nothing


def test_a_period_that_cuts_a_tax_year_takes_its_share_of_that_year_s_tax():
    """2025 nets to +1000 (tax 190); a period from 01.06 holds +1500 of it: all of the year's tax, not 0.19 × 1500.
    A December gain in a year that ended at a loss pays nothing."""
    gains = pd.DataFrame({
        "close_date": pd.to_datetime(["2025-02-01", "2025-07-01", "2025-10-01", "2026-01-10", "2026-12-10"]),
        "gain_pln": [-500.0, 1500.0, 0.0, -800.0, 300.0], "realised": True, "wrapper": None,
    })
    part = T.realised_by_year(gains, start=pd.Timestamp("2025-06-01"))
    assert part["tax_pln"].tolist() == [pytest.approx(190.0), 0.0]
    half = pd.DataFrame({"close_date": pd.to_datetime(["2025-03-01", "2025-11-01"]), "gain_pln": [600.0, 400.0],
                         "realised": True, "wrapper": None})
    assert T.realised_by_year(half, start=pd.Timestamp("2025-06-01"))["tax_pln"].tolist() == [pytest.approx(76.0)]


# ------------------------------------------------------------------------------------ bonds


@pytest.fixture(scope="module")
def shipped():
    table = files.load_series(config_dir=Path("does-not-exist"))
    series = {
        code: B.SeriesParams(code, e["type"], e["first_rate"], e["margin"], e["early_fee"], e["maturity_interest"])
        for code, e in table.series.items()
    }
    official = {key: rate for key, (rate, _) in table.rates.items()}
    reference = tuple(sorted((date.fromisoformat(day), rate) for day, rate in table.reference))
    return series, B.MarketData(official=official, reference=reference)


def test_series_on_sale_in_a_month():
    assert S.series_code("EDO", date(2026, 7, 15)) == "EDO0736"
    assert S.series_code("OTS", date(2019, 1, 1)) == "OTS0419"
    assert S.sale_month("EDO0129") == date(2019, 1, 1)


def test_one_bond_deposit_follows_the_official_interest_table(shipped):
    """EDO0129 bought 01.01.2019 (D-099): 100 zł is one bond, worth 166,84 on 02.01.2026 by the PKO table."""
    params, data = shipped
    days = pd.date_range("2019-01-01", "2026-01-02", freq="D")
    shadow = S.bond_shadow("EDO", params, data, frame({"A": 100.0}, days), NO_FLOWS, {}, days[0])
    assert shadow.value.iloc[-1] == pytest.approx(166.84, abs=0.01)
    assert shadow.value.iloc[0] == 100


def test_a_withdrawal_redeems_bonds_early_with_the_fee_and_the_tax(shipped):
    params, data = shipped
    days = pd.date_range("2019-01-01", "2021-06-30", freq="D")
    purchase, day = date(2019, 1, 1), date(2021, 6, 30)
    periods = B.schedule(params["EDO0129"], purchase, data, until=day)
    early = float(B.early_redemption(params["EDO0129"], periods, day))
    net = early - 0.19 * (early - 100)
    # Withdraw what 10 bonds pay out on the last day: nothing is left and nothing is owed.
    shadow = S.bond_shadow("EDO", params, data, frame({"A": 1000.0}, days), flows(("2021-06-30", "A", -10 * net)),
                           {}, days[0])
    assert shadow.value.iloc[-1] == pytest.approx(0, abs=1e-6) and shadow.max_debt == pytest.approx(0, abs=1e-6)
    # On IKE the same withdrawal leaves the tax's worth of bonds in the account.
    ike = S.bond_shadow("EDO", params, data, frame({"A": 1000.0}, days), flows(("2021-06-30", "A", -10 * net)),
                        {"A": "IKE"}, days[0])
    assert ike.value.iloc[-1] > 0


def test_a_coupon_buys_the_current_series_at_once(shipped):
    """COI bought 01.03.2024: on 01.03.2025 the first coupon, less 19 %, buys COI0329 at 100 zł; the old bond is back
    at 100 zł, so the line is worth 100 + the net coupon that day."""
    params, data = shipped
    days = pd.date_range("2024-03-01", "2025-03-01", freq="D")
    shadow = S.bond_shadow("COI", params, data, frame({"A": 100.0}, days), NO_FLOWS, {}, days[0])
    first = params["COI0328"].first_rate
    coupon = round(float(first), 2)  # 100 x rate % x 12/12
    assert shadow.value.iloc[-1] == pytest.approx(100 + coupon * 0.81, abs=0.01)
    after = S.bond_shadow("COI", params, data, frame({"A": 100.0}, days), NO_FLOWS, {}, days[0], taxes=S.AFTER_TAX)
    assert after.tax >= 0


def test_a_bond_line_before_the_first_series_starts_with_it(shipped):
    params, data = shipped
    days = pd.date_range("2018-06-01", "2019-03-01", freq="D")
    values = frame({"A": 100.0}, days)
    values.loc["2019-01-01", "A"] = 250.0
    shadow = S.bond_shadow("EDO", params, data, values, NO_FLOWS, {}, days[0])
    assert shadow.start == pd.Timestamp("2019-01-01") and shadow.value.iloc[0] == 250
    assert shadow.note == "od 01.01.2019, pierwszej serii EDO w danych"


def test_from_the_first_day_the_alternatives_get_the_deposit_not_its_close():
    """D-126: 1000 zł paid in on the first day, worth 990 zł at its close: the alternatives start with 1000 zł, so
    "Skarpeta" ends without a result. From a later day they start with the value of that day."""
    values = frame({"A": 990.0})
    values.loc[DAYS[1]:, "A"] = 990.0
    money = flows(("2025-01-01", "A", 1000.0), ("2025-01-05", "A", 200.0))
    price = pd.Series(10.0, index=DAYS)
    assert S.sock(values, money, DAYS[0]).value.iloc[[0, -1]].tolist() == [1000, 1200]
    assert S.priced_shadow(price, values, money, {}, DAYS[0]).value.iloc[[0, -1]].tolist() == [1000, 1200]
    assert S.sock(values, money, DAYS[1]).value.iloc[[0, -1]].tolist() == [990, 1190]


# ------------------------------------------------------------------------------- the return in % (D-141)


def test_the_return_of_an_alternative_does_not_depend_on_the_money():
    """10 -> 20 -> 25 -> 30 zł is +200 %, whatever was paid in, withdrawn or owed on the way; the sock earns 0 %."""
    price = pd.Series([10, 10, 10, 20, 20, 20, 20, 25, 25, 30], index=DAYS, dtype=float)
    money = flows(("2025-01-04", "A", -4000.0), ("2025-01-06", "A", 500.0), ("2025-01-08", "A", 2500.0))
    own = pd.Series(1.0, index=DAYS)
    shadow = S.priced_shadow(price, frame({"A": 1000.0}), money, {}, DAYS[0])
    assert S.cumulative_return(shadow, own).round(9).tolist() == [0, 0, 0, 1, 1, 1, 1, 1.5, 1.5, 2]
    assert S.cumulative_return(S.sock(frame({"A": 1000.0}), money, DAYS[0]), own).tolist() == [0.0] * 10


def test_a_line_that_starts_later_leaves_the_portfolio_s_return():
    """The portfolio is at +50 % when the series starts, and the series then doubles: 1.5 x 2 - 1 = +200 %. A line
    from the first day starts at 0 %, though the portfolio's own first day already has a result (D-126)."""
    own = pd.Series([1.1, 1.2, 1.5] + [1.6] * 7, index=DAYS)
    late = pd.Series([np.nan, np.nan, 10, 10, 20, 20, 20, 20, 20, 20], index=DAYS, dtype=float)
    values = frame({"A": 1000.0})
    values.loc[DAYS[2], "A"] = 1500.0
    line = S.cumulative_return(S.priced_shadow(late, values, NO_FLOWS, {}, DAYS[0]), own)
    assert line.index[0] == DAYS[2] and line.iloc[[0, -1]].tolist() == pytest.approx([0.5, 2.0])
    full = S.cumulative_return(S.priced_shadow(late.bfill(), values, NO_FLOWS, {}, DAYS[0]), own)
    assert full.iloc[[0, -1]].tolist() == pytest.approx([0.0, 1.0])


def test_the_real_return_takes_out_the_inflation_since_the_line_s_first_day():
    """Prices rise 25 % over the period: the sock loses 20 %, and a series that doubles earns 2 / 1.25 - 1 = 60 %."""
    own = pd.Series(1.0, index=DAYS)
    to_today = pd.Series(np.linspace(1.25, 1.0, len(DAYS)), index=DAYS)
    price = pd.Series([10.0] * 5 + [20.0] * 5, index=DAYS)
    sock = S.sock(frame({"A": 1000.0}), NO_FLOWS, DAYS[0])
    double = S.priced_shadow(price, frame({"A": 1000.0}), NO_FLOWS, {}, DAYS[0])
    assert S.cumulative_return(sock, own, to_today).iloc[[0, -1]].tolist() == pytest.approx([0.0, -0.2])
    assert S.cumulative_return(double, own, to_today).iloc[-1] == pytest.approx(0.6)


def test_the_return_of_bonds_leaves_out_the_deposits_and_counts_the_early_redemption(shipped):
    params, data = shipped
    days = pd.date_range("2019-01-01", "2021-06-30", freq="D")
    own = pd.Series(1.0, index=days)

    def bonds(money: pd.DataFrame) -> S.Shadow:
        return S.bond_shadow("EDO", params, data, frame({"A": 1000.0}, days), money, {}, days[0])

    alone = bonds(NO_FLOWS)
    assert S.cumulative_return(alone, own).iloc[-1] == pytest.approx(alone.value.iloc[-1] / 1000 - 1)
    # The same series bought twice in its month: a deposit nine times the start is no gain on its day.
    more = S.cumulative_return(bonds(flows(("2019-01-20", "A", 9000.0))), own)
    assert more["2019-01-20"] == pytest.approx(S.cumulative_return(alone, own)["2019-01-20"])
    # Everything redeemed and 500 zł owed: the return is what the bonds paid out, then flat while nothing is held; the
    # 500 zł that repays the debt buys nothing.
    payout = 1000 + bonds(flows(("2020-06-30", "A", -5000.0))).value["2020-06-30"] + 4000  # 5000 less the debt
    broke = bonds(flows(("2020-06-30", "A", -payout - 500), ("2020-09-01", "A", 500.0)))
    line = S.cumulative_return(broke, own)
    assert broke.max_debt == pytest.approx(500) and broke.value.iloc[-1] == pytest.approx(0, abs=1e-6)
    assert line["2020-06-30"] == pytest.approx(payout / 1000 - 1) and line["2020-06-30"] < line["2020-06-29"]
    assert (line["2020-06-30":] == line["2020-06-30"]).all()


# --------------------------------------------------------------- what is worked out once per data version


def same_lines(got: dict, want: dict) -> None:
    assert got.keys() == want.keys()
    for key, line in want.items():
        assert (got[key] is None) == (line is None), key
        if line is None:
            continue
        pd.testing.assert_series_equal(got[key].value, line.value, check_exact=True)
        if line.growth is not None:
            pd.testing.assert_series_equal(got[key].growth, line.growth, check_exact=True)
        assert (got[key].tax, got[key].max_debt, got[key].note) == (line.tax, line.max_debt, line.note), key
        if line.fx_daily is not None:
            pd.testing.assert_series_equal(got[key].fx_daily, line.fx_daily, check_exact=True)


def test_shared_inputs_give_the_lines_of_fresh_ones(inputs):  # noqa: F811
    """What the periods, bond types and tax modes share is worked out once and none of them changes it."""
    raw, today = inputs
    v = valuation.value_portfolio(raw, today)
    wrappers = {a: w if isinstance(w, str) else None
                for a, w in zip(raw.accounts["account_id"], raw.accounts["tax_wrapper"], strict=True)}

    def fresh() -> S.Inputs:
        return S.Inputs(v, wrappers, raw.bonds.lots, raw.bonds.params(), raw.bonds.market())

    shared, end = fresh(), v.total.index[-1]
    before = shared.values.copy(), shared.fx_daily.copy(), shared.gains.copy()
    for start in (v.total.index[0], end - pd.Timedelta(days=365), end - pd.Timedelta(days=30)):
        for kind, taxes in (("EDO", S.REAL), ("ROR", S.AFTER_TAX), ("EDO", S.AFTER_TAX)):
            same_lines(S.lines(shared, start, bond_kind=kind, taxes=taxes),
                       S.lines(fresh(), start, bond_kind=kind, taxes=taxes))
    pd.testing.assert_frame_equal(shared.values, before[0], check_exact=True)
    pd.testing.assert_series_equal(shared.fx_daily, before[1], check_exact=True)
    pd.testing.assert_frame_equal(shared.gains, before[2], check_exact=True)
    pd.testing.assert_series_equal(shared.fx_daily, attribution.fx_pnl(v).sum(axis=1), check_exact=True)
    pd.testing.assert_frame_equal(shared.gains, T.lot_gains(v.lots, v.daily, v.fx, wrappers, end), check_exact=True)


REBUILT = "UPDATE source_files SET imported_at = '2999-01-01T00:00:00+00:00'"  # what a sync does
FETCHED = ("INSERT INTO fetch_log (source, key, date_from, date_to, fetched_at) "
           "VALUES ('test', 'x', '2024-01-01', '2024-01-01', '2999-01-01T00:00:00+00:00')")  # a market update
CHANGES = {
    "bond series": ("UPDATE bond_series SET first_rate = first_rate + 3", REBUILT),
    "dividend tax": ("UPDATE cash_ledger SET amount = amount * 2 WHERE type = 'WHT'", REBUILT),
    "revised CPI": ("UPDATE cpi_monthly SET mom = mom + 0.5", FETCHED),
    "prices": ("UPDATE prices SET close = close * 1.1 WHERE date >= date('now', '-20 days')", FETCHED),
}


def open_page(period: str = "Maks.") -> AppTest:
    at = AppTest.from_file(str(APP_DIR / "views" / "what_if.py"), default_timeout=120)
    at.session_state["whatif_period"] = period
    at.session_state["whatif_taxes"] = "Na rękę"
    at.session_state["whatif_real"] = True
    return at.run()


def shown(at: AppTest) -> tuple[list[pd.DataFrame], list[str]]:
    assert not at.exception, at.exception
    return [d.value for d in at.dataframe], [h.proto.body for h in at.get("html")]


def same_page(got: tuple, want: tuple) -> bool:
    return got[1] == want[1] and len(got[0]) == len(want[0]) and all(
        a.equals(b) for a, b in zip(got[0], want[0], strict=True))


@pytest.mark.parametrize("change", CHANGES)
def test_the_page_prepares_its_data_once_until_they_change(data_dir, tmp_path, monkeypatch, change):  # noqa: F811
    settings = Settings(data_dir=tmp_path / "data")
    shutil.copytree(data_dir.data_dir, settings.data_dir)
    monkeypatch.setenv(DATA_DIR_ENV, str(settings.data_dir))
    reads, load = [], valuation.load_bond_inputs
    monkeypatch.setattr(valuation, "load_bond_inputs", lambda db_path: reads.append(db_path) or load(db_path))

    at = open_page()
    before = shown(at)
    assert before[0] and before[1]
    assert same_page(shown(at.run()), before)
    year = shown(open_page("1R"))
    assert not same_page(year, before)
    assert len(reads) == 1  # every period from the same data

    with closing(sqlite3.connect(settings.db_path)) as conn:
        for statement in CHANGES[change]:
            conn.execute(statement)
        conn.commit()
    after, year_after = shown(at.run()), shown(open_page("1R"))
    assert len(reads) == 2
    assert not same_page(after, before)
    st.cache_data.clear()
    st.cache_resource.clear()
    assert same_page(after, shown(open_page())) and same_page(year_after, shown(open_page("1R")))
