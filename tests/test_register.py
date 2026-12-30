"""The files of the register of prices (D-160): made here, served by a fake server; every value is made up."""

from __future__ import annotations

import io
import re
from datetime import date

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from finance_analytics.market import register
from finance_analytics.market.register import PropertyError, classify_land, fetch_sales

UNTIL = date(2026, 11, 16)
SECRET = "ul. Zmyślona 1"
TEXT, NUMBER, WHOLE = pa.string(), pa.float64(), pa.int16()
COMMON = {
    "teryt": TEXT, "tran_lokalny_id_iip": TEXT, "tran_rodzaj_trans": TEXT, "tran_rodzaj_rynku": TEXT,
    "tran_sprzedajacy": TEXT, "tran_cena_brutto": NUMBER, "dok_data": pa.date32(), "dok_tworca": TEXT,
    "nier_rodzaj": TEXT, "nier_udzial": TEXT, "nier_cena_brutto": NUMBER,
}
COLUMNS = {
    "lokale": {**COMMON, "lok_id_lokalu": TEXT, "lok_funkcja": TEXT, "lok_liczba_izb": WHOLE, "lok_nr_kond": WHOLE,
               "lok_pow_uzyt": NUMBER, "lok_cena_brutto": NUMBER, "lok_adres": TEXT, "geometry": pa.binary()},
    "budynki": {**COMMON, "bud_id_budynku": TEXT, "bud_rodzaj": TEXT, "bud_adres": TEXT},
    "dzialki": {**COMMON, "dzi_id_dzialki": TEXT, "dzi_pow_ewid": NUMBER, "dzi_cena_brutto": NUMBER,
                "dzi_sposob_uzyt": TEXT, "dzi_przezn_wmpzp": TEXT, "dzi_adres": TEXT},
}


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(register, "RETRY_PAUSE", 0)


def deed(number, **fields):
    return {"teryt": "1465", "tran_lokalny_id_iip": f"deal-{number}", "tran_rodzaj_trans": "wolnyRynek",
            "tran_rodzaj_rynku": "rynekWtorny", "tran_sprzedajacy": "osobaFizyczna", "nier_udzial": "1/1",
            "dok_data": date(2026, 2, 10), "dok_tworca": "Notariusz Zmyślony", **fields}


def flat(number=1, **fields):
    return deed(number, **{
        "lok_id_lokalu": f"146512_8.1114.110_BUD.{number}_LOK", "lok_funkcja": "mieszkalna", "lok_pow_uzyt": 50,
        "lok_cena_brutto": 500000, "lok_nr_kond": 2, "lok_liczba_izb": 3, "lok_adres": SECRET, **fields})


def house(number=1, **fields):
    return deed(number, **{"nier_rodzaj": "nieruchomoscGruntowaZabudowana", "bud_rodzaj": "mieszkalny",
                           "bud_id_budynku": f"146512_8.1114.{number}_BUD", "tran_cena_brutto": 650000, **fields})


def parcel(number, size, price=100000, **fields):
    return deed(number, **{"nier_rodzaj": "nieruchomoscGruntowaNiezabudowana", "dzi_pow_ewid": size,
                           "dzi_id_dzialki": f"146512_8.1114.{number}/1", "dzi_sposob_uzyt": "inne",
                           "tran_cena_brutto": price, **fields})


def file_of(rows, layer="lokale", *, without=(), group=None, **options):
    columns = {name: kind for name, kind in COLUMNS[layer].items() if name not in without}
    table = pa.table({name: pa.array([row.get(name) for row in rows], kind) for name, kind in columns.items()})
    out = io.BytesIO()
    pq.write_table(table, out, row_group_size=group or max(len(rows), 1), **options)
    return out.getvalue()


class Response:
    def __init__(self, content, status=200, **headers):
        self.content, self.status_code, self.headers = content, status, headers


class Server:
    """Answers requests for a part of one file, as the real one does. `spoil(number of the request, response)`."""

    def __init__(self, content, spoil=None):
        self.file, self.spoil, self.calls, self.sent = content, spoil, [], b""

    def get(self, url, params, headers, timeout):
        assert headers["User-Agent"] == "finance-analytics" and headers["Accept-Encoding"] == "identity"
        assert params is None
        self.calls.append((url, headers["Range"]))
        first, last = re.fullmatch(r"bytes=(\d*)-(\d+)", headers["Range"]).groups()
        size = len(self.file)
        start, end = (int(first), min(int(last), size - 1)) if first else (max(size - int(last), 0), size - 1)
        content = self.file[start:end + 1]
        self.sent += content
        response = Response(content, 206, **{"Content-Range": f"bytes {start}-{end}/{size}", "ETag": '"a"'})
        return self.spoil(len(self.calls), response) if self.spoil else response


def fetch(rows, kind="flat", county="1465", **options):
    layer = register.QUERIES[kind].layer
    return fetch_sales(county[:2], layer, [(county, kind)], UNTIL, get=Server(file_of(rows, layer)).get,
                       **options)[county, kind]


# ------------------------------------------------------------------------------- which rows count


def test_a_sale_keeps_price_size_date_area_and_a_hash_only():
    (sale,) = fetch([flat(7, lok_cena_brutto=600000, lok_pow_uzyt=40.5)])
    assert sale[:4] == (date(2026, 2, 10), 600000.0, 40.5, "146512_8.1114")
    assert sale.object != 0 and isinstance(sale.object, int) and sale.kind == "flat"
    assert "Zmyśl" not in repr(sale)


@pytest.mark.parametrize("other", [
    {"teryt": "1466"}, {"tran_rodzaj_trans": "przetarg"}, {"nier_udzial": "1/2"}, {"lok_funkcja": "garaz"},
    {"tran_rodzaj_rynku": "rynekPierwotny"}, {"dok_data": date(2017, 12, 31)}, {"dok_data": date(2026, 11, 17)},
    {"dok_data": date(9200, 1, 1)}, {"dok_data": None}, {"lok_pow_uzyt": 9}, {"lok_pow_uzyt": 401},
    {"lok_pow_uzyt": None}, {"lok_pow_uzyt": float("nan")}, {"lok_cena_brutto": 20000},
    {"lok_cena_brutto": 6_000_000}, {"lok_cena_brutto": float("inf")},  # 400 and 120 000 zl per m2
])
def test_other_rows_and_those_that_cannot_be_right_are_left_out(other):
    assert fetch([flat(1, **other)]) == []


def test_the_price_of_the_flat_then_of_the_property_then_of_a_deed_about_one_unit():
    sales = fetch([
        flat(1, lok_cena_brutto=None),  # no price at all
        flat(2, lok_cena_brutto=None, nier_cena_brutto=410000),
        flat(3, lok_cena_brutto=0, tran_cena_brutto=420000),
        flat(4, lok_cena_brutto=None, tran_cena_brutto=900000, tran_lokalny_id_iip="two"),
        flat(5, lok_cena_brutto=None, tran_cena_brutto=900000, tran_lokalny_id_iip="two"),
        flat(6, lok_cena_brutto=None, tran_cena_brutto=430000, tran_lokalny_id_iip=None),
    ])
    assert sorted(s.price for s in sales) == [410000, 420000]


def test_the_price_of_a_deed_with_a_place_in_a_garage_is_not_the_one_of_the_flat():
    garage = flat(9, lok_funkcja="garaz", nier_udzial="1/80", tran_lokalny_id_iip="deal-1")
    assert fetch([flat(1, lok_cena_brutto=None, tran_cena_brutto=450000), garage]) == []


def test_the_same_sale_twice_counts_once_but_a_resale_counts_again():
    sales = fetch([flat(1), flat(1), flat(1, dok_data=date(2026, 3, 10))])
    assert [s.date.month for s in sales] == [2, 3] and sales[0].object == sales[1].object


def test_flats_of_one_building_are_told_apart_by_size_floor_and_rooms():
    building = {"lok_id_lokalu": "146512_8.1114.110_BUD.1_LOK"}
    sales = fetch([flat(1, **building), flat(2, **building, lok_pow_uzyt=51), flat(3, **building, lok_nr_kond=None),
                   flat(4, **building, lok_liczba_izb=2), flat(5, **building, dok_data=date(2026, 3, 1))])
    assert len({s.object for s in sales}) == 4 and sales[0].object == sales[4].object


def test_an_id_that_does_not_say_where_tells_nothing():
    sales = fetch([flat(1, lok_id_lokalu="7"), flat(2, lok_id_lokalu=None)])
    assert [(s.object, s.place) for s in sales] == [(0, ""), (0, "")]


# ------------------------------------------------------------------------------- the market left empty


def unmarked(number, **fields):
    return flat(number, tran_rodzaj_rynku=None, **fields)


def test_without_a_market_a_private_seller_stands_for_a_second_hand_sale():
    rows = [unmarked(1), unmarked(2, tran_sprzedajacy="osobaPrawna"), unmarked(3, tran_sprzedajacy=None)]
    assert [s.place for s in fetch(rows)] == ["146512_8.1114"]


@pytest.mark.parametrize(("new", "old", "counted"), [
    (7, 23, False),  # 77% of the private sellers that are marked sold second-hand
    (6, 24, True),  # 80%
    (20, 9, True),  # 29: too few to say
])
def test_unless_the_marked_sales_of_the_county_contradict_it(new, old, counted):
    marked = [flat(i, tran_rodzaj_rynku="rynekPierwotny") for i in range(new)]
    marked += [flat(100 + i) for i in range(old)]
    assert len(fetch([*marked, unmarked(999)])) == old + counted


# ------------------------------------------------------------------------------- the other kinds


def test_garages_need_no_size():
    garage = {"lok_funkcja": "garaz", "lok_cena_brutto": 45000}
    sales = fetch([
        flat(1, **garage, lok_pow_uzyt=None), flat(2, **garage | {"lok_pow_uzyt": 16}),
        flat(3, **garage | {"lok_cena_brutto": 900}), flat(4, **garage | {"lok_cena_brutto": 600000}),
    ], "garage")
    assert [(s.price, s.area, s.kind) for s in sales] == [(45000, None, "garage"), (45000, 16, "garage")]
    assert sales[0].object == 0 != sales[1].object  # without a size it cannot be told from its neighbours


def test_places_in_a_garage_hall_are_sold_as_small_parts_of_it():
    """D-170: the id and the size are those of the hall, so neither tells one place from another."""
    place = {"lok_funkcja": "garaz", "lok_id_lokalu": "146512_8.1114.110_BUD.9_LOK", "lok_pow_uzyt": 900}
    sold = {1: "1/120", 2: "1250/79489", 3: "1/5", 4: " 2 / 60 "}
    others = {5: "1/1", 6: "1/2", 7: "1/4", 8: None, 9: "", 10: "-/-", 11: "1/0", 12: "0/80", 13: "12/80 cz."}
    rows = [flat(n, **place, nier_udzial=part, lok_cena_brutto=40000 + n) for n, part in (sold | others).items()]
    rows += [flat(20, **place, nier_udzial="1/80", tran_rodzaj_rynku="rynekPierwotny"),
             flat(21, nier_udzial="1/80")]  # a part of a flat
    sales = fetch(rows, "parking")
    assert [(s.price, s.area, s.object, s.kind) for s in sales] == [(40000 + n, None, 0, "parking") for n in sold]
    assert {s.place for s in sales} == {"146512_8.1114"}
    assert [s.price for s in fetch(rows, "garage")] == [40005]
    assert fetch([flat(1)], "parking") == []


def test_the_price_of_a_place_sold_with_a_flat():
    place = {"lok_funkcja": "garaz", "nier_udzial": "1/80", "tran_lokalny_id_iip": "deal-1"}
    both = [flat(1), flat(2, **place, lok_cena_brutto=None, tran_cena_brutto=540000)]
    assert fetch(both, "parking") == []  # only the price of the whole deed is known
    assert [s.price for s in fetch([flat(1), flat(2, **place, lok_cena_brutto=40000)], "parking")] == [40000]


def test_premises_are_shops_or_offices_with_a_price_per_m2():
    sales = fetch([
        flat(1, lok_funkcja="handlowoUslugowa", lok_pow_uzyt=80), flat(2, lok_funkcja="biurowa"),
        flat(3, lok_funkcja="biurowa", lok_pow_uzyt=None), flat(4, lok_funkcja="biurowa", lok_cena_brutto=10000),
    ], "premises")
    assert [(s.price, s.area, s.kind) for s in sales] == [(500000, 80, "premises"), (500000, 50, "premises")]


def test_houses_are_priced_by_a_deed_about_one_house():
    sales = fetch([
        house(1, tran_rodzaj_rynku=None, tran_sprzedajacy="osobaPrawna"),
        house(8, bud_rodzaj="gospodarczy", tran_lokalny_id_iip="deal-1"),  # its shed
        house(2, tran_lokalny_id_iip="two"), house(3, tran_lokalny_id_iip="two"),
        house(4, tran_cena_brutto=20000), house(5, nier_rodzaj="nieruchomoscLokalowa"),
    ], "house")
    assert [(s.price, s.area, s.place, s.kind) for s in sales] == [(650000, None, "146512_8.1114", "house")]
    assert sales[0].object != 0


def parcels(scale):
    """Ten plots of 1000 m2 and then the cases; sizes written as hectares times `scale`."""
    field = {"dzi_sposob_uzyt": "gruntyRolne"}
    return [
        *(parcel(i, 0.1 * scale) for i in range(10)),
        parcel(20, 2 * scale, 120000, **field),
        parcel(21, 2 * scale, 130000, **field, dzi_przezn_wmpzp="teren zabudowy mieszkaniowej"),  # 2 ha: no plot
        parcel(22, 0.3 * scale, 90000, **field),  # arable but under 1 ha: a plot
        parcel(23, 0.01 * scale, 9000),  # 100 m2
        parcel(24, 0.1 * scale, tran_lokalny_id_iip="two"), parcel(25, 0.1 * scale, tran_lokalny_id_iip="two"),
        parcel(26, None),
    ]


@pytest.mark.parametrize("scale", [1, 10000])
def test_parcels_split_into_plots_and_farmland_in_either_unit(scale):
    sales = fetch(parcels(scale), "land")
    assert all(s.kind == "land" for s in sales) and len(sales) == 14  # the two of one deed are left out
    found = classify_land(sales)
    assert [(s.kind, s.area) for s in found if s.kind == "farmland"] == [("farmland", 20000)]
    assert sorted(s.area for s in found if s.kind == "plot") == [1000] * 10 + [3000]


def test_too_few_parcels_to_tell_the_unit():
    assert classify_land(fetch(parcels(1)[:9], "land")) is None


# ------------------------------------------------------------------------------- the download


def test_one_file_answers_for_every_county_and_kind():
    rows = [flat(1), flat(2, teryt="1463"), flat(3, lok_funkcja="garaz", lok_cena_brutto=40000), flat(4, teryt="1462")]
    server = Server(file_of(rows, group=2))
    wanted = [("1465", "flat"), ("1465", "garage"), ("1463", "flat"), ("1401", "flat")]
    found = fetch_sales("14", "lokale", wanted, UNTIL, get=server.get)
    assert {key: len(sales) for key, sales in found.items()} == dict(zip(wanted, (1, 1, 1, 0), strict=True))
    assert {url for url, _ in server.calls} == {register.FILE_URL.format(voivodeship="14", layer="lokale")}


def test_only_the_columns_needed_are_downloaded(monkeypatch):
    rows = [flat(i, geometry=b"MAP" * 50) for i in range(60)]
    content = file_of(rows, group=25, compression="none", write_statistics=False)
    index = int.from_bytes(content[-8:-4], "little") + 8
    monkeypatch.setattr(register, "TAIL", index)
    monkeypatch.setattr(register, "GAP", 0)
    monkeypatch.setattr(register, "PART", 300)
    server, shown = Server(content), []
    assert len(ask(server, shown.append)) == 60
    for text in (SECRET, "Notariusz", "MAP"):
        assert text.encode() in content and text.encode() not in server.sent
    assert len(server.calls) > 10 and len(server.sent) < len(content)
    assert shown == sorted(shown) and shown[-1] == 1 and len(shown) == len(server.calls) - 1


def test_an_index_longer_than_expected_is_asked_for_again(monkeypatch):
    monkeypatch.setattr(register, "TAIL", 100)
    assert len(fetch([flat(1), flat(2)])) == 2


def test_a_server_that_sends_the_whole_file_is_fine_too():
    content = file_of([flat(1)])
    server = Server(content, lambda number, response: Response(content))
    assert len(fetch_sales("14", "lokale", [("1465", "flat")], UNTIL, get=server.get)["1465", "flat"]) == 1
    assert len(server.calls) == 1


def small_parts(monkeypatch):
    monkeypatch.setattr(register, "TAIL", 5000)
    monkeypatch.setattr(register, "PART", 500)
    return file_of([flat(i) for i in range(300)], group=100)


def ask(server, moved=lambda part: None):
    return fetch_sales("14", "lokale", [("1465", "flat")], UNTIL, moved, get=server.get)["1465", "flat"]


def test_a_part_that_failed_is_asked_for_again(monkeypatch):
    def spoil(number, response):
        if number == 3:
            raise ConnectionError("... the whole url ...")
        return Response(b"", 503) if number == 5 else response

    assert len(ask(Server(small_parts(monkeypatch), spoil))) == 300


def test_a_file_replaced_half_way_is_not_mixed_with_the_old_one(monkeypatch):
    def spoil(number, response):
        response.headers["ETag"] = '"b"' if number > 4 else '"a"'
        return response

    with pytest.raises(PropertyError, match="zmienił się w trakcie"):
        ask(Server(small_parts(monkeypatch), spoil))


def test_closing_the_page_stops_the_download(monkeypatch):
    class Closed(BaseException):
        pass

    def moved(part):
        raise Closed

    server = Server(small_parts(monkeypatch))
    with pytest.raises(Closed):
        ask(server, moved)
    assert len(server.calls) < 40


@pytest.mark.parametrize(("response", "message", "tries"), [
    (Response(b"<html>ul. Zmyslona"), "niezrozumiała", 1),
    (Response(b"ul. Zmyslona" + b"\xff\xff\xff\x7fPAR1"), "niezrozumiała", 1),
    (Response(b"ul. Zmyslona" * 9 + b"\x20\x00\x00\x00PAR1"), "niezrozumiała", 1),
    (Response(b"abc", 206, **{"Content-Range": "bytes 0-99/100"}), "niezrozumiała", 1),
    (Response(b"abc", 206), "niezrozumiała", 1),
    (Response(b"", 503), "HTTP 503", 3),
    (Response(b"", 404), "HTTP 404", 1),
    (Response(b"", 429), "limit", 1),
])
def test_errors_are_polish_and_hold_nothing_of_the_answer(response, message, tries):
    server = Server(b"x", lambda number, _: response)
    with pytest.raises(PropertyError, match=message) as error:
        ask(server)
    assert "Zmyslona" not in str(error.value) and len(server.calls) == tries


def test_no_connection():
    calls = []

    def get(url, **options):
        calls.append(url)
        raise ConnectionError("... the whole url ...")

    with pytest.raises(PropertyError, match="brak połączenia") as error:
        fetch_sales("14", "lokale", [("1465", "flat")], UNTIL, get=get)
    assert "url" not in str(error.value) and len(calls) == 3


def test_a_file_without_a_needed_column_asks_for_a_newer_app():
    server = Server(file_of([flat(1)], without=("lok_pow_uzyt",)))
    with pytest.raises(PropertyError, match="nowsza wersja aplikacji"):
        ask(server)


@pytest.mark.parametrize("county", ["1465/../x", "146", "3064"])
def test_only_counties_of_the_voivodeship_are_asked_for(county):
    server = Server(b"")
    with pytest.raises(PropertyError, match="kod powiatu"):
        fetch_sales("14", "lokale", [(county, "flat")], UNTIL, get=server.get)
    assert server.calls == []


def test_a_file_without_rows():
    assert fetch([]) == []
