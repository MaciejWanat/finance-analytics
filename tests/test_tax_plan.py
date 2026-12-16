"""What to sell before the year ends (D-109), on hand-computed cases."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime

import pandas as pd
import pytest

from finance_analytics.portfolio import tax as T
from finance_analytics.portfolio import tax_plan as P

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def lot(symbol: str, value: float, gain: float, *, opened: str = "2025-03-10", volume: float = 10.0,
        account: str = "A", wrapper: str | None = None, currency: str = "USD", account_currency: str = "USD",
        closed: str | None = None, tax_year: int = 2026) -> dict:
    return {"account_id": account, "symbol": symbol, "name": symbol, "open_date": pd.Timestamp(opened),
            "close_date": pd.Timestamp(closed) if closed else pd.NaT, "volume": volume, "cost_pln": value - gain,
            "revenue_pln": value, "gain_pln": gain, "realised": closed is not None, "wrapper": wrapper,
            "position_id": f"{symbol}-{opened}", "currency": currency, "account_currency": account_currency,
            "tax_year": tax_year}


def plan(rows: list[dict], year: P.TaxYear, method: str = P.CHOSEN, now: datetime = NOW):
    """(units, direction, amount, proposed sales, the year after them)."""
    found = P.units(pd.DataFrame(rows, columns=T.LOT_COLUMNS), method, year.year, now)
    direction, amount = P.need(year)
    sold = P.sales(found, P.propose(found, direction, amount), direction, amount)
    return found, direction, amount, sold, P.outcome(year, sum(s.gain for s in sold))


def newer(symbol: str, value: float, gain: float, **more) -> list[dict]:
    """A position that XTB closes only whole: an older one of the same instrument, at no gain, stays."""
    return [lot(symbol, 1_000, 0, opened="2024-01-10", **more), lot(symbol, value, gain, **more)]


def names(sold: list[P.Sale]) -> set[str]:
    return {s.unit.symbol for s in sold}


# ------------------------------------------------------------------------------------ the tax year


def test_losses_lower_the_tax_and_a_small_one_does_not_pay_for_the_conversion():
    """10 000 zł of gains, tax 1 900. Losses of 2 000 and 3 000 take it to 950. Buying C back costs 1 % of 10 000 zł,
    more than the 57 zł its 300 zł of loss saves."""
    year = P.TaxYear(2026, realised=10_000)
    assert P.outcome(year).tax == pytest.approx(1900)
    found, direction, amount, sold, after = plan([
        lot("A.US", 5_000, -2_000), lot("B.US", 20_000, -3_000, account_currency="PLN"),
        lot("C.US", 10_000, -300, account_currency="PLN"), lot("D.US", 9_000, 4_000)], year)
    assert (direction, amount) == (P.LOSSES, 10_000)
    assert names(sold) == {"A.US", "B.US"} and after.tax == pytest.approx(950)
    assert [s.unit.symbol for s in sold] == ["A.US", "B.US"]  # 40 % of its value is loss, then 15 %
    assert P.savings(year, sold) == [pytest.approx(380), pytest.approx(570)]
    assert [s.cost for s in sold] == [0, pytest.approx(200)]
    reasons = {u.symbol: P.reason(u, direction, amount) for u in found if u.symbol in ("C.US", "D.US")}
    assert reasons == {"C.US": P.TOO_COSTLY, "D.US": P.WRONG_SIGN}


def test_only_as_many_shares_are_sold_as_the_gap_needs():
    """1 000 zł of gains and a position 5 000 zł down on 10 shares: 2 of them are enough, 8 stay (D-112)."""
    *_, sold, after = plan([lot("A.US", 6_000, -5_000), lot("B.US", 2_500, -1_200)], P.TaxYear(2026, realised=1_000))
    assert [(s.unit.symbol, s.volume, s.value, s.gain, s.share) for s in sold] == [("A.US", 2, 1_200, -1_000, 0.2)]
    assert sold[0].partial and (after.tax, after.carried) == (0, 0)


def test_whole_shares_round_up_and_parts_of_a_share_do_not_have_to():
    """420 zł of a 1 000 zł loss on 10 shares: 5 shares. Bought in parts of a share: 4.2, to four decimal places."""
    year = P.TaxYear(2026, realised=420)
    *_, sold, after = plan([lot("A.US", 3_000, -1_000)], year)
    assert (sold[0].volume, after.tax, after.carried) == (5, 0, pytest.approx(80))
    *_, sold, _ = plan([lot("A.US", 3_000, -1_050, volume=10.5)], year)
    assert sold[0].volume == pytest.approx(4.2)
    *_, sold, after = plan([lot("A.US", 3_000, -1_050, volume=10.5)], P.TaxYear(2026, realised=421.234))
    assert sold[0].volume == pytest.approx(4.2124) and after.tax == 0  # 4.21234 rounded up


def test_a_position_bought_after_another_one_goes_whole_until_the_older_is_sold():
    """XTB closes a chosen position only whole, and an order for a number of shares takes the oldest. A newer loss of
    5 000 zł behind a winner is sold whole for a gap of 1 000; behind a losing one that goes too, in part."""
    year = P.TaxYear(2026, realised=1_000)
    found, *_, sold, after = plan(newer("A.US", 6_000, -5_000), year)
    assert [(s.volume, s.gain, s.partial) for s in sold] == [(10, -5_000, False)] and after.carried == 4_000
    oldest, second = found
    assert oldest.divisible(()) and not second.divisible(()) and second.divisible({oldest.id})
    rows = [lot("A.US", 1_000, -800, opened="2024-01-10"), lot("A.US", 2_000, -1_000)]
    *_, sold, after = plan(rows, year)
    assert [(s.volume, s.gain) for s in sold] == [(10, -800), (2, -200)] and after.tax == after.carried == 0


def test_the_order_of_one_day_is_the_order_of_the_rows():
    rows = [lot("A.US", 1_000, -800), lot("A.US", 2_000, -1_000) | {"position_id": "second"}]
    first, second = P.units(pd.DataFrame(rows), P.CHOSEN, 2026, NOW)
    assert first.older == () and second.older == (first.id,)


def test_whole_positions_close_the_gap_with_the_cheapest_that_does():
    """1 000 zł of gains: the deepest loss (A, 5 000 of 6 000 zł) would do, but B closes the gap with less selling."""
    found, direction, amount, sold, after = plan(
        [*newer("A.US", 6_000, -5_000), *newer("B.US", 2_500, -1_200), *newer("C.US", 900, -400)],
        P.TaxYear(2026, realised=1_000))
    assert names(sold) == {"B.US"} and after.tax == 0
    assert after.carried == pytest.approx(200)  # the rest of the loss waits for the next years
    assert P.reason(next(u for u in found if u.symbol == "A.US" and u.older), direction, amount) == P.NOT_NEEDED


def test_a_pick_made_needless_by_a_later_one_is_dropped():
    """A (50 % loss) does not close 1 000; B alone does, so A goes back. When B can be sold in part, A with half of B
    is less selling (2 500 zł) than the whole of B (3 000 zł), so both stay."""
    year = P.TaxYear(2026, realised=1_000)
    *_, sold, after = plan([*newer("A.US", 1_000, -500), *newer("B.US", 3_000, -1_000)], year)
    assert names(sold) == {"B.US"} and after.tax == 0
    *_, sold, after = plan([lot("A.US", 1_000, -500), lot("B.US", 3_000, -1_000)], year)
    assert [(s.unit.symbol, s.share) for s in sold] == [("A.US", 1), ("B.US", 0.5)] and after.tax == 0


def test_an_earlier_pick_is_cut_when_a_whole_one_closes_the_gap():
    """B goes whole (600 of the 1 000), so of A, which came first, 4 of 8 shares are enough."""
    *_, sold, after = plan([lot("A.US", 1_600, -800, volume=8), *newer("B.US", 1_800, -600)],
                           P.TaxYear(2026, realised=1_000))
    assert [(s.unit.symbol, s.volume, s.gain) for s in sold] == [("A.US", 4, -400), ("B.US", 10, -600)]
    assert after.tax == after.carried == 0


def test_older_losses_come_first_and_other_brokers_count():
    """5 000 here and 1 000 elsewhere, less 4 000 from 2023: 2 000 left to cover."""
    year = P.TaxYear(2026, realised=5_000, other=1_000, losses={2021: 0.0, 2023: 4_000.0})
    now = P.outcome(year)
    assert (now.deducted, now.taxable, now.tax) == (4_000, 2_000, pytest.approx(380))
    assert P.need(year) == (P.LOSSES, 2_000)


def test_carried_losses_are_used_by_the_gains_that_followed():
    """The 3 000 of 2021 covers the 1 000 of 2022; 2024 adds 500; the 700 of 2025 takes from 2021 first. 2020 is too
    old for 2026."""
    by_year = {2020: -9_000.0, 2021: -3_000.0, 2022: 1_000.0, 2024: -500.0, 2025: 700.0}
    left = P.carried_losses(by_year, 2026)
    assert list(left) == [2021, 2022, 2023, 2024, 2025]
    assert left[2021] == 3_000 and left[2024] == 500  # 2020's loss, the oldest, covered both gains
    without_2020 = P.carried_losses({y: g for y, g in by_year.items() if y > 2020}, 2026)
    assert without_2020[2021] == pytest.approx(1_300) and without_2020[2024] == 500


def test_the_year_of_a_sale_is_the_one_it_settles_in_and_wrappers_do_not_count():
    gains = pd.DataFrame([
        lot("X.PL", 100, 50, closed="2025-12-29", tax_year=2026), lot("X.PL", 100, 20, closed="2026-05-04"),
        lot("X.PL", 100, 900, closed="2026-05-04", account="I", wrapper="IKE"), lot("X.PL", 100, 7)])
    assert P.net_by_year(gains) == {2026: 70}
    assert [u.account_id for u in P.units(gains, P.CHOSEN, 2026, NOW)] == ["A"]


# ------------------------------------------------------------------------------------ expiring losses


def test_an_expiring_loss_is_filled_with_gains_and_never_exceeded():
    """1 000 zł from 2021 expires; this year's result is −200, so gains of 1 200 use it up. Of whole positions B alone
    would go above."""
    year = P.TaxYear(2026, realised=-200, losses={2021: 1_000.0})
    found, direction, amount, sold, after = plan(
        [*newer("A.US", 3_000, 900), *newer("B.US", 4_000, 1_500), *newer("C.US", 2_000, 250),
         lot("D.US", 500, -100)], year)
    assert (direction, amount) == (P.GAINS, 1_200)
    assert names(sold) == {"A.US", "C.US"} and after.tax == 0
    assert after.lost == pytest.approx(50)  # 1 150 of gains: 200 cover this year's loss, 950 the old one
    assert sum(P.savings(year, sold)) == pytest.approx(0.19 * 950)
    assert P.reason(next(u for u in found if u.symbol == "B.US" and u.older), direction, amount) == P.TOO_BIG


def test_a_part_of_a_winner_uses_the_expiring_loss_up():
    """A gain of 1 500 zł on 10 shares, room for 1 200: 8 shares. At 450 zł a share 2 fit; a third would be
    taxed."""
    year = P.TaxYear(2026, realised=-200, losses={2021: 1_000.0})
    *_, sold, after = plan([lot("B.US", 4_000, 1_500)], year)
    assert (sold[0].volume, sold[0].gain, after.tax, after.lost) == (8, 1_200, 0, 0)
    *_, sold, after = plan([lot("B.US", 9_000, 4_500)], year)
    assert (sold[0].volume, sold[0].gain, after.tax) == (2, 900, 0)
    found, direction, amount, sold, _ = plan([lot("B.US", 9_000, 1_500, volume=1)], year)
    assert not sold and P.reason(found[0], direction, amount) == P.TOO_BIG  # not even one share fits


def test_a_loss_that_can_wait_needs_no_sale():
    year = P.TaxYear(2026, realised=-500, losses={2024: 300.0})
    _, direction, _, sold, after = plan([lot("A.US", 3_000, 900), lot("B.US", 3_000, -900)], year)
    assert direction == P.NOTHING and not sold
    assert (after.tax, after.carried, after.lost) == (0, 800, 0)


# ------------------------------------------------------------------------------------ FIFO


def test_fifo_sells_the_older_gain_before_the_newer_loss():
    """The oldest position is 300 zł up, the next two 1 000 and 200 down: the sale through all three brings −900. The
    chosen-position way takes the 1 000 alone."""
    rows = [lot("A.US", 2_000, 300, opened="2024-01-10"), lot("A.US", 3_000, -1_000, opened="2025-02-10"),
            lot("A.US", 1_000, -200, opened="2025-06-10"), lot("A.US", 1_000, 50, opened="2026-01-10")]
    year = P.TaxYear(2026, realised=1_000)
    *_, sold, after = plan(rows, year, P.FIFO)
    assert [(s.lots, s.gain, s.value, s.partial) for s in sold] == [(3, -900, 6_000, True)]  # the fourth stays
    assert after.tax == pytest.approx(19)
    *_, sold, after = plan(rows, year)
    assert [s.gain for s in sold] == [-1_000] and after.tax == 0


def test_fifo_stops_as_soon_as_the_gap_is_closed_in_whole_shares():
    """A 1 000 zł loss on 10 shares, 420 zł needed: 4.2 shares, so 5 of them; with fractional shares exactly 4.2."""
    year = P.TaxYear(2026, realised=420)
    *_, sold, after = plan([lot("A.US", 3_000, -1_000)], year, P.FIFO)
    assert (sold[0].volume, sold[0].partial, after.tax) == (5, True, 0)
    *_, sold, after = plan([lot("A.US", 3_000, -1_050, volume=10.5)], year, P.FIFO)
    assert sold[0].volume == pytest.approx(4.2) and after.tax == pytest.approx(0)


def test_fifo_keeps_accounts_apart():
    rows = [lot("A.US", 2_000, 900, opened="2024-01-10", account="B"), lot("A.US", 2_000, -600)]
    *_, sold, _ = plan(rows, P.TaxYear(2026, realised=600), P.FIFO)
    assert [(s.unit.account_id, s.gain) for s in sold] == [("A", -600)]


# ------------------------------------------------------------------------------------ choices and deadlines


def test_a_winner_added_by_hand_is_sold_whole_and_raises_the_tax():
    year = P.TaxYear(2026, realised=1_000)
    found = P.units(pd.DataFrame([lot("A.US", 3_000, -1_000), lot("B.US", 5_000, 2_000)]), P.CHOSEN, 2026, NOW)
    sold = P.sales(found, [u.id for u in found], *P.need(year))
    assert P.outcome(year, sum(s.gain for s in sold)).tax == pytest.approx(380)
    assert sum(P.savings(year, sold)) == pytest.approx(190 - 380)


def test_a_market_past_its_last_day_is_left_out():
    """On 29 December a Warsaw sale settles in January; a US one still counts."""
    rows = [lot("A.PL", 2_000, -900, currency="PLN", account_currency="PLN"), lot("B.US", 3_000, -900)]
    late = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    found, direction, amount, sold, _ = plan(rows, P.TaxYear(2026, realised=900), now=late)
    assert names(sold) == {"B.US"}
    warsaw = next(u for u in found if u.symbol == "A.PL")
    assert warsaw.last_day == date(2026, 12, 28) and P.reason(warsaw, direction, amount) == P.LATE


def test_a_position_without_a_price_is_named_not_counted():
    found, direction, amount, sold, _ = plan([lot("A.US", float("nan"), float("nan"))],
                                             P.TaxYear(2026, realised=900))
    assert not sold and P.reason(found[0], direction, amount) == P.NO_PRICE
    assert P.sales(found, [found[0].id], direction, amount) == []


@pytest.mark.parametrize("method", [P.CHOSEN, P.FIFO])
@pytest.mark.parametrize("seed", range(60))
def test_every_proposal_can_be_carried_out_in_xtb_and_overshoots_by_less_than_a_share(method, seed):
    """Random portfolios: a part is sold only of a position with nothing older left, one per instrument and account,
    in whole shares unless bought in parts; gains never go above the room for them, losses never make the tax rise."""
    rng = random.Random(seed)
    rows = []
    for number in range(rng.randint(1, 14)):
        value = rng.uniform(200, 9_000)
        rows.append(lot(rng.choice(["A.US", "B.US", "C.UK"]), value, value * rng.uniform(-0.8, 0.6),
                        opened=f"2025-{rng.randint(1, 12):02}-10", volume=rng.choice([1, 3, 10, 40]),
                        account=rng.choice("AB"), account_currency=rng.choice(["USD", "PLN"]))
                    | {"position_id": str(number)})
        if rows[-1]["symbol"] == "C.UK":
            rows[-1]["volume"] += 0.1234
    for year in (P.TaxYear(2026, realised=rng.uniform(100, 6_000)),
                 P.TaxYear(2026, realised=-100, losses={2021: rng.uniform(300, 4_000)})):
        found, direction, amount, sold, after = plan(rows, year, method)
        gone = {s.unit.id for s in sold if not s.partial}
        parts = [s for s in sold if s.partial]
        assert len({(s.unit.account_id, s.unit.symbol) for s in parts}) == len(parts)
        for sale in parts:
            assert sale.unit.divisible(gone)
            assert sale.unit.symbol == "C.UK" or sale.volume == pytest.approx(round(sale.volume))
        assert all(s.volume > 0 for s in sold)
        before = P.outcome(year)
        assert after.burden <= before.burden + 0.01
        if direction == P.GAINS:
            assert after.tax == 0 and sum(s.gain for s in sold) <= amount + 0.01
        if direction == P.LOSSES and method == P.CHOSEN and parts:  # one share less would leave some tax
            (part,) = parts
            share = 1e-4 if part.unit.fractional else 1
            assert -after.net < share * -part.gain / part.volume + 0.01
