"""The register of prices from notarial deeds (RCN), read from the files GUGiK publishes for whole voivodeships (D-160).

One Parquet file holds the units (`lokale`), buildings (`budynki`) or parcels (`dzialki`) of a voivodeship, all years,
and is made anew every day or so. GUGiK's map service (WFS) is no source: it withholds every sale without a place on the
map, which is whole years of most cities.

Only the code of the voivodeship leaves the computer. A file has up to 170 MB, so only the columns needed are
downloaded, in parts, and kept in memory while they are read. The file also holds addresses, notaries and places on the
map: they are never asked for. Of a sale only price, size, date, cadastral area, the use of a parcel and a hash of the
property are kept, and nothing of the file is ever logged or put in an error message.
"""

from __future__ import annotations

import io
import math
import re
import time
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date
from hashlib import blake2b
from statistics import median
from typing import TYPE_CHECKING, NamedTuple

from finance_analytics.market.http import http_get
from finance_analytics.sources.places import COUNTY_CODE, PLACE_CODE

if TYPE_CHECKING:
    import pyarrow as pa
    import pyarrow.parquet as pq

FILE_URL = ("https://opendata.geoportal.gov.pl/InneDane/latest_exports/rcn_transakcje_ceny/PARQUET/"
            "{voivodeship}_transakcje_ceny_{layer}.parquet")
HEADERS = {"User-Agent": "finance-analytics"}  # generic, no personal data

FIRST_DAY = date(2018, 1, 1)  # the register before it has too few sales to be worth keeping
TAIL = 256 * 1024  # the end of a file: its index and, in the files seen so far, room to spare
PART = 2_000_000  # bytes of one request
GAP = 64 * 1024  # columns closer than this are asked for together
CONNECTIONS = 4  # the server gives each about 0.3 MB a second
TRIES = 3
RETRY_PAUSE = 1.0
READ_ROWS = 50_000  # of a file at a time
BATCH = 10_000  # rows turned into Python objects at a time

# The register gives a parcel's size in hectares in most counties and in m2 in some: a median above this means m2.
LAND_M2_ABOVE = 20.0
LAND_SAMPLE = 10  # parcels needed to tell the unit

DEED, MARKET, SELLER = "tran_lokalny_id_iip", "tran_rodzaj_rynku", "tran_sprzedajacy"
PART_SOLD = "nier_udzial"
SECOND_HAND, PRIVATE = "rynekWtorny", "osobaFizyczna"
# A private seller stands for a second-hand sale only where the marked sales of the county do not contradict it.
PRIVATE_CHECKED = 30
PRIVATE_SHARE = 0.8


class PropertyError(RuntimeError):
    """A download that failed; its message is Polish and holds nothing of the answer."""


class RateLimitError(PropertyError):
    pass


class _Broken(PropertyError):
    """No connection or a fault of the server: worth another try."""


class Sale(NamedTuple):
    date: date
    price: float
    area: float | None  # m2; a parcel ('land') still in the unit of the register
    place: str
    object: int
    kind: str = "flat"
    arable: bool = False  # a parcel used as arable land that no plan turns into building land


@dataclass(frozen=True)
class Query:
    """One kind of question to the register; all of them ask for free-market sales of a whole property, or of places in
    a garage hall."""

    layer: str
    conditions: tuple[tuple[str, tuple[str, ...]], ...]  # (column, any of these values)
    object_field: str
    area_field: str | None
    price_fields: tuple[str, ...]  # of the property itself; else the price of a deed about this one thing
    part: float | None = None  # sold as a part of a unit, at most this large; None: only whole things
    single_only: bool = False  # keep only deeds about one thing: the price of others is for several
    unit: bool = False  # a unit in a building: second-hand only, and known by more than its id


def _units(*functions: str) -> Query:
    """Second-hand units in buildings: flats, garages, commercial premises."""
    return Query("lokale", (("lok_funkcja", functions),), "lok_id_lokalu", "lok_pow_uzyt",
                 ("lok_cena_brutto", "nier_cena_brutto"), unit=True)


QUERIES = {
    "flat": _units("mieszkalna"),
    "garage": _units("garaz"),
    # A place in a garage hall is sold as a part of the hall: "1/120", or "1250/79489" where the areas are the parts.
    # A half or a third is a garage for two or three, not a place (D-170).
    "parking": Query("lokale", (("lok_funkcja", ("garaz",)),), "lok_id_lokalu", None,
                     ("lok_cena_brutto", "nier_cena_brutto"), part=0.2, unit=True),
    "premises": _units("handlowoUslugowa", "biurowa"),
    "house": Query(
        "budynki", (("nier_rodzaj", ("nieruchomoscGruntowaZabudowana",)), ("bud_rodzaj", ("mieszkalny",))),
        "bud_id_budynku", None, (), single_only=True,
    ),
    # Plots and farmland come from one answer and are told apart by their size and use.
    "land": Query(
        "dzialki", (("nier_rodzaj", ("nieruchomoscGruntowaNiezabudowana",)),),
        "dzi_id_dzialki", "dzi_pow_ewid", ("dzi_cena_brutto", "nier_cena_brutto"), single_only=True,
    ),
}
_FREE_MARKET, _WHOLE = ("tran_rodzaj_trans", ("wolnyRynek",)), (PART_SOLD, ("1/1",))
_COLUMNS = {
    "lokale": {MARKET, SELLER, "lok_nr_kond", "lok_liczba_izb"},
    "budynki": set(),
    "dzialki": {"dzi_sposob_uzyt", "dzi_przezn_wmpzp"},
}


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
    "parking": _Limits(price=(1_000, 500_000)),
    "premises": _Limits(area=(5, 5_000), unit=(300, 100_000)),
    "house": _Limits(price=(30_000, 20_000_000)),
    "plot": _Limits(area=(200, 10_000), unit=(1, 20_000)),
    "farmland": _Limits(area=(10_000, math.inf), unit=(1_000, 1_000_000), per=10_000),
}

Moved = Callable[[float], None]  # called with the part of a file that is there, 0 to 1


def unreadable() -> PropertyError:
    return PropertyError("niezrozumiała odpowiedź serwera")


def request(get, url: str, params=None, *, headers: dict[str, str] | None = None, timeout: int = 90,
            fine: tuple[int, ...] = (200,)):
    """One request; anything but an answer with a `fine` status is a PropertyError."""
    try:
        response = get(url, params=params, headers=HEADERS | (headers or {}), timeout=timeout)
    except OSError as exc:  # every error of `requests` is one; its text may quote the whole request
        raise _Broken("brak połączenia z serwerem") from exc
    if response.status_code == 429:
        raise RateLimitError("wyczerpany limit zapytań serwera, spróbuj później")
    if response.status_code not in fine:
        error = _Broken if response.status_code >= 500 else PropertyError
        raise error(f"serwer odpowiedział błędem HTTP {response.status_code}")
    return response


# --------------------------------------------------------------------- a remote file


class _Pieces(io.RawIOBase):
    """A remote file of which some parts were downloaded; reading anything else is an error."""

    def __init__(self, size: int) -> None:
        self.size, self._at = size, 0
        self._parts: dict[int, bytes] = {}
        self._starts: list[int] = []

    def put(self, start: int, content: bytes) -> None:
        self._parts[start] = content
        self._starts = sorted(self._parts)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._at

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self._at = offset + {io.SEEK_SET: 0, io.SEEK_CUR: self._at, io.SEEK_END: self.size}[whence]
        return self._at

    def readinto(self, buffer) -> int:
        wanted, filled = min(len(buffer), max(self.size - self._at, 0)), 0
        while filled < wanted:
            before = bisect_right(self._starts, self._at) - 1
            start = self._starts[before] if before >= 0 else 0
            found = memoryview(self._parts.get(start, b""))[self._at - start:][:wanted - filled]
            if not found:
                raise OSError("a part that was not downloaded")
            buffer[filled:filled + len(found)] = found
            filled += len(found)
            self._at += len(found)
        return filled


class _Part(NamedTuple):
    start: int
    size: int  # of the whole file
    version: str | None
    content: bytes


def _download(get, url: str, asked: str) -> _Part:
    """The bytes `asked` for ('0-99', or '-99' for the last ones); all of them from a server that ignores the range."""
    for attempt in range(1, TRIES + 1):
        try:
            # Compressed on the way, the bytes would not be the ones the range means.
            answer = request(get, url, headers={"Range": f"bytes={asked}", "Accept-Encoding": "identity"},
                             fine=(200, 206))
            break
        except _Broken:
            if attempt == TRIES:
                raise
            time.sleep(RETRY_PAUSE * attempt)
    version = answer.headers.get("ETag")
    if answer.status_code == 200:
        return _Part(0, len(answer.content), version, answer.content)
    place = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", answer.headers.get("Content-Range", ""))
    if not place or int(place[2]) - int(place[1]) + 1 != len(answer.content):
        raise unreadable()
    return _Part(int(place[1]), int(place[3]), version, answer.content)


def _open(get, url: str, columns: set[str], moved: Moved) -> pq.ParquetFile:
    """The file with these columns downloaded: first its index, at the end, then the parts it says they are in."""
    import pyarrow.parquet as pq  # not needed to start the app (D-111)

    tail = _download(get, url, f"-{TAIL}")
    if tail.content[-4:] != b"PAR1":
        raise unreadable()
    index = int.from_bytes(tail.content[-8:-4], "little") + 8
    if index > tail.size:
        raise unreadable()
    if index > len(tail.content):
        tail = _download(get, url, f"-{index}")
    pieces = _Pieces(tail.size)
    pieces.put(tail.start, tail.content)
    # The index is read on its own and nothing is buffered ahead: the library would ask for bytes that are not here.
    file = pq.ParquetFile(pieces, metadata=pq.read_metadata(io.BytesIO(b"PAR1" + tail.content)), pre_buffer=False)
    if columns - set(file.schema_arrow.names):
        raise PropertyError("rejestr zmienił układ plików, potrzebna jest nowsza wersja aplikacji")

    parts = [(at, min(end, at + PART)) for start, end in _ranges(file.metadata, columns, tail.start)
             for at in range(start, end, PART)]
    total, there = sum(end - start for start, end in parts), 0
    pool = ThreadPoolExecutor(CONNECTIONS)
    try:
        for done in as_completed([pool.submit(_download, get, url, f"{a}-{b - 1}") for a, b in parts]):
            part = done.result()
            if (part.size, part.version) != (tail.size, tail.version):
                raise PropertyError("plik rejestru zmienił się w trakcie pobierania, spróbuj ponownie")
            pieces.put(part.start, part.content)
            there += len(part.content)
            moved(min(there / total, 1.0))
    finally:  # also when the page that shows the progress is closed
        pool.shutdown(wait=False, cancel_futures=True)
    return file


def _ranges(index: pq.FileMetaData, columns: set[str], stop: int) -> list[tuple[int, int]]:
    """Where in the file the columns are, neighbours together; nothing from `stop` on, which is there already."""
    found = []
    for group in range(index.num_row_groups):
        for column in range(index.num_columns):
            chunk = index.row_group(group).column(column)
            if chunk.path_in_schema in columns:
                start = min(at for at in (chunk.dictionary_page_offset, chunk.data_page_offset) if at)
                found.append((start, min(start + chunk.total_compressed_size, stop)))
    ranges: list[tuple[int, int]] = []
    for start, end in sorted(found):
        if start >= stop:
            break
        if ranges and start - ranges[-1][1] <= GAP:
            ranges[-1] = (ranges[-1][0], max(end, ranges[-1][1]))
        else:
            ranges.append((start, end))
    return ranges


# --------------------------------------------------------------------------- its sales


def fetch_sales(voivodeship: str, layer: str, wanted: Iterable[tuple[str, str]], until: date,
                moved: Moved = lambda part: None, *, get=http_get) -> dict[tuple[str, str], list[Sale]]:
    """The sales from 2018 to `until` that answer each (county, key of QUERIES) of `wanted`, all from one file.
    `moved` is called in the calling thread."""
    import pyarrow as pa

    wanted = list(wanted)
    if any(not COUNTY_CODE.fullmatch(county) or county[:2] != voivodeship for county, _ in wanted):
        raise PropertyError("nieprawidłowy kod powiatu")
    queries = [QUERIES[query] for _, query in wanted]
    columns = _COLUMNS[layer] | {"teryt", "dok_data", DEED, "tran_cena_brutto", _FREE_MARKET[0], PART_SOLD} | {
        name for q in queries for name in (*dict(q.conditions), q.object_field, q.area_field, *q.price_fields) if name}
    url = FILE_URL.format(voivodeship=voivodeship, layer=layer)
    try:
        rows = _rows_of(_open(get, url, columns, moved), sorted(columns), sorted({c for c, _ in wanted}), until)
        return {(county, query): _sales(_where(rows, "teryt", (county,)), query) for county, query in wanted}
    except (pa.ArrowException, OSError) as exc:
        raise unreadable() from exc


def _where(rows: pa.Table, column: str, values: tuple[str, ...]) -> pa.Table:
    import pyarrow as pa
    import pyarrow.compute as pc

    return rows.filter(pc.is_in(rows[column], value_set=pa.array(values, rows.schema.field(column).type)))


def _rows_of(file: pq.ParquetFile, columns: list[str], counties: list[str], until: date) -> pa.Table:
    """The rows of these counties in the years looked at, some at a time: a file has up to two million, and a Raspberry
    Pi little memory (R-020)."""
    import pyarrow as pa
    import pyarrow.compute as pc

    found = []
    for batch in file.iter_batches(READ_ROWS, columns=columns, use_threads=False):
        rows = _where(pa.Table.from_batches([batch]), "teryt", tuple(counties))
        found.append(rows.filter(pc.and_(pc.greater_equal(rows["dok_data"], pa.scalar(FIRST_DAY)),
                                         pc.less_equal(rows["dok_data"], pa.scalar(until)))))
    return pa.concat_tables(found) if found else file.schema_arrow.empty_table().select(columns)


def _second_hand(rows: pa.Table) -> pa.Table:
    """Second-hand sales. Many counties leave the market empty, some for years: a private seller then stands for it,
    unless the sales of the county that are marked say that private sellers there sell new ones too."""
    import pyarrow.compute as pc

    market, private = pc.fill_null(rows[MARKET], ""), pc.fill_null(pc.equal(rows[SELLER], PRIVATE), False)
    second, unmarked = pc.equal(market, SECOND_HAND), pc.equal(market, "")
    checked = pc.sum(pc.and_(private, pc.invert(unmarked))).as_py() or 0
    agree = pc.sum(pc.and_(private, second)).as_py() or 0
    if checked >= PRIVATE_CHECKED and agree < PRIVATE_SHARE * checked:
        return rows.filter(second)
    return rows.filter(pc.or_(second, pc.and_(unmarked, private)))


def _sales(rows: pa.Table, kind: str) -> list[Sale]:
    """The sales of one county that answer the query `kind`."""
    import pyarrow as pa

    query, found = QUERIES[kind], rows
    for column, values in (_FREE_MARKET, *query.conditions, *([] if query.part else [_WHOLE])):
        found = _where(found, column, values)
    if query.part:
        places = [0 < _fraction(sold) <= query.part for sold in found[PART_SOLD].to_pylist()]
        found = found.filter(pa.array(places, pa.bool_()))  # the type for a county without any
    # The price of a deed is the one of a flat only when nothing else was sold with it, a place in a garage neither.
    # A house stays one with its shed, so there only houses count, and only parcels among parcels.
    things = Counter((rows if query.unit else found)[DEED].to_pylist())
    if query.unit:
        found = _second_hand(found)
    return sales_from_rows((row for batch in found.to_batches(BATCH) for row in batch.to_pylist()), kind, things)


def _fraction(sold: str | None) -> float:
    """'1/4' -> 0.25; 0 for anything else."""
    parts = re.fullmatch(r"([0-9]+)\s*/\s*([0-9]+)", (sold or "").strip())
    return int(parts[1]) / int(parts[2]) if parts and int(parts[2]) else 0.0


def _positive(value: float | None) -> float | None:
    return float(value) if value is not None and value > 0 else None  # NaN is not above zero either


def _place(property_id: str) -> str:
    """'146512_8.1114.110_BUD.11_LOK' -> '146512_8.1114'."""
    head = ".".join(property_id.split(".")[:2])
    if PLACE_CODE.fullmatch(head):
        return head
    commune = head.partition(".")[0]
    return commune if PLACE_CODE.fullmatch(commune) else ""


def _object(property_id: str, row: dict, query: Query) -> int:
    """A hash that tells the same property sold again; 0: unknown.

    The id of a unit names only its building, so the size, floor and rooms are part of what makes it the same one. An id
    without a cadastral area ('7') is one that many have, and the one of a garage hall is shared by all its places."""
    if query.part or not _place(property_id):
        return 0
    known = [property_id]
    if query.unit:
        if _positive(row[query.area_field]) is None:
            return 0
        known += [str(row[column]) for column in (query.area_field, "lok_nr_kond", "lok_liczba_izb")]
    return int.from_bytes(blake2b("|".join(known).encode(), digest_size=8).digest(), "big", signed=True)


def _fits(price: float, area: float | None, limits: _Limits) -> bool:
    if not limits.price[0] <= price <= limits.price[1]:
        return False
    if limits.area is None:
        return True
    if area is None or not limits.area[0] <= area <= limits.area[1]:
        return False
    return limits.unit is None or limits.unit[0] <= price / area * limits.per <= limits.unit[1]


def sales_from_rows(rows: Iterable[dict], kind: str, things: Counter) -> list[Sale]:
    """Rows worth keeping: a price of this property and believable figures. `things`: how many each deed is about.
    Parcels (`kind` "land") are sorted out later, by `classify_land`, once the unit of their size is known."""
    return list(_kept(rows, kind, things))


def _kept(rows: Iterable[dict], kind: str, things: Counter) -> Iterator[Sale]:
    query, seen = QUERIES[kind], set()
    for row in rows:
        alone = bool(row[DEED]) and things[row[DEED]] == 1
        if query.single_only and not alone:
            continue
        price = next((found for name in query.price_fields if (found := _positive(row[name]))), None)
        if price is None and alone:
            price = _positive(row["tran_cena_brutto"])
        area = _positive(row[query.area_field]) if query.area_field else None
        if price is None or not (area if kind == "land" else _fits(price, area, LIMITS[kind])):
            continue
        property_id = (row[query.object_field] or "").strip()
        same, day = _object(property_id, row, query), row["dok_data"]
        if same:
            if (same, day, price) in seen:
                continue
            seen.add((same, day, price))
        arable = kind == "land" and (row["dzi_sposob_uzyt"] == "gruntyRolne"
                                     and "budow" not in (row["dzi_przezn_wmpzp"] or "").lower())
        yield Sale(day, price, area, _place(property_id), same, kind, arable)


def classify_land(sales: list[Sale]) -> list[Sale] | None:
    """Plots and farmland among parcels, sizes in m2. The unit is one for all of `sales`; None when there are too few
    parcels to tell it."""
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
