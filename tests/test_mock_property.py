"""The demo's synthetic property prices: seeded, plausible, dated in the past, and no download needed afterwards."""

from __future__ import annotations

from contextlib import closing
from datetime import date

import pytest

from finance_analytics.db import connect, migrate
from finance_analytics.market import cache
from finance_analytics.market.nbp import GOLD_TICKER
from finance_analytics.mock.property import DISTRICTS, FETCH_LOG, write_mock_property

TODAY = date(2026, 12, 23)


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "finance.db"
    write_mock_property(path, TODAY)
    return path


def _rows(db_path, sql, args=()):
    with closing(connect(db_path)) as conn:
        return conn.execute(sql, args).fetchall()


def _per_m2_by_year(db_path):
    rows = _rows(db_path, "SELECT substr(date, 1, 4), price / area FROM property_sales "
                          "WHERE kind = 'flat' AND area IS NOT NULL AND area >= 40 AND area <= 70")
    by_year: dict[str, list[float]] = {}
    for year, per_m2 in rows:
        by_year.setdefault(year, []).append(per_m2)
    return {year: sorted(values)[len(values) // 2] for year, values in by_year.items()}


def test_prices_per_m2_grow_from_about_5000_to_about_8500(db_path):
    medians = _per_m2_by_year(db_path)
    assert 4300 <= medians["2018"] <= 5700
    assert 7300 <= medians["2026"] <= 9700
    years = sorted(medians)
    assert all(medians[a] < medians[b] for a, b in zip(years, years[1:], strict=False))


def test_sales_are_dated_in_the_past_and_cover_the_register(db_path):
    first, last = _rows(db_path, "SELECT MIN(date), MAX(date) FROM property_sales WHERE kind = 'flat'")[0]
    assert first >= "2018-01-01"
    assert last < TODAY.isoformat()
    assert last.startswith("2026-10")  # two months before today
    per_month = _rows(db_path, "SELECT COUNT(*) FROM property_sales WHERE kind = 'flat'")[0][0] / 106
    assert 150 <= per_month <= 200


def test_four_districts_and_their_areas_are_named(db_path):
    places = {p for (p,) in _rows(db_path, "SELECT DISTINCT place FROM property_sales "
                                           "WHERE kind = 'flat' AND place != ''")}
    for district in DISTRICTS:
        assert any(p.startswith(district) for p in places)
    names = _rows(db_path, "SELECT code, name FROM property_places")
    assert len(names) == 14
    assert all(code.startswith(tuple(DISTRICTS)) and name for code, name in names)


def test_about_three_percent_of_flats_are_sold_twice_a_year_apart(db_path):
    total = _rows(db_path, "SELECT COUNT(*) FROM property_sales WHERE kind = 'flat' AND object != 0")[0][0]
    repeated = _rows(db_path, "SELECT COUNT(*) FROM (SELECT object FROM property_sales "
                              "WHERE kind = 'flat' AND object != 0 GROUP BY object HAVING COUNT(*) > 1)")[0][0]
    assert 0.01 <= repeated / total <= 0.05
    gaps = _rows(db_path, "SELECT MIN(julianday(date)), MAX(julianday(date)) FROM property_sales "
                          "WHERE kind = 'flat' AND object != 0 GROUP BY object HAVING COUNT(*) > 1")
    assert gaps and all(high - low >= 365 for low, high in gaps)


def test_smaller_flats_cost_more_per_m2(db_path):
    small = _rows(db_path, "SELECT AVG(price / area) FROM property_sales WHERE kind = 'flat' AND area < 35")[0][0]
    large = _rows(db_path, "SELECT AVG(price / area) FROM property_sales WHERE kind = 'flat' AND area > 90")[0][0]
    assert small > large


def test_medians_and_index_follow_the_same_trend(db_path):
    brackets = {b for (b,) in _rows(db_path, "SELECT series FROM price_series WHERE series LIKE 'gus:flat:1061:%'")}
    assert brackets == {f"gus:flat:1061:{b}" for b in ("all", "0-40", "40-60", "60-80", "80+")}
    first, last = tuple(_rows(db_path, "SELECT MIN(date), MAX(date) FROM price_series "
                                       "WHERE series = 'gus:flat:1061:all'")[0])
    assert (first, last) == ("2010-03-31", "2025-12-31")
    eurostat = _rows(db_path, "SELECT MIN(date), MAX(date) FROM price_series WHERE series = 'eurostat:dwellings'")
    assert tuple(eurostat[0]) == ("2010-03-31", "2026-06-30")


def test_other_kinds_are_sold_in_the_county(db_path):
    for kind in ("garage", "premises", "house", "plot"):
        count = _rows(db_path, "SELECT COUNT(*) FROM property_sales WHERE kind = ?", (kind,))[0][0]
        assert count > 100, kind
    # the register rarely has the area of a house; premises always have theirs
    assert _rows(db_path, "SELECT COUNT(*) FROM property_sales WHERE kind = 'house' AND area IS NOT NULL")[0][0] == 0
    assert _rows(db_path, "SELECT COUNT(*) FROM property_sales WHERE kind = 'premises' AND area IS NULL")[0][0] == 0


def test_other_kinds_are_in_their_ranges(db_path):
    """The register's bounds: garages 1 000-500 000 zł, houses 30 000-20 000 000 zł, plots 200-10 000 m2."""
    garage = _rows(db_path, "SELECT MIN(price), MAX(price) FROM property_sales WHERE kind = 'garage'")[0]
    assert garage[0] >= 1000 and garage[1] <= 500000
    house = _rows(db_path, "SELECT MIN(price), MAX(price) FROM property_sales WHERE kind = 'house'")[0]
    assert house[0] >= 30000 and house[1] <= 20000000
    plot = _rows(db_path, "SELECT MIN(area), MAX(area), MIN(price / area), MAX(price / area) "
                          "FROM property_sales WHERE kind = 'plot'")[0]
    assert plot[0] >= 200 and plot[1] <= 10000
    assert plot[2] >= 1 and plot[3] <= 20000
    premises = _rows(db_path, "SELECT MIN(area), MAX(area), MIN(price / area), MAX(price / area) "
                              "FROM property_sales WHERE kind = 'premises'")[0]
    assert premises[0] >= 5 and premises[1] <= 5000
    assert premises[2] >= 300 and premises[3] <= 100000


def test_houses_and_plots_are_sold_twice_a_year_apart(db_path):
    for kind in ("house", "plot"):
        pairs = _rows(db_path, "SELECT MIN(julianday(date)), MAX(julianday(date)) FROM property_sales "
                               "WHERE kind = ? AND object != 0 GROUP BY object HAVING COUNT(*) > 1", (kind,))
        assert pairs, kind
        assert all(high - low >= 365 for low, high in pairs)


def test_used_cars_index_is_monthly_to_the_last_complete_month(db_path):
    rows = _rows(db_path, "SELECT MIN(date), MAX(date), COUNT(*) FROM price_series WHERE series = 'eurostat:used_cars'")
    first, last, count = tuple(rows[0])
    assert (first, last) == ("1996-01-31", "2026-11-30")
    assert count == (2026 - 1996) * 12 + 11


def test_farmland_series_are_yearly_for_each_soil(db_path):
    for soil in ("all", "good", "medium", "poor"):
        rows = _rows(db_path, "SELECT date, value FROM price_series WHERE series = ? ORDER BY date",
                     (f"gus:farmland:10:{soil}",))
        assert [d for d, _ in rows] == [f"{year}-12-31" for year in range(2010, 2026)]
        assert all(v > 0 for _, v in rows)


def test_gold_price_is_written_once_on_business_days(db_path):
    rows = _rows(db_path, "SELECT date, close FROM prices WHERE ticker = ? ORDER BY date", (GOLD_TICKER,))
    assert rows[0][0] == "2013-01-02"
    assert rows[-1][0] <= TODAY.isoformat()
    assert all(date.fromisoformat(d).weekday() < 5 for d, _ in rows)
    price_2026 = [close for d, close in rows if d.startswith("2026-06")]
    assert 360 <= sum(price_2026) / len(price_2026) <= 510


def test_an_existing_gold_price_is_never_overwritten(tmp_path):
    path = tmp_path / "gold.db"
    write_mock_property(path, TODAY)
    with closing(connect(path)) as conn:
        conn.execute("UPDATE prices SET close = 1.0 WHERE ticker = ? AND date = '2026-06-30'", (GOLD_TICKER,))
        conn.commit()
    write_mock_property(path, TODAY)
    assert _rows(path, "SELECT close FROM prices WHERE ticker = ? AND date = '2026-06-30'", (GOLD_TICKER,))[0][0] == 1.0


def test_fetch_log_says_the_demo_needs_no_download(db_path):
    with closing(connect(db_path)) as conn:
        assert cache.coverage(conn, "rcn", "1061:flat") == (date(2018, 1, 1), TODAY)
        for source, key, _ in FETCH_LOG:
            assert cache.coverage(conn, source, key) is not None, (source, key)
        errors = conn.execute("SELECT COUNT(*) FROM fetch_log WHERE last_error IS NOT NULL").fetchone()[0]
    assert errors == 0


def test_same_call_gives_the_same_rows_and_running_twice_does_not_double_them(tmp_path):
    first, second = tmp_path / "a.db", tmp_path / "b.db"
    write_mock_property(first, TODAY)
    write_mock_property(second, TODAY)
    query = "SELECT * FROM property_sales ORDER BY kind, date, price, object"
    assert _rows(first, query) == _rows(second, query)
    assert _rows(first, "SELECT * FROM price_series ORDER BY series, date") == \
        _rows(second, "SELECT * FROM price_series ORDER BY series, date")

    count = _rows(first, "SELECT COUNT(*) FROM property_sales")[0][0]
    write_mock_property(first, TODAY)
    assert _rows(first, "SELECT COUNT(*) FROM property_sales")[0][0] == count


def test_the_tables_of_the_migration_are_created_when_missing(tmp_path):
    path = tmp_path / "new.db"
    write_mock_property(path, TODAY)
    with closing(connect(path)) as conn:
        assert migrate(conn) == []  # already up to date: nothing left to apply
