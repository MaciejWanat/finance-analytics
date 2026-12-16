"""Settlement days and the last sale of a tax year (D-110)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from finance_analytics.market.settlement import last_sale, sale_possible, settlement_day, tax_year_of


@pytest.mark.parametrize(("symbol", "last"), [
    ("PKN.PL", date(2026, 12, 28)),  # KDPW settles nothing on 31 December: a sale on the 29th settles in January
    ("SAP.DE", date(2026, 12, 29)),
    ("VUAA.UK", date(2026, 12, 29)),
    ("NVDA.US", date(2026, 12, 30)),
    ("ASML.NL", date(2026, 12, 29)),  # an unknown market counts as a euro one
])
def test_the_last_sale_of_2026(symbol, last):
    assert last_sale(symbol, 2026) == last
    assert tax_year_of(symbol, last) == 2026


@pytest.mark.parametrize(("symbol", "day", "settles"), [
    ("PKN.PL", date(2026, 12, 28), date(2026, 12, 30)),
    ("PKN.PL", date(2026, 12, 29), date(2027, 1, 4)),  # 31.12 and 1.01 off, then a weekend
    ("PKN.PL", date(2025, 12, 29), date(2026, 1, 2)),
    ("SAP.DE", date(2026, 12, 30), date(2027, 1, 4)),
    ("VUAA.UK", date(2026, 12, 24), date(2026, 12, 30)),  # 25.12 and the moved Boxing Day (28.12) off
    ("NVDA.US", date(2026, 12, 30), date(2026, 12, 31)),
    ("NVDA.US", date(2026, 12, 31), date(2027, 1, 4)),
    ("NVDA.US", date(2026, 7, 2), date(2026, 7, 6)),  # Independence Day observed on Friday 3 July
])
def test_settlement_skips_holidays_and_weekends(symbol, day, settles):
    assert settlement_day(symbol, day) == settles
    assert tax_year_of(symbol, day) == settles.year


def test_the_cycle_got_shorter_in_the_us_and_will_in_europe():
    assert settlement_day("NVDA.US", date(2024, 5, 23)) == date(2024, 5, 28)  # T+2 over Memorial Day
    assert settlement_day("NVDA.US", date(2024, 5, 28)) == date(2024, 5, 29)
    assert settlement_day("SAP.DE", date(2027, 10, 8)) == date(2027, 10, 12)
    assert settlement_day("SAP.DE", date(2027, 10, 11)) == date(2027, 10, 12)


def test_a_sale_is_possible_until_the_last_session_closes():
    assert sale_possible("PKN.PL", 2026, datetime(2026, 12, 28, 15, 59, tzinfo=UTC))  # 16:59 in Warsaw
    assert not sale_possible("PKN.PL", 2026, datetime(2026, 12, 28, 16, 1, tzinfo=UTC))
    assert sale_possible("NVDA.US", 2026, datetime(2026, 12, 30, 20, 59, tzinfo=UTC))
    assert not sale_possible("NVDA.US", 2026, datetime(2026, 12, 30, 21, 1, tzinfo=UTC))
