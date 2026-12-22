"""Sections B, C and D of "Co by było, gdyby…" (D-101): hand-computed cases on a tiny made-up valuation."""

from __future__ import annotations

import pandas as pd
import pytest

from finance_analytics.portfolio import insights as I
from finance_analytics.portfolio.valuation import Valuation

DAYS = pd.date_range("2025-01-01", "2025-01-10", freq="D")


def lot(position_id: str, *, volume: float, open_date: str, cost: float, close_date: str | None = None,
        sale_value: float | None = None, open_price: float = 10.0, close_price: float | None = None) -> dict:
    return {"account_id": "A", "symbol": "X.PL", "name": "Spółka X", "ticker": "X.WA", "volume": volume,
            "volume_adj": volume, "open_date": pd.Timestamp(open_date),
            "close_date": pd.Timestamp(close_date) if close_date else pd.NaT, "open_price": open_price,
            "close_price": close_price, "purchase_value": cost, "sale_value": sale_value, "commission": None,
            "cost_pln": cost, "account_currency": "PLN", "position_id": position_id}


def valuation(total: list[float], lots: list[dict], prices: list[float], flows=()) -> Valuation:
    daily = pd.DataFrame({"date": DAYS, "account_id": "A", "account": "XTB PLN", "kind": "cash", "symbol": "Gotówka",
                          "value_pln": total})
    return Valuation(
        daily=daily,
        flows=pd.DataFrame(list(flows), columns=["date", "account_id", "amount_pln"]).astype(
            {"date": "datetime64[ns]", "amount_pln": float}),
        lots=pd.DataFrame(lots),
        prices=pd.DataFrame({"X.WA": prices}, index=DAYS),
        fx=pd.DataFrame(index=DAYS),
        currencies={"X.WA": "PLN"},
    )


def test_a_sale_is_set_against_its_proceeds_grown_by_the_portfolio():
    """10 shares sold on 03.01 for 100 zł; the investments then rose 10 % (TWR), the share to 15 zł and it paid 1 zł
    a share, 15 % withheld: 150 + 8,50 against 110 zł grown proceeds -> keeping it would have earned 48,50 zł more."""
    v = valuation([1000.0] * 5 + [1100.0] * 5,
                  [lot("1", volume=10, open_date="2024-12-01", cost=80.0, close_date="2025-01-03", sale_value=100.0,
                       close_price=10.0)],
                  [10.0] * 9 + [15.0])
    dividends = pd.DataFrame({"ticker": ["X.WA", "X.WA"], "date": pd.to_datetime(["2025-01-02", "2025-01-08"]),
                              "value": [5.0, 1.0]})  # the first one before the sale does not count
    table = I.unsold(v, DAYS[0], DAYS[-1], dividends, {"X.PL": 0.15})
    row = table.iloc[0]
    assert row["proceeds"] == pytest.approx(100) and row["grown"] == pytest.approx(110)
    assert row["value_today"] == pytest.approx(150) and row["dividends"] == pytest.approx(8.5)
    assert row["difference"] == pytest.approx(48.5)


def test_a_split_close_is_not_a_sale():
    v = valuation([1000.0] * 10, [lot("1", volume=10, open_date="2024-12-01", cost=100.0, close_date="2025-01-03",
                                      sale_value=100.0, close_price=10.0)], [10.0] * 10)
    assert I.unsold(v, DAYS[0], DAYS[-1], pd.DataFrame(columns=["ticker", "date", "value"]), {}).empty


def test_a_position_sold_in_part_is_one_purchase():
    """Position 7: 10 shares for 100 zł; 4 sold for 60 zł, 6 still held at 12 zł: 60 + 72 - 100 = +32 zł, +32 %."""
    v = valuation([1000.0] * 10, [
        lot("7", volume=4, open_date="2025-01-02", cost=40.0, close_date="2025-01-05", sale_value=60.0,
            close_price=15.0),
        lot("7/rest", volume=6, open_date="2025-01-02", cost=60.0),
        lot("8", volume=1, open_date="2025-01-03", cost=20.0),
    ], [10.0] * 9 + [12.0])
    table = I.purchases(v, DAYS[0], DAYS[-1])
    assert table["result"].tolist() == pytest.approx([32.0, -8.0])
    assert table.iloc[0]["status"] == "częściowo sprzedana" and table.iloc[0]["pct"] == pytest.approx(0.32)


def test_equal_monthly_installments_against_two_real_deposits():
    """1000 zł on 01.01, +10 % on 10.02, 2000 zł deposited on 20.02 -> 3100 zł. The same 2000 zł as 1000 on 01.02 and
    01.03 catches the rise with 1000 more -> 3200 zł: the timing cost 100 zł."""
    days = pd.date_range("2025-01-01", "2025-03-31", freq="D")
    values = pd.Series(1000.0, index=days)
    values[days >= "2025-02-10"] = 1100.0
    values[days >= "2025-02-20"] = 3100.0
    flows = pd.Series([2000.0], index=pd.to_datetime(["2025-02-20"]))
    result = I.timing(values, flows, days[0], days[-1])
    assert result.installments == 2 and result.deposited == 2000
    assert result.real == 3100 and result.even == pytest.approx(3200) and result.difference == pytest.approx(100)


def test_the_projection_month_for_a_fixed_rate_and_deposit():
    today = pd.Timestamp("2026-12-14")
    flat = I.projection(90_000, 100_000, 1000, 0.0, today)
    assert flat.months == 10 and flat.month == pd.Timestamp("2027-10-01")
    grown = I.projection(90_000, 100_000, 0, 0.12, today)  # 1 % a month compounded: 90 000 x 1.12^(n/12)
    assert grown.months == 12 and grown.month == pd.Timestamp("2027-12-01")
    assert I.projection(100_000, 100_000, 0, 0.0, today).reached
    assert I.projection(1000, 100_000, 0, 0.0, today).month is None
    assert I.next_round_target(123_456) == 200_000 and I.next_round_target(200_000) == 300_000


def test_the_longest_run_of_positive_days():
    results = pd.Series([5, 3, -1, 2, 2, 2, 0, 1], index=pd.date_range("2025-01-01", periods=8))
    assert I.longest_run(results) == (3, pd.Timestamp("2025-01-04"), pd.Timestamp("2025-01-06"))


def test_ike_savings_net_sales_by_the_year_they_settle_in():
    """D-110: a loss of 1000 zł sold on 31.12.2025 settles in 2026, so it lowers the gain of 2026 and not of 2025."""
    gains = pd.DataFrame({"wrapper": "IKE", "realised": True, "gain_pln": [2000.0, -1000.0, 3000.0],
                          "close_date": pd.to_datetime(["2025-06-02", "2025-12-31", "2026-03-02"]),
                          "tax_year": [2025, 2026, 2026]})
    paid = pd.DataFrame({"tax_wrapper": pd.Series(dtype=object), "date": pd.Series(dtype="datetime64[ns]"),
                         "gross_pln": pd.Series(dtype=float), "wht_pln": pd.Series(dtype=float)})
    saved = I.wrapper_savings(gains, paid, pd.Timestamp("2025-01-01"), pd.Timestamp("2026-06-30"))
    assert saved.realised == pytest.approx(0.19 * 2000 + 0.19 * 2000)
    only_2025 = I.wrapper_savings(gains, paid, pd.Timestamp("2025-01-01"), pd.Timestamp("2025-12-31"))
    assert only_2025.realised == pytest.approx(0.19 * 2000)


def test_the_average_deposit_of_a_short_history_is_per_month_of_it():
    """D-129: 1000 zł a month for three months is 1000 zł a month, not 250 zł."""
    end = pd.Timestamp("2026-03-31")
    short = pd.Series(1000.0, index=pd.to_datetime(["2026-01-01", "2026-02-01", "2026-03-01"]))
    assert I.average_monthly_deposit(short, end) == pytest.approx(1000, rel=0.05)
    assert I.average_monthly_deposit(short.iloc[-1:], pd.Timestamp("2026-03-03")) == 1000  # at least one month
    long = pd.Series(1000.0, index=pd.date_range("2024-01-01", "2026-03-01", freq="MS"))
    assert I.average_monthly_deposit(long, end) == pytest.approx(1000)
    assert I.average_monthly_deposit(long[long.index < "2025-01-01"], end) == 0
