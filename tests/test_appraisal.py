"""Values from public prices: tiny hand-computed cases for flats, then for each other kind, random broken data, and a
synthetic county with a known trend and spread (D-145 to D-149). All prices are made up."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from finance_analytics.db.migrate import migrate
from finance_analytics.portfolio import appraisal
from finance_analytics.portfolio.appraisal import (
    ASK,
    KINDS,
    SALES_COLUMNS,
    Appraisal,
    CountyData,
    Market,
    PriceIndex,
    appraisal_version,
    appraise,
    appraise_all,
    appraise_gold,
    appraise_parking,
    car_market,
    confidence,
    farmland_index,
    gus_bracket,
    last_complete_month,
    load_county,
    median_level,
    prepare,
    resale_misses,
    whole_range,
)
from finance_analytics.portfolio.net_worth import (
    ITEM_COLUMNS,
    NUMBER_COLUMNS,
    WealthInputs,
    bought_finished,
    explain_change,
    finishing_costs,
    gains,
    load_wealth,
    value_net_worth,
    with_appraisals,
)
from tests.test_net_worth import NOTHING, portfolio

D = pd.Timestamp
TODAY = date(2026, 12, 23)
COUNTY, DISTRICT, AREA = "1261", "126104_9", "126104_9.0030"


def month(text: str) -> int:
    return int(np.datetime64(text, "M").astype(int))


def block(first, *units, n=70, area=50.0, place="126102_9.0001") -> list[tuple]:
    """`n` sales on the 15th of each month from `first`, one price per m2 (`units`) per month."""
    return [(D(f"{np.datetime64(first, 'M') + np.timedelta64(i, 'M')}-15"), unit * area, area, place, 0)
            for i, unit in enumerate(units) for _ in range(n)]


def quarters(first, *values, bracket="all") -> list[tuple]:
    return [(bracket, day, value) for day, value in
            zip(pd.date_range(first, periods=len(values), freq="QE"), values, strict=True)]


def county(sales=(), medians=(), country=()) -> CountyData:
    """`country`: like `medians`, without the bracket."""
    index = pd.Series([v for _, _, v in country], pd.DatetimeIndex([d for _, d, _ in country]), dtype=float)
    return CountyData(
        pd.DataFrame(list(sales), columns=SALES_COLUMNS).astype(
            {"date": "datetime64[ns]", "price": float, "area": float, "object": "int64"}),
        pd.DataFrame(list(medians), columns=["bracket", "date", "value"]).astype(
            {"date": "datetime64[ns]", "value": float}), index)


def flat(item_id="flat", *, kind="flat", since="2026-01-01", until=None, share=1.0, **needs) -> dict:
    """An item valued automatically; `needs`: place, area, soil, grams, yearly_loss."""
    return dict.fromkeys(ITEM_COLUMNS) | {
        "id": item_id, "side": "asset", "name": "Rzecz", "kind": kind, "currency": "PLN", "share": share,
        "since": since, "until": until, "method": "auto", "county": COUNTY, "area": 50.0} | needs


def wealth(items, known=()) -> WealthInputs:
    return WealthInputs(
        pd.DataFrame(items, columns=ITEM_COLUMNS).astype(
            {"since": "datetime64[ns]", "until": "datetime64[ns]"} | dict.fromkeys(NUMBER_COLUMNS, float)),
        pd.DataFrame(list(known), columns=["item_id", "date", "amount"]).astype(
            {"date": "datetime64[ns]", "amount": float}),
        pd.DataFrame({"currency": [], "date": pd.DatetimeIndex([]), "mid": np.array([], dtype=float)}))


def one(*known, **item) -> tuple:
    """(the item, its amounts); `known`: (day, amount) pairs."""
    inputs = wealth([flat(**item)], [("flat", *pair) for pair in known])
    return next(inputs.items.itertuples(index=False)), inputs.amounts


def value(data: CountyData, *known, today=TODAY, **item) -> Appraisal:
    """One flat."""
    return appraise(*one(*known, **item), prepare(data, today), today)


def steps(a: Appraisal) -> dict[str, float]:
    return {f"{day:%Y-%m-%d}": round(amount, 2) for day, amount in a.steps.itertuples(index=False)}


def index_of(data: CountyData, today=TODAY) -> tuple[dict[str, float], list[str]]:
    index = prepare(data, today).index
    months = np.arange(index.first, index.last + 1).astype("datetime64[M]")
    return {str(m): round(float(v), 4) for m, v in zip(months, index.values, strict=True)}, list(index.sources)


# --------------------------------------------------------------------------------- complete months


@pytest.mark.parametrize(("counts", "last"), [
    ([10] * 12 + [5], 12),  # half of the usual number is enough
    ([10] * 12 + [4], 11),
    ([10] * 12 + [6, 3, 1], 12),  # the usual tail: deeds that have not come yet
    ([10] * 12 + [0, 0, 7], 14),
    ([10] * 12 + [0] * 12 + [2], 24),  # a whole empty year before it: nothing to be compared with
    ([10] * 3 + [0] * 9 + [2], 2),  # a gap does not lower the bar
    ([1], 0),
    ([3, 1], 0),
])
def test_the_last_complete_month(counts, last):
    months = np.repeat(np.arange(len(counts)) + 600, counts)
    assert last_complete_month(months, 600 + len(counts)) == 600 + last


def test_the_current_month_is_never_complete():
    months = np.repeat([600, 601, 602], 10)
    assert last_complete_month(months, 602) == 601
    assert last_complete_month(months, 600) is None
    assert last_complete_month(np.array([], dtype=int), 600) is None


# ------------------------------------------------------------------------------------------- index


def test_the_index_is_the_median_of_three_months_with_enough_sales():
    # 70 a month, 210 in three: of prices rising month by month the median is the middle one
    values, sources = index_of(county(block("2026-05", 1000, 1100, 1300, 1600, 1700)))
    assert values == {"2026-07": 1100, "2026-08": 1300, "2026-09": 1600} and sources == ["rcn"] * 3


@pytest.mark.parametrize(("a_month", "window"), [(67, 3), (66, 6), (34, 6), (33, 12), (5, 12), (4, None)])
def test_fewer_sales_a_month_need_a_longer_window(a_month, window):
    values, sources = index_of(county(block("2025-01", *[1000] * 22, n=a_month)))
    # A window counts only when all of its months are there.
    expected = [] if window is None else [str(m) for m in np.arange(
        np.datetime64("2025-01") + np.timedelta64(window - 1, "M"), np.datetime64("2026-11"))]
    assert (list(values) if sources != [""] else []) == expected


def test_only_the_months_after_the_last_gap_come_from_the_register():
    sales = block("2024-01", *[1000] * 6) + block("2025-06", *[2000] * 6)
    values, sources = index_of(county(sales))
    # The gap is over when a window has 0.3 of the usual 210: one month of 70 is enough
    assert list(values) == [str(m) for m in np.arange(np.datetime64("2025-06"), np.datetime64("2025-12"))]
    assert set(values.values()) == {2000} and set(sources) == {"rcn"}


def test_gus_and_eurostat_add_the_months_the_register_lacks_without_a_jump():
    sales = block("2026-01", *[1000] * 6)  # an index from 2026-03 to 2026-06
    gus = quarters("2025-09-30", 1800, 1890, 2000, 2060, 2120)  # to 2026-09, other flats, so another level
    europe = quarters("2025-06-30", 90, 100, 105, 110, 115, 120, 126)  # to 2026-12
    values, sources = index_of(county(sales, gus, europe))
    assert values == {
        # Eurostat 90 -> 100 against the 900 of GUS at 2025-09
        "2025-06": 810, "2025-07": 840, "2025-08": 870,
        # GUS x 1000 / 2000, straight lines between the quarters
        "2025-09": 900, "2025-10": 915, "2025-11": 930, "2025-12": 945, "2026-01": 963.3333, "2026-02": 981.6667,
        "2026-03": 1000, "2026-04": 1000, "2026-05": 1000, "2026-06": 1000,
        # GUS x 1000 / 2060
        "2026-07": 1009.7087, "2026-08": 1019.4175, "2026-09": 1029.1262,
        # Eurostat 120 -> 126 against it
        "2026-10": 1046.2783, "2026-11": 1063.4304, "2026-12": 1080.5825,
    }
    assert sources == ["eurostat"] * 3 + ["gus"] * 6 + ["rcn"] * 4 + ["gus"] * 3 + ["eurostat"] * 3


def test_the_index_stands_still_outside_its_months_and_an_index_apart_adds_nothing():
    index = PriceIndex(600, np.array([10.0, 11, 12]), np.array(["rcn"] * 3))
    assert index.at([1, 600, 601, 602, 900]).tolist() == [10, 10, 11, 12, 12]
    before = PriceIndex(590, np.array([5.0, 6]), np.array(["gus"] * 2))
    after = PriceIndex(610, np.array([5.0, 6]), np.array(["gus"] * 2))
    inside = PriceIndex(601, np.array([5.0]), np.array(["gus"]))
    for other in (before, after, inside):
        assert index.extended(other).values.tolist() == [10, 11, 12] and index.extended(other).first == 600


def test_with_few_sales_the_medians_of_gus_are_averaged_over_a_year():
    values, _ = index_of(county(medians=quarters("2025-03-31", 1000, 1400, 1000, 1400, 1000, 1400)))
    # From the fourth quarter on, always two low and two high ones: the jumps of 40 % are noise
    assert [values[m] for m in ("2025-03", "2025-06", "2025-12", "2026-03", "2026-06")] == [
        1000, 1200, 1200, 1200, 1200]
    # A county with many sales has reliable quarters: each stands for itself
    busy, _ = index_of(county(block("2026-04", *[1000] * 6), quarters("2025-12-31", 1000, 1400, 1000, 1000)))
    assert busy["2026-03"] == pytest.approx(1400) and busy["2025-12"] == pytest.approx(1000)


# ------------------------------------------------------------------------------------------- level


def level(data, area=50.0, place=None):
    return median_level(prepare(data, TODAY), area, place)


def test_similar_flats_are_within_a_quarter_of_the_size():
    def sold(area, unit, n):
        return block("2026-10", unit, n=n, area=area)

    data = county(sold(37.5, 900, 10) + sold(62.5, 1100, 5) + sold(37.4, 5000, 50) + sold(62.6, 5000, 50))
    found = level(data)
    assert (found.unit, found.compared, found.source, found.place) == (900, 15, "rcn", None)
    assert level(county(sold(37.5, 900, 14))) is None  # one too few, and nothing published


def test_prices_of_the_last_twelve_months_are_moved_to_the_newest_one():
    # 2025-10 is a month too old; the index doubles between 2025-12 and 2026-10 (GUS), so 1000 then is 2000 now
    sales = block("2025-10", 9000, n=40) + block("2025-12", 1000, n=20) + block("2026-10", 2000, n=20)
    found = level(county(sales, quarters("2025-12-31", 500, 500, 500, 500), quarters("2025-12-31", 1, 1, 1, 1)))
    assert found.compared == 40 and found.unit == 1500  # nothing moved: 20 x 1000 and 20 x 2000
    market = prepare(county(sales), TODAY)
    doubled = PriceIndex(month("2025-12"), np.linspace(1, 2, 11), np.array(["rcn"] * 11))
    found = median_level(replace(market, index=doubled), 50.0, None)
    assert found.compared == 40 and found.unit == pytest.approx(2000)


def test_the_smallest_place_with_enough_sales_is_used():
    area = block("2026-10", 3000, n=14, place=AREA)
    district = block("2026-10", 2000, n=10, place="126104_9.0031") + block("2026-10", 2000, n=10, place=DISTRICT)
    rest = block("2026-10", 1000, n=60)
    found = level(county(area + area[:1] + district + rest), place=AREA)
    assert (found.unit, found.compared, found.place) == (3000, 15, AREA)
    found = level(county(area + district + rest), place=AREA)
    assert (found.unit, found.compared, found.place) == (2000, 34, DISTRICT)
    found = level(county(area + rest), place=AREA)
    assert (found.unit, found.compared, found.place) == (1000, 74, None)
    assert level(county(area + district + rest), place="126105_9").place is None  # nothing sold there at all


@pytest.mark.parametrize(("area", "bracket"), [
    (10, "0-40"), (40, "0-40"), (40.1, "40-60"), (60, "40-60"), (60.5, "60-80"), (80, "60-80"), (80.01, "80+"),
    (400, "80+")])
def test_the_brackets_of_gus(area, bracket):
    assert gus_bracket(area) == bracket


def test_without_sales_the_level_is_the_median_of_gus_for_the_size():
    whole = quarters("2025-09-30", 1000, 1000, 1000, 1000, 1000)
    small = quarters("2025-09-30", 9000, 1200, 1300, 1400, 1500, bracket="0-40")
    found = level(county(medians=whole + small), 40.0)
    assert (found.unit, found.source, found.compared) == (1350, "gus", 0)  # the last four, not the first
    assert found.month == month("2026-09")
    # Another size has no medians, or a single one that may stand on two sales: all flats
    assert level(county(medians=whole + small), 41.0).unit == 1000
    assert level(county(medians=whole + small[-1:]), 40.0).unit == 1000
    a = value(county(medians=whole), area=41.0)
    assert (a.basis, a.source, a.compared, a.prices_to) == ("median", "gus", 0, D("2026-09-30"))
    assert a.amount == 41_000 and a.error is None and a.checked == 0 and a.confidence == "low" and not a.problem


# --------------------------------------------------------------------------------- history by month


# An index of 1000, 1100, 1200, 1300 zl per m2 in 2026-07 … 2026-10 (each month's median is the middle of three)
RISING = county(block("2026-05", 900, 1000, 1100, 1200, 1300, 1300))


def test_a_median_moves_back_with_the_index_on_the_first_day_of_each_month():
    index, _ = index_of(RISING)
    assert index == {"2026-07": 1000, "2026-08": 1100, "2026-09": 1200, "2026-10": 1300}
    a = value(RISING, since="2026-08-20")
    # At today's prices: May to July x 1300/1000 = 1170, 1300, 1430; August 1200 x 1300/1100 = 1418.18;
    # September 1300 x 1300/1200 = 1408.33; October 1300. The middle of six groups of 70: (1300 + 1408.33) / 2
    assert a.unit_price == pytest.approx(1354.1667, abs=0.001) and a.compared == 420
    now = 1354.1667 * 50
    assert steps(a) == pytest.approx({"2026-08-01": now * 11 / 13, "2026-09-01": now * 12 / 13, "2026-10-01": now},
                                     abs=0.01)
    assert (a.basis, a.source, a.prices_to, a.place, a.problem) == ("median", "rcn", D("2026-10-31"), None, None)
    assert a.amount == pytest.approx(now, abs=0.01) and a.known is None


def test_a_flat_older_than_the_prices_and_one_newer():
    old = value(RISING, since="2026-04-10")
    assert list(steps(old).values())[:4] == pytest.approx([1354.1667 * 50 / 1.3] * 4, abs=0.01)  # April to July
    assert old.problem == "Ceny mamy dopiero od 07.2026, więc wcześniej wartość stoi w miejscu."
    new = value(RISING, since="2026-12-05")
    assert steps(new) == pytest.approx({"2026-12-01": 1354.1667 * 50}, abs=0.01) and new.problem is None
    assert steps(value(RISING, since="2027-03-05")) == steps(new)  # not bought yet: only today's value


def test_a_known_value_moves_with_the_index_and_is_exact_on_its_day():
    a = value(RISING, ("2026-08-20", 440_000), since="2026-08-20")
    assert steps(a) == {"2026-08-01": 440_000, "2026-08-20": 440_000, "2026-09-01": 480_000, "2026-10-01": 520_000}
    assert (a.basis, a.source, a.prices_to, a.compared) == ("known", "rcn", D("2026-10-31"), 0)
    assert (a.known, a.known_on, a.unit_price, a.place) == (440_000, D("2026-08-20"), None, None)
    # Before it: moved back, with no jump on the day itself
    a = value(RISING, ("2026-09-15", 480_000), since="2026-07-10")
    assert steps(a) == {"2026-07-01": 400_000, "2026-08-01": 440_000, "2026-09-01": 480_000, "2026-09-15": 480_000,
                        "2026-10-01": 520_000}


def test_the_newest_of_several_known_values_counts():
    a = value(RISING, ("2026-09-15", 600_000), ("2026-07-10", 400_000), ("2026-08-05", 0), since="2026-07-10")
    assert steps(a) == {"2026-07-01": 400_000, "2026-07-10": 400_000, "2026-08-01": 440_000, "2026-09-01": 480_000,
                        "2026-09-15": 600_000, "2026-10-01": 650_000}  # 0 says nothing about the value
    assert a.known == 600_000


def test_a_known_value_after_the_last_month_of_prices_today_and_in_the_future():
    a = value(RISING, ("2026-12-23", 700_000), since="2026-09-01")
    assert list(steps(a).items())[-2:] == [("2026-10-01", 700_000), ("2026-12-23", 700_000)]
    a = value(RISING, ("2026-12-24", 700_000), since="2026-09-01")
    assert a.basis == "median"  # tomorrow is not known yet


def test_the_price_of_a_sale_changes_only_the_last_day_held():
    a = value(RISING, ("2026-07-10", 400_000), ("2026-10-01", 500_000), since="2026-07-10", until="2026-10-01")
    assert steps(a) == {"2026-07-01": 400_000, "2026-07-10": 400_000, "2026-08-01": 440_000, "2026-09-01": 480_000,
                        "2026-10-01": 500_000}
    assert a.known == 400_000
    # Sold on the first day of a month without a price: no step for that month, it would count as the price
    a = value(RISING, ("2026-07-10", 400_000), since="2026-07-10", until="2026-10-01")
    assert list(steps(a))[-1] == "2026-09-01"
    # The only known value: it says more about this flat than the median, so it is moved back
    a = value(RISING, ("2026-10-10", 650_000), since="2026-07-10", until="2026-10-10")
    assert steps(a) == {"2026-07-01": 500_000, "2026-08-01": 550_000, "2026-09-01": 600_000, "2026-10-01": 650_000,
                        "2026-10-10": 650_000}
    # An amount after the sale does not count
    a = value(RISING, ("2026-07-10", 400_000), ("2026-10-20", 1), since="2026-07-10", until="2026-10-10")
    assert a.amount == 520_000


def test_a_known_value_from_long_before_the_prices_does_not_stand_still_until_them():
    """Bought in 2003 for 100 000, the prices start in 2026: 100 000 x 1.3 would be far from the median."""
    a = value(RISING, ("2003-07-01", 100_000), since="2003-07-01")
    now, start = 1354.1667 * 50, 1354.1667 * 50 / 1.3
    held = steps(a)
    assert a.basis == "median" and a.amount == pytest.approx(now, abs=0.01)
    assert held["2003-07-01"] == 100_000 and held["2026-07-01"] == pytest.approx(start, abs=0.01)
    half = (D("2015-01-01") - D("2003-07-01")) / (D("2026-07-01") - D("2003-07-01"))
    assert held["2015-01-01"] == pytest.approx(100_000 + (start - 100_000) * half, abs=0.01)
    assert "01.07.2003" in a.problem and "mediana" in a.problem
    # A later known value leads instead of the median
    a = value(RISING, ("2003-07-01", 100_000), ("2026-08-20", 440_000), since="2003-07-01")
    assert (a.basis, a.known) == ("known", 440_000) and steps(a)["2026-07-01"] == 400_000
    assert steps(a)["2003-07-01"] == 100_000 and "prostą linią" in a.problem
    # A few months before the prices is close enough to be moved, also on a day of its own
    a = value(RISING, ("2025-07-01", 300_000), since="2025-07-01")
    assert (a.basis, a.amount) == ("known", 390_000)
    # Nothing to compare with: the old value moved by the prices there are, with a warning and no confidence
    a = value(county(country=quarters("2020-03-31", *[100] * 26)), ("2003-07-01", 100_000), since="2003-07-01")
    assert (a.basis, a.amount, a.confidence, a.error) == ("known", 100_000, "low", None)
    assert "nie są doliczone" in a.problem


# ------------------------------------------------------------------------------------------- error


def test_the_error_of_a_median_is_measured_on_the_same_kind_of_sales():
    # 20 flats at 1000 and 10 at 1200: the others' median is 1000 for each, so 20 are right and 10 are 20 % off
    a = value(county(block("2026-10", 1000, n=20) + block("2026-10", 1200, n=10)), since="2026-10-01")
    assert (a.checked, a.error, a.error_wide) == (30, 0, pytest.approx(0.2))
    # The other way round 10 of the 30 are 1 - 1000/1200 off
    a = value(county(block("2026-10", 1000, n=10) + block("2026-10", 1200, n=20)), since="2026-10-01")
    assert a.error == 0 and a.error_wide == pytest.approx(1 / 6) and a.confidence == "high"
    # Never more than 400 of them
    assert value(county(block("2026-10", 1000, n=900)), since="2026-10-01").checked == 400


def test_a_flat_sold_twice_in_a_year_is_not_compared_with_itself():
    rows = [(D("2026-10-15"), 50_000.0 * (1 + i / 100), 50.0, AREA, i // 11) for i in range(1, 22)]
    # Objects 1 (rows 11 to 21); object 0 is "no id", so those ten differ. 1 is compared with the ten others only.
    market = prepare(county(rows), TODAY)
    misses = median_level(market, 50.0, None).misses
    unit = 1000 * (1 + np.arange(1, 22) / 100)
    assert misses[-1] == pytest.approx(unit[-1] / np.median(unit[:10]) - 1)
    assert misses[0] == pytest.approx(abs(unit[0] / np.median(unit[1:]) - 1))


def twice(first, second, before, after, n, start_id, area=(50.0, 50.0)) -> list[tuple]:
    return [(D(day), price, size, AREA, start_id + i) for i in range(n)
            for day, price, size in ((first, before, area[0]), (second, after, area[1]))]


def test_flats_sold_twice_check_a_known_value():
    index = PriceIndex(month("2020-01"), np.linspace(1, 2, 73), np.array(["rcn"] * 73))  # doubles until 2026-01

    def pairs(rows):
        sales = county(rows).sales
        return resale_misses(sales.assign(month=sales["date"].to_numpy().astype("datetime64[M]").astype(int)), index)

    found = pairs(twice("2020-01-10", "2026-01-10", 100_000, 250_000, 1, 1)  # 200 000 expected
                  + twice("2020-01-10", "2020-06-10", 100_000, 900_000, 1, 2)  # less than half a year
                  + twice("2020-01-10", "2026-01-10", 100_000, 900_000, 1, 3, area=(50.0, 80.0))  # not the same flat
                  + twice("2020-01-10", "2026-01-10", 100_000, 160_000, 1, 4, area=(50.0, np.nan))
                  + twice("2020-01-10", "2026-01-10", 100_000, 900_000, 1, 0)[:2]  # no id
                  + twice("2019-01-10", "2026-01-10", 100_000, 900_000, 1, 5)  # before the prices
                  + [(D(d), 100_000 * f, 50.0, AREA, 6) for d, f in (("2020-01-10", 1), ("2023-01-10", 1.5),
                                                                       ("2026-01-10", 3))])
    assert found["miss"].tolist() == pytest.approx([0.25, 0.2, 0, 0.5])  # three sales: two pairs, 1.5 and 2 expected
    assert found["years"].round().tolist() == [6, 6, 3, 3]


def test_the_age_of_the_known_value_chooses_the_pairs():
    busy = block("2020-01", *[1000] * 82)  # up to 2026-10, prices stand still
    close = twice("2025-01-10", "2026-01-10", 100_000, 109_000, 30, 1)  # a year apart: 9 % off
    far = twice("2020-06-10", "2026-01-10", 100_000, 140_000, 30, 100)  # over four: 40 %
    data = county(busy + close + far)
    fresh = value(data, ("2026-10-01", 500_000), since="2026-10-01")  # younger than any pair: the closest ones
    assert (fresh.checked, fresh.error, fresh.confidence) == (30, pytest.approx(0.09), "high")
    assert (fresh.low, fresh.high) == (pytest.approx(455_000), pytest.approx(545_000))
    old = value(data, ("2021-01-01", 500_000), since="2021-01-01")
    assert (old.checked, old.error, old.confidence) == (30, pytest.approx(0.4), "low")
    middle = value(data, ("2024-01-01", 500_000), since="2024-01-01")  # none two to four years apart: all
    assert (middle.checked, middle.error, middle.error_wide) == (60, pytest.approx(0.245), pytest.approx(0.4))
    few = value(county(busy + close[:58]), ("2026-01-01", 500_000), since="2026-01-01")  # 29 pairs
    assert (few.checked, few.error, few.low, few.high, few.confidence) == (0, None, None, None, "low")


@pytest.mark.parametrize(("error", "word"), [(0.0, "high"), (0.1, "high"), (0.101, "medium"), (0.25, "medium"),
                                              (0.26, "low"), (None, "low")])
def test_confidence(error, word):
    assert confidence(error) == word


# ------------------------------------------------------------------------------ thin and odd data


def test_nothing_downloaded_yet_and_nothing_to_compare_with():
    empty = value(county(), ("2026-02-01", 500_000))
    assert empty.steps.empty and empty.amount is None and empty.low is None and empty.confidence == "low"
    assert empty.problem == KINDS["flat"].no_prices == value(county()).problem and empty.prices_to is None
    few = county(block("2026-10", 1000, n=14))
    assert value(few).problem == f"{KINDS['flat'].no_level} {ASK}"
    # Downloaded, and nothing was sold there: not a price that waits for a download
    asked = value(replace(county(country=quarters("2026-09-30", 100)), fetched=True))
    assert asked.problem == value(few).problem and asked.prices_to == D("2026-09-30")
    assert value(few, ("2026-02-01", 500_000)).problem == appraisal.NO_CHANGES  # 14 sales move nothing
    # A known value from before all prices has nothing to be moved by either (D-165)
    old = ("1965-05-01", 1_000)
    assert value(county(), old).steps.empty and value(county(), old).problem == KINDS["flat"].no_prices
    assert value(few, old).problem == appraisal.NO_CHANGES
    house = appraise(*one(old, kind="house"), prepare(county(), TODAY, "house", appraisal.STILL), TODAY)
    assert house.steps.empty and house.problem == KINDS["house"].no_prices
    # Eurostat alone moves a known value, but says nothing about the level
    europe = county(country=quarters("2026-03-31", 100, 105, 110))
    assert value(europe).problem == KINDS["flat"].no_prices
    a = value(europe, ("2026-03-05", 500_000))
    # Averaged over a year: 100, 102.5, 105
    assert (a.source, a.amount, a.confidence) == ("eurostat", 525_000, "low")
    # Enough to compare with, too few to say how prices moved
    a = value(county(block("2026-10", 1000, n=15)))
    assert a.amount == 50_000 and a.problem == appraisal.NO_CHANGES and len(set(a.steps["amount"])) == 1


def test_a_size_that_is_missing():
    assert value(RISING, area=np.nan).problem == appraisal.NO_AREA
    assert value(RISING, ("2026-08-20", 440_000), area=np.nan).amount == 520_000  # not needed for a known value


def test_sales_without_a_size_or_a_date_and_from_the_future():
    odd = [(pd.NaT, 1.0, 50.0, "", 0), (D("2026-10-15"), 1.0, np.nan, "", 0), (D("2026-10-15"), 1.0, 0.0, "", 0),
           (D("2026-10-15"), np.nan, 50.0, "", 0), (D("2027-05-01"), 1.0, 50.0, "", 0)]
    data = county(odd * 20 + block("2026-05", 900, 1000, 1100, 1200, 1300, 1300))
    a = value(data, since="2026-08-20")
    assert a.compared == 420 and a.unit_price == pytest.approx(1354.1667, abs=0.001)


@pytest.mark.parametrize("kind", KINDS)
def test_random_data_never_break_it(kind):
    """Whatever is missing: a value that is positive on every step and exact on known days, or a reason why not."""
    rng = np.random.default_rng(20261223)
    valued = 0
    for _ in range(150 if kind == "flat" else 60):
        since = D("1998-01-01") + pd.Timedelta(days=int(rng.integers(0, 10_500)))
        until = since + pd.Timedelta(days=int(rng.integers(0, 4_000))) if rng.random() < 0.3 else None
        known = {since + pd.Timedelta(days=int(rng.integers(-300, 5_000))): rng.choice([0, 200_000, 600_000])
                 for _ in range(rng.integers(0, 4))}
        item = one(*known.items(), kind=kind, since=since, until=until, place=rng.choice([None, DISTRICT, AREA]),
                   area=rng.choice([12, 40, 60, 300, 25_000, np.nan]), soil=rng.choice([None, "good", "poor"]),
                   grams=rng.choice([31.1, 5, 0, np.nan]), yearly_loss=rng.choice([0, 0.12, 0.5, 1, np.nan]))
        if kind == "gold":
            days = pd.date_range(rng.choice(["2013-01-02", "2026-12-01"]), TODAY, freq="B")
            days = days[rng.random(len(days)) < rng.choice([0, 0.5, 1])]
            a = appraise_gold(*item, pd.Series(rng.uniform(100, 600, len(days)), days), TODAY)
        elif kind == "car":
            months = pd.date_range("2014-12-31", rng.choice(["2020-01-31", "2026-11-30"]), freq="ME")
            months = months[:rng.choice([0, 1, 999])]
            prices = pd.Series(rng.uniform(80, 120, len(months)), months)
            a = appraise(*item, car_market(*item, prices, TODAY), TODAY)
        else:
            a = appraise(*item, random_market(rng, kind), TODAY)
        if a.steps.empty:
            assert a.problem
            continue
        valued += 1
        amounts = a.steps.set_index("date")["amount"]
        assert amounts.index.is_monotonic_increasing and amounts.index.is_unique and amounts.index[-1] <= D(TODAY)
        assert amounts.index[0] == (since if kind == "gold" else since.to_period("M").start_time)
        assert np.isfinite(amounts).all() and (amounts > 0).all()
        for day, amount in known.items():
            counts = day == until or (kind != "gold" and since <= day <= (until or D(TODAY)))
            if amount and counts and day <= D(TODAY):
                assert amounts[day] == amount
        assert a.error is None or a.low <= a.amount <= a.high
        assert (a.source and a.prices_to is not None) or a.problem
    assert valued >= 15


def random_market(rng, kind) -> Market:
    """A county with few sales, gaps, unknown sizes, and published series that stop early or are missing."""
    def sold(a_month):
        sales = synthetic(rng, a_month=a_month, first=rng.choice(["2018-01", "2026-08"]), resold=0.2)
        sales = sales[(sales["date"] < "2021-03-01") | (sales["date"] > rng.choice(["2021-02-28", "2023-01-10"]))]
        sales.loc[rng.random(len(sales)) < 0.05, "area"] = np.nan
        return sales

    gus = quarters("2010-03-31", *rng.uniform(4_000, 9_000, 66))
    gus = [row for row in gus if rng.random() < 0.7][:rng.choice([0, 20, 66])]
    europe = quarters("2010-03-31", *np.linspace(100, 200, 66))[:rng.choice([0, 66])]
    flats = county(sold(rng.choice([0, 0.05, 1, 6, 40, 90])).itertuples(index=False), gus, europe)
    if kind == "flat":
        return prepare(flats, TODAY)
    sales = sold(rng.choice([0, 0.05, 1, 6]))
    if kind == "farmland":
        years = pd.date_range("1999-12-31", periods=20, freq="YE").repeat(2)
        prices = pd.DataFrame({"soil": rng.choice(["all", "good", "poor"], 40), "date": years,
                               "value": rng.uniform(5_000, 90_000, 40)}).drop_duplicates(["soil", "date"])
        return prepare(county(sales.assign(area=sales["area"] * 1_000).itertuples(index=False)), TODAY, kind,
                       farmland_index(prices[:rng.choice([0, 3, 40])], rng.choice([None, "good", "medium"])))
    if kind == "house":
        sales["area"] = np.nan
    market = prepare(flats, TODAY)
    return prepare(county(sales.itertuples(index=False)), TODAY, kind, market.index, market.last)


# ------------------------------------------------------------------------------------ other kinds


def other(kind, sales, *known, flats=RISING, **item) -> Appraisal:
    """An item of another kind of property in a county with these flats."""
    market = prepare(flats, TODAY)
    return appraise(*one(*known, kind=kind, **item), prepare(county(sales), TODAY, kind, market.index, market.last),
                    TODAY)


def whole(day, price, n, area=np.nan) -> list[tuple]:
    """`n` sales at one price for the whole."""
    return [(D(day), price, area, AREA, 0)] * n


def test_a_garage_costs_the_median_of_whole_garages_and_moves_with_flats():
    # Flats 1100 in August and 1300 in October: 22 000 then is 26 000 now. The middle of 8 x 26 000 and 8 x 30 000.
    # The size does not matter: 900 m2 is the whole hall
    sales = whole("2026-08-10", 22_000, 8) + whole("2026-10-10", 30_000, 4, area=18.0) + whole(
        "2026-10-10", 30_000, 4, area=900.0)
    a = other("garage", sales, since="2026-08-20", area=np.nan)
    assert (a.basis, a.source, a.compared, a.prices_to) == ("median", "rcn", 16, D("2026-10-31"))
    assert a.unit_price == pytest.approx(28_000) and a.amount == pytest.approx(28_000)
    assert steps(a)["2026-08-01"] == pytest.approx(28_000 * 11 / 13, abs=0.01)
    # Without itself each one sees 7 of its own price and 8 of the other: off by 4/30 or by 4/26
    assert a.checked == 16 and a.error == pytest.approx((4 / 30 + 4 / 26) / 2) and a.confidence == "medium"
    a = other("garage", sales, ("2026-08-20", 33_000), since="2026-08-20")
    assert (a.basis, a.amount, a.unit_price) == ("known", 39_000, None)


def test_garages_sold_twice_are_the_same_ones_whatever_their_size():
    flats = county(block("2020-01", *[1000] * 82))
    pairs = twice("2025-01-10", "2026-01-10", 40_000, 50_000, 30, 1, area=(18.0, 900.0))
    known = ("2025-06-01", 45_000)
    a = other("garage", pairs, known, flats=flats, since="2025-06-01")
    assert (a.checked, a.error) == (30, pytest.approx(0.25))
    assert other("premises", pairs, known, flats=flats, since="2025-06-01").checked == 0  # there the size counts


def test_too_few_garages():
    a = other("garage", whole("2026-10-10", 30_000, 14), since="2026-08-20")
    assert a.steps.empty and a.problem == f"{KINDS['garage'].no_level} {ASK}" and "garaży" in a.problem
    assert a.prices_to == D("2026-10-31")  # there are prices, only not enough
    a = other("garage", [], since="2026-08-20")  # never asked for, though the flats of the county are there
    assert a.problem == KINDS["garage"].no_prices and a.prices_to is None


def test_a_month_without_garages_is_complete_when_the_one_of_flats_is():
    # The last garage was sold in 2025-11; the flats say that the register is complete up to 2026-10
    sales = whole("2025-10-10", 90_000, 20) + whole("2025-11-10", 30_000, 15)
    a = other("garage", sales, since="2026-08-20")
    assert (a.amount, a.compared, a.prices_to) == (pytest.approx(39_000), 15, D("2026-10-31"))  # x 1300 / 1000


def test_premises_are_compared_within_half_of_the_size():
    def sold(area, unit, n):
        return whole("2026-10-10", unit * area, n, area=area)

    sales = sold(50, 8_000, 8) + sold(150, 6_000, 7) + sold(49.9, 1, 30) + sold(150.1, 1, 30) + sold(np.nan, 1, 30)
    a = other("premises", sales, since="2026-10-01", area=100.0)
    assert (a.compared, a.unit_price, a.amount, a.place) == (15, 8_000, 800_000, None)
    assert other("premises", sales, area=np.nan).problem == appraisal.NO_AREA
    few = other("premises", sold(50, 8_000, 14), area=100.0)
    assert few.steps.empty and "lokali" in few.problem and ASK in few.problem


@pytest.mark.parametrize("kind", ["house", "plot"])
def test_houses_and_plots_start_from_a_known_value(kind):
    sales = whole("2026-10-10", 700_000, 50, area=800.0)  # however many were sold
    a = other(kind, sales, since="2026-08-20")
    assert a.steps.empty and a.problem == f"{KINDS[kind].no_level} {ASK}" and a.prices_to == D("2026-10-31")
    a = other(kind, sales, ("2026-08-20", 440_000), since="2026-08-20", area=np.nan)
    assert steps(a) == {"2026-08-01": 440_000, "2026-08-20": 440_000, "2026-09-01": 480_000, "2026-10-01": 520_000}
    assert (a.basis, a.source, a.error, a.checked, a.confidence, a.problem) == ("known", "rcn", None, 0, "low", None)
    # Older than all prices and no median to lead to
    a = other(kind, sales, ("2003-07-01", 100_000), since="2003-07-01")
    assert (a.amount, a.confidence) == (130_000, "low") and "nie są doliczone" in a.problem


def test_the_error_of_a_house_is_measured_on_houses_sold_twice():
    flats = county(block("2020-01", *[1000] * 82))
    pairs = twice("2025-01-10", "2026-01-10", 400_000, 480_000, 30, 1, area=(np.nan, np.nan))
    a = other("house", pairs, ("2025-06-01", 500_000), flats=flats, since="2025-06-01")
    assert (a.checked, a.error, a.confidence) == (30, pytest.approx(0.2), "medium")
    assert other("house", pairs[2:], ("2025-06-01", 500_000), flats=flats).error is None  # 29: never a guess


def land(*values, soil="all") -> pd.DataFrame:
    """Prices of arable land at the end of 2023, 2024, …"""
    return pd.DataFrame({"soil": soil, "date": pd.date_range("2023-12-31", periods=len(values), freq="YE"),
                         "value": np.array(values, dtype=float)})


def field(sales, *known, prices=None, soil=None, **item) -> Appraisal:
    index = farmland_index(land(50_000, 50_000, 60_000) if prices is None else prices, soil)
    return appraise(*one(*known, kind="farmland", soil=soil, **item), prepare(county(sales), TODAY, "farmland", index),
                    TODAY)


def fields(day, hectare, n, hectares=2.0) -> list[tuple]:
    return whole(day, hectare * hectares, n, area=hectares * 10_000)


def test_farmland_costs_the_median_of_a_hectare():
    # 40 000 zl per ha at the end of 2024 is 48 000 at the end of 2025, and after that prices stand still
    sales = fields("2024-12-10", 40_000, 10) + fields("2026-10-10", 60_000, 10, hectares=7.5)
    small, old = fields("2026-10-10", 900_000, 50, hectares=0.99), fields("2023-10-10", 900_000, 50)
    a = field(sales + small + old, since="2024-12-01", area=30_000.0)
    assert (a.compared, a.unit_price, a.amount) == (20, 54_000, 162_000)  # 3 ha
    assert (a.basis, a.source, a.prices_to) == ("median", "rcn", D("2026-10-31"))
    assert steps(a)["2024-12-01"] == 135_000 and steps(a)["2025-06-01"] == 148_500  # half way to the end of 2025
    assert a.error == pytest.approx(0.225) and a.confidence == "medium"  # off by 12/60 or by 12/48
    few = field(fields("2026-10-10", 60_000, 14), area=30_000.0)
    assert few.steps.empty and few.problem == f"{KINDS['farmland'].no_level} {ASK}"
    assert field(sales, area=np.nan).problem == appraisal.NO_AREA


@pytest.mark.parametrize(("off", "used"), [(0.34, True), (0.36, False)])
def test_a_median_of_farmland_that_is_too_often_wrong_is_not_used(off, used):
    # The median is 100 000 for each of them: 20 are right, and the median of 41 misses is the first of the others
    sales = (fields("2026-10-10", 100_000, 20) + fields("2026-10-10", 100_000 * (1 + off), 10)
             + fields("2026-10-10", 100_000 * (1 - off), 11))
    a = field(sales, area=10_000.0)
    if used:
        assert (a.amount, a.error, a.confidence) == (100_000, pytest.approx(off), "low")
    else:
        assert a.steps.empty and a.problem == f"{KINDS['farmland'].too_wrong} {ASK}"
        assert a.prices_to == D("2025-12-31")
        known = field(sales, ("2025-12-05", 90_000), area=10_000.0)
        assert (known.basis, known.amount) == ("known", 90_000)
        # A value older than the prices has nothing to lead to either
        old = field(sales, ("2003-07-01", 5_000), area=10_000.0, since="2003-07-01")
        assert (old.basis, old.error, old.checked) == ("known", None, 0) and "nie są doliczone" in old.problem


def test_a_known_value_of_farmland_moves_with_the_soil_of_the_voivodeship():
    prices = pd.concat([land(50_000, 50_000, 60_000), land(80_000, 100_000, soil="good")])  # no good soil in 2025
    known, since = ("2023-12-05", 200_000), "2023-12-05"
    a = field([], known, prices=prices, soil="good", since=since)
    assert steps(a)["2024-12-01"] == 250_000 and a.amount == 300_000  # x 100/80, then x 60/50 of all land
    assert (a.basis, a.source, a.prices_to) == ("known", "gus", D("2025-12-31"))
    assert field([], known, prices=prices, soil="poor", since=since).amount == 240_000  # no such series: all land
    # Nothing downloaded
    assert field([], known, prices=land(), since=since).problem == KINDS["farmland"].no_prices
    assert field([], since=since).problem == KINDS["farmland"].no_prices


def car(*known, prices, today, **item) -> Appraisal:
    found = one(*known, kind="car", area=np.nan, **item)
    return appraise(*found, car_market(*found, prices, today), today)


def test_a_car_loses_value_with_age_on_top_of_the_prices_of_used_cars():
    prices = pd.Series(np.linspace(100, 90, 13), pd.date_range("2025-06-30", periods=13, freq="ME"))
    bought = ("2025-06-20", 80_000)
    a = car(bought, prices=prices, today=date(2026, 6, 15), since="2025-06-20")
    # A year older and prices 10 % lower: 80 000 x 0.9 x 0.88
    assert a.amount == pytest.approx(63_360) and steps(a)["2025-06-20"] == 80_000 and len(a.steps) == 14
    assert steps(a)["2025-12-01"] == pytest.approx(80_000 * 0.95 * 0.88**0.5, abs=0.01)
    assert (a.basis, a.source, a.prices_to) == ("known", "eurostat", D("2026-06-30"))
    assert (a.error, a.checked, a.confidence, a.problem) == (None, 0, "low", None)
    # Another yearly loss; the prices end in June, but the car goes on getting older
    a = car(bought, prices=prices, today=date(2026, 12, 15), since="2025-06-20", yearly_loss=0.2)
    assert a.amount == pytest.approx(80_000 * 0.9 * 0.8**1.5) and a.prices_to == D("2026-06-30")
    # Known only now: it was worth more before
    a = car(("2026-06-10", 63_360), prices=prices, today=date(2026, 6, 15), since="2025-06-20")
    assert steps(a)["2025-06-01"] == 80_000 and a.amount == 63_360


def test_a_car_older_than_the_prices_gets_older_without_them():
    prices = pd.Series([100.0, 50.0], pd.DatetimeIndex(["2014-12-31", "2015-12-31"]))
    a = car(("2010-12-05", 100_000), prices=prices, today=date(2015, 12, 15), since="2010-12-05")
    assert steps(a)["2012-12-01"] == pytest.approx(100_000 * 0.88**2, abs=0.01)
    assert steps(a)["2014-12-01"] == pytest.approx(100_000 * 0.88**4, abs=0.01)  # no straight line, no jump
    assert a.amount == pytest.approx(100_000 * 0.88**5 / 2) and a.confidence == "low"
    assert a.problem == ("Ceny używanych aut mamy dopiero od 12.2014. Zmiany cen przed tym miesiącem nie są doliczone, "
                         "liczy się wtedy tylko wiek auta.")


def test_a_car_without_a_value_or_without_prices():
    prices = pd.Series([100.0], pd.DatetimeIndex(["2026-05-31"]))
    a = car(prices=prices, today=date(2026, 6, 15))
    assert a.steps.empty and a.problem == f"{KINDS['car'].no_level} {ASK}" and a.prices_to == D("2026-05-31")
    a = car(("2022-06-01", 100_000), prices=prices[:0], today=date(2026, 6, 15))
    assert a.steps.empty and a.problem == KINDS["car"].no_prices and a.prices_to is None


GOLD = pd.Series([400.0, 410.0, 420.0], pd.DatetimeIndex(["2026-12-17", "2026-12-18", "2026-12-21"]))  # Thu, Fri, Mon


def gold(*known, prices=GOLD, grams=31.1, **item) -> Appraisal:
    return appraise_gold(*one(*known, kind="gold", grams=grams, **item), prices, TODAY)


def test_gold_is_worth_its_grams_at_the_price_of_the_day():
    a = gold(("2026-12-20", 1), since="2026-12-19")  # a value typed in does not count
    assert steps(a) == {"2026-12-19": 12_751, "2026-12-21": 13_062}  # Saturday: the price of Friday
    assert (a.basis, a.source, a.prices_to, a.unit_price) == ("market", "nbp", D("2026-12-21"), 420)
    assert (a.confidence, a.error, a.low, a.known, a.problem) == ("high", None, None, None, None)
    early = gold(since="2010-05-05")
    assert steps(early) == {"2010-05-05": 12_440, "2026-12-17": 12_440, "2026-12-18": 12_751, "2026-12-21": 13_062}
    assert early.problem == "Ceny złota mamy dopiero od 12.2026, więc wcześniej wartość stoi w miejscu."
    assert steps(gold(since="2026-12-23")) == {"2026-12-23": 13_062}  # no price of today yet: the last one


def test_gold_that_was_sold_and_gold_that_cannot_be_valued():
    a = gold(("2026-12-21", 12_000), since="2026-12-17", until="2026-12-21")
    assert steps(a) == {"2026-12-17": 12_440, "2026-12-18": 12_751, "2026-12-21": 12_000}  # what it was sold for
    assert list(steps(gold(since="2026-12-17", until="2026-12-21"))) == ["2026-12-17", "2026-12-18"]
    assert gold(prices=GOLD[:0]).problem == KINDS["gold"].no_prices and gold(prices=GOLD[:0]).prices_to is None
    for grams in (0, np.nan):
        a = gold(grams=grams)
        assert a.steps.empty and a.problem == appraisal.NO_GRAMS and a.prices_to == D("2026-12-21")


# ------------------------------------------------------------------------------ a synthetic county


def synthetic(rng, a_month, first="2018-01", spread=0.2, yearly=0.08, resold=0.0) -> pd.DataFrame:
    """Flats at 6 000 zl per m2 in 2018, dearer by `yearly`, each off by a log-normal `spread`; the last months not
    all there yet. `resold`: the part of the flats that share an id with another one of the same size."""
    months = np.arange(np.datetime64(first, "M"), np.datetime64("2027-01", "M"))
    expected = np.full(len(months), float(a_month))
    expected[-3:] *= [0.7, 0.2, 0.02]
    each = np.repeat(np.arange(len(months)), rng.poisson(expected))
    day = months[each].astype("datetime64[D]") + rng.integers(0, 28, len(each)).astype("timedelta64[D]")
    years = (day - np.datetime64("2018-01-01")) / np.timedelta64(1, "D") / 365.25
    area = rng.uniform(25, 90, len(each)).round(1)
    flat_id = rng.integers(1, 2**62, len(each))
    pairs = rng.permutation(len(each))[:int(len(each) * resold) // 2 * 2].reshape(-1, 2)
    flat_id[pairs[:, 1]], area[pairs[:, 1]] = flat_id[pairs[:, 0]], area[pairs[:, 0]]
    price = area * 6_000 * (1 + yearly) ** years * np.exp(rng.normal(0, spread, len(each)))
    place = rng.choice([AREA, "126104_9.0031", "126102_9.0001"], len(each))
    return pd.DataFrame({"date": day.astype("datetime64[ns]"), "price": price, "area": area, "place": place,
                         "object": flat_id}, columns=SALES_COLUMNS)


def test_a_synthetic_county_gives_back_its_trend_and_its_spread():
    sales = synthetic(np.random.default_rng(1), a_month=500, resold=0.1)
    data = county(sales.itertuples(index=False))
    market = prepare(data, TODAY)
    assert market.last == month("2026-10")
    for place in (None, DISTRICT, AREA):
        a = value(data, since="2019-01-01", place=place, area=50.0)
        # The median of a window lies in its middle: a month before the last one, 8.75 years after 2018-01-01
        assert a.unit_price == pytest.approx(6_000 * 1.08**8.75, rel=0.04) and a.place == place
        yearly = (a.steps["amount"].iloc[-1] / a.steps["amount"].iloc[0]) ** (12 / (len(a.steps) - 1)) - 1
        assert yearly == pytest.approx(0.08, abs=0.005)
        # Half of a normal spread of 0.2 is within 0.135, four in five within 0.256
        assert a.checked == 400 and a.error == pytest.approx(0.135, abs=0.025)
        assert a.error_wide == pytest.approx(0.26, abs=0.04) and a.confidence == "medium"
    a = value(data, ("2021-05-10", 400_000), since="2021-05-10")
    assert a.amount == pytest.approx(400_000 * 1.08**5.42, rel=0.03)
    # Both prices of a pair are off: the spread of their ratio is 0.2 x √2
    assert a.checked > 300 and a.error == pytest.approx(0.19, abs=0.03)


@pytest.mark.parametrize(("a_month", "noise"), [(6, 0.025), (30, 0.02), (70, 0.02), (400, 0.01)])
def test_the_index_does_not_jump_from_month_to_month(a_month, noise):
    """With the usual spread of city flats, about 0.28; prices rise by about 0.6 % a month."""
    data = county(synthetic(np.random.default_rng(3), a_month, spread=0.28).itertuples(index=False))
    index = prepare(data, TODAY).index
    assert len(index.values) > 90 and np.diff(np.log(index.values)).std() < noise


# -------------------------------------------------------------------------------- the net worth


def test_the_steps_take_the_place_of_the_amounts_and_only_there():
    inputs = wealth([flat(since="2026-08-20", share=0.5), flat("other", since="2026-08-20")],
                    [("flat", "2026-08-20", 440_000), ("other", "2026-08-20", 100_000)])
    market = prepare(RISING, TODAY)
    amounts = inputs.amounts
    valued = appraise(next(inputs.items.itertuples(index=False)), amounts[amounts["item_id"] == "flat"], market, TODAY)
    unknown = value(county(), ("2026-08-20", 100_000))
    nw = value_net_worth(with_appraisals(inputs, {"flat": valued, "other": unknown}), NOTHING.total, TODAY)
    daily = nw.daily.set_index(["item_id", "date"])["value_pln"]
    assert daily["flat", D("2026-08-20")] == 220_000 and daily["flat", D(TODAY)] == 260_000
    assert daily["flat"].index[0] == D("2026-08-20") and not nw.daily["carried"].any()
    assert set(daily["other"]) == {100_000}  # not valued: the known value stays
    assert inputs.amounts["amount"].tolist() == [440_000, 100_000]  # the inputs are not changed
    assert with_appraisals(inputs, {}) is inputs and with_appraisals(inputs, {"other": unknown}) is inputs


def test_the_four_parts_still_add_up():
    inputs = wealth([flat(since="2026-07-10", until="2026-10-01"), flat("median", since="2026-08-20", share=0.5)],
                    [("flat", "2026-07-10", 400_000), ("flat", "2026-10-01", 500_000)])
    market = prepare(RISING, TODAY)
    appraisals = {item.id: appraise(item, inputs.amounts[inputs.amounts["item_id"] == item.id], market, TODAY)
                  for item in inputs.items.itertuples(index=False)}
    v = portfolio("2026-12-23", bank=[("bank-pln", "2026-07-01", 450_000), ("bank-pln", "2026-07-10", 50_000),
                                      ("bank-pln", "2026-10-01", 550_000)])
    nw = value_net_worth(with_appraisals(inputs, appraisals), v.total, TODAY)
    for start, end in (("2026-07-01", "2026-12-23"), ("2026-08-10", "2026-09-10"), ("2026-07-10", "2026-10-01")):
        c = explain_change(nw, D(start), D(end))
        assert c.valuations + c.traded + c.repaid + c.borrowed == pytest.approx(c.total, abs=0.001)
    # The first flat from 400 000 to the 500 000 it was sold for; half of the second from August to October
    whole = explain_change(nw, D("2026-07-01"), D("2026-12-23"))
    second = appraisals["median"].amount / 2
    assert whole.valuations == pytest.approx(100_000 + second * (1 - 11 / 13), abs=0.01)
    assert whole.traded == pytest.approx(400_000 - 500_000 + second * 11 / 13, abs=0.01)


# ------------------------------------------------------------------------ a flat from a developer (D-174)


def test_a_flat_from_a_developer_moves_from_the_first_day_with_the_works_in_its_price():
    """Prices of 1100, 1200 and 1300 in August, September and October; 440 000 for the flat and 60 000 of works, which
    ended on 15 September. Moved apart, the price would lose its 40 000 of growth on that day."""
    rows = [("flat", "2026-08-20", 440_000, "stan deweloperski"), ("flat", "2026-09-15", 500_000, "z wykończeniem")]
    amounts = pd.DataFrame(rows, columns=["item_id", "date", "amount", "note"]).astype({"date": "datetime64[ns]"})
    inputs = bought_finished(wealth([flat(since="2026-08-20")], [row[:3] for row in rows]), finishing_costs(amounts))
    a = appraise(next(inputs.items.itertuples(index=False)), inputs.amounts, prepare(RISING, TODAY), TODAY)
    assert steps(a) == {"2026-08-01": 500_000, "2026-08-20": 500_000, "2026-09-01": 545_454.55,
                        "2026-10-01": 590_909.09}
    assert (a.basis, a.known, a.known_on) == ("known", 500_000, D("2026-08-20"))
    nw = value_net_worth(with_appraisals(inputs, {"flat": a}), NOTHING.total, TODAY)
    assert gains(nw).iloc[-1] == pytest.approx(90_909.09)
    change = explain_change(nw, D("2026-08-01"), D(f"{TODAY}"))
    assert (change.traded, change.finishing) == (pytest.approx(440_000), 60_000)


# ------------------------------------------------------------------------ what belongs to a flat (D-170)


def with_places(sales, *known, **item) -> tuple[WealthInputs, Appraisal]:
    """A flat in a county with these places in garage halls, and its appraisal."""
    inputs = wealth([flat(since="2026-08-20", **item)], [("flat", *pair) for pair in known])
    row, market = next(inputs.items.itertuples(index=False)), prepare(RISING, TODAY)
    halls = prepare(county(sales), TODAY, "parking", market.index, market.last)
    return inputs, replace(appraise(row, inputs.amounts, market, TODAY), parking=appraise_parking(row, halls, TODAY))


def test_parking_places_cost_the_median_of_places_in_halls_and_move_with_flats():
    inputs, a = with_places(whole("2026-10-10", 39_000, 15), ("2026-08-20", 440_000), parking_places=2, storage=10_000)
    assert (a.parking.basis, a.parking.compared, a.parking.unit_price) == ("median", 15, pytest.approx(39_000))
    assert steps(a.parking) == {"2026-08-01": 66_000, "2026-09-01": 72_000, "2026-10-01": 78_000}
    assert a.amount == 520_000 and a.known == 440_000  # the flat alone, whatever belongs to it
    total = with_appraisals(inputs, {"flat": a}).amounts.set_index("date")["amount"]
    assert {f"{day:%m-%d}": round(amount, 2) for day, amount in total.items()} == {
        "08-01": 516_000, "08-20": 516_000, "09-01": 562_000, "10-01": 608_000}
    assert inputs.amounts["amount"].tolist() == [440_000]  # the inputs are not changed


def test_places_near_the_flat_come_first():
    sales = whole("2026-10-10", 60_000, 15) + [(D("2026-10-10"), 30_000, np.nan, "126104_9.0031", 0)] * 15
    _, near = with_places(sales, parking_places=1, place=AREA)
    _, anywhere = with_places(sales, parking_places=1)
    assert (near.parking.place, near.parking.amount) == (AREA, pytest.approx(60_000))
    assert (anywhere.parking.place, anywhere.parking.amount) == (None, pytest.approx(45_000))


def test_too_few_places_leave_the_flat_and_the_typed_amounts():
    inputs, a = with_places(whole("2026-10-10", 39_000, 14), ("2026-08-20", 440_000), parking_places=1, storage=10_000)
    assert a.parking.steps.empty and "halach garażowych" in a.parking.problem and ASK not in a.parking.problem
    assert with_appraisals(inputs, {"flat": a}).amounts["amount"].iloc[-1] == 530_000
    assert whole_range(replace(a, error=0.1), 10_000) == (pytest.approx(478_000), pytest.approx(582_000))


def test_the_range_of_a_flat_with_its_parking_place_and_storage_room():
    _, a = with_places(whole("2026-10-10", 40_000, 15), ("2026-08-20", 440_000), parking_places=1)
    a = replace(a, error=0.1, parking=replace(a.parking, error=0.25))
    assert whole_range(a, 10_000) == (pytest.approx(468_000 + 40_000), pytest.approx(572_000 + 60_000))
    unmeasured = replace(a, parking=replace(a.parking, error=None))
    assert whole_range(unmeasured) == (pytest.approx(468_000 + 40_000), pytest.approx(572_000 + 40_000))
    assert whole_range(replace(a, error=None), 10_000) is None


def test_typed_extras_are_added_to_every_amount_of_a_flat_by_hand():
    inputs = wealth([flat(method="manual", since="2026-01-01", until="2026-10-01", share=0.5, parking=30_000,
                          storage=10_000), flat("gone", method="manual", since="2026-01-01", until="2026-10-01",
                                                storage=5_000), flat("empty", method="manual", storage=5_000),
                     flat("other", method="manual")],
                    [("flat", "2026-02-01", 400_000), ("flat", "2026-06-01", 450_000), ("flat", "2026-10-01", 500_000),
                     ("gone", "2026-02-01", 100_000), ("gone", "2026-10-01", 0), ("other", "2026-02-01", 7_000)])
    nw = value_net_worth(with_appraisals(inputs, {}), NOTHING.total, TODAY)
    daily = nw.daily.set_index(["item_id", "date"])["value_pln"]
    assert daily["flat", D("2026-01-01")] == daily["flat", D("2026-05-31")] == 220_000
    assert daily["flat", D("2026-06-01")] == 245_000
    assert daily["flat", D("2026-09-30")] == 270_000 and daily["flat"].index[-1] == D("2026-09-30")
    assert nw.daily.set_index(["item_id", "date"])["carried"]["flat"].sum() == 31  # still before the first amount
    assert set(daily["gone"]) == {105_000}  # 0 on the day of the sale is no price, with extras neither
    assert set(daily["other"]) == {7_000}
    assert "empty" not in daily.index and len(nw.warnings) == 1  # a storage room alone does not make a flat


# ----------------------------------------------------------------------------------------- loader


def test_the_loader_and_its_version(tmp_path):
    db = tmp_path / "finance.db"
    with closing(sqlite3.connect(db)) as conn:
        migrate(conn)
        empty = load_county(db, COUNTY, "flat")
        assert empty.sales.empty and empty.medians.empty and empty.country.empty
        before = appraisal_version(db)
        rows = [(COUNTY, "flat", f"{day:%Y-%m-%d}", price, area, place, flat_id)
                for day, price, area, place, flat_id in RISING.sales.itertuples(index=False)]
        conn.executemany("INSERT INTO property_sales VALUES (?, ?, ?, ?, ?, ?, ?)", [
            *rows, ("1465", "flat", "2026-10-15", 9.0, 50.0, "", 0),
            (COUNTY, "garage", "2026-10-15", 9.0, None, "", 0)])
        conn.executemany("INSERT INTO price_series VALUES (?, ?, ?)", [
            (f"gus:flat:{COUNTY}:all", "2026-06-30", 950), (f"gus:flat:{COUNTY}:40-60", "2026-06-30", 960),
            ("gus:flat:1465:all", "2026-06-30", 9), ("eurostat:dwellings", "2026-06-30", 100)])
        conn.executemany(
            "INSERT INTO wealth_items (id, side, name, kind, currency, share, since, method, county, area) "
            "VALUES (?, 'asset', 'Mieszkanie', 'flat', 'PLN', 1, '2026-08-20', ?, ?, 50)",
            [("auto", "auto", COUNTY), ("far", "auto", "0201"), ("own", "manual", None)])
        conn.commit()
        loaded = load_county(db, COUNTY, "flat")
        assert len(loaded.sales) == 420 and list(loaded.sales.columns) == SALES_COLUMNS
        assert loaded.medians["bracket"].tolist() == ["40-60", "all"] and loaded.country.tolist() == [100]
        assert load_county(db, COUNTY, "garage").sales["area"].isna().all()
        found = appraise_all(db, load_wealth(db), TODAY)
        assert list(found) == ["auto", "far"]
        assert found["auto"].unit_price == pytest.approx(1354.1667, abs=0.001) and found["far"].steps.empty
        filled = appraisal_version(db)
        conn.execute("INSERT INTO fetch_log VALUES ('rcn', '1261:flat', '2018-01-01', '2026-12-23', "
                     "'2026-12-23T10:00:00+00:00', NULL)")
        conn.commit()
        fetched = appraisal_version(db)
        conn.execute("INSERT INTO prices VALUES ('XAU.NBP', '2026-12-23', 420, 'PLN')")  # leaves no trace in fetch_log
        conn.commit()
        assert len({before, filled, fetched, appraisal_version(db)}) == 4 and hash(filled)
        assert load_county(db, COUNTY, "flat").fetched and not load_county(db, COUNTY, "garage").fetched


def test_every_kind_from_the_database(tmp_path):
    db = tmp_path / "finance.db"
    items = [
        {"id": "flat", "kind": "flat", "area": 50}, {"id": "garage", "kind": "garage"},
        {"id": "parked", "kind": "flat", "area": 50, "parking_places": 2, "storage": 5_000},
        {"id": "premises", "kind": "premises", "area": 120}, {"id": "house", "kind": "house"},
        {"id": "plot", "kind": "plot", "area": 800}, {"id": "empty", "kind": "plot"},
        {"id": "field", "kind": "farmland", "area": 20_000},
        {"id": "poor", "kind": "farmland", "area": 20_000, "soil": "poor", "since": "2024-12-10"},
        {"id": "gold", "kind": "gold", "grams": 10},
        {"id": "car", "kind": "car", "make": "Marka", "model": "Model", "year": 2020, "yearly_loss": 0.12,
         "since": "2025-12-10"},
        {"id": "pension", "kind": "pension"}, {"id": "own", "kind": "house", "method": "manual"}]
    with closing(sqlite3.connect(db)) as conn:
        migrate(conn)
        sales = {"flat": RISING.sales, "garage": county(whole("2026-10-10", 30_000, 15)).sales,
                 "parking": county(whole("2026-10-10", 20_000, 15)).sales,
                 "premises": county(whole("2026-10-10", 800_000, 15, area=100.0)).sales,
                 "farmland": county(fields("2026-10-10", 60_000, 15)).sales}
        for kind, rows in sales.items():
            conn.executemany("INSERT INTO property_sales VALUES (?, ?, ?, ?, ?, ?, ?)", [
                (COUNTY, kind, f"{day:%Y-%m-%d}", price, None if np.isnan(area) else area, place, flat_id)
                for day, price, area, place, flat_id in rows.itertuples(index=False)])
        conn.executemany("INSERT INTO price_series VALUES (?, ?, ?)", [
            ("gus:farmland:12:all", "2024-12-31", 50_000), ("gus:farmland:12:all", "2025-12-31", 60_000),
            ("gus:farmland:12:poor", "2024-12-31", 20_000), ("gus:farmland:12:poor", "2025-12-31", 30_000),
            ("gus:farmland:14:all", "2025-12-31", 1), ("eurostat:used_cars", "2025-12-31", 100),
            ("eurostat:used_cars", "2026-12-31", 90)])
        conn.executemany("INSERT INTO prices VALUES ('XAU.NBP', ?, ?, 'PLN')",
                         [("2026-12-21", 420), ("2026-12-22", 430)])
        for item in items:
            row = {"side": "asset", "name": "Rzecz", "currency": "PLN", "share": 1, "since": "2026-08-20",
                   "method": "auto", "county": COUNTY} | item
            conn.execute(f"INSERT INTO wealth_items ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                         list(row.values()))
        conn.executemany("INSERT INTO wealth_amounts (item_id, date, amount, row_no) VALUES (?, ?, ?, 1)", [
            ("house", "2026-08-20", 440_000), ("plot", "2026-08-20", 110_000), ("poor", "2024-12-10", 100_000),
            ("car", "2025-12-10", 80_000)])
        conn.commit()
    inputs = load_wealth(db)
    found = appraise_all(db, inputs, TODAY)
    assert {item_id: a.amount and round(a.amount) for item_id, a in found.items()} == {
        "flat": 67_708, "garage": 30_000, "parked": 67_708, "premises": 960_000, "house": 520_000, "plot": 130_000,
        "empty": None, "field": 120_000, "poor": 150_000, "gold": 4_300, "car": 63_360, "pension": None}
    assert found["pension"].problem == appraisal.NOT_AUTOMATIC
    nw = value_net_worth(with_appraisals(inputs, found), NOTHING.total, TODAY)
    assert found["flat"].parking is None and found["parked"].parking.amount == pytest.approx(40_000)
    assert nw.net.iloc[-1] == pytest.approx(sum(a.amount or 0 for a in found.values()) + 45_000)
    assert len(nw.warnings) == 3  # the plot without a value, the pension and the house by hand


def test_a_database_without_the_tables(tmp_path):
    db = tmp_path / "finance.db"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE fx_rates (currency TEXT, date TEXT, mid REAL)")
    assert load_county(db, COUNTY, "flat").sales.empty and appraisal_version(db) == ()
    assert appraise_all(db, load_wealth(db), TODAY) == {}
    assert value(load_county(db, COUNTY, "flat")).problem == KINDS["flat"].no_prices
