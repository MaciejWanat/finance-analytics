"""Synthetic property prices of one county for the demo (made-up values, never copied from the register).

The demo county is Łódź (TERYT 1061). Prices rise smoothly from about 5 000 zł per m2 in 2018 to about 8 500 zł now,
flats of a smaller size cost more per m2, four districts differ by up to about 20 %, and each sale has a log-normal
spread of about 15 %. Everything comes from one fixed seed, so the same call always writes the same rows.
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from finance_analytics.db import connect, migrate
from finance_analytics.market import cache

SEED = 1061
COUNTY = "1061"
START = date(2018, 1, 1)
PRICE_2018 = 5000.0  # zł per m2 at the start of the register
PRICE_NOW = 8500.0  # zł per m2 on the day the demo is built
REFERENCE_AREA = 52.0  # m2; smaller flats are dearer per m2 than this, larger ones cheaper
SPREAD = 0.15  # sigma of the log-normal noise of one sale
DWELLING_SALE_MONTHS = 2  # the register is complete up to this many months before today
SALES_PER_MONTH = (150, 200)
DOUBLE_SALE_SHARE = 0.03  # share of flats sold twice, at least a year apart
NO_ID_SHARE = 0.02  # sales whose register id is unknown (object 0)
NO_AREA_SHARE = 0.01  # sales where the register does not say the area

# Districts of Łódź (commune codes) with their price level against the city, and their cadastral areas.
DISTRICTS = {"106102_9": 0.92, "106103_9": 0.97, "106104_9": 1.04, "106105_9": 1.12}
AREAS_PER_DISTRICT = {"106102_9": 3, "106103_9": 4, "106104_9": 3, "106105_9": 4}
# Made-up names of the cadastral areas, in the order of the districts above.
AREA_NAMES = [
    "Lipowa Dolina", "Stare Młyny", "Kasztanowa", "Wrzosowa", "Tkacka Góra", "Nad Zalewem", "Jeziorna",
    "Dębowe Wzgórze", "Ogrodowa", "Sosnowy Park", "Piaskowa", "Akacjowa", "Modrzewiowa", "Zielona Przystań",
]

# Brackets of area (m2) and their level against the city-wide median (GUS-like medians).
BRACKET_LEVEL = {"all": 1.0, "0-40": 1.09, "40-60": 1.02, "60-80": 0.98, "80+": 0.92}
EUROSTAT_START = date(2010, 1, 1)
EUROSTAT_GROWTH = 0.055  # a year, on the index 2015 = 100


def write_mock_property(db_path: Path, today: date) -> None:
    """Replace the demo property tables and fetch_log rows of county 1061 with fresh synthetic data.

    Only the market cache tables are touched; the rows are rebuilt from the seed, so a second run changes nothing.
    """
    rng = np.random.default_rng(SEED)
    last_sale_day = _end_of_month(today, months_back=DWELLING_SALE_MONTHS)
    growth = np.log(PRICE_NOW / PRICE_2018) / ((today - START).days / 365.25)
    with closing(connect(db_path)) as conn:
        migrate(conn)
        with conn:
            _clear(conn)
            _insert_places(conn)
            conn.executemany(
                "INSERT INTO property_sales (county, kind, date, price, area, place, object) "
                "VALUES (?, 'flat', ?, ?, ?, ?, ?)",
                _sales(rng, last_sale_day, growth),
            )
            conn.executemany("INSERT INTO price_series (series, date, value) VALUES (?, ?, ?)",
                             _gus_medians(rng, today, growth) + _eurostat(rng, today))
            cache.record(conn, "rcn", f"{COUNTY}:flat", START, today)
            cache.record(conn, "gus_bdl", COUNTY, EUROSTAT_START, today)
            cache.record(conn, "eurostat", "dwellings", EUROSTAT_START, today)


def _clear(conn) -> None:
    conn.execute("DELETE FROM property_sales WHERE county = ?", (COUNTY,))
    conn.execute("DELETE FROM price_series WHERE series LIKE ? OR series = 'eurostat:dwellings'",
                 (f"gus:flat:{COUNTY}:%",))
    conn.execute("DELETE FROM property_places")
    conn.execute(
        "DELETE FROM fetch_log WHERE (source = 'rcn' AND key = ?) OR (source = 'gus_bdl' AND key = ?) "
        "OR (source = 'eurostat' AND key = 'dwellings')",
        (f"{COUNTY}:flat", COUNTY),
    )


def _areas() -> list[tuple[str, str, float]]:
    """(cadastral area code, name, district factor) for every area of the demo county."""
    areas = []
    names = iter(AREA_NAMES)
    for district, factor in DISTRICTS.items():
        for number in range(1, AREAS_PER_DISTRICT[district] + 1):
            areas.append((f"{district}.{number * 2:04d}", next(names), factor))
    return areas


def _insert_places(conn) -> None:
    rows = [(code, name) for code, name, _ in _areas()]
    conn.executemany("INSERT INTO property_places (code, name) VALUES (?, ?)", rows)


def _sales(rng: np.random.Generator, last_day: date, growth: float) -> list[tuple]:
    """One row per sale: the price follows the trend, the district, the size and a log-normal spread."""
    areas = _areas()
    months = _month_starts(START, last_day)
    counts = rng.integers(SALES_PER_MONTH[0], SALES_PER_MONTH[1] + 1, len(months))
    month_idx = np.repeat(np.arange(len(months)), counts)
    days_in_month = np.array([_days_in(m) for m in months])[month_idx]
    offset = (rng.random(len(month_idx)) * days_in_month).astype(int)
    dates = np.array(months, dtype="datetime64[D]")[month_idx] + offset

    area_idx = rng.integers(0, len(areas), len(dates))
    district_factor = np.array([f for _, _, f in areas])[area_idx] * rng.uniform(0.97, 1.03, len(areas))[area_idx]
    area_m2 = np.clip(np.exp(rng.normal(np.log(54.0), 0.32, len(dates))), 16.0, 200.0).round(1)
    places = _places(rng, area_idx, [code for code, _, _ in areas])
    objects = rng.integers(1, 2**62, len(dates), dtype=np.int64)
    objects[rng.random(len(dates)) < NO_ID_SHARE] = 0

    price = _price(dates, area_m2, district_factor, growth, rng)
    area_out = np.where(rng.random(len(dates)) < NO_AREA_SHARE, np.nan, area_m2)

    # Flats sold twice: the same object again, 13 months to 7 years later, at the price of that day.
    repeat = np.flatnonzero((objects != 0) & (dates <= np.datetime64(last_day - timedelta(days=400))))
    repeat = rng.choice(repeat, size=min(len(repeat), round(DOUBLE_SALE_SHARE * len(dates))), replace=False)
    later = dates[repeat] + rng.integers(400, 2600, len(repeat)).astype("timedelta64[D]")
    keep = later <= np.datetime64(last_day)
    repeat, later = repeat[keep], later[keep]
    later_price = _price(later, area_m2[repeat], district_factor[repeat], growth, rng)

    all_dates = np.concatenate([dates, later])
    all_price = np.concatenate([price, later_price])
    all_area = np.concatenate([area_out, area_out[repeat]])
    all_places = np.concatenate([places, places[repeat]])
    all_objects = np.concatenate([objects, objects[repeat]])
    order = np.argsort(all_dates, kind="stable")
    iso = np.datetime_as_string(all_dates[order], unit="D")
    return [
        (COUNTY, day, float(round(p, 0)), None if np.isnan(a) else float(a), place, int(obj))
        for day, p, a, place, obj in zip(iso, all_price[order], all_area[order], all_places[order],
                                         all_objects[order], strict=True)
    ]


def _price(dates: np.ndarray, area_m2: np.ndarray, district_factor: np.ndarray, growth: float,
           rng: np.random.Generator) -> np.ndarray:
    """Price of the whole flat in zł: trend x district x size x noise, rounded to 100 zł."""
    years = (dates - np.datetime64(START)).astype(float) / 365.25
    trend = PRICE_2018 * np.exp(growth * years)
    size = (REFERENCE_AREA / area_m2) ** 0.12
    noise = np.exp(rng.normal(0.0, SPREAD, len(dates)))
    return np.round(trend * district_factor * size * noise * area_m2, -2)


def _places(rng: np.random.Generator, area_idx: np.ndarray, codes: list[str]) -> np.ndarray:
    """Most sales name their cadastral area, some only the district, a few nothing."""
    kind = rng.random(len(area_idx))
    own = np.array(codes, dtype=object)[area_idx]
    district = np.array([c.split(".")[0] for c in codes], dtype=object)[area_idx]
    return np.where(kind < 0.9, own, np.where(kind < 0.95, district, "")).astype(object)


def _gus_medians(rng: np.random.Generator, today: date, growth: float) -> list[tuple[str, str, float]]:
    """Quarterly medians of the secondary market, from 2010 to the end of last year, on the same trend."""
    rows = []
    for quarter in _quarter_ends(date(2010, 3, 31), date(today.year - 1, 12, 31)):
        years = (quarter - START).days / 365.25
        level = PRICE_2018 * np.exp(growth * years) * rng.lognormal(0.0, 0.01)
        for bracket, factor in BRACKET_LEVEL.items():
            rows.append((f"gus:flat:{COUNTY}:{bracket}", quarter.isoformat(), float(round(level * factor, 0))))
    return rows


def _eurostat(rng: np.random.Generator, today: date) -> list[tuple[str, str, float]]:
    """Quarterly index of existing dwellings (2015 = 100), up to two quarters ago."""
    last = _quarter_end_back(today, quarters=2)
    rows = []
    for quarter in _quarter_ends(date(2010, 3, 31), last):
        years = (quarter - date(2015, 1, 1)).days / 365.25
        value = 100.0 * np.exp(EUROSTAT_GROWTH * years) * rng.lognormal(0.0, 0.004)
        rows.append(("eurostat:dwellings", quarter.isoformat(), round(float(value), 2)))
    return rows


def _month_starts(first: date, last: date) -> list[date]:
    months = []
    current = first.replace(day=1)
    while current <= last:
        months.append(current)
        current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
    return months


def _days_in(month_start: date) -> int:
    return ((month_start.replace(day=28) + timedelta(days=4)).replace(day=1) - month_start).days


def _end_of_month(today: date, *, months_back: int) -> date:
    """Last day of the month `months_back` months before the month of `today`."""
    year, month = today.year, today.month - months_back
    while month < 1:
        month += 12
        year -= 1
    return date(year, month, _days_in(date(year, month, 1)))


def _quarter_ends(first: date, last: date) -> list[date]:
    ends = []
    for year in range(first.year, last.year + 1):
        for month in (3, 6, 9, 12):
            end = date(year, month, _days_in(date(year, month, 1)))
            if first <= end <= last:
                ends.append(end)
    return ends


def _quarter_end_back(today: date, *, quarters: int) -> date:
    """Last day of the quarter that is `quarters` quarters before the quarter of `today`."""
    current = (today.month - 1) // 3  # 0..3 within the year
    index = today.year * 4 + current - quarters
    year, quarter = divmod(index, 4)
    month = quarter * 3 + 3
    return date(year, month, _days_in(date(year, month, 1)))
