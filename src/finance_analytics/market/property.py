"""Public prices for the automatic values of "Majątek" (D-145, D-146), kept in a market cache.

Only the codes of a voivodeship, a county and its cadastral areas ever leave the computer:
- RCN, the register of prices from notarial deeds (GUGiK): sales of flats, garages, places in garage halls, commercial
  premises, houses and undeveloped parcels, one file for a voivodeship (`market.register`);
- GUS Local Data Bank: quarterly median price of a m2 of a flat by county, yearly price of a hectare of arable land by
  voivodeship;
- Eurostat: the indexes of existing dwellings (`prc_hpi_q`) and of used cars (`prc_hicp_minr`) in Poland.
GUGiK's ULDK names the cadastral areas. The price of gold is NBP's (`market.nbp`).

`fetch_log` says what is there: source 'rcn', key '<county>:<kind>', the days read (always from 2018 on). The published
series have the day they were read as `date_to`: 'gus_bdl', key '<county>' and 'farmland:<voivodeship>'; 'eurostat', key
'dwellings' and 'used_cars'. A `date_to` 30 days old is due. Source 'uldk', key '<county>': when the names of the areas
of a county the form asked about (`update_county_areas`) were last asked for.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from operator import attrgetter
from typing import NamedTuple

from finance_analytics.market import cache
from finance_analytics.market.http import http_get
from finance_analytics.market.register import (
    FIRST_DAY,
    QUERIES,
    Moved,
    PropertyError,
    RateLimitError,
    Sale,
    classify_land,
    fetch_sales,
    request,
    unreadable,
)
from finance_analytics.sources.places import communes, counties

GUS_URL = "https://bdl.stat.gov.pl/api/v1/data/by-unit/{unit}"
EUROSTAT_URL = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
ULDK_URL = "https://uldk.gugik.gov.pl/"

SALES_SOURCE, GUS_SOURCE, EUROSTAT_SOURCE, AREAS_SOURCE = "rcn", "gus_bdl", "eurostat", "uldk"
SOURCES = (SALES_SOURCE, GUS_SOURCE, EUROSTAT_SOURCE, AREAS_SOURCE)
DWELLINGS_KEY, CARS_KEY = "dwellings", "used_cars"
COUNTRY_SERIES, CARS_SERIES = "eurostat:dwellings", "eurostat:used_cars"

REFRESH_AFTER = timedelta(days=30)
FILE_STEPS = 10  # of the progress bar, for each file of the register
AREA_SALES_FOR_NAME = 15
NAMES_PER_RUN = 200
MIN_STORED = 10  # fewer than half of at least so many sales is a fault of the source, not news
EMPTY_ANSWER = "{source}: pusta odpowiedź, zostają poprzednie ceny"
TOO_FEW = "dużo mniej sprzedaży niż poprzednio, zostają poprzednie ceny"
NAME_PAUSE = 0.1

# GUS variable ids of the median price per m2 of the secondary market: (first id of a quarter, its last month and day)
GUS_QUARTERS = ((633957, (3, 31)), (633972, (6, 30)), (633987, (9, 30)), (634002, (12, 31)))
GUS_BRACKETS = ("all", "0-40", "40-60", "60-80", "80+")
GUS_VARIABLES = {
    first + i: (bracket, end) for first, end in GUS_QUARTERS for i, bracket in enumerate(GUS_BRACKETS)
}

LAND_PRICE_VARIABLES = {
    var: (soil, (12, 31)) for var, soil in ((4899, "all"), (4902, "good"), (4905, "medium"), (4908, "poor"))
}

LAND_KINDS = ("plot", "farmland")
REGISTER_KINDS = ("flat", "garage", "premises", "house", *LAND_KINDS)  # of items; "parking" belongs to a flat
MOVED_BY_FLATS = ("garage", "premises", "house", "plot")  # their index is the one of the county's flats
log = logging.getLogger(__name__)


# voivodeship, layer, the (county, key of QUERIES) to find, last day, progress
SalesFetch = Callable[[str, str, list[tuple[str, str]], date, Moved], dict[tuple[str, str], list[Sale]]]
MediansFetch = Callable[[str], list[tuple[str, date, float]]]  # GUS unit -> (bracket, last day of quarter, zl/m2)
LandPricesFetch = Callable[[str], list[tuple[str, date, float]]]  # GUS unit -> (soil, last day of year, zl/ha)
CountryFetch = Callable[[], list[tuple[date, float]]]  # an index of Eurostat: (last day of the period, value)
NameFetch = Callable[[str], str | None]


# ---------------------------------------------------------------------- downloads


def _gus_values(unit: str, variables: dict, get) -> list[tuple[str, date, float]]:
    """All years GUS has for one unit, as (what the variable means, last day of its period, value); 0 means none."""
    params = [("var-id", str(v)) for v in variables] + [("format", "json"), ("page-size", "100")]
    response = request(get, GUS_URL.format(unit=unit), params)
    try:
        found = []
        for variable in response.json()["results"]:
            what, (month, day) = variables[int(variable["id"])]
            for value in variable["values"]:
                if value.get("val"):
                    found.append((what, date(int(value["year"]), month, day), float(value["val"])))
    except (ValueError, KeyError, TypeError) as exc:
        raise unreadable() from exc
    return found


def fetch_medians(unit: str, *, get=http_get) -> list[tuple[str, date, float]]:
    """Every quarterly median price per m2 of a flat GUS has for a county, by size bracket."""
    return _gus_values(unit, GUS_VARIABLES, get)


def fetch_land_prices(unit: str, *, get=http_get) -> list[tuple[str, date, float]]:
    """The average price of a hectare of arable land of a voivodeship by year and soil."""
    return _gus_values(unit, LAND_PRICE_VARIABLES, get)


def _quarter_end(year: int, quarter: int) -> date:
    return (date(year + quarter // 4, quarter % 4 * 3 + 1, 1)) - timedelta(days=1)


def _eurostat(dataset: str, filters: dict[str, str], period_end: Callable[[str], date], get) -> list:
    """One series of Eurostat for Poland: (last day of the period, value), oldest first."""
    response = request(get, EUROSTAT_URL + dataset, {"format": "JSON", "geo": "PL", **filters}, timeout=60)
    try:
        data = response.json()
        if any(size != 1 for name, size in zip(data["id"], data["size"], strict=True) if name != "time"):
            raise unreadable()
        values = data["value"]
        found = [
            (period_end(period), float(values[str(index)]))
            for period, index in data["dimension"]["time"]["category"]["index"].items()
            if values.get(str(index)) is not None
        ]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise unreadable() from exc
    if not found:
        raise unreadable()
    return sorted(found)


def fetch_country(*, get=http_get) -> list[tuple[date, float]]:
    """The index of prices of existing dwellings in Poland (2015 = 100), by quarter."""
    def quarter(period: str) -> date:
        year, number = period.split("-Q")
        return _quarter_end(int(year), int(number))

    return _eurostat("prc_hpi_q", {"purchase": "DW_EXST", "unit": "I15_Q"}, quarter, get)


def fetch_used_cars(*, get=http_get) -> list[tuple[date, float]]:
    """The index of prices of used cars in Poland (2015 = 100), by month."""
    def month(period: str) -> date:
        year, number = period.split("-")
        return date(int(year) + int(number) // 12, int(number) % 12 + 1, 1) - timedelta(days=1)

    return _eurostat("prc_hicp_minr", {"coicop18": "CP07112", "unit": "I15"}, month, get)


def fetch_name(area: str, *, get=http_get) -> str | None:
    """The name of a cadastral area ("0" on the first line of the answer: found)."""
    response = request(get, ULDK_URL, {"request": "GetRegionById", "id": area, "result": "region"}, timeout=20)
    lines = response.text.splitlines()
    if len(lines) < 2 or lines[0].strip() != "0":
        return None
    return lines[1].split("|")[0].strip() or None


@dataclass(frozen=True)
class PropertyClients:
    sales: SalesFetch = fetch_sales
    medians: MediansFetch = fetch_medians
    country: CountryFetch = fetch_country
    name: NameFetch = fetch_name
    pause: Callable[[float], None] = time.sleep
    land_prices: LandPricesFetch = fetch_land_prices
    used_cars: CountryFetch = fetch_used_cars


# ------------------------------------------------------------------------ what is due


class Needed(NamedTuple):
    county: str
    kind: str
    until: date | None  # None: something there is still held; else the day the last one was sold


def _latest(a: date | None, b: date | None) -> date | None:
    return None if a is None or b is None else max(a, b)


def _merge(found: dict, key, until: date | None) -> None:
    found[key] = _latest(until, found.get(key, until))


def _auto_items(conn: sqlite3.Connection, kind: str, also: str = "1") -> list[tuple[str | None, date | None]]:
    """(county, day sold) of every automatically valued item of a kind; `also`: one more condition, in SQL."""
    rows = conn.execute(
        f"SELECT county, until FROM wealth_items WHERE side = 'asset' AND method = 'auto' AND kind = ? AND {also}",
        (kind,),
    ).fetchall()
    return [(county, date.fromisoformat(until) if until else None) for county, until in rows]


def needed_property(conn: sqlite3.Connection) -> list[Needed]:
    """The sales of the register that the automatic items of "Majątek" need, the flats that move other kinds too."""
    found: dict[tuple[str, str], date | None] = {}
    for kind in REGISTER_KINDS:
        for county, until in _auto_items(conn, kind):
            if not county:
                continue
            _merge(found, (county, kind), until)
            if kind in MOVED_BY_FLATS:
                _merge(found, (county, "flat"), until)
    for county, until in _auto_items(conn, "flat", "parking_places IS NOT NULL"):
        if county:
            _merge(found, (county, "parking"), until)
    return [Needed(county, kind, until) for (county, kind), until in sorted(found.items())]


class _Wanted(NamedTuple):
    """The sales of one county that answer one query of the register."""

    county: str
    query: str  # a key of QUERIES
    kinds: tuple[str, ...]  # the kinds its rows are saved as
    name: str


@dataclass
class _File:
    """One file of the register, and everything to find in it."""

    voivodeship: str
    layer: str
    wanted: list[_Wanted] = field(default_factory=list)
    due: bool = False


@dataclass
class _Series:
    """A published series to download whole and replace."""

    source: str
    key: str
    label: str  # of its error
    item: str  # of the progress bar
    names: tuple[str, ...]  # every series of price_series it replaces
    fetch: Callable[[], list[tuple[str, date, float]]]  # (series, day, value)


def _stale(covered: tuple[date, date] | None, today: date, force: bool) -> bool:
    if covered is None:
        return True
    return covered[1] < today if force else today - covered[1] >= REFRESH_AFTER


def _due(covered: tuple[date, date] | None, until: date | None, today: date, force: bool) -> bool:
    """Missing, old while something is held, or not read since the last one was sold."""
    if covered is None:
        return True
    if until is None or until > today:
        return _stale(covered, today, force)
    return covered[1] < until


def _wanted(county: str, query: str, kinds: Iterable[str]) -> _Wanted:
    known = counties().get(county)
    return _Wanted(county, query, tuple(kinds), known.name if known else county)


def _voivodeship_name(code: str) -> str:
    return next((c.region for c in counties().values() if c.code.startswith(code)), code)


def _series_needed(conn: sqlite3.Connection, clients: PropertyClients,
                   flats: dict[str, date | None]) -> list[tuple[_Series, date | None]]:
    """Every published series some automatic item uses, with the day the last of them was sold."""
    found: list[tuple[_Series, date | None]] = []
    for county, until in flats.items():
        if not (known := counties().get(county)):
            continue
        prefix = f"gus:flat:{county}:"

        def medians(unit=known.gus_unit, prefix=prefix):
            return [(prefix + bracket, day, value) for bracket, day, value in clients.medians(unit)]

        series = _Series(GUS_SOURCE, county, f"GUS, ceny mieszkań: {known.name}", known.name,
                         tuple(prefix + b for b in GUS_BRACKETS), medians)
        found.append((series, until))

    farmland: dict[str, date | None] = {}
    for county, until in _auto_items(conn, "farmland"):
        if county:
            _merge(farmland, county[:2], until)
    for code, until in sorted(farmland.items()):
        if not (known := next((c for c in counties().values() if c.code.startswith(code)), None)):
            continue
        prefix = f"gus:farmland:{code}:"

        def land(unit=known.gus_unit[:4] + "0" * 8, prefix=prefix):  # the voivodeship of a county's unit
            return [(prefix + soil, day, value) for soil, day, value in clients.land_prices(unit)]

        name = f"woj. {known.region}"
        series = _Series(GUS_SOURCE, f"farmland:{code}", f"GUS, ceny gruntów rolnych: {name}", name,
                         tuple(prefix + soil for soil, _ in LAND_PRICE_VARIABLES.values()), land)
        found.append((series, until))

    def country(name: str, key: str, label: str, fetch: CountryFetch, items: list[date | None]) -> None:
        if not items:
            return
        series = _Series(EUROSTAT_SOURCE, key, f"Eurostat, {label}", "Polska", (name,),
                         lambda: [(name, day, value) for day, value in fetch()])
        found.append((series, None if None in items else max(items)))

    country(COUNTRY_SERIES, DWELLINGS_KEY, "ceny mieszkań", clients.country, list(flats.values()))
    country(CARS_SERIES, CARS_KEY, "ceny samochodów", clients.used_cars,
            [until for _, until in _auto_items(conn, "car")])
    return found


def _plan(conn: sqlite3.Connection, clients: PropertyClients, today: date,
          force: bool) -> tuple[list[_File], list[_Series]]:
    """The files of the register that items need, due or not, and the published series to download. A file read for one
    county or kind is read for all that need it, so that the same megabytes are not asked for again next week."""
    queries: dict[tuple[str, str], dict[str, date | None]] = {}
    flats: dict[str, date | None] = {}
    for county, kind, until in needed_property(conn):
        queries.setdefault((county, "land" if kind in LAND_KINDS else kind), {})[kind] = until
        if kind == "flat":
            flats[county] = until
    files: dict[tuple[str, str], _File] = {}
    for (county, query), kinds in queries.items():
        where = (county[:2], QUERIES[query].layer)
        file = files.setdefault(where, _File(*where))
        file.wanted.append(_wanted(county, query, kinds))
        file.due |= any(_due(cache.coverage(conn, SALES_SOURCE, f"{county}:{kind}"), until, today, force)
                        for kind, until in kinds.items())
    series = [
        s for s, until in _series_needed(conn, clients, flats)
        if _due(cache.coverage(conn, s.source, s.key), until, today, force)
    ]
    return list(files.values()), series


# ---------------------------------------------------------------------------- update


Progress = Callable[[str, int, int], None]  # (name of the county, steps done, total steps)


@dataclass
class PropertyReport:
    fetched: dict[str, int] = field(default_factory=dict)  # county name -> sales saved
    errors: dict[str, str] = field(default_factory=dict)  # "Rejestr cen: Kraków" -> Polish message
    series: int = 0  # values of GUS and Eurostat saved
    names: int = 0  # cadastral areas named
    gold: int = 0  # days of the NBP gold price saved, when asked for by the button of "Majątek"


class _Steps:
    """The progress bar: `FILE_STEPS` for a file of the register, one for everything else."""

    def __init__(self, progress: Progress | None, total: int) -> None:
        self._progress, self._total, self._done = progress, total, 0

    def show(self, item: str) -> None:
        if self._progress:
            self._progress(item, self._done, self._total)

    def one(self, item: str) -> None:
        self.show(item)
        self._done += 1

    def file(self, item: str) -> Moved:
        """Show the start of a file; what this returns shows how much of it is there."""
        first = self._done
        self.show(item)
        self._done += FILE_STEPS

        def moved(part: float) -> None:
            if self._progress and part < 1:
                self._progress(item, first + int(part * FILE_STEPS), self._total)

        return moved


def update_property(
    conn: sqlite3.Connection,
    today: date,
    *,
    clients: PropertyClients | None = None,
    force: bool = False,
    progress: Progress | None = None,
) -> PropertyReport:
    """Bring the cache of public prices up to date; network trouble is recorded and reported, never raised.

    `force`: asked for by the user, so whatever was not read today is read again.
    """
    clients = clients or PropertyClients()
    report = PropertyReport()
    files, series = _plan(conn, clients, today, force)
    steps = _Steps(progress, FILE_STEPS * sum(file.due for file in files) + len(series))
    for file in filter(attrgetter("due"), files):
        _update_sales(conn, file, today, clients, report, steps)
    gus_limit: str | None = None
    for one in series:
        steps.one(one.item)
        try:
            if one.source == GUS_SOURCE and gus_limit:
                raise RateLimitError(gus_limit)
            _update_series(conn, one, today, report)
        except PropertyError as exc:
            if one.source == GUS_SOURCE and isinstance(exc, RateLimitError):
                gus_limit = str(exc)
            _failed(conn, one.source, one.key, one.label, exc, report)
    _update_names(conn, [w for file in files for w in file.wanted if w.query == "flat"], clients, report, force)
    return report


def county_areas_ready(conn: sqlite3.Connection, county: str, today: date) -> bool:
    """Whether the form already has every cadastral area it can offer in a county, so asking would bring nothing new."""
    if county not in counties() or _districts(county):
        return True
    covered = cache.coverage(conn, SALES_SOURCE, f"{county}:flat")
    if _stale(covered, today, False):
        return False
    named = cache.coverage(conn, AREAS_SOURCE, county)  # ULDK does not know every area: those stay without a name
    return (named is not None and named[1] >= covered[1]) or not _unnamed_areas(conn, county)


def update_county_areas(
    conn: sqlite3.Connection,
    county: str,
    today: date,
    *,
    clients: PropertyClients | None = None,
    progress: Progress | None = None,
) -> PropertyReport:
    """The flat sales of a county no item is in yet, and the names of its busy areas, for the form."""
    report = PropertyReport()
    if county_areas_ready(conn, county, today):
        return report
    clients = clients or PropertyClients()
    flats = _wanted(county, "flat", ["flat"])
    file = _File(county[:2], QUERIES["flat"].layer, [flats])
    if _stale(cache.coverage(conn, SALES_SOURCE, f"{county}:flat"), today, False):
        _update_sales(conn, file, today, clients, report, _Steps(progress, FILE_STEPS))
    if report.errors:
        return report
    if error := _update_names(conn, [flats], clients, report, force=True):
        _failed(conn, AREAS_SOURCE, county, f"Nazwy okolic: {flats.name}", error, report)
    else:
        with conn:
            cache.record(conn, AREAS_SOURCE, county, today, today)
    return report


def _failed(conn: sqlite3.Connection, source: str, key: str, label: str, error: PropertyError,
            report: PropertyReport) -> None:
    with conn:
        cache.record_error(conn, source, key, str(error))
    report.errors[label] = str(error)


_REGISTER_LABELS = {"flat": "", "garage": " (garaże)", "parking": " (miejsca parkingowe)",
                    "premises": " (lokale użytkowe)", "house": " (domy)", "land": " (działki i grunty)"}


def _update_sales(conn: sqlite3.Connection, file: _File, today: date, clients: PropertyClients,
                  report: PropertyReport, steps: _Steps) -> None:
    """Everything wanted from one file; each county and kind replaced in one transaction."""
    try:
        found = clients.sales(file.voivodeship, file.layer, [(w.county, w.query) for w in file.wanted], today,
                              steps.file(", ".join(dict.fromkeys(w.name for w in file.wanted))))
    except PropertyError as exc:
        for wanted in file.wanted:
            _sales_failed(conn, wanted, exc, report)
        return
    for wanted in file.wanted:
        sales = found[wanted.county, wanted.query]
        stored = _stored_sales(conn, wanted)
        # The whole history is replaced, so a file that lost most of a county must not take it along. What an older
        # source left is no measure for the first file (migration 0021): it would be refused for ever.
        measured = any(cache.coverage(conn, SALES_SOURCE, f"{wanted.county}:{kind}") for kind in wanted.kinds)
        if stored >= MIN_STORED and (not sales or measured and len(sales) < stored / 2):
            reason = TOO_FEW if sales else EMPTY_ANSWER.format(source="rejestr cen")
            _sales_failed(conn, wanted, PropertyError(reason), report)
            continue
        _save_sales(conn, wanted, today, classify_land(sales) if wanted.query == "land" else sales, report)


def _sales_failed(conn: sqlite3.Connection, wanted: _Wanted, error: PropertyError, report: PropertyReport) -> None:
    label = f"Rejestr cen{_REGISTER_LABELS[wanted.query]}: {wanted.name}"
    for kind in wanted.kinds:
        _failed(conn, SALES_SOURCE, f"{wanted.county}:{kind}", label, error, report)


def _stored_sales(conn: sqlite3.Connection, wanted: _Wanted) -> int:
    marks = ",".join("?" * len(wanted.kinds))
    return conn.execute(f"SELECT COUNT(*) FROM property_sales WHERE county = ? AND kind IN ({marks})",
                        (wanted.county, *wanted.kinds)).fetchone()[0]


def _save_sales(conn: sqlite3.Connection, wanted: _Wanted, today: date, sales: list[Sale] | None,
                report: PropertyReport) -> None:
    """Replace the sales of a county; None (unusable) keeps what is stored, but it counts as read."""
    saved = 0
    with conn:
        for kind in wanted.kinds:
            cache.record(conn, SALES_SOURCE, f"{wanted.county}:{kind}", FIRST_DAY, today)
            if sales is None:
                continue
            conn.execute("DELETE FROM property_sales WHERE county = ? AND kind = ?", (wanted.county, kind))
            saved += conn.executemany(
                "INSERT INTO property_sales (county, kind, date, price, area, place, object) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                ((wanted.county, kind, s.date.isoformat(), s.price, s.area, s.place, s.object)
                 for s in sales if s.kind == kind),
            ).rowcount
    report.fetched[wanted.name] = report.fetched.get(wanted.name, 0) + max(saved, 0)


def _update_series(conn: sqlite3.Connection, series: _Series, today: date, report: PropertyReport) -> None:
    rows = series.fetch()
    if not rows and any(conn.execute("SELECT 1 FROM price_series WHERE series = ? LIMIT 1", (name,)).fetchone()
                        for name in series.names):
        raise PropertyError(EMPTY_ANSWER.format(source=series.label.split(",")[0]))
    with conn:
        conn.executemany("DELETE FROM price_series WHERE series = ?", [(name,) for name in series.names])
        conn.executemany(
            "INSERT OR REPLACE INTO price_series (series, date, value) VALUES (?, ?, ?)",
            [(name, day.isoformat(), value) for name, day, value in rows],
        )
        cache.record(conn, series.source, series.key, FIRST_DAY, today)
    report.series += len(rows)


def _unnamed_areas(conn: sqlite3.Connection, county: str) -> list[str]:
    """Cadastral areas with enough sales in the last year of the data and no name yet, the busiest first."""
    rows = conn.execute(
        "SELECT place FROM property_sales WHERE county = ? AND kind = 'flat' AND instr(place, '.') > 0 "
        "AND date > (SELECT date(MAX(date), '-12 months') FROM property_sales WHERE county = ? AND kind = 'flat') "
        "AND place NOT IN (SELECT code FROM property_places) GROUP BY place HAVING COUNT(*) >= ? "
        "ORDER BY COUNT(*) DESC, place",
        (county, county, AREA_SALES_FOR_NAME),
    ).fetchall()
    return [place for (place,) in rows]


def _has_names(conn: sqlite3.Connection, county: str) -> bool:
    found = conn.execute("SELECT 1 FROM property_places WHERE code LIKE ? LIMIT 1", (county + "%",)).fetchone()
    return found is not None


def _districts(county: str) -> bool:
    """Whether the communes are city districts: the form offers them, and the areas have only numbers."""
    return any(code.endswith(("_8", "_9")) for code in communes(county))


def _update_names(conn: sqlite3.Connection, flats: list[_Wanted], clients: PropertyClients, report: PropertyReport,
                  force: bool) -> PropertyError | None:
    """Names for the areas the form can offer. Where the communes are city districts the areas have only numbers.

    Asked for after new sales, on the user's request, or when a county has none yet. A failure ends the run of names
    and is returned, but is no error of an update: the form then offers the communes alone.
    """
    areas = [
        area for w in flats
        if not _districts(w.county) and (force or w.name in report.fetched or not _has_names(conn, w.county))
        for area in _unnamed_areas(conn, w.county)
    ]
    for i, area in enumerate(dict.fromkeys(areas)):
        if i == NAMES_PER_RUN:
            break
        if i:
            clients.pause(NAME_PAUSE)
        try:
            name = clients.name(area)
        except PropertyError as exc:
            log.info("Names of cadastral areas stopped: %s", exc)
            return exc
        if name:
            with conn:
                conn.execute("INSERT OR REPLACE INTO property_places (code, name) VALUES (?, ?)", (area, name))
            report.names += 1
    return None
