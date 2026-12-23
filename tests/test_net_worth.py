"""Net worth on tiny hand-computed cases (D-143, D-144)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date

import numpy as np
import pandas as pd
import pytest

from finance_analytics.db.migrate import migrate
from finance_analytics.portfolio.net_worth import (
    DAILY_COLUMNS,
    Change,
    WealthInputs,
    explain_change,
    load_wealth,
    value_net_worth,
    wealth_version,
)
from finance_analytics.portfolio.returns import opening_capital
from finance_analytics.portfolio.slicing import without_accounts
from finance_analytics.portfolio.valuation import value_portfolio
from tests.test_valuation import make_inputs

D = pd.Timestamp
EUR = [("EUR", "2026-01-05", 4.0), ("EUR", "2026-01-06", 4.1), ("EUR", "2026-01-07", 4.2)]
BANKS = {"bank-pln", "bank-eur"}
ACCOUNTS = pd.DataFrame(
    [("pln", "XTB PLN", "PLN", None), ("bank-pln", "Bank", "PLN", None), ("bank-eur", "Bank EUR", "EUR", None)],
    columns=["account_id", "alias", "currency", "tax_wrapper"])


def asset(item_id, kind="flat", *, currency="PLN", share=1.0, since=None, until=None):
    return (item_id, "asset", item_id.title(), kind, currency, share, since, until, None)


def debt(item_id, *, currency="PLN", share=1.0, linked=None):
    return (item_id, "debt", item_id.title(), None, currency, share, None, None, linked)


def wealth(items=(), amounts=(), fx=()) -> WealthInputs:
    return WealthInputs(
        items=pd.DataFrame(list(items), columns=["id", "side", "name", "kind", "currency", "share", "since", "until",
                                                 "linked_id"]).astype({"since": "datetime64[ns]",
                                                                       "until": "datetime64[ns]", "share": float}),
        amounts=pd.DataFrame(list(amounts), columns=["item_id", "date", "amount"]).astype(
            {"date": "datetime64[ns]", "amount": float}),
        fx=pd.DataFrame(list(fx), columns=["currency", "date", "mid"]).astype(
            {"date": "datetime64[ns]", "mid": float}),
    )


def portfolio(end, *, bank=(), ledger=(), lots=(), prices=(), fx=(), live_fx=None):
    """A valuation of bank balances (account, day, balance), the ledger, lots and prices of one PLN broker account."""
    inputs = make_inputs(
        accounts=ACCOUNTS, currencies={"ABC": "PLN"}, fx=[(c, D(d), m) for c, d, m in fx],
        prices=[("ABC", D(d), p) for d, p in prices], ledger=[("pln", D(d), kind, a) for d, kind, a in ledger],
        lots=[("pln", 1, "ABC.PL", "ABC", "stock", "ABC", qty, D(d), D(closed) if closed else pd.NaT, price,
               qty * price) for d, closed, qty, price in lots])
    inputs.cash_snapshots = pd.DataFrame([(a, D(d), b) for a, d, b in bank],
                                         columns=["account_id", "date", "balance"]).astype({"date": "datetime64[ns]"})
    return value_portfolio(inputs, date.fromisoformat(end), live_fx=live_fx)


NOTHING = portfolio("2026-01-31")  # no accounts, no trades


def worth(inputs, end, v=NOTHING):
    return value_net_worth(inputs, v.total, date.fromisoformat(end))


def change(inputs, start, end, v=NOTHING, last=None) -> Change:
    """The change from `start` to `end` on a net worth up to `last` (default: `end`), checked to add up."""
    result = explain_change(worth(inputs, last or end, v), v, BANKS, D(start), D(end))
    assert parts(result).sum() == pytest.approx(result.total, abs=0.001)
    return result


def parts(c: Change) -> np.ndarray:
    return np.array([c.investments, c.valuations, c.repaid, c.rest])


def row(c: Change) -> list[float]:
    """total, investments, valuations, repaid, rest: to the grosz."""
    return [round(x, 2) + 0.0 for x in (c.total, *parts(c))]


def rows(nw, item_id):
    return nw.daily[nw.daily["item_id"] == item_id].set_index("date")


# ------------------------------------------------------------------------------------ values by day


def test_a_value_holds_until_the_next_one_and_the_first_is_carried_back():
    nw = worth(wealth([asset("flat", share=0.5, since="2026-01-03", until="2026-01-08")],
                      [("flat", "2026-01-05", 800_000), ("flat", "2026-01-07", 820_000),
                       ("flat", "2026-01-09", 999_999)]), "2026-01-10")  # after the sale: ignored
    flat = rows(nw, "flat")
    assert list(nw.daily.columns) == DAILY_COLUMNS
    assert list(flat.index) == list(pd.date_range("2026-01-03", "2026-01-07"))  # not held on the 8th
    assert flat["amount"].tolist() == [800_000] * 4 + [820_000]
    assert flat["value_pln"].tolist() == [400_000] * 4 + [410_000]  # half of it is the user's
    assert flat["carried"].tolist() == [True, True, False, False, False]
    assert set(flat["group"]) == {"property"}
    assert nw.net.index[0] == D("2026-01-03") and nw.net.index[-1] == D("2026-01-10")
    assert nw.net.tolist() == [400_000] * 4 + [410_000, 0, 0, 0]
    assert not nw.warnings


def test_an_amount_before_since_is_the_value_on_since():
    inputs = wealth([asset("car", "car", since="2026-01-05")],
                    [("car", "2025-12-01", 60_000), ("car", "2026-01-02", 55_000), ("car", "2026-01-07", 50_000)])
    car = rows(worth(inputs, "2026-01-07"), "car")
    assert car.index[0] == D("2026-01-05")
    assert car["amount"].tolist() == [55_000, 55_000, 50_000] and not car["carried"].any()
    assert row(change(inputs, "2026-01-05", "2026-01-07")) == [-5_000, 0, -5_000, 0, 0]


def test_the_price_of_the_sale_counts_on_the_last_day_held():
    items = [asset("car", "car", since="2026-01-05", until="2026-01-08")]
    car = rows(worth(wealth(items, [("car", "2026-01-05", 50_000), ("car", "2026-01-08", 45_000)]), "2026-01-09"),
               "car")
    assert car["amount"].tolist() == [50_000, 50_000, 45_000]  # the 5th, 6th and 7th
    zero = rows(worth(wealth(items, [("car", "2026-01-05", 50_000), ("car", "2026-01-08", 0)]), "2026-01-09"), "car")
    assert zero["amount"].tolist() == [50_000] * 3  # "0 left" is not a price
    only = rows(worth(wealth(items, [("car", "2026-01-08", 45_000)]), "2026-01-09"), "car")
    assert only["amount"].tolist() == [45_000] * 3 and only["carried"].all()


def test_the_rate_is_the_last_one_published_and_before_the_first_one_the_first():
    nw = worth(wealth([asset("gold", "gold", currency="EUR")], [("gold", "2026-01-03", 1_000)], EUR), "2026-01-09")
    gold = rows(nw, "gold")
    # the 3rd and 4th before any rate; the 8th and 9th after the last one
    assert gold["fx"].tolist() == [4.0, 4.0, 4.0, 4.1, 4.2, 4.2, 4.2]
    assert gold["value_pln"].tolist() == pytest.approx([4_000, 4_000, 4_000, 4_100, 4_200, 4_200, 4_200])


def test_items_that_cannot_be_valued_are_left_out_with_a_warning():
    nw = worth(wealth([asset("flat"), asset("plot", "plot", currency="CHF"), debt("loan"),
                       asset("car", "car", since="2026-01-05", until="2026-01-05")],
                      [("plot", "2026-01-05", 100), ("car", "2026-01-05", 100)], EUR), "2026-01-06")
    assert nw.daily.empty and list(nw.daily.columns) == DAILY_COLUMNS and nw.net.empty and nw.by_group().empty
    assert len(nw.warnings) == 4
    assert "Flat: brak wartości" in nw.warnings[0] and "Loan: brak salda" in nw.warnings[3]
    assert nw.warnings[1].startswith("Brak kursów NBP dla CHF") and "Plot" in nw.warnings[1]
    assert "Car" in nw.warnings[2]


def test_a_linked_debt_runs_from_the_first_day_of_its_asset():
    inputs = wealth(
        [asset("flat", since="2026-01-02", until="2026-01-08"), asset("empty", since="2026-01-01"),
         debt("mortgage", linked="flat"), debt("early", linked="flat"), debt("other"), debt("orphan", linked="empty")],
        [("flat", "2026-01-02", 800_000), ("mortgage", "2026-01-05", 300_000), ("mortgage", "2026-01-09", 0),
         ("early", "2026-01-01", 10_000), ("other", "2026-01-05", 1_000), ("orphan", "2026-01-06", 500)])
    nw = worth(inputs, "2026-01-10")
    mortgage = rows(nw, "mortgage")
    assert mortgage.index[0] == D("2026-01-02")
    assert mortgage["carried"].tolist() == [True] * 3 + [False] * 6
    # Not ended by the sale on the 8th; repaid on the 9th, and its rows go on at 0.
    assert mortgage["value_pln"].tolist() == [300_000] * 7 + [0, 0]
    assert rows(nw, "early").index[0] == D("2026-01-01")  # its own balance is older than the flat
    assert rows(nw, "other").index[0] == D("2026-01-05")
    assert rows(nw, "orphan").index[0] == D("2026-01-06")  # an asset without a value is not on the chart
    assert nw.debts[D("2026-01-06")] == 311_500 and nw.assets[D("2026-01-06")] == 800_000
    assert nw.net[D("2026-01-06")] == 488_500


def test_parts_sum_to_the_net_worth_every_day():
    v = portfolio("2026-01-10", bank=[("bank-pln", "2026-01-04", 5_000)])
    nw = worth(wealth(
        [asset("flat"), asset("garage", "garage"), asset("car", "car", until="2026-01-08"), asset("zero", "gold"),
         debt("loan", linked="flat")],
        [("flat", "2026-01-03", 500_000), ("garage", "2026-01-05", 40_000), ("car", "2026-01-05", 30_000),
         ("zero", "2026-01-05", 0), ("loan", "2026-01-06", 200_000)]), "2026-01-10", v)
    groups = nw.by_group()
    assert list(groups.columns) == ["portfolio", "property", "car", "debt"]  # gold never had a value
    assert groups.loc[D("2026-01-03")].tolist() == [0, 500_000, 0, -200_000]
    assert groups.loc[D("2026-01-05")].tolist() == [5_000, 540_000, 30_000, -200_000]
    assert groups.loc[D("2026-01-08")].tolist() == [5_000, 540_000, 0, -200_000]
    assert groups.sum(axis=1).tolist() == nw.net.tolist()
    assert (nw.portfolio + 0).tolist() == [0] + [5_000] * 7


# ---------------------------------------------------------------------------------- the change


def test_buying_a_flat_with_a_loan_changes_nothing_and_a_payment_repays_its_capital():
    v = portfolio("2026-02-06", bank=[("bank-pln", "2026-01-05", 400_000), ("bank-pln", "2026-01-06", 100_000),
                                      ("bank-pln", "2026-02-06", 97_500)])
    inputs = wealth([asset("flat"), debt("loan", linked="flat")],
                    [("flat", "2026-01-06", 800_000), ("loan", "2026-01-06", 500_000),
                     ("loan", "2026-02-06", 499_000)])
    assert row(change(inputs, "2026-01-05", "2026-01-06", v, "2026-02-06")) == [0, 0, 0, 0, 0]
    # 2 500 leaves the bank, 1 000 of it is capital: 1 500 of interest is the whole change
    assert row(change(inputs, "2026-02-05", "2026-02-06", v)) == [-1_500, 0, 0, 1_000, -2_500]
    assert row(change(inputs, "2026-01-05", "2026-02-06", v)) == [-1_500, 0, 0, 1_000, -2_500]


SHARES = {  # 10 shares bought at 100 with the first deposit; closes 105, 110, 108; 500 more paid in on the 7th
    "ledger": [("2026-01-05", "DEPOSIT", 1_000), ("2026-01-05", "BUY", -1_000), ("2026-01-07", "DEPOSIT", 500)],
    "lots": [("2026-01-05", None, 10, 100)],
    "prices": [("2026-01-05", 105), ("2026-01-06", 110), ("2026-01-07", 108)],
}


def test_the_investments_from_their_first_day_are_measured_from_the_first_deposit():
    v = portfolio("2026-01-07", **SHARES)  # worth 1 050, 1 100 and 1 080 + 500
    none = wealth()
    # 1 580 - 1 000 - 500 = 80, the whole profit (D-126); the close of the 5th would give 30
    assert row(change(none, "2026-01-05", "2026-01-07", v)) == [580, 80, 0, 0, 500]
    assert row(change(none, "2020-01-01", "2026-01-07", v)) == [580, 80, 0, 0, 500]  # before anything: the first day
    assert row(change(none, "2026-01-05", "2026-01-05", v, "2026-01-07")) == [50, 50, 0, 0, 0]
    assert row(change(none, "2026-01-06", "2026-01-07", v)) == [480, -20, 0, 0, 500]  # 1 580 - 1 100 - 500


def test_a_start_before_the_investments_began():
    v = portfolio("2026-01-07", **SHARES)
    flat = wealth([asset("flat")], [("flat", "2026-01-01", 300_000), ("flat", "2026-01-06", 303_000)])
    # The same 80 as from their first day; both deposits are money put in
    assert row(change(flat, "2026-01-01", "2026-01-07", v)) == [4_580, 80, 3_000, 0, 1_500]
    assert row(change(flat, "2026-01-01", "2026-01-04", v, "2026-01-07")) == [0, 0, 0, 0, 0]
    # From their first day on: measured from the deposit, the flat from its close
    assert row(change(flat, "2026-01-05", "2026-01-07", v)) == [3_580, 80, 3_000, 0, 500]


def test_investments_without_a_first_deposit_start_with_their_first_close():
    # An export that starts after the deposit: the 1 050 found on the first day are not a result.
    v = portfolio("2026-01-07", lots=SHARES["lots"], prices=SHARES["prices"])
    flat = wealth([asset("flat")], [("flat", "2026-01-01", 300_000)])
    assert row(change(flat, "2026-01-01", "2026-01-07", v)) == [1_080, 30, 0, 0, 1_050]
    assert row(change(flat, "2026-01-05", "2026-01-07", v)) == [30, 30, 0, 0, 0]


def test_the_result_of_the_investments_is_the_one_of_portfel():
    v = portfolio("2026-01-07", bank=[("bank-pln", "2026-01-02", 9_000), ("bank-pln", "2026-01-05", 8_000)], **SHARES)
    invested = without_accounts(v, BANKS)
    total = invested.total.reindex(v.total.index, fill_value=0.0)  # as portfolio_view
    flows = invested.flows.set_index("date")["amount_pln"]
    for start in ("2026-01-02", "2026-01-04", "2026-01-06"):
        paid = flows[flows.index > D(start)].sum()
        expected = total.iloc[-1] - opening_capital(total, flows, D(start)) - paid
        assert change(wealth(), start, "2026-01-07", v).investments == pytest.approx(expected)
    # 1 000 moved from the bank to the broker on the 5th: not saved, not spent
    assert row(change(wealth(), "2026-01-02", "2026-01-06", v, "2026-01-07")) == [100, 100, 0, 0, 0]


def test_a_car_bought_and_sold_within_the_period_costs_its_loss_of_value():
    v = portfolio("2026-01-10", bank=[("bank-pln", "2026-01-05", 60_000), ("bank-pln", "2026-01-06", 10_000),
                                      ("bank-pln", "2026-01-09", 55_000)])
    items = [asset("car", "car", since="2026-01-06", until="2026-01-09")]
    bought = [("car", "2026-01-06", 50_000), ("car", "2026-01-08", 46_000)]
    # Sold for 45 000 with a last value of 46 000: without the price the missing 1 000 is in the rest
    assert row(change(wealth(items, bought), "2026-01-05", "2026-01-10", v)) == [-5_000, 0, -4_000, 0, -1_000]
    sold = wealth(items, [*bought, ("car", "2026-01-09", 45_000)])
    assert row(change(sold, "2026-01-05", "2026-01-10", v)) == [-5_000, 0, -5_000, 0, 0]
    assert row(change(sold, "2026-01-08", "2026-01-09", v, "2026-01-10")) == [0, 0, 0, 0, 0]  # the day of the sale
    assert row(change(sold, "2026-01-05", "2026-01-07", v, "2026-01-10")) == [0, 0, 0, 0, 0]


def test_a_flat_sold_on_the_day_its_loan_is_repaid():
    v = portfolio("2026-01-10", bank=[("bank-pln", "2026-01-05", 10_000), ("bank-pln", "2026-01-10", 510_000)])
    inputs = wealth([asset("flat", until="2026-01-10"), debt("loan", linked="flat")],
                    [("flat", "2026-01-05", 800_000), ("loan", "2026-01-05", 300_000), ("loan", "2026-01-10", 0)])
    # 800 000 for the flat: 500 000 to the bank and 300 000 to the loan, out of the rest
    assert row(change(inputs, "2026-01-09", "2026-01-10", v)) == [0, 0, 0, 300_000, -300_000]
    assert worth(inputs, "2026-01-10", v).net.iloc[-1] == 510_000


def test_shares_of_the_asset_and_of_its_debt_differ():
    inputs = wealth([asset("flat", share=0.5), debt("loan", share=0.25, linked="flat")],
                    [("flat", "2026-01-05", 800_000), ("flat", "2026-01-07", 820_000),
                     ("loan", "2026-01-05", 400_000), ("loan", "2026-01-06", 392_000), ("loan", "2026-01-07", 396_000)])
    nw = worth(inputs, "2026-01-07")
    assert nw.net.tolist() == [300_000, 302_000, 311_000]  # 400 000 - 100 000, … , 410 000 - 99 000
    # valuations 0.5 x 20 000; repaid 0.25 x 8 000; borrowed again 0.25 x 4 000
    assert row(change(inputs, "2026-01-05", "2026-01-07")) == [11_000, 0, 10_000, 2_000, -1_000]


def test_a_loan_and_a_bank_account_in_euro_with_the_rate_moving():
    v = portfolio("2026-01-07", bank=[("bank-eur", "2026-01-05", 1_000), ("bank-eur", "2026-01-07", 1_500)], fx=EUR)
    inputs = wealth([debt("loan", currency="EUR", share=0.5)],
                    [("loan", "2026-01-05", 100_000), ("loan", "2026-01-06", 99_000), ("loan", "2026-01-07", 99_500)],
                    EUR)
    # The user's part: 50 000, 49 500 and 49 750 EUR at 4.0, 4.1 and 4.2.
    # Rates: the debt -50 000 x 0.1 - 49 500 x 0.1 = -9 950; the bank 1 000 x 0.2 = +200
    # Repaid 500 x 4.1 = 2 050; borrowed 250 x 4.2 = 1 050; paid into the bank 500 x 4.2 = 2 100
    # Total: (6 300 - 208 950) - (4 000 - 200 000) = -6 650
    assert row(change(inputs, "2026-01-05", "2026-01-07", v)) == [-6_650, 0, -9_750, 2_050, 1_050]


def test_a_balance_carried_back_moves_only_with_the_rate():
    inputs = wealth([asset("flat", since="2026-01-05"), debt("loan", currency="EUR", linked="flat")],
                    [("flat", "2026-01-05", 800_000), ("loan", "2026-01-07", 100_000), ("loan", "2026-01-08", 90_000)],
                    EUR)
    nw = worth(inputs, "2026-01-08")
    assert nw.net.tolist() == pytest.approx([400_000, 390_000, 380_000, 422_000])
    assert row(change(inputs, "2026-01-05", "2026-01-07")) == [-20_000, 0, -20_000, 0, 0]
    assert row(change(inputs, "2026-01-05", "2026-01-08")) == [22_000, 0, -20_000, 42_000, 0]


def test_only_items_only_a_portfolio_and_nothing_at_all():
    flat = wealth([asset("flat"), debt("loan")], [("flat", "2026-01-05", 800_000), ("flat", "2026-01-07", 810_000),
                                                  ("loan", "2026-01-06", 100_000)])
    assert row(change(flat, "2026-01-05", "2026-01-07")) == [-90_000, 0, 10_000, 0, -100_000]
    v = portfolio("2026-01-07", bank=[("bank-pln", "2026-01-05", 1_000.55), ("bank-pln", "2026-01-06", 700)])
    nw = worth(wealth(), "2026-01-07", v)
    assert nw.daily.empty and nw.net.tolist() == v.total.tolist() and not nw.warnings
    assert nw.by_group().to_dict("list") == {"portfolio": [1_000.55, 700, 700]}
    assert row(change(wealth(), "2026-01-05", "2026-01-07", v)) == [-300.55, 0, 0, 0, -300.55]  # only a bank account
    empty = worth(wealth(), "2026-01-07")
    assert empty.net.empty and empty.by_group().empty
    assert explain_change(empty, NOTHING, BANKS, D("2026-01-05"), D("2026-01-07")) == Change(0, 0, 0, 0, 0)


def test_a_period_ending_on_a_weekend_uses_the_rate_of_friday():
    fx = [("EUR", "2026-01-08", 4.0), ("EUR", "2026-01-09", 4.1), ("EUR", "2026-01-12", 4.5)]  # Thu, Fri, Mon
    inputs = wealth([asset("gold", "gold", currency="EUR")], [("gold", "2026-01-08", 1_000)], fx)
    v = portfolio("2026-01-11", bank=[("bank-eur", "2026-01-08", 100)], fx=fx)
    for end in ("2026-01-09", "2026-01-11"):  # Friday and Sunday: 1 000 x 0.1 + 100 x 0.1
        assert row(change(inputs, "2026-01-08", end, v, "2026-01-11")) == [110, 0, 110, 0, 0]
    late = explain_change(worth(inputs, "2026-01-11", v), v, BANKS, D("2026-01-08"), D("2026-01-20"))
    assert row(late) == [110, 0, 110, 0, 0]  # past the last day: up to the last day


def test_the_parts_add_up_over_random_periods():
    rng = np.random.default_rng(20260105)
    days = pd.date_range("2025-01-01", "2025-06-30").strftime("%Y-%m-%d").to_numpy(dtype=object)
    end = "2025-06-30"

    def some(n):
        return sorted(rng.choice(days, n, replace=False))

    for _ in range(12):
        fx = [("EUR", d, 4 + rng.normal(0, 0.2)) for d in some(100)]
        items, amounts = [], []
        for i in range(rng.integers(0, 9)):
            first, middle, sold = some(3)
            items.append(asset(f"a{i}", rng.choice(["flat", "plot", "car", "gold"]), share=rng.uniform(0.1, 1),
                               currency=rng.choice(["PLN", "EUR"]), since=rng.choice([first, middle, None]),
                               until=rng.choice([sold, None])))
        for i in range(rng.integers(0, 5)):
            linked = rng.choice([item[0] for item in items] + ["none"]) if items else None
            items.append(debt(f"d{i}", currency=rng.choice(["PLN", "EUR"]), share=rng.uniform(0.1, 1), linked=linked))
        for item in items:
            amounts += [(item[0], d, max(0.0, rng.uniform(-20_000, 500_000))) for d in some(rng.integers(0, 7))]
        opened, closed = some(2)
        v = portfolio(
            end, fx=fx, live_fx={"EUR": 4.4}, lots=[(opened, None, 7, 90), (opened, closed, 5, 95)],
            prices=[(d, rng.uniform(50, 150)) for d in some(90)],
            ledger=[(d, "DEPOSIT", rng.uniform(100, 5_000)) for d in some(4)]
            + [(opened, "BUY", -1_105), (closed, "SELL", 500), (closed, "WITHDRAWAL", -300)],
            bank=[(a, d, rng.uniform(0, 50_000)) for a in BANKS for d in some(5)]) if rng.random() < 0.9 else NOTHING
        nw = worth(wealth(items, amounts, fx), end, v)
        assert nw.by_group().sum(axis=1).to_numpy() == pytest.approx(nw.net.to_numpy(), abs=0.001)
        began = None if v.daily.empty else without_accounts(v, BANKS).total.index[0]
        for _ in range(8):
            start, middle, stop = (D(d) for d in some(3))
            whole = explain_change(nw, v, BANKS, start, stop)
            assert parts(whole).sum() == pytest.approx(whole.total, abs=0.001)
            if nw.net.empty or start < nw.net.index[0] or start == began:
                continue
            assert whole.total == pytest.approx(nw.net[stop] - nw.net[start], abs=0.001)
            if middle != began:  # every part of two periods in a row adds up to that of both together
                halves = [explain_change(nw, v, BANKS, start, middle), explain_change(nw, v, BANKS, middle, stop)]
                assert parts(halves[0]) + parts(halves[1]) == pytest.approx(parts(whole), abs=0.001)


# --------------------------------------------------------------------------------------- load


def test_load_wealth_and_its_version(tmp_path):
    db = tmp_path / "finance.db"
    with closing(sqlite3.connect(db)) as conn:
        migrate(conn)
        empty = load_wealth(db)
        assert empty.items.empty and empty.amounts.empty and empty.fx.empty
        before = wealth_version(db)
        conn.executemany("INSERT INTO wealth_items (id, side, name, kind, currency, share, since, until, linked_id) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            ("flat", "asset", "Mieszkanie", "flat", "PLN", 0.5, "2026-01-05", None, None),
            ("loan", "debt", "Kredyt", None, "EUR", 1, None, None, "flat")])
        conn.executemany("INSERT INTO wealth_amounts (item_id, date, amount, row_no) VALUES (?, ?, ?, 1)", [
            ("flat", "2026-01-05", 800_000), ("loan", "2026-01-06", 100_000)])
        conn.executemany("INSERT INTO fx_rates (currency, date, mid) VALUES (?, ?, ?)", [*EUR,
                                                                                         ("USD", "2026-01-05", 3.6)])
        conn.commit()
        loaded = load_wealth(db)
        assert loaded.items["linked_id"].tolist() == [None, "flat"] and loaded.items["kind"].tolist() == ["flat", None]
        assert loaded.items["since"].tolist()[0] == D("2026-01-05") and loaded.items["until"].isna().all()
        assert loaded.items["method"].tolist() == ["manual", "manual"]  # valued by hand unless the file says otherwise
        for column in ("county", "place", "soil", "make", "model"):
            assert loaded.items[column].tolist() == [None, None]
        assert loaded.items[["area", "grams", "year", "yearly_loss"]].isna().all(axis=None)
        assert set(loaded.fx["currency"]) == {"EUR"}
        nw = worth(loaded, "2026-01-06")
        assert nw.net.tolist() == pytest.approx([400_000 - 400_000, 400_000 - 410_000])
        assert worth(empty, "2026-01-06").net.empty
        filled = wealth_version(db)
        conn.execute("UPDATE wealth_amounts SET date = '2026-01-04' WHERE item_id = 'loan'")
        conn.commit()
        assert len({before, filled, wealth_version(db)}) == 3 and wealth_version(db) == wealth_version(db)


def test_a_database_without_the_tables_gives_no_items(tmp_path):
    db = tmp_path / "finance.db"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE fx_rates (currency TEXT, date TEXT, mid REAL)")
    inputs = load_wealth(db)
    assert inputs.items.empty and inputs.amounts.empty and inputs.fx.empty
    for column in (inputs.items["since"], inputs.items["until"], inputs.amounts["date"], inputs.fx["date"]):
        assert pd.api.types.is_datetime64_any_dtype(column)
    for column in (*(inputs.items[c] for c in ("share", "area", "grams", "year", "yearly_loss")),
                   inputs.amounts["amount"], inputs.fx["mid"]):
        assert column.dtype == float
    assert wealth_version(db) == ()
    assert worth(inputs, "2026-01-06").net.empty
