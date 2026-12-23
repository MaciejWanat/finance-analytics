"""Public prices for the automatic values of "Majątek" (D-145, D-146), kept in a market cache.

Only the county's code, the codes of cadastral areas and dates ever leave the computer:
- RCN, the register of prices from notarial deeds (GUGiK, WFS): sales of flats, garages, commercial premises, houses
  and undeveloped parcels of a county, a quarter of a year per request. The answer also holds addresses and notaries:
  only price, size, date, cadastral area, the use of a parcel and a hash of the property's id are read, and nothing else
  is stored, logged or put in an error message;
- GUS Local Data Bank: quarterly median price of a m2 of a flat by county, yearly price of a hectare of arable land by
  voivodeship;
- Eurostat: the indexes of existing dwellings (`prc_hpi_q`) and of used cars (`prc_hicp_minr`) in Poland.
GUGiK's ULDK names the cadastral areas. The price of gold is NBP's (`market.nbp`).

`fetch_log` says what is there: source 'rcn', key '<county>:<kind>', the days read (from 2018 on). The published series
have the day they were read as `date_to`: 'gus_bdl', key '<county>' and 'farmland:<voivodeship>'; 'eurostat', key
'dwellings' and 'used_cars'. A `date_to` 30 days old is due.
"""

from __future__ import annotations

import io
import logging
import math
import sqlite3
import time
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from hashlib import blake2b
from statistics import median
from typing import NamedTuple

from finance_analytics.market import cache
from finance_analytics.market.http import http_get
from finance_analytics.sources.places import COUNTY_CODE, PLACE_CODE, communes, counties

RCN_URL = "https://mapy.geoportal.gov.pl/wss/service/rcn"
GUS_URL = "https://bdl.stat.gov.pl/api/v1/data/by-unit/{unit}"
EUROSTAT_URL = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
ULDK_URL = "https://uldk.gugik.gov.pl/"
HEADERS = {"User-Agent": "finance-analytics"}  # generic, no personal data

SALES_SOURCE, GUS_SOURCE, EUROSTAT_SOURCE = "rcn", "gus_bdl", "eurostat"
SOURCES = (SALES_SOURCE, GUS_SOURCE, EUROSTAT_SOURCE)
DWELLINGS_KEY, CARS_KEY = "dwellings", "used_cars"
COUNTRY_SERIES, CARS_SERIES = "eurostat:dwellings", "eurostat:used_cars"

FIRST_DAY = date(2018, 1, 1)  # the register before it has too few sales to be worth the download
REFRESH_AFTER = timedelta(days=30)
REREAD = timedelta(days=365)  # deeds reach the register months late
PAGE_SIZE = 10_000
MAX_PAGES = 100
# The register gives a parcel's size in hectares in most counties and in m2 in some: a median above this means m2.
LAND_M2_ABOVE = 20.0
LAND_SAMPLE = 10  # parcels needed to tell the unit
AREA_SALES_FOR_NAME = 15
NAMES_PER_RUN = 200
MIN_STORED = 10  # an empty answer about a range with at least so many sales is a fault of the source, not news
EMPTY_ANSWER = "{source}: pusta odpowiedź, zostają poprzednie ceny"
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

_FES = "http://www.opengis.net/fes/2.0"


@dataclass(frozen=True)
class _Query:
    """One kind of question to the register; all of them ask for free-market sales of a whole property."""

    layer: str
    conditions: tuple[tuple[str, str | tuple[str, ...]], ...]  # a tuple of values: any of them
    object_field: str
    area_field: str | None
    price_fields: tuple[str, ...]  # of the property itself; else the price of a transaction with one row
    single_only: bool = False  # keep only transactions with one row: the price of others is for several things


def _premises(function: str | tuple[str, ...]) -> _Query:
    """Second-hand units in buildings: flats, garages, commercial premises."""
    return _Query(
        "lokale", (("LOK_FUNKCJA", function), ("TRAN_RODZAJ_RYNKU", "rynekWtorny")),
        "LOK_ID_LOKALU", "LOK_POW_UZYT", ("LOK_CENA_BRUTTO", "NIER_CENA_BRUTTO"),
    )


QUERIES = {
    "flat": _premises("mieszkalna"),
    "garage": _premises("garaz"),
    "premises": _premises(("handlowoUslugowa", "biurowa")),
    "house": _Query(
        "budynki", (("NIER_RODZAJ", "nieruchomoscGruntowaZabudowana"), ("BUD_RODZAJ", "mieszkalny")),
        "BUD_ID_BUDYNKU", None, (), single_only=True,
    ),
    # Plots and farmland come from one answer and are told apart by their size and use.
    "land": _Query(
        "dzialki", (("NIER_RODZAJ", "nieruchomoscGruntowaNiezabudowana"),),
        "DZI_ID_DZIALKI", "DZI_POW_EWID", ("DZI_CENA_BRUTTO", "NIER_CENA_BRUTTO"), single_only=True,
    ),
}
LAND_KINDS = ("plot", "farmland")
REGISTER_KINDS = ("flat", "garage", "premises", "house", *LAND_KINDS)
MOVED_BY_FLATS = ("garage", "premises", "house", "plot")  # their index is the one of the county's flats


@dataclass(frozen=True)
class _Limits:
    """What a believable sale of a kind looks like."""

    price: tuple[float, float] = (0.0, math.inf)
    area: tuple[float, float] | None = None  # m2; None: the size is not needed
    unit: tuple[float, float] | None = None  # zl per `per` m2
    per: float = 1.0


LIMITS = {
    "flat": _Limits(area=(10, 400), unit=(500, 100_000)),
    "garage": _Limits(price=(1_000, 500_000)),
    "premises": _Limits(area=(5, 5_000), unit=(300, 100_000)),
    "house": _Limits(price=(30_000, 20_000_000)),
    "plot": _Limits(area=(200, 10_000), unit=(1, 20_000)),
    "farmland": _Limits(area=(10_000, math.inf), unit=(1_000, 1_000_000), per=10_000),
}

_FIELDS = {"DOK_DATA", "TRAN_CENA_BRUTTO", "TRAN_LOKALNY_ID_IIP", "DZI_SPOSOB_UZYT", "DZI_PRZEZN_WMPZP"} | {
    name for q in QUERIES.values() for name in (q.object_field, q.area_field, *q.price_fields) if name
}
log = logging.getLogger(__name__)


class PropertyError(RuntimeError):
    """A download that failed; its message is Polish and holds nothing of the answer."""


class RateLimitError(PropertyError):
    pass


class Sale(NamedTuple):
    date: date
    price: float
    area: float | None  # m2; a parcel ('land') still in the unit of the register
    place: str
    object: int
    kind: str = "flat"
    arable: bool = False  # a parcel used as arable land that no plan turns into building land


SalesFetch = Callable[[str, date, date, str], list[Sale]]  # county, first day, last day, a key of QUERIES
MediansFetch = Callable[[str], list[tuple[str, date, float]]]  # GUS unit -> (bracket, last day of quarter, zl/m2)
LandPricesFetch = Callable[[str], list[tuple[str, date, float]]]  # GUS unit -> (soil, last day of year, zl/ha)
CountryFetch = Callable[[], list[tuple[date, float]]]  # an index of Eurostat: (last day of the period, value)
NameFetch = Callable[[str], str | None]


# ---------------------------------------------------------------------- downloads


def _request(get, url: str, params, *, timeout: int = 90):
    try:
        response = get(url, params=params, headers=HEADERS, timeout=timeout)
    except OSError as exc:  # every error of `requests` is one; its text may quote the whole request
        raise PropertyError("brak połączenia z serwerem") from exc
    if response.status_code == 429:
        raise RateLimitError("wyczerpany limit zapytań serwera, spróbuj później")
    if response.status_code != 200:
        raise PropertyError(f"serwer odpowiedział błędem HTTP {response.status_code}")
    return response


def _unreadable() -> PropertyError:
    return PropertyError("niezrozumiała odpowiedź serwera")


def _filter(county: str, start: date, end: date, query: _Query) -> str:
    """Free-market sales of whole properties of a county, deeds dated in [start, end]."""
    def condition(operator: str, name: str, value: str) -> str:
        return (f"<fes:{operator}><fes:ValueReference>{name}</fes:ValueReference>"
                f"<fes:Literal>{value}</fes:Literal></fes:{operator}>")

    conditions = [
        condition("PropertyIsEqualTo", "TERYT", county),
        condition("PropertyIsGreaterThanOrEqualTo", "DOK_DATA", start.isoformat()),
        condition("PropertyIsLessThan", "DOK_DATA", (end + timedelta(days=1)).isoformat()),
        condition("PropertyIsEqualTo", "TRAN_RODZAJ_TRANS", "wolnyRynek"),
        condition("PropertyIsEqualTo", "NIER_UDZIAL", "1/1"),
    ]
    for name, value in query.conditions:
        if isinstance(value, str):
            conditions.append(condition("PropertyIsEqualTo", name, value))
        else:
            either = "".join(condition("PropertyIsEqualTo", name, v) for v in value)
            conditions.append(f"<fes:Or>{either}</fes:Or>")
    return f'<fes:Filter xmlns:fes="{_FES}"><fes:And>{"".join(conditions)}</fes:And></fes:Filter>'


def _parse_page(content: bytes) -> tuple[list[dict[str, str]], bool]:
    """The needed fields of every row of one page, and whether the server says there is a next page."""
    rows, root, more = [], None, False
    try:
        for event, element in ET.iterparse(io.BytesIO(content), events=("start", "end")):
            tag = element.tag.rpartition("}")[2]
            if root is None:
                if tag != "FeatureCollection":  # an exception report, a maintenance page
                    raise _unreadable()
                root, more = element, element.get("next") is not None
            elif event == "end" and tag == "member":
                row = {}
                for child in element.iter():
                    name = child.tag.rpartition("}")[2]
                    if name in _FIELDS:
                        row[name] = "".join(child.itertext()).strip()  # DOK_DATA holds a gml:timePosition
                rows.append(row)
                root.clear()
    except ET.ParseError as exc:
        raise _unreadable() from exc
    if root is None:
        raise _unreadable()
    return rows, more


def _number(text: str | None) -> float | None:
    try:
        value = float((text or "").replace(",", "."))
    except ValueError:
        return None
    return value if value > 0 else None


def _object_hash(flat_id: str) -> int:
    if not flat_id:
        return 0
    return int.from_bytes(blake2b(flat_id.encode(), digest_size=8).digest(), "big", signed=True)


def _place(property_id: str) -> str:
    """'146512_8.1114.110_BUD.11_LOK' -> '146512_8.1114'."""
    head = ".".join(property_id.split(".")[:2])
    if PLACE_CODE.fullmatch(head):
        return head
    commune = head.partition(".")[0]
    return commune if PLACE_CODE.fullmatch(commune) else ""


def _fits(price: float, area: float | None, limits: _Limits) -> bool:
    if not limits.price[0] <= price <= limits.price[1]:
        return False
    if limits.area is None:
        return True
    if area is None or not limits.area[0] <= area <= limits.area[1]:
        return False
    return limits.unit is None or limits.unit[0] <= price / area * limits.per <= limits.unit[1]


def sales_from_rows(rows: list[dict[str, str]], start: date, end: date, kind: str = "flat") -> list[Sale]:
    """Rows of the register worth keeping: a date in the range, a price of this property, believable figures.
    Parcels (`kind` "land") are sorted out later, by `classify_land`, once the unit of their size is known."""
    query = QUERIES[kind]
    in_transaction = Counter(row.get("TRAN_LOKALNY_ID_IIP") for row in rows)
    sales, seen = [], set()
    for row in rows:
        try:
            day = date.fromisoformat(row.get("DOK_DATA", "")[:10])
        except ValueError:
            continue
        transaction = row.get("TRAN_LOKALNY_ID_IIP")
        single = bool(transaction) and in_transaction[transaction] == 1
        price = next((found for name in query.price_fields if (found := _number(row.get(name)))), None)
        if price is None and single:
            price = _number(row.get("TRAN_CENA_BRUTTO"))
        if price is None or not start <= day <= end or (query.single_only and not single):
            continue
        area = _number(row.get(query.area_field)) if query.area_field else None
        if kind == "land":
            if area is None:
                continue
        elif not _fits(price, area, LIMITS[kind]):
            continue
        property_id = row.get(query.object_field, "")
        hashed = _object_hash(property_id)
        if hashed:
            if (hashed, day, price) in seen:
                continue
            seen.add((hashed, day, price))
        arable = (row.get("DZI_SPOSOB_UZYT") == "gruntyRolne"
                  and "budow" not in row.get("DZI_PRZEZN_WMPZP", "").lower())
        sales.append(Sale(day, price, area, _place(property_id), hashed, kind, kind == "land" and arable))
    return sales


def classify_land(sales: list[Sale]) -> list[Sale] | None:
    """Plots and farmland among parcels, sizes in m2. The unit is one for all of `sales`, so it cannot differ between
    the quarters of one download; None when there are too few parcels to tell it."""
    if len(sales) < LAND_SAMPLE:
        return None
    to_m2 = 1.0 if median(s.area for s in sales) > LAND_M2_ABOVE else 10_000.0
    found = []
    for sale in sales:
        area = round(sale.area * to_m2, 2)
        kind = "farmland" if sale.arable and area >= LIMITS["farmland"].area[0] else "plot"
        if _fits(sale.price, area, LIMITS[kind]):
            found.append(sale._replace(area=area, kind=kind))
    return found


def fetch_sales(county: str, start: date, end: date, kind: str = "flat", *, get=http_get) -> list[Sale]:
    """Sales of one county in [start, end] that answer the query `kind`, page by page."""
    if not COUNTY_CODE.fullmatch(county):
        raise PropertyError("nieprawidłowy kod powiatu")
    query = QUERIES[kind]
    params = {
        "service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": f"ms:{query.layer}",
        "filter": _filter(county, start, end, query), "count": PAGE_SIZE,
    }
    rows: list[dict[str, str]] = []
    for _ in range(MAX_PAGES):
        response = _request(get, RCN_URL, {**params, "startIndex": len(rows)})
        page, more = _parse_page(response.content)
        rows += page
        if not page or (len(page) < PAGE_SIZE and not more):
            return sales_from_rows(rows, start, end, kind)
    raise PropertyError("za dużo stron odpowiedzi")


def _gus_values(unit: str, variables: dict, get) -> list[tuple[str, date, float]]:
    """All years GUS has for one unit, as (what the variable means, last day of its period, value); 0 means none."""
    params = [("var-id", str(v)) for v in variables] + [("format", "json"), ("page-size", "100")]
    response = _request(get, GUS_URL.format(unit=unit), params)
    try:
        found = []
        for variable in response.json()["results"]:
            what, (month, day) = variables[int(variable["id"])]
            for value in variable["values"]:
                if value.get("val"):
                    found.append((what, date(int(value["year"]), month, day), float(value["val"])))
    except (ValueError, KeyError, TypeError) as exc:
        raise _unreadable() from exc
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
    response = _request(get, EUROSTAT_URL + dataset, {"format": "JSON", "geo": "PL", **filters}, timeout=60)
    try:
        data = response.json()
        if any(size != 1 for name, size in zip(data["id"], data["size"], strict=True) if name != "time"):
            raise _unreadable()
        values = data["value"]
        found = [
            (period_end(period), float(values[str(index)]))
            for period, index in data["dimension"]["time"]["category"]["index"].items()
            if values.get(str(index)) is not None
        ]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise _unreadable() from exc
    if not found:
        raise _unreadable()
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
    response = _request(get, ULDK_URL, {"request": "GetRegionById", "id": area, "result": "region"}, timeout=20)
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


def _auto_items(conn: sqlite3.Connection, kind: str) -> list[tuple[str | None, date | None]]:
    """(county, day sold) of every automatically valued item of a kind."""
    rows = conn.execute(
        "SELECT county, until FROM wealth_items WHERE side = 'asset' AND method = 'auto' AND kind = ?", (kind,)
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
    return [Needed(county, kind, until) for (county, kind), until in sorted(found.items())]


def _quarters(start: date, end: date) -> list[tuple[date, date]]:
    """[start, end] cut at the ends of quarters, oldest first."""
    parts = []
    while start <= end:
        last = min(end, _quarter_end(start.year, (start.month - 1) // 3 + 1))
        parts.append((start, last))
        start = last + timedelta(days=1)
    return parts


@dataclass
class _Plan:
    """The requests of one query of the register for one county."""

    county: str
    query: str  # a key of QUERIES
    kinds: tuple[str, ...]  # the kinds its rows are saved as
    name: str
    reread: list[tuple[date, date]] = field(default_factory=list)  # read, then saved in one transaction
    older: list[tuple[date, date]] = field(default_factory=list)  # history not there yet, newest first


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


def _reread_from(covered: tuple[date, date]) -> date:
    """The quarter in which the last year read before begins."""
    first, last = covered
    start = max(FIRST_DAY, first, last - REREAD)
    return max(first, date(start.year, (start.month - 1) // 3 * 3 + 1, 1))


def _sales_plan(conn: sqlite3.Connection, county: str, query: str, kinds: dict[str, date | None], today: date,
                force: bool) -> _Plan:
    known = counties().get(county)
    plan = _Plan(county, query, tuple(kinds), known.name if known else county)
    covered = {kind: cache.coverage(conn, SALES_SOURCE, f"{county}:{kind}") for kind in kinds}
    due = [kind for kind, until in kinds.items() if _due(covered[kind], until, today, force)]
    if query == "land":
        # All or nothing: the unit of the sizes is decided on everything read in a run.
        if any(c is None for c in covered.values()):
            plan.reread = _quarters(FIRST_DAY, today)
        elif due:
            plan.reread = _quarters(min(_reread_from(covered[kind]) for kind in due), today)
        return plan
    (read,) = covered.values()
    if read is None:
        plan.older = _quarters(FIRST_DAY, today)[::-1]
        return plan
    if read[0] > FIRST_DAY:
        plan.older = _quarters(FIRST_DAY, read[0] - timedelta(days=1))[::-1]
    if due:
        plan.reread = _quarters(_reread_from(read), today)
    return plan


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
          force: bool) -> tuple[list[_Plan], list[_Series]]:
    """What to download: sales of the register and published series."""
    queries: dict[tuple[str, str], dict[str, date | None]] = {}
    flats: dict[str, date | None] = {}
    for county, kind, until in needed_property(conn):
        queries.setdefault((county, "land" if kind in LAND_KINDS else kind), {})[kind] = until
        if kind == "flat":
            flats[county] = until
    plans = [_sales_plan(conn, county, query, kinds, today, force) for (county, query), kinds in queries.items()]
    series = [
        s for s, until in _series_needed(conn, clients, flats)
        if _due(cache.coverage(conn, s.source, s.key), until, today, force)
    ]
    return plans, series


# ---------------------------------------------------------------------------- update


@dataclass
class PropertyReport:
    fetched: dict[str, int] = field(default_factory=dict)  # county name -> sales saved
    errors: dict[str, str] = field(default_factory=dict)  # "Rejestr cen: Kraków" -> Polish message
    series: int = 0  # values of GUS and Eurostat saved
    names: int = 0  # cadastral areas named
    gold: int = 0  # days of the NBP gold price saved, when asked for by the button of "Majątek"


Step = Callable[[str], None]  # called with the county's name before each download


def update_property(
    conn: sqlite3.Connection,
    today: date,
    *,
    clients: PropertyClients | None = None,
    force: bool = False,
    progress: Callable[[str, int, int], None] | None = None,  # (county's name, steps done, total steps)
) -> PropertyReport:
    """Bring the cache of public prices up to date; network trouble is recorded and reported, never raised.

    `force`: asked for by the user, so whatever was not read today is read again.
    """
    clients = clients or PropertyClients()
    report = PropertyReport()
    plans, series = _plan(conn, clients, today, force)
    total = sum(len(p.reread) + len(p.older) for p in plans) + len(series)
    done = 0

    def step(item: str) -> None:
        nonlocal done
        if progress:
            progress(item, done, total)
        done += 1

    for plan in plans:
        _update_sales(conn, plan, clients, report, step)
    gus_limit: str | None = None
    for one in series:
        step(one.item)
        try:
            if one.source == GUS_SOURCE and gus_limit:
                raise RateLimitError(gus_limit)
            _update_series(conn, one, today, report)
        except PropertyError as exc:
            if one.source == GUS_SOURCE and isinstance(exc, RateLimitError):
                gus_limit = str(exc)
            _failed(conn, one.source, one.key, one.label, exc, report)
    _update_names(conn, [p for p in plans if p.query == "flat"], clients, report, force)
    return report


def _failed(conn: sqlite3.Connection, source: str, key: str, label: str, error: PropertyError,
            report: PropertyReport) -> None:
    with conn:
        cache.record_error(conn, source, key, str(error))
    report.errors[label] = str(error)


_REGISTER_LABELS = {"flat": "", "garage": " (garaże)", "premises": " (lokale użytkowe)", "house": " (domy)",
                    "land": " (działki i grunty)"}


def _update_sales(conn: sqlite3.Connection, plan: _Plan, clients: PropertyClients, report: PropertyReport,
                  step: Step) -> None:
    """The range read again (all or nothing), then the missing history, each quarter saved as it arrives."""
    def read(start: date, end: date) -> list[Sale]:
        step(plan.name)
        return clients.sales(plan.county, start, end, plan.query)

    try:
        if plan.reread:
            sales = [sale for start, end in plan.reread for sale in read(start, end)]
            if not sales and _stored_sales(conn, plan) >= MIN_STORED:
                raise PropertyError(EMPTY_ANSWER.format(source="rejestr cen"))
            if plan.query == "land":
                sales = classify_land(sales)
            _save_sales(conn, plan, plan.reread[0][0], plan.reread[-1][1], sales, report)
        for start, end in plan.older:
            _save_sales(conn, plan, start, end, read(start, end), report)
    except PropertyError as exc:
        label = f"Rejestr cen{_REGISTER_LABELS[plan.query]}: {plan.name}"
        for kind in plan.kinds:
            _failed(conn, SALES_SOURCE, f"{plan.county}:{kind}", label, exc, report)


def _stored_sales(conn: sqlite3.Connection, plan: _Plan) -> int:
    """How many sales the range read again already has."""
    marks = ",".join("?" * len(plan.kinds))
    return conn.execute(
        f"SELECT COUNT(*) FROM property_sales WHERE county = ? AND kind IN ({marks}) AND date BETWEEN ? AND ?",
        (plan.county, *plan.kinds, plan.reread[0][0].isoformat(), plan.reread[-1][1].isoformat()),
    ).fetchone()[0]


def _save_sales(conn: sqlite3.Connection, plan: _Plan, start: date, end: date, sales: list[Sale] | None,
                report: PropertyReport) -> None:
    """Replace the sales of the days read; None (unusable) keeps what is stored, but the days count as read."""
    saved = 0
    with conn:
        for kind in plan.kinds:
            if sales is None:
                cache.record(conn, SALES_SOURCE, f"{plan.county}:{kind}", start, end)
                continue
            rows = [
                (plan.county, kind, s.date.isoformat(), s.price, s.area, s.place, s.object)
                for s in sales if s.kind == kind
            ]
            conn.execute(
                "DELETE FROM property_sales WHERE county = ? AND kind = ? AND date BETWEEN ? AND ?",
                (plan.county, kind, start.isoformat(), end.isoformat()),
            )
            conn.executemany(
                "INSERT INTO property_sales (county, kind, date, price, area, place, object) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", rows,
            )
            cache.record(conn, SALES_SOURCE, f"{plan.county}:{kind}", start, end)
            saved += len(rows)
    report.fetched[plan.name] = report.fetched.get(plan.name, 0) + saved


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


def _update_names(conn: sqlite3.Connection, plans: list[_Plan], clients: PropertyClients, report: PropertyReport,
                  force: bool) -> None:
    """Names for the areas the form can offer. Where the communes are city districts the areas have only numbers.

    Asked for after new sales, on the user's request, or when a county has none yet. A failure ends the run of names
    and is no error: the form then offers the communes alone.
    """
    areas: list[str] = []
    for plan in plans:
        if any(code.endswith(("_8", "_9")) for code in communes(plan.county)):
            continue
        if force or plan.name in report.fetched or not _has_names(conn, plan.county):
            areas += _unnamed_areas(conn, plan.county)
    for i, area in enumerate(dict.fromkeys(areas)):
        if i == NAMES_PER_RUN:
            break
        if i:
            clients.pause(NAME_PAUSE)
        try:
            name = clients.name(area)
        except PropertyError as exc:
            log.info("Names of cadastral areas stopped: %s", exc)
            break
        if name:
            with conn:
                conn.execute("INSERT OR REPLACE INTO property_places (code, name) VALUES (?, ?)", (area, name))
            report.names += 1
