"""Public prices of property for the automatic values of "Majątek" (D-145), kept in a market cache.

Three sources, and only the county's code and the codes of cadastral areas ever leave the computer:
- RCN, the register of prices from notarial deeds (GUGiK, WFS): every sale of a flat in a county, a quarter of a year
  per request. The answer also holds addresses and notaries: only price, size, date, cadastral area and a hash of the
  flat's id are read, and nothing else is stored, logged or put in an error message;
- GUS Local Data Bank: quarterly median price per m2 of the county;
- Eurostat `prc_hpi_q`: the index of existing dwellings in Poland.
GUGiK's ULDK names the cadastral areas.

`fetch_log` says what is there: source 'rcn', key '<county>:<kind>', the days read (from 2018 on); 'gus_bdl', key
'<county>', and 'eurostat', key 'dwellings', whose `date_to` is the day they were read. A `date_to` 30 days old is due.
"""

from __future__ import annotations

import io
import logging
import sqlite3
import time
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from hashlib import blake2b
from typing import NamedTuple

from finance_analytics.market import cache
from finance_analytics.market.http import http_get
from finance_analytics.sources.places import COUNTY_CODE, PLACE_CODE, communes, counties

RCN_URL = "https://mapy.geoportal.gov.pl/wss/service/rcn"
GUS_URL = "https://bdl.stat.gov.pl/api/v1/data/by-unit/{unit}"
EUROSTAT_URL = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hpi_q"
ULDK_URL = "https://uldk.gugik.gov.pl/"
HEADERS = {"User-Agent": "finance-analytics"}  # generic, no personal data

SALES_SOURCE, GUS_SOURCE, EUROSTAT_SOURCE = "rcn", "gus_bdl", "eurostat"
SOURCES = (SALES_SOURCE, GUS_SOURCE, EUROSTAT_SOURCE)
EUROSTAT_KEY = "dwellings"
COUNTRY_SERIES = "eurostat:dwellings"

FIRST_DAY = date(2018, 1, 1)  # the register before it has too few sales to be worth the download
REFRESH_AFTER = timedelta(days=30)
REREAD = timedelta(days=365)  # deeds reach the register months late
PAGE_SIZE = 10_000
MAX_PAGES = 100
AREA_RANGE = (10.0, 400.0)
UNIT_PRICE_RANGE = (500.0, 100_000.0)
AREA_SALES_FOR_NAME = 15
NAMES_PER_RUN = 200
NAME_PAUSE = 0.1

# GUS variable ids of the median price per m2 of the secondary market: (first id of a quarter, its last month and day)
GUS_QUARTERS = ((633957, (3, 31)), (633972, (6, 30)), (633987, (9, 30)), (634002, (12, 31)))
GUS_BRACKETS = ("all", "0-40", "40-60", "60-80", "80+")
GUS_VARIABLES = {
    first + i: (bracket, end) for first, end in GUS_QUARTERS for i, bracket in enumerate(GUS_BRACKETS)
}

_FES = "http://www.opengis.net/fes/2.0"
_FIELDS = {
    "DOK_DATA", "LOK_CENA_BRUTTO", "NIER_CENA_BRUTTO", "TRAN_CENA_BRUTTO", "TRAN_LOKALNY_ID_IIP", "LOK_POW_UZYT",
    "LOK_ID_LOKALU",
}
log = logging.getLogger(__name__)


class PropertyError(RuntimeError):
    """A download that failed; its message is Polish and holds nothing of the answer."""


class RateLimitError(PropertyError):
    pass


class Sale(NamedTuple):
    date: date
    price: float
    area: float
    place: str
    object: int


SalesFetch = Callable[[str, date, date], list[Sale]]  # county, first day, last day
MediansFetch = Callable[[str], list[tuple[str, date, float]]]  # GUS unit -> (bracket, last day of quarter, zl/m2)
CountryFetch = Callable[[], list[tuple[date, float]]]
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


def _filter(county: str, start: date, end: date) -> str:
    """Free-market sales of whole second-hand flats of a county, deeds dated in [start, end]."""
    def condition(operator: str, name: str, value: str) -> str:
        return (f"<fes:{operator}><fes:ValueReference>{name}</fes:ValueReference>"
                f"<fes:Literal>{value}</fes:Literal></fes:{operator}>")

    conditions = [
        condition("PropertyIsEqualTo", "TERYT", county),
        condition("PropertyIsGreaterThanOrEqualTo", "DOK_DATA", start.isoformat()),
        condition("PropertyIsLessThan", "DOK_DATA", (end + timedelta(days=1)).isoformat()),
        condition("PropertyIsEqualTo", "TRAN_RODZAJ_TRANS", "wolnyRynek"),
        condition("PropertyIsEqualTo", "NIER_UDZIAL", "1/1"),
        condition("PropertyIsEqualTo", "LOK_FUNKCJA", "mieszkalna"),
        condition("PropertyIsEqualTo", "TRAN_RODZAJ_RYNKU", "rynekWtorny"),
    ]
    return f'<fes:Filter xmlns:fes="{_FES}"><fes:And>{"".join(conditions)}</fes:And></fes:Filter>'


def _parse_page(content: bytes) -> tuple[list[dict[str, str]], bool]:
    """The needed fields of every flat of one page, and whether the server says there is a next page."""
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


def _place(flat_id: str) -> str:
    """'146512_8.1114.110_BUD.11_LOK' -> '146512_8.1114'."""
    head = ".".join(flat_id.split(".")[:2])
    if PLACE_CODE.fullmatch(head):
        return head
    commune = head.partition(".")[0]
    return commune if PLACE_CODE.fullmatch(commune) else ""


def sales_from_rows(rows: list[dict[str, str]], start: date, end: date) -> list[Sale]:
    """Rows of the register worth keeping: a date in the range, a price of the flat, a believable size and price."""
    in_transaction = Counter(row.get("TRAN_LOKALNY_ID_IIP") for row in rows)
    sales, seen = [], set()
    for row in rows:
        try:
            day = date.fromisoformat(row.get("DOK_DATA", "")[:10])
        except ValueError:
            continue
        price = _number(row.get("LOK_CENA_BRUTTO")) or _number(row.get("NIER_CENA_BRUTTO"))
        transaction = row.get("TRAN_LOKALNY_ID_IIP")
        if price is None and transaction and in_transaction[transaction] == 1:
            price = _number(row.get("TRAN_CENA_BRUTTO"))
        area = _number(row.get("LOK_POW_UZYT"))
        if not (start <= day <= end) or price is None or area is None:
            continue
        if not (AREA_RANGE[0] <= area <= AREA_RANGE[1] and UNIT_PRICE_RANGE[0] <= price / area <= UNIT_PRICE_RANGE[1]):
            continue
        flat_id = row.get("LOK_ID_LOKALU", "")
        flat = _object_hash(flat_id)
        if flat:
            if (flat, day, price) in seen:
                continue
            seen.add((flat, day, price))
        sales.append(Sale(day, price, area, _place(flat_id), flat))
    return sales


def fetch_sales(county: str, start: date, end: date, *, get=http_get) -> list[Sale]:
    """Sales of flats of one county in [start, end], page by page."""
    if not COUNTY_CODE.fullmatch(county):
        raise PropertyError("nieprawidłowy kod powiatu")
    params = {
        "service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": "ms:lokale",
        "filter": _filter(county, start, end), "count": PAGE_SIZE,
    }
    rows: list[dict[str, str]] = []
    for _ in range(MAX_PAGES):
        response = _request(get, RCN_URL, {**params, "startIndex": len(rows)})
        page, more = _parse_page(response.content)
        rows += page
        if not page or (len(page) < PAGE_SIZE and not more):
            return sales_from_rows(rows, start, end)
    raise PropertyError("za dużo stron odpowiedzi")


def fetch_medians(unit: str, *, get=http_get) -> list[tuple[str, date, float]]:
    """Every quarterly median GUS has for a county, all years; 0 means it has none."""
    params = [("var-id", str(v)) for v in GUS_VARIABLES] + [("format", "json"), ("page-size", "100")]
    response = _request(get, GUS_URL.format(unit=unit), params)
    try:
        found = []
        for variable in response.json()["results"]:
            bracket, (month, day) = GUS_VARIABLES[int(variable["id"])]
            for value in variable["values"]:
                if value.get("val"):
                    found.append((bracket, date(int(value["year"]), month, day), float(value["val"])))
    except (ValueError, KeyError, TypeError) as exc:
        raise _unreadable() from exc
    return found


def _quarter_end(year: int, quarter: int) -> date:
    return (date(year + quarter // 4, quarter % 4 * 3 + 1, 1)) - timedelta(days=1)


def fetch_country(*, get=http_get) -> list[tuple[date, float]]:
    """The index of prices of existing dwellings in Poland (2015 = 100), by quarter."""
    params = {"format": "JSON", "geo": "PL", "purchase": "DW_EXST", "unit": "I15_Q"}
    response = _request(get, EUROSTAT_URL, params, timeout=60)
    try:
        data = response.json()
        if any(size != 1 for name, size in zip(data["id"], data["size"], strict=True) if name != "time"):
            raise _unreadable()
        values = data["value"]
        found = []
        for period, index in data["dimension"]["time"]["category"]["index"].items():
            value = values.get(str(index))
            if value is not None:
                year, quarter = period.split("-Q")
                found.append((_quarter_end(int(year), int(quarter)), float(value)))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise _unreadable() from exc
    if not found:
        raise _unreadable()
    return sorted(found)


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


# ------------------------------------------------------------------------ what is due


class Needed(NamedTuple):
    county: str
    kind: str
    until: date | None  # None: something there is still held; else the day the last one was sold


def needed_property(conn: sqlite3.Connection) -> list[Needed]:
    """Counties whose prices the automatically valued items of "Majątek" need."""
    rows = conn.execute(
        "SELECT county, kind, until FROM wealth_items WHERE side = 'asset' AND method = 'auto' AND kind = 'flat' "
        "AND county IS NOT NULL"
    ).fetchall()
    found: dict[tuple[str, str], date | None] = {}
    for county, kind, until in rows:
        sold = date.fromisoformat(until) if until else None
        key = (county, kind)
        previous = found.get(key, sold)
        found[key] = None if sold is None or previous is None else max(sold, previous)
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
    county: str
    kind: str
    name: str
    reread: list[tuple[date, date]] = field(default_factory=list)  # read again and replaced, in one transaction
    older: list[tuple[date, date]] = field(default_factory=list)  # history not there yet, newest first
    gus_unit: str | None = None  # set when the medians of GUS are due


def _stale(covered: tuple[date, date] | None, today: date, force: bool) -> bool:
    if covered is None:
        return True
    return covered[1] < today if force else today - covered[1] >= REFRESH_AFTER


def _plan(conn: sqlite3.Connection, today: date, force: bool) -> tuple[list[_Plan], bool]:
    """What to download, and whether the country's index is due."""
    plans, held_any, needed = [], False, needed_property(conn)
    for county, kind, until in needed:
        known = counties().get(county)
        plan = _Plan(county, kind, known.name if known else county)
        held = until is None or until > today
        held_any |= held
        covered = cache.coverage(conn, SALES_SOURCE, f"{county}:{kind}")
        if covered is None:
            plan.older = _quarters(FIRST_DAY, today)[::-1]
        else:
            first, last = covered
            if first > FIRST_DAY:
                plan.older = _quarters(FIRST_DAY, first - timedelta(days=1))[::-1]
            sold_later = not held and last < until  # one more read up to the sale
            if (held and _stale(covered, today, force)) or sold_later:
                start = max(FIRST_DAY, first, last - REREAD)
                start = max(first, date(start.year, (start.month - 1) // 3 * 3 + 1, 1))
                plan.reread = _quarters(start, today)
        gus = cache.coverage(conn, GUS_SOURCE, county)
        if known and (gus is None or (held and _stale(gus, today, force)) or (not held and gus[1] < until)):
            plan.gus_unit = known.gus_unit
        plans.append(plan)
    country = cache.coverage(conn, EUROSTAT_SOURCE, EUROSTAT_KEY)
    country_due = bool(needed) and (country is None or (held_any and _stale(country, today, force)))
    return plans, country_due


# ---------------------------------------------------------------------------- update


@dataclass
class PropertyReport:
    fetched: dict[str, int] = field(default_factory=dict)  # county name -> sales saved
    errors: dict[str, str] = field(default_factory=dict)  # "Rejestr cen: Kraków" -> Polish message
    series: int = 0  # values of GUS and Eurostat saved
    names: int = 0  # cadastral areas named


Step = Callable[[str], None]  # called with the county's name before each download


def update_property(
    conn: sqlite3.Connection,
    today: date,
    *,
    clients: PropertyClients | None = None,
    force: bool = False,
    progress: Callable[[str, int, int], None] | None = None,  # (county's name, steps done, total steps)
) -> PropertyReport:
    """Bring the cache of property prices up to date; network trouble is recorded and reported, never raised.

    `force`: asked for by the user, so whatever was not read today is read again.
    """
    clients = clients or PropertyClients()
    report = PropertyReport()
    plans, country_due = _plan(conn, today, force)
    total = sum(len(p.reread) + len(p.older) + (p.gus_unit is not None) for p in plans) + country_due
    done = 0

    def step(item: str) -> None:
        nonlocal done
        if progress:
            progress(item, done, total)
        done += 1

    gus_limit: str | None = None
    for plan in plans:
        _update_sales(conn, plan, clients, report, step)
        if plan.gus_unit is None:
            continue
        step(plan.name)
        try:
            if gus_limit:
                raise RateLimitError(gus_limit)
            _update_medians(conn, plan, today, clients, report)
        except PropertyError as exc:
            if isinstance(exc, RateLimitError):
                gus_limit = str(exc)
            _failed(conn, GUS_SOURCE, plan.county, f"GUS, ceny mieszkań: {plan.name}", exc, report)
    if country_due:
        step("Polska")
        try:
            _update_country(conn, today, clients, report)
        except PropertyError as exc:
            _failed(conn, EUROSTAT_SOURCE, EUROSTAT_KEY, "Eurostat, ceny mieszkań", exc, report)
    _update_names(conn, plans, clients, report, force)
    return report


def _failed(conn: sqlite3.Connection, source: str, key: str, label: str, error: PropertyError,
            report: PropertyReport) -> None:
    with conn:
        cache.record_error(conn, source, key, str(error))
    report.errors[label] = str(error)


def _update_sales(conn: sqlite3.Connection, plan: _Plan, clients: PropertyClients, report: PropertyReport,
                  step: Step) -> None:
    """The last year again (all or nothing), then the missing history, each quarter saved as it arrives."""
    key, label = f"{plan.county}:{plan.kind}", f"Rejestr cen: {plan.name}"
    try:
        if plan.reread:
            sales = []
            for start, end in plan.reread:
                step(plan.name)
                sales += clients.sales(plan.county, start, end)
            _save_sales(conn, plan, plan.reread[0][0], plan.reread[-1][1], sales, report)
        for start, end in plan.older:
            step(plan.name)
            _save_sales(conn, plan, start, end, clients.sales(plan.county, start, end), report)
    except PropertyError as exc:
        _failed(conn, SALES_SOURCE, key, label, exc, report)


def _save_sales(conn: sqlite3.Connection, plan: _Plan, start: date, end: date, sales: list[Sale],
                report: PropertyReport) -> None:
    with conn:
        conn.execute(
            "DELETE FROM property_sales WHERE county = ? AND kind = ? AND date BETWEEN ? AND ?",
            (plan.county, plan.kind, start.isoformat(), end.isoformat()),
        )
        conn.executemany(
            "INSERT INTO property_sales (county, kind, date, price, area, place, object) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(plan.county, plan.kind, s.date.isoformat(), s.price, s.area, s.place, s.object) for s in sales],
        )
        cache.record(conn, SALES_SOURCE, f"{plan.county}:{plan.kind}", start, end)
    report.fetched[plan.name] = report.fetched.get(plan.name, 0) + len(sales)


def _update_medians(conn: sqlite3.Connection, plan: _Plan, today: date, clients: PropertyClients,
                    report: PropertyReport) -> None:
    rows = clients.medians(plan.gus_unit)
    prefix = f"gus:flat:{plan.county}:"
    with conn:
        conn.executemany("DELETE FROM price_series WHERE series = ?", [(prefix + b,) for b in GUS_BRACKETS])
        conn.executemany(
            "INSERT OR REPLACE INTO price_series (series, date, value) VALUES (?, ?, ?)",
            [(prefix + bracket, day.isoformat(), value) for bracket, day, value in rows],
        )
        cache.record(conn, GUS_SOURCE, plan.county, FIRST_DAY, today)
    report.series += len(rows)


def _update_country(conn: sqlite3.Connection, today: date, clients: PropertyClients, report: PropertyReport) -> None:
    rows = clients.country()
    with conn:
        conn.execute("DELETE FROM price_series WHERE series = ?", (COUNTRY_SERIES,))
        conn.executemany(
            "INSERT INTO price_series (series, date, value) VALUES (?, ?, ?)",
            [(COUNTRY_SERIES, day.isoformat(), value) for day, value in rows],
        )
        cache.record(conn, EUROSTAT_SOURCE, EUROSTAT_KEY, FIRST_DAY, today)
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
