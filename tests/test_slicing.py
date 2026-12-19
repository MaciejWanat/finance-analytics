"""A filtered part of the portfolio measured as a portfolio of its own (D-085)."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest
from test_valuation import FX, PRICES, D, lot, make_inputs

from finance_analytics.portfolio.returns import twr_index
from finance_analytics.portfolio.slicing import Slice, part_flows, slice_valuation, without_accounts
from finance_analytics.portfolio.valuation import CASH_SYMBOL, value_portfolio

STOCKS = Slice(classes=frozenset({"stock"}))


def flows_of(v) -> pd.Series:
    return v.flows.groupby("date")["amount_pln"].sum()


def test_a_purchase_is_a_deposit_into_the_part_at_the_days_value():
    inputs = make_inputs(lots=[lot()], ledger=[("usd", D("2026-01-05"), "DEPOSIT", 2000.0),
                                               ("usd", D("2026-01-05"), "STOCK_PURCHASE", -1000.0)],
                         prices=PRICES, fx=FX)
    v = value_portfolio(inputs, date(2026, 1, 7))
    part = slice_valuation(v, STOCKS)
    assert set(part.daily["kind"]) == {"position"}
    assert flows_of(part).to_dict() == {D("2026-01-05"): pytest.approx(4000.0)}  # 10 × 100 USD × 4.0
    twr = twr_index(part.total, flows_of(part))
    assert twr.iloc[-1] == pytest.approx(10 * 110 * 4.1 / 4000)  # only the price and the rate moved it


def test_a_sale_is_a_withdrawal_and_the_part_runs_to_the_portfolios_last_day():
    inputs = make_inputs(lots=[lot(close_date="2026-01-07")], prices=PRICES, fx=FX,
                         ledger=[("usd", D("2026-01-05"), "DEPOSIT", 1000.0)])
    v = value_portfolio(inputs, date(2026, 1, 8))
    part = slice_valuation(v, STOCKS)
    assert part.total.index[-1] == D("2026-01-08") and part.total.iloc[-1] == 0
    assert flows_of(part)[D("2026-01-07")] == pytest.approx(-10 * 110 * 4.1)


def test_a_trade_is_counted_at_what_the_cash_paid_so_the_cash_keeps_no_result():
    """D-121: bought at 102 USD with the day closing at 100; the 2 USD a share are the position's loss, not the
    cash's. With almost no cash left the old close-price flow gave the cash a return of hundreds of percent."""
    inputs = make_inputs(lots=[lot(open_price=102.0, purchase_value=1020.0)], prices=PRICES, fx=FX,
                         ledger=[("usd", D("2026-01-05"), "DEPOSIT", 1025.0),
                                 ("usd", D("2026-01-05"), "STOCK_PURCHASE", -1020.0)])
    v = value_portfolio(inputs, date(2026, 1, 7))
    stocks = slice_valuation(v, STOCKS)
    assert flows_of(stocks).to_dict() == {D("2026-01-05"): pytest.approx(1020 * 4.0)}
    assert twr_index(stocks.total, flows_of(stocks)).iloc[-1] == pytest.approx(10 * 110 * 4.1 / (1020 * 4.0))
    cash = slice_valuation(v, Slice(classes=frozenset({"cash"})))
    cash_twr = twr_index(cash.total, flows_of(cash))
    assert cash_twr.iloc[-1] == pytest.approx(4.1 / 4.0)  # 5 USD left: only the dollar moved them


def test_a_sale_is_counted_at_its_sale_value():
    inputs = make_inputs(lots=[lot(close_date="2026-01-07")], prices=PRICES, fx=FX,
                         ledger=[("usd", D("2026-01-05"), "DEPOSIT", 1000.0)])
    inputs.lots["sale_value"] = [1080.0]  # sold at 108 with the day closing at 110
    v = value_portfolio(inputs, date(2026, 1, 8))
    stocks = slice_valuation(v, STOCKS)
    assert flows_of(stocks)[D("2026-01-07")] == pytest.approx(-1080 * 4.1)
    # D-122: bought for 1000 USD at 4.0, sold for 1080 USD at 4.1; the sale day is not −100%.
    assert twr_index(stocks.total, flows_of(stocks)).iloc[-1] == pytest.approx(1080 * 4.1 / (1000 * 4.0))


def test_a_dividend_leaves_the_position_for_the_accounts_cash():
    inputs = make_inputs(lots=[lot()], prices=PRICES, fx=FX,
                         ledger=[("usd", D("2026-01-05"), "DEPOSIT", 1000.0),
                                 ("usd", D("2026-01-06"), "DIVIDEND", 5.0),
                                 ("usd", D("2026-01-06"), "WHT", -0.75)])
    inputs.ledger["symbol"] = [None, "NVDA.US", "NVDA.US"]
    v = value_portfolio(inputs, date(2026, 1, 7))
    assert v.income["amount_pln"].sum() == pytest.approx(4.25 * 4.1)
    flows = part_flows(v)
    on_the_day = flows[flows["date"] == D("2026-01-06")].set_index("symbol")["amount_pln"]
    assert on_the_day["NVDA.US"] == pytest.approx(-4.25 * 4.1)
    assert on_the_day[CASH_SYMBOL] == pytest.approx(4.25 * 4.1)


def test_without_the_bank_accounts_the_investments_keep_their_own_deposits_and_value():
    """D-102: the bank's spending is a flow of the whole portfolio, not of the investments."""
    accounts = pd.DataFrame([("usd", "XTB USD", "USD", None), ("bank-pln", "Bank PLN", "PLN", None)],
                            columns=["account_id", "alias", "currency", "tax_wrapper"])
    inputs = make_inputs(lots=[lot()], prices=PRICES, fx=FX, accounts=accounts,
                         ledger=[("usd", D("2026-01-05"), "DEPOSIT", 1000.0)])
    inputs.cash_snapshots = pd.DataFrame({"account_id": ["bank-pln", "bank-pln"],
                                          "date": [D("2026-01-05"), D("2026-01-06")], "balance": [5000.0, 4500.0]})
    v = value_portfolio(inputs, date(2026, 1, 7))
    assert flows_of(v)[D("2026-01-06")] == pytest.approx(-500.0)
    invested = without_accounts(v, {"bank-pln"})
    assert flows_of(invested).to_dict() == {D("2026-01-05"): pytest.approx(4000.0)}  # 1000 USD × 4.0
    assert set(invested.daily["account_id"]) == {"usd"}
    bank = v.daily[v.daily["account_id"] == "bank-pln"].groupby("date")["value_pln"].sum()
    pd.testing.assert_series_equal(v.total - invested.total, bank, check_names=False, check_freq=False)
    # The bank's value moved only with its flows, so the whole and the investments earned the same.
    def result(part):
        flows = flows_of(part)
        return part.total.iloc[-1] - part.total.iloc[0] - flows[flows.index > part.total.index[0]].sum()

    assert result(v) == pytest.approx(result(invested))
    assert without_accounts(v, set()) is v and without_accounts(v, {"elsewhere"}) is v


def test_no_filter_is_the_valuation_itself():
    v = value_portfolio(make_inputs(lots=[lot()], prices=PRICES, fx=FX), date(2026, 1, 7))
    assert slice_valuation(v, Slice()) is v


def test_mask_ands_dimensions_and_ors_within_them():
    frame = pd.DataFrame({"symbol": ["A", "B", "C"], "asset_class": ["stock", "etf", "stock"]})
    both = Slice(classes=frozenset({"stock", "etf"}), symbols=frozenset({"A", "B"}))
    assert both.mask(frame).tolist() == [True, True, False]
    assert Slice(classes=frozenset({"stock"}), symbols=frozenset({"B"})).mask(frame).tolist() == [False] * 3


@pytest.fixture(scope="module")
def mock_valuation(tmp_path_factory):
    from conftest import go_online
    from test_market import TODAY, FakePriceClient, fake_nbp_get

    from finance_analytics.config import Settings
    from finance_analytics.market import nbp
    from finance_analytics.market.update import update_market
    from finance_analytics.mock.xtb_export import write_mock_export
    from finance_analytics.portfolio.valuation import load_inputs
    from finance_analytics.sources.sync import import_xtb, sync

    root = tmp_path_factory.mktemp("slicing")
    settings = Settings(data_dir=root / "data")
    write_mock_export(root / "export")
    import_xtb(root / "export", settings)
    sync(settings)
    go_online(settings)
    update_market(settings, today=TODAY, price_client=FakePriceClient(),
                  fx_fetch=lambda c, s, e: nbp.fetch_rates(c, s, e, get=fake_nbp_get([])),
                  gold_fetch=lambda s, e: [],
                  cpi_fetch=lambda: [(2026, 1, 100.0, 103.0)])
    return value_portfolio(load_inputs(settings.db_path), TODAY)


def test_the_parts_flows_sum_to_the_portfolios_flows(mock_valuation):
    v = mock_valuation
    parts = part_flows(v).groupby("date")["amount_pln"].sum()
    external = flows_of(v)
    both = pd.concat([parts, external], axis=1).fillna(0.0)
    assert (both.iloc[:, 0] - both.iloc[:, 1]).abs().max() < 1e-6


def test_a_filter_keeping_every_class_gives_the_same_twr(mock_valuation):
    v = mock_valuation
    everything = slice_valuation(v, Slice(classes=frozenset(v.daily["asset_class"])))
    whole = twr_index(v.total, flows_of(v))
    part = twr_index(everything.total, flows_of(everything))
    assert part.iloc[-1] == pytest.approx(whole.iloc[-1], rel=1e-9)


def test_classes_split_the_value_without_a_remainder(mock_valuation):
    v = mock_valuation
    pieces = [slice_valuation(v, Slice(classes=frozenset({c}))).total for c in v.daily["asset_class"].unique()]
    summed = pd.concat(pieces, axis=1).fillna(0.0).sum(axis=1)
    pd.testing.assert_series_equal(summed.reindex(v.total.index), v.total, check_names=False, check_freq=False)


def test_the_cash_of_the_mock_portfolio_earns_only_currencies_and_interest(mock_valuation):
    """D-121: no trade leaves its gap to the close in the cash, so no day of it jumps."""
    from finance_analytics.portfolio.returns import daily_returns

    cash = slice_valuation(mock_valuation, Slice(classes=frozenset({"cash"})))
    returns = daily_returns(cash.total, flows_of(cash))
    assert returns.abs().max() < 0.05
