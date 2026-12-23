"""Property prices (D-145): the register, GUS, Eurostat and ULDK, all faked; every value below is made up."""

from __future__ import annotations

import json
from contextlib import closing
from datetime import UTC, date, datetime, timedelta

import pytest
from conftest import go_online

from finance_analytics import reports
from finance_analytics.config import Settings
from finance_analytics.db import connect, migrate
from finance_analytics.market import auto, cache
from finance_analytics.market import property as rcn
from finance_analytics.market.network import OfflineError
from finance_analytics.market.property import PropertyClients, PropertyError, Sale, update_property
from finance_analytics.market.update import update_market, update_property_prices
from finance_analytics.portfolio.valuation import data_version
from finance_analytics.sources.reset import ResetChoice, reset_data

TODAY = date(2026, 11, 16)
QUARTERS_SINCE_2018 = 36  # 2018 Q1 to 2026 Q4


@pytest.fixture
def settings(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    settings.data_dir.mkdir()
    with closing(connect(settings.db_path)) as conn:
        migrate(conn)
    return settings


@pytest.fixture
def conn(settings):
    with closing(connect(settings.db_path)) as c:
        yield c


def add_item(conn, item="flat", county="1061", until=None):
    with conn:
        conn.execute(
            "INSERT INTO wealth_items (id, side, name, kind, currency, share, since, until, method, county, area) "
            "VALUES (?, 'asset', ?, 'flat', 'PLN', 1, '2020-01-01', ?, 'auto', ?, 50)",
            (item, item, until, county),
        )


# ---------------------------------------------------------------- the register


def member(**fields):
    body = []
    for name, value in fields.items():
        if name == "DOK_DATA":
            value = f"<gml:TimeInstant><gml:timePosition>{value}</gml:timePosition></gml:TimeInstant>"
        body.append(f"<ms:{name}>{value}</ms:{name}>")
    return f"<wfs:member><ms:lokale><ms:LOK_ADRES>ul. Zmyślona 1</ms:LOK_ADRES>{''.join(body)}</ms:lokale></wfs:member>"


def collection(*members, extra=""):
    return (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<wfs:FeatureCollection xmlns:ms='http://mapserver.gis.umn.edu/mapserver' "
        "xmlns:gml='http://www.opengis.net/gml/3.2' xmlns:wfs='http://www.opengis.net/wfs/2.0' "
        f"{extra}>{''.join(members)}</wfs:FeatureCollection>"
    ).encode()


def flat(number=1, *, day="2026-02-10", price=500000, area=50, deal=None, **more):
    fields = {
        "TRAN_LOKALNY_ID_IIP": deal or f"deal-{number}", "DOK_DATA": day, "LOK_POW_UZYT": area,
        "LOK_ID_LOKALU": f"146512_8.1114.110_BUD.{number}_LOK", "LOK_CENA_BRUTTO": price,
    }
    fields.update(more)
    return member(**fields)


class Response:
    def __init__(self, content=b"", status=200):
        self.content, self.status_code = content, status
        self.text = content.decode()

    def json(self):
        return json.loads(self.content)


def serve(*responses):
    calls = []

    def get(url, params, headers, timeout):
        assert headers == {"User-Agent": "finance-analytics"}
        calls.append((url, params))
        return responses[min(len(calls), len(responses)) - 1]

    return get, calls


def fetch(*members):
    get, _ = serve(Response(collection(*members)))
    return rcn.fetch_sales("1465", date(2026, 1, 1), date(2026, 3, 31), get=get)


def test_a_sale_keeps_price_size_date_area_and_a_hash_only():
    (sale,) = fetch(flat(7, price=600000, area="40.5"))
    assert sale[:4] == (date(2026, 2, 10), 600000.0, 40.5, "146512_8.1114")
    assert sale.object != 0 and isinstance(sale.object, int) and sale.kind == "flat"


def test_the_filter_asks_for_free_market_sales_of_whole_second_hand_flats():
    get, calls = serve(Response(collection()))
    rcn.fetch_sales("1465", date(2026, 1, 1), date(2026, 3, 31), get=get)
    (url, params), = calls
    assert url == rcn.RCN_URL and params["count"] == 10000 and params["startIndex"] == 0
    for text in ("TERYT", "1465", "2026-01-01", "2026-04-01", "wolnyRynek", "1/1", "mieszkalna", "rynekWtorny"):
        assert f">{text}<" in params["filter"]


def test_the_price_of_the_flat_then_of_the_property_then_of_a_single_row_transaction():
    sales = fetch(
        flat(1, price=""),  # no price at all: dropped below, its own transaction has none
        flat(2, price="", NIER_CENA_BRUTTO=410000),
        flat(3, price="0", TRAN_CENA_BRUTTO=420000),
        flat(4, price="", TRAN_CENA_BRUTTO=900000, deal="two"),
        flat(5, price="", TRAN_CENA_BRUTTO=900000, deal="two"),
    )
    assert sorted(s.price for s in sales) == [410000, 420000]


@pytest.mark.parametrize(
    "bad",
    [
        {"day": "2025-12-31"}, {"day": "9200-01-01"}, {"day": "unknown"}, {"area": 9}, {"area": 401},
        {"area": ""}, {"price": 20000}, {"price": 6_000_000},  # 400 and 120000 zl per m2
    ],
)
def test_rows_that_cannot_be_right_are_dropped(bad):
    assert fetch(flat(1, **bad)) == []


def test_the_same_sale_twice_counts_once_but_a_resale_counts_again():
    sales = fetch(flat(1), flat(1), flat(1, day="2026-03-10"))
    assert [s.date.month for s in sales] == [2, 3]
    assert sales[0].object == sales[1].object


def test_pages_until_one_is_not_full(monkeypatch):
    monkeypatch.setattr(rcn, "PAGE_SIZE", 2)
    get, calls = serve(Response(collection(flat(1), flat(2))), Response(collection(flat(3))))
    assert len(rcn.fetch_sales("1465", date(2026, 1, 1), date(2026, 3, 31), get=get)) == 3
    assert [params["startIndex"] for _, params in calls] == [0, 2]


def test_a_server_that_caps_the_page_says_there_is_more():
    get, calls = serve(Response(collection(flat(1), extra="next='x'")), Response(collection(flat(2))))
    assert len(rcn.fetch_sales("1465", date(2026, 1, 1), date(2026, 3, 31), get=get)) == 2
    assert len(calls) == 2


@pytest.mark.parametrize(
    "response, message",
    [
        (Response(b"<ows:ExceptionReport xmlns:ows='o'>ul. Zmyslona</ows:ExceptionReport>"), "niezrozumiała"),
        (Response(b"<html>ul. Zmyslona"), "niezrozumiała"),
        (Response(b"", status=503), "HTTP 503"),
        (Response(b"", status=429), "limit"),
    ],
)
def test_errors_are_polish_and_hold_nothing_of_the_answer(response, message):
    get, _ = serve(response)
    with pytest.raises(PropertyError, match=message) as error:
        rcn.fetch_sales("1465", date(2026, 1, 1), date(2026, 3, 31), get=get)
    assert "Zmyslona" not in str(error.value)


def test_no_connection():
    def get(url, **options):
        raise ConnectionError("... the whole url ...")

    with pytest.raises(PropertyError, match="brak połączenia") as error:
        rcn.fetch_sales("1465", date(2026, 1, 1), date(2026, 3, 31), get=get)
    assert "url" not in str(error.value)


# ------------------------------------------------------- GUS, Eurostat, ULDK


def test_gus_medians_by_quarter_and_bracket_without_the_zeros():
    answer = {"results": [
        {"id": 633957, "values": [{"year": "2025", "val": 7000}, {"year": "2026", "val": 0}]},
        {"id": 634006, "values": [{"year": "2025", "val": 6500.0}]},
    ]}
    get, calls = serve(Response(json.dumps(answer).encode()))
    assert rcn.fetch_medians("unit", get=get) == [
        ("all", date(2025, 3, 31), 7000.0), ("80+", date(2025, 12, 31), 6500.0)]
    url, params = calls[0]
    assert url.endswith("/by-unit/unit") and sum(name == "var-id" for name, _ in params) == 20


def test_eurostat_quarters():
    answer = {
        "id": ["freq", "time"], "size": [1, 3], "value": {"0": 150.5, "2": 160},
        "dimension": {"time": {"category": {"index": {"2025-Q3": 0, "2025-Q4": 1, "2026-Q1": 2}}}},
    }
    get, calls = serve(Response(json.dumps(answer).encode()))
    assert rcn.fetch_country(get=get) == [(date(2025, 9, 30), 150.5), (date(2026, 3, 31), 160.0)]
    assert calls[0][1] == {"format": "JSON", "geo": "PL", "purchase": "DW_EXST", "unit": "I15_Q"}


@pytest.mark.parametrize("text, name", [("0\nSródmieście\n", "Sródmieście"), ("-1 brak\n", None), ("0\n", None)])
def test_names_of_cadastral_areas(text, name):
    get, _ = serve(Response(text.encode()))
    assert rcn.fetch_name("126104_9.0030", get=get) == name


# ---------------------------------------------------------------------- update


class Fake:
    """Every source, with one sale in each quarter asked for."""

    def __init__(self, *, fail_from=None, flats=1, place="026401_1.0001"):
        self.calls: list[tuple] = []
        self.fail_from, self.flats, self.place = fail_from, flats, place

    def sales(self, county, start, end, query="flat"):
        self.calls.append(("sales", county, start, end) if query == "flat" else (query, county, start, end))
        if self.fail_from is not None and start < self.fail_from:
            raise PropertyError("brak połączenia z serwerem")
        return [Sale(end, 500000.0, 50.0, self.place, i + 1) for i in range(self.flats)]

    def medians(self, unit):
        self.calls.append(("medians", unit))
        return [("all", date(2026, 3, 31), 8000.0)]

    def country(self):
        self.calls.append(("country",))
        return [(date(2026, 3, 31), 170.0)]

    def land_prices(self, unit):
        self.calls.append(("land_prices", unit))
        return [("all", date(2025, 12, 31), 60000.0), ("good", date(2025, 12, 31), 70000.0)]

    def used_cars(self):
        self.calls.append(("used_cars",))
        return [(date(2026, 10, 31), 90.5)]

    def name(self, area):
        self.calls.append(("name", area))
        return f"Obręb {area[-4:]}"

    @property
    def clients(self):
        return PropertyClients(self.sales, self.medians, self.country, self.name, pause=lambda seconds: None,
                               land_prices=self.land_prices, used_cars=self.used_cars)

    def asked(self, what):
        return [call for call in self.calls if call[0] == what]


def days(conn):
    return cache.coverage(conn, "rcn", "0264:flat")


def test_the_first_download_is_newest_first_and_saves_everything(conn):
    add_item(conn, county="0264")
    fake, progress = Fake(), []
    report = update_property(conn, TODAY, clients=fake.clients, progress=lambda *a: progress.append(a))
    asked = fake.asked("sales")
    assert len(asked) == QUARTERS_SINCE_2018
    assert asked[0][2:] == (date(2026, 10, 1), TODAY) and asked[-1][2:] == (date(2018, 1, 1), date(2018, 3, 31))
    assert days(conn) == (date(2018, 1, 1), TODAY)
    assert not report.errors and sum(report.fetched.values()) == QUARTERS_SINCE_2018 and report.series == 2
    assert [p[1] for p in progress] == list(range(len(progress))) and progress[-1][2] == len(progress)
    series = conn.execute("SELECT series FROM price_series ORDER BY series").fetchall()
    assert [row[0] for row in series] == ["eurostat:dwellings", "gus:flat:0264:all"]


def test_an_interrupted_download_goes_on_where_it_stopped(conn, settings):
    add_item(conn, county="0264")
    report = update_property(conn, TODAY, clients=Fake(fail_from=date(2025, 1, 1)).clients)
    assert list(report.errors) == ["Rejestr cen: Wrocław"]
    assert days(conn) == (date(2025, 1, 1), TODAY)
    fake = Fake()
    report = update_property(conn, TODAY + timedelta(days=1), clients=fake.clients)
    assert fake.asked("sales")[0][2:] == (date(2024, 10, 1), date(2024, 12, 31)) and not report.errors
    assert days(conn) == (date(2018, 1, 1), TODAY)
    assert reports.property_coverage(settings.db_path)["error"].isna().all()


def test_refresh_only_after_30_days_and_replaces_the_last_year(conn):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake().clients)
    soon = Fake()
    update_property(conn, TODAY + timedelta(days=29), clients=soon.clients)
    assert soon.calls == []
    later = Fake(flats=2)
    today = TODAY + timedelta(days=30)
    update_property(conn, today, clients=later.clients)
    asked = later.asked("sales")
    assert asked[0][2] == date(2025, 10, 1) and asked[-1][3] == today  # oldest first, whole quarters
    assert later.asked("medians") and later.asked("country")
    assert days(conn) == (date(2018, 1, 1), today)
    total = conn.execute("SELECT COUNT(*) FROM property_sales").fetchone()[0]
    assert total == QUARTERS_SINCE_2018 - len(asked) + 2 * len(asked)


def test_a_failed_refresh_changes_nothing_and_is_tried_again(conn):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake().clients)
    today = TODAY + timedelta(days=40)
    report = update_property(conn, today, clients=Fake(fail_from=date(2026, 6, 1)).clients)
    assert report.errors and days(conn) == (date(2018, 1, 1), TODAY)
    assert conn.execute("SELECT COUNT(*) FROM property_sales").fetchone()[0] == QUARTERS_SINCE_2018
    again = Fake()
    assert not update_property(conn, today, clients=again.clients).errors and again.asked("sales")


def test_the_users_request_ignores_the_30_days_but_not_a_success_from_today(conn):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake().clients)
    same_day = Fake()
    update_property(conn, TODAY, clients=same_day.clients, force=True)
    assert same_day.calls == []
    next_day = Fake()
    update_property(conn, TODAY + timedelta(days=1), clients=next_day.clients, force=True)
    assert next_day.asked("sales") and next_day.asked("medians") and next_day.asked("country")


def test_a_sold_item_is_not_refreshed_once_its_history_is_there(conn):
    add_item(conn, county="0264", until="2025-06-30")
    update_property(conn, TODAY, clients=Fake().clients)
    later = Fake()
    update_property(conn, TODAY + timedelta(days=200), clients=later.clients, force=True)
    assert later.calls == []


def test_one_held_item_keeps_its_county_fresh(conn):
    add_item(conn, "old", county="0264", until="2025-06-30")
    add_item(conn, "new", county="0264")
    assert rcn.needed_property(conn) == [("0264", "flat", None)]


def test_nothing_to_do_without_automatic_items(conn):
    fake = Fake()
    report = update_property(conn, TODAY, clients=fake.clients, force=True)
    assert fake.calls == [] and not report.errors


def test_the_limit_of_gus_is_not_tried_twice(conn):
    add_item(conn, "a", county="0264")
    add_item(conn, "b", county="1465")
    fake = Fake()

    def limited(unit):
        fake.calls.append(("medians", unit))
        raise rcn.RateLimitError("wyczerpany limit")

    clients = PropertyClients(fake.sales, limited, fake.country, fake.name, pause=lambda seconds: None)
    report = update_property(conn, TODAY, clients=clients)
    assert len(fake.asked("medians")) == 1
    assert sorted(report.errors) == ["GUS, ceny mieszkań: Warszawa", "GUS, ceny mieszkań: Wrocław"]


def test_names_only_for_busy_areas_and_not_where_communes_are_districts(conn, settings):
    add_item(conn, county="1217")  # a county with towns and rural communes
    fake = Fake(flats=15, place="121701_1.0001")
    report = update_property(conn, TODAY, clients=fake.clients)
    assert fake.asked("name") == [("name", "121701_1.0001")] and report.names == 1
    areas = reports.property_areas(settings.db_path, "1217")
    assert areas.to_dict("records") == [{"code": "121701_1.0001", "name": "Obręb 0001", "flats": 75}]
    assert reports.property_areas(settings.db_path, "0264").empty
    with conn:
        conn.execute("UPDATE property_places SET name = '005'")
    assert reports.property_areas(settings.db_path, "1217").empty

    add_item(conn, "city", county="1061")  # Łódź: districts, areas are only numbers
    fake = Fake(flats=15, place="106102_9.0001")
    update_property(conn, TODAY, clients=fake.clients)
    assert fake.asked("name") == []


def test_a_failure_of_the_names_is_no_error(conn):
    add_item(conn, county="1217")
    fake = Fake(flats=15, place="121701_1.0001")

    def broken(area):
        raise PropertyError("x")

    clients = PropertyClients(fake.sales, fake.medians, fake.country, broken, pause=lambda seconds: None)
    assert not update_property(conn, TODAY, clients=clients).errors


def test_coverage_shows_the_stored_days_and_the_last_error(conn, settings):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake(fail_from=date(2026, 10, 1)).clients)
    add_item(conn, "other", county="1465")
    update_property(conn, TODAY, clients=Fake(fail_from=date(2030, 1, 1)).clients)
    coverage = reports.property_coverage(settings.db_path).set_index("county")
    assert list(coverage["name"]) == ["Warszawa", "Wrocław"]
    assert coverage.loc["1465", "sales"] == 0 and coverage.loc["1465", "error"] == "brak połączenia z serwerem"


# ------------------------------------------------------------ the wider update


def test_offline_only_on_request(settings, conn):
    add_item(conn, county="0264")
    fake = Fake()
    with pytest.raises(OfflineError):
        update_property_prices(settings, today=TODAY, clients=fake.clients)
    assert fake.calls == []
    progress = []
    report = update_property_prices(settings, today=TODAY, clients=fake.clients, manual=True,
                                    progress=lambda *a: progress.append(a))
    assert report.fetched and progress[0] == ("property", "Wrocław", 0, len(progress))


def test_the_market_update_ends_with_property_prices(settings, conn):
    go_online(settings)
    add_item(conn, county="0264")
    fake, progress = Fake(fail_from=date(2025, 1, 1)), []
    report = update_market(
        settings, today=TODAY, property_clients=fake.clients, cpi_fetch=lambda: [(2026, 10, 100.1, 103.0)],
        gold_fetch=lambda start, end: [], fx_fetch=lambda *a: [], progress=lambda *a: progress.append(a),
    )
    assert report.property_prices.fetched and "Rejestr cen: Wrocław" in report.errors
    flats = [p for p in progress if p[0] == "property"]
    assert flats[0][2] == 3 and flats[0][3] == progress[-1][3] > 3


def test_property_prices_do_not_postpone_the_daily_update(settings, conn):
    with conn:
        cache.record(conn, "nbp", "USD", TODAY, TODAY)
        conn.execute("UPDATE fetch_log SET fetched_at = '2026-01-01T00:00:00+00:00'")
        for source in rcn.SOURCES:
            cache.record(conn, source, "x", TODAY, TODAY)
    assert auto.last_update(settings.db_path) == datetime(2026, 1, 1, tzinfo=UTC)


def test_reset_clears_the_cached_prices(settings, conn):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake(flats=15, place="026401_1.0001").clients)
    reset_data(settings, ResetChoice(exports=False, manual=False, accounts=False, market=True))
    for table in ("property_sales", "property_places", "price_series"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


# ------------------------------------------------------------ answers that cannot be right


def test_an_empty_answer_keeps_the_stored_prices_and_is_an_error(conn, settings):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake(flats=3).clients)
    count = "SELECT (SELECT COUNT(*) FROM property_sales), (SELECT COUNT(*) FROM price_series)"
    before, covered = tuple(conn.execute(count).fetchone()), days(conn)
    empty = PropertyClients(sales=lambda *a, **k: [], medians=lambda unit: [], country=lambda: [],
                            name=lambda area: None, pause=lambda seconds: None)
    report = update_property(conn, TODAY + timedelta(days=40), clients=empty)
    assert {"Rejestr cen: Wrocław", "GUS, ceny mieszkań: Wrocław"} <= set(report.errors)
    assert "pusta odpowiedź" in report.errors["Rejestr cen: Wrocław"]
    assert tuple(conn.execute(count).fetchone()) == before and days(conn) == covered  # so it is tried again


def test_a_county_with_hardly_any_sales_may_have_none(conn):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake().clients)  # one a quarter: five in the year read again
    fake = Fake(flats=0)
    report = update_property(conn, TODAY + timedelta(days=40), clients=fake.clients)
    assert fake.asked("sales") and not report.errors


def test_a_failed_first_download_still_waits_for_prices(conn, settings):
    add_item(conn, county="0264")
    (item,) = reports.wealth_without_prices(settings.db_path)
    report = update_property(conn, TODAY, clients=Fake(fail_from=date(2030, 1, 1)).clients)
    assert report.errors
    assert reports.wealth_without_prices(settings.db_path) == {item}


def test_new_rates_are_seen_while_property_prices_are_still_downloading(conn, settings):
    go_online(settings)
    add_item(conn, county="0264")
    before, during = data_version(settings.db_path), []

    class Watched(Fake):
        def sales(self, *args, **kwargs):
            during.append(data_version(settings.db_path))
            return super().sales(*args, **kwargs)

    update_market(settings, today=TODAY, property_clients=Watched().clients, gold_fetch=lambda start, end: [],
                  cpi_fetch=lambda: [(2026, 10, 100.1, 103.0)], fx_fetch=lambda *a: [])
    assert during[0] != before and len(set(during)) == 1  # the new CPI at once, but not a new version every quarter
