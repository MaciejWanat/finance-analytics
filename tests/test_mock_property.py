"""The demo's synthetic property prices: seeded, plausible, dated in the past, and no download needed afterwards."""

from __future__ import annotations

from contextlib import closing
from datetime import date

import pytest

from finance_analytics.db import connect, migrate
from finance_analytics.market import cache
from finance_analytics.mock.property import DISTRICTS, write_mock_property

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
                          "WHERE area IS NOT NULL AND area >= 40 AND area <= 70")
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
    first, last = _rows(db_path, "SELECT MIN(date), MAX(date) FROM property_sales")[0]
    assert first >= "2018-01-01"
    assert last < TODAY.isoformat()
    assert last.startswith("2026-10")  # two months before today
    per_month = _rows(db_path, "SELECT COUNT(*) FROM property_sales")[0][0] / 106
    assert 150 <= per_month <= 200


def test_four_districts_and_their_areas_are_named(db_path):
    places = {p for (p,) in _rows(db_path, "SELECT DISTINCT place FROM property_sales WHERE place != ''")}
    for district in DISTRICTS:
        assert any(p.startswith(district) for p in places)
    names = _rows(db_path, "SELECT code, name FROM property_places")
    assert len(names) == 14
    assert all(code.startswith(tuple(DISTRICTS)) and name for code, name in names)


def test_about_three_percent_of_flats_are_sold_twice_a_year_apart(db_path):
    total = _rows(db_path, "SELECT COUNT(*) FROM property_sales WHERE object != 0")[0][0]
    repeated = _rows(db_path, "SELECT COUNT(*) FROM (SELECT object FROM property_sales WHERE object != 0 "
                              "GROUP BY object HAVING COUNT(*) > 1)")[0][0]
    assert 0.01 <= repeated / total <= 0.05
    gaps = _rows(db_path, "SELECT MIN(julianday(date)), MAX(julianday(date)) FROM property_sales "
                          "WHERE object != 0 GROUP BY object HAVING COUNT(*) > 1")
    assert gaps and all(high - low >= 365 for low, high in gaps)


def test_smaller_flats_cost_more_per_m2(db_path):
    small = _rows(db_path, "SELECT AVG(price / area) FROM property_sales WHERE area < 35")[0][0]
    large = _rows(db_path, "SELECT AVG(price / area) FROM property_sales WHERE area > 90")[0][0]
    assert small > large


def test_medians_and_index_follow_the_same_trend(db_path):
    brackets = {b for (b,) in _rows(db_path, "SELECT series FROM price_series WHERE series LIKE 'gus:flat:1061:%'")}
    assert brackets == {f"gus:flat:1061:{b}" for b in ("all", "0-40", "40-60", "60-80", "80+")}
    first, last = tuple(_rows(db_path, "SELECT MIN(date), MAX(date) FROM price_series "
                                       "WHERE series = 'gus:flat:1061:all'")[0])
    assert (first, last) == ("2010-03-31", "2025-12-31")
    eurostat = _rows(db_path, "SELECT MIN(date), MAX(date) FROM price_series WHERE series = 'eurostat:dwellings'")
    assert tuple(eurostat[0]) == ("2010-03-31", "2026-06-30")


def test_fetch_log_says_the_demo_needs_no_download(db_path):
    with closing(connect(db_path)) as conn:
        assert cache.coverage(conn, "rcn", "1061:flat") == (date(2018, 1, 1), TODAY)
        assert cache.coverage(conn, "gus_bdl", "1061") is not None
        assert cache.coverage(conn, "eurostat", "dwellings") is not None
        errors = conn.execute("SELECT COUNT(*) FROM fetch_log WHERE last_error IS NOT NULL").fetchone()[0]
    assert errors == 0


def test_same_call_gives_the_same_rows_and_running_twice_does_not_double_them(tmp_path):
    first, second = tmp_path / "a.db", tmp_path / "b.db"
    write_mock_property(first, TODAY)
    write_mock_property(second, TODAY)
    query = "SELECT * FROM property_sales ORDER BY date, price, object"
    assert _rows(first, query) == _rows(second, query)

    count = _rows(first, "SELECT COUNT(*) FROM property_sales")[0][0]
    write_mock_property(first, TODAY)
    assert _rows(first, "SELECT COUNT(*) FROM property_sales")[0][0] == count


def test_the_tables_of_the_migration_are_created_when_missing(tmp_path):
    path = tmp_path / "new.db"
    write_mock_property(path, TODAY)
    with closing(connect(path)) as conn:
        assert migrate(conn) == []  # already up to date: nothing left to apply
