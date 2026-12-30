"""Synthetic property prices of one county for the demo (made-up values, never copied from the register).

The demo county is Łódź (TERYT 1061), voivodeship 10. Prices rise smoothly from about 5 000 zł per m2 in 2018 to about
8 500 zł now for flats; garages, premises, houses, plots and parking places follow the same trend from their own level.
Flats of a smaller size cost more per m2, four districts differ by up to about 20 %, and each sale has a log-normal
spread.
Everything comes from fixed seeds, so the same call always writes the same rows.
"""

from __future__ import annotations

from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

from finance_analytics.db import connect, migrate
from finance_analytics.market import cache
from finance_analytics.market.nbp import GOLD_FIRST_DAY, GOLD_KEY, GOLD_SOURCE, GOLD_TICKER

SEED = 1061
COUNTY = "1061"
VOIVODESHIP = "10"  # łódzkie, the first two digits of the county
START = date(2018, 1, 1)
PRICE_2018 = 5000.0  # zł per m2 at the start of the register
PRICE_NOW = 8500.0  # zł per m2 on the day the demo is built
REFERENCE_AREA = 52.0  # m2; smaller flats are dearer per m2 than this, larger ones cheaper
SPREAD = 0.15  # sigma of the log-normal noise of one sale
DWELLING_SALE_MONTHS = 2  # the register is complete up to this many months before today
SALES_PER_MONTH = (150, 200)
DOUBLE_SALE_SHARE = 0.03  # share of flats (and of houses and plots) sold twice, at least a year apart
NO_ID_SHARE = 0.02  # sales whose register id is unknown (object 0)
NO_AREA_SHARE = 0.01  # flat sales where the register does not say the area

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
FARMLAND_2010 = 22000.0  # zł per ha of arable land in the voivodeship, 2010 (GUS P1460, 'all')
FARMLAND_GROWTH = 0.085  # a year
FARMLAND_LEVEL = {"all": 1.0, "good": 1.25, "medium": 1.0, "poor": 0.72}
USED_CARS_START = date(1996, 1, 1)
USED_CARS_1996 = 60.0  # the index of used cars in the EU in 1996, rising about 3 % a year
GOLD_PRICE_2013 = 130.0  # zł per g, the first day of the NBP series
GOLD_PRICE_NOW = 480.0  # zł per g on the day the demo is built

# Other kinds of property: sales a month, the price of the whole (or per m2 for premises and plots) in 2018,
# the area as (median m2, sigma, low, high) or None for no area, the share of missing areas, the noise and
# whether the register pairs the same object sold twice (houses and plots).
OTHER_KINDS = {
    "garage": {"per_month": (20, 35), "price_2018": 30000.0, "per_m2": False, "area": (18.0, 0.2, 8.0, 40.0),
               "missing_area": 0.3, "noise": 0.2, "pairs": False},
    "premises": {"per_month": (15, 25), "price_2018": 4250.0, "per_m2": True, "area": (80.0, 0.6, 20.0, 600.0),
                 "missing_area": 0.0, "noise": 0.2, "pairs": False},
    "house": {"per_month": (5, 9), "price_2018": 400000.0, "per_m2": False, "area": None,
              "missing_area": 1.0, "noise": 0.3, "pairs": True},
    "plot": {"per_month": (10, 15), "price_2018": 180.0, "per_m2": True, "area": (1000.0, 0.5, 200.0, 10000.0),
             "missing_area": 0.0, "noise": 0.2, "pairs": True},
    "parking": {"per_month": (15, 30), "price_2018": 21000.0, "per_m2": False, "area": None,
                "missing_area": 1.0, "noise": 0.3, "pairs": False},
}
# (source, key, first day) of every download the demo replaces; the demo needs none of them.
FETCH_LOG = [
    ("rcn", f"{COUNTY}:flat", START),
    ("rcn", f"{COUNTY}:garage", START),
    ("rcn", f"{COUNTY}:premises", START),
    ("rcn", f"{COUNTY}:house", START),
    ("rcn", f"{COUNTY}:plot", START),
    ("rcn", f"{COUNTY}:parking", START),
    ("gus_bdl", COUNTY, EUROSTAT_START),
    ("gus_bdl", f"farmland:{VOIVODESHIP}", EUROSTAT_START),
    ("eurostat", "dwellings", EUROSTAT_START),
    ("eurostat", "used_cars", USED_CARS_START),
]


def write_mock_property(db_path: Path, today: date) -> None:
    """Replace the demo's public prices of county 1061 with fresh synthetic data.

    The market cache only: the county's sales, medians, indexes and their fetch_log rows are rebuilt from the seed.
    The gold price goes into `prices` only when there is none yet, so a real NBP price is never overwritten.
    """
    rng = np.random.default_rng(SEED)
    last_sale_day = _end_of_month(today, months_back=DWELLING_SALE_MONTHS)
    growth = np.log(PRICE_NOW / PRICE_2018) / ((today - START).days / 365.25)
    with closing(connect(db_path)) as conn:
        migrate(conn)
        with conn:
            _clear(conn)
            _insert_places(conn)
            _insert_sales(conn, _sales(rng, last_sale_day, growth))
            for kind in OTHER_KINDS:
                _insert_sales(conn, _kind_sales(rng, kind, last_sale_day, growth))
            conn.executemany("INSERT INTO price_series (series, date, value) VALUES (?, ?, ?)",
                             _gus_medians(rng, today, growth) + _eurostat(rng, today) + _farmland(today)
                             + _used_cars(rng, today))
            for source, key, first in FETCH_LOG:
                cache.record(conn, source, key, first, today)
            _write_gold(conn, today)


def _clear(conn) -> None:
    conn.execute("DELETE FROM property_sales WHERE county = ?", (COUNTY,))
    conn.execute("DELETE FROM price_series WHERE series LIKE 'gus:%:1061:%' OR series LIKE 'gus:farmland:10:%' "
                 "OR series IN ('eurostat:dwellings', 'eurostat:used_cars')")
    conn.execute("DELETE FROM property_places")
    conn.executemany("DELETE FROM fetch_log WHERE source = ? AND key = ?", [(s, k) for s, k, _ in FETCH_LOG])


def _insert_sales(conn, rows: list[tuple]) -> None:
    conn.executemany("INSERT INTO property_sales (county, kind, date, price, area, place, object) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)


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
    """One row per flat sale: the price follows the trend, the district, the size and a log-normal spread."""
    areas = _areas()
    dates, area_idx = _dates_and_areas(rng, last_day, (SALES_PER_MONTH[0], SALES_PER_MONTH[1]), len(areas))
    district_factor = np.array([f for _, _, f in areas])[area_idx] * rng.uniform(0.97, 1.03, len(areas))[area_idx]
    area_m2 = np.clip(np.exp(rng.normal(np.log(54.0), 0.32, len(dates))), 16.0, 200.0).round(1)
    places = _places(rng, area_idx, [code for code, _, _ in areas])
    objects = _object_ids(rng, len(dates))

    price = _price(dates, area_m2, district_factor, growth, rng)
    area_out = np.where(rng.random(len(dates)) < NO_AREA_SHARE, np.nan, area_m2)

    # Flats sold twice: the same object again, 13 months to 7 years later, at the price of that day.
    repeat = np.flatnonzero((objects != 0) & (dates <= np.datetime64(last_day - timedelta(days=400))))
    repeat = rng.choice(repeat, size=min(len(repeat), round(DOUBLE_SALE_SHARE * len(dates))), replace=False)
    later = dates[repeat] + rng.integers(400, 2600, len(repeat)).astype("timedelta64[D]")
    keep = later <= np.datetime64(last_day)
    repeat, later = repeat[keep], later[keep]
    later_price = _price(later, area_m2[repeat], district_factor[repeat], growth, rng)
    return _rows("flat", dates, price, area_out, places, objects, repeat, later, later_price)


def _kind_sales(rng: np.random.Generator, kind: str, last_day: date, growth: float) -> list[tuple]:
    """Sales of a garage, premises, house or plot: the same trend, its own level and, for some kinds, pairs."""
    spec = OTHER_KINDS[kind]
    areas = _areas()
    dates, area_idx = _dates_and_areas(rng, last_day, spec["per_month"], len(areas))
    district_factor = np.array([f for _, _, f in areas])[area_idx] * rng.uniform(0.97, 1.03, len(areas))[area_idx]
    area = _kind_area(rng, spec, len(dates))
    places = _places(rng, area_idx, [code for code, _, _ in areas])
    objects = _object_ids(rng, len(dates))
    price = _kind_price(spec, dates, area, district_factor, growth, rng)

    repeat = np.array([], dtype=int)
    if spec["pairs"]:
        candidates = np.flatnonzero((objects != 0) & (dates <= np.datetime64(last_day - timedelta(days=400))))
        repeat = rng.choice(candidates, size=min(len(candidates), round(DOUBLE_SALE_SHARE * len(dates))), replace=False)
    later = dates[repeat] + rng.integers(400, 2600, len(repeat)).astype("timedelta64[D]")
    keep = later <= np.datetime64(last_day)
    repeat, later = repeat[keep], later[keep]
    later_price = _kind_price(spec, later, area[repeat], district_factor[repeat], growth, rng)
    return _rows(kind, dates, price, area, places, objects, repeat, later, later_price)


def _dates_and_areas(rng: np.random.Generator, last_day: date, per_month: tuple[int, int],
                     area_count: int) -> tuple[np.ndarray, np.ndarray]:
    """Sale days from 2018 to the last day (a random day of each month), and a cadastral area for each sale."""
    months = _month_starts(START, last_day)
    counts = rng.integers(per_month[0], per_month[1] + 1, len(months))
    month_idx = np.repeat(np.arange(len(months)), counts)
    days_in_month = np.array([_days_in(m) for m in months])[month_idx]
    offset = (rng.random(len(month_idx)) * days_in_month).astype(int)
    dates = np.array(months, dtype="datetime64[D]")[month_idx] + offset
    return dates, rng.integers(0, area_count, len(dates))


def _object_ids(rng: np.random.Generator, count: int) -> np.ndarray:
    objects = rng.integers(1, 2**62, count, dtype=np.int64)
    objects[rng.random(count) < NO_ID_SHARE] = 0
    return objects


def _kind_area(rng: np.random.Generator, spec: dict, count: int) -> np.ndarray:
    if spec["area"] is None:
        return np.full(count, np.nan)
    median, sigma, low, high = spec["area"]
    area = np.clip(np.exp(rng.normal(np.log(median), sigma, count)), low, high).round(1)
    area[rng.random(count) < spec["missing_area"]] = np.nan
    return area


def _rows(kind: str, dates: np.ndarray, price: np.ndarray, area: np.ndarray, places: np.ndarray,
          objects: np.ndarray, repeat: np.ndarray, later: np.ndarray, later_price: np.ndarray) -> list[tuple]:
    """Sales as table rows, the second sale of each repeated object included and the rows in date order."""
    all_dates = np.concatenate([dates, later])
    all_price = np.concatenate([price, later_price])
    all_area = np.concatenate([area, area[repeat]])
    all_places = np.concatenate([places, places[repeat]])
    all_objects = np.concatenate([objects, objects[repeat]])
    order = np.argsort(all_dates, kind="stable")
    iso = np.datetime_as_string(all_dates[order], unit="D")
    return [
        (COUNTY, kind, day, float(round(p, 0)), None if np.isnan(a) else float(a), place, int(obj))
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


def _kind_price(spec: dict, dates: np.ndarray, area: np.ndarray, district_factor: np.ndarray, growth: float,
                rng: np.random.Generator) -> np.ndarray:
    """Price in zł: of the whole (garage, house) or per m2 times the area (premises, plot), on the same trend."""
    years = (dates - np.datetime64(START)).astype(float) / 365.25
    trend = np.exp(growth * years)
    noise = np.exp(rng.normal(0.0, spec["noise"], len(dates)))
    if not spec["per_m2"]:
        return np.round(spec["price_2018"] * trend * district_factor * noise, -2)
    size = (spec["area"][0] / area) ** 0.1  # bigger premises and plots are cheaper per m2
    return np.round(spec["price_2018"] * trend * district_factor * size * noise * area, -2)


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


def _farmland(today: date) -> list[tuple[str, str, float]]:
    """Yearly prices of arable land per ha in the voivodeship (GUS P1460), 2010 to the end of last year."""
    rows = []
    for year in range(2010, today.year):
        base = FARMLAND_2010 * np.exp(FARMLAND_GROWTH * (year - 2010))
        for soil, factor in FARMLAND_LEVEL.items():
            rows.append((f"gus:farmland:{VOIVODESHIP}:{soil}", f"{year}-12-31", float(round(base * factor, 0))))
    return rows


def _used_cars(rng: np.random.Generator, today: date) -> list[tuple[str, str, float]]:
    """Monthly index of used cars (Eurostat), from 1996 to the last complete month: a month's last day each."""
    rows = []
    for start in _month_starts(USED_CARS_START, _end_of_month(today, months_back=1)):
        end = date(start.year, start.month, _days_in(start))
        value = USED_CARS_1996 * np.exp(0.03 * (end - USED_CARS_START).days / 365.25) * rng.lognormal(0.0, 0.004)
        rows.append(("eurostat:used_cars", end.isoformat(), round(float(value), 2)))
    return rows


def _write_gold(conn, today: date) -> None:
    """The NBP gold price of the demo, if the database has none yet (a real update would fetch it instead)."""
    if conn.execute("SELECT 1 FROM prices WHERE ticker = ? LIMIT 1", (GOLD_TICKER,)).fetchone():
        return
    rows = _gold_rows(today)
    conn.executemany("INSERT OR REPLACE INTO prices (ticker, date, close, currency) VALUES (?, ?, ?, ?)", rows)
    conn.execute("INSERT OR REPLACE INTO ticker_info (ticker, currency, name, exchange, fetched_at) "
                 "VALUES (?, 'PLN', 'Złoto (NBP, 1 g)', 'NBP', ?)",
                 (GOLD_TICKER, datetime.now(UTC).replace(microsecond=0).isoformat()))
    cache.record(conn, GOLD_SOURCE, GOLD_KEY, GOLD_FIRST_DAY, today - timedelta(days=1))


def _gold_rows(today: date) -> list[tuple[str, str, float, str]]:
    """PLN per gram on the NBP's business days: a smooth trend with a slow wobble, from 2013 to today."""
    rng = np.random.default_rng([SEED, 2])
    days = np.arange(np.datetime64(GOLD_FIRST_DAY, "D"), np.datetime64(today, "D") + np.timedelta64(1, "D"))
    days = days[((days.astype(int) + 3) % 7) < 5]  # 1970-01-01 was a Thursday: Saturdays and Sundays are dropped
    years = (days - np.datetime64(GOLD_FIRST_DAY)).astype(float) / 365.25
    span = (today - GOLD_FIRST_DAY).days / 365.25
    trend = GOLD_PRICE_2013 * np.exp(np.log(GOLD_PRICE_NOW / GOLD_PRICE_2013) * years / span)
    wobble, level = np.empty(len(days)), 0.0
    for i, shock in enumerate(rng.normal(0.0, 0.006, len(days))):
        level = 0.99 * level + shock
        wobble[i] = level
    price = np.round(trend * np.exp(wobble), 2)
    return [(GOLD_TICKER, day, float(p), "PLN") for day, p in zip(np.datetime_as_string(days, unit="D"), price,
                                                                   strict=True)]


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
