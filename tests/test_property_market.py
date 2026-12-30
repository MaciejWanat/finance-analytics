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
from finance_analytics.market.property import FILE_STEPS, PropertyClients, PropertyError, Sale, update_property
from finance_analytics.market.update import update_county_areas, update_market, update_property_prices
from finance_analytics.portfolio.valuation import data_version
from finance_analytics.sources.reset import ResetChoice, reset_data

TODAY = date(2026, 11, 16)
SALES = 20  # the fake register finds in a county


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
    """Every source, with `flats` sales two weeks apart in each county asked for."""

    def __init__(self, *, fail=False, flats=SALES, place="026401_1.0001"):
        self.calls: list[tuple] = []
        self.fail, self.flats, self.place = fail, flats, place

    def sales(self, voivodeship, layer, wanted, until, moved):
        self.calls.append(("sales", voivodeship, layer, wanted))
        for part in (0.25, 0.5, 1.0):
            moved(part)
        if self.fail:
            raise PropertyError("brak połączenia z serwerem")
        return {(county, query): self.found(query, until) for county, query in wanted}

    def found(self, query, until):
        return [Sale(until - timedelta(days=14 * i), 500000.0, 50.0, self.place, i + 1, query)
                for i in range(self.flats)]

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


def stored(conn, county="0264"):
    return conn.execute("SELECT COUNT(*) FROM property_sales WHERE county = ?", (county,)).fetchone()[0]


def test_the_first_download_saves_everything(conn):
    add_item(conn, county="0264")
    fake, progress = Fake(), []
    report = update_property(conn, TODAY, clients=fake.clients, progress=lambda *a: progress.append(a))
    assert fake.asked("sales") == [("sales", "02", "lokale", [("0264", "flat")])]
    assert days(conn) == (date(2018, 1, 1), TODAY) and stored(conn) == SALES
    assert not report.errors and report.fetched == {"Wrocław": SALES} and report.series == 2
    steps = [p[1] for p in progress]
    assert steps == sorted(steps) and steps[0] == 0 and FILE_STEPS / 2 in steps
    assert {p[2] for p in progress} == {FILE_STEPS + 2} and steps[-1] == FILE_STEPS + 1
    series = conn.execute("SELECT series FROM price_series ORDER BY series").fetchall()
    assert [row[0] for row in series] == ["eurostat:dwellings", "gus:flat:0264:all"]


def test_one_file_for_every_county_of_a_voivodeship(conn):
    add_item(conn, "a", county="1465")
    add_item(conn, "b", county="0264")
    update_property(conn, TODAY, clients=Fake().clients)
    add_item(conn, "c", county="1217")
    add_item(conn, "d", county="1463")
    fake = Fake()
    update_property(conn, TODAY + timedelta(days=1), clients=fake.clients)
    # Wrocław is fresh, so its file is not read; Warszawa is fresh too, but comes with Radom in one.
    assert fake.asked("sales") == [("sales", "12", "lokale", [("1217", "flat")]),
                                   ("sales", "14", "lokale", [("1463", "flat"), ("1465", "flat")])]
    assert cache.coverage(conn, "rcn", "1465:flat")[1] == TODAY + timedelta(days=1)
    assert [stored(conn, county) for county in ("0264", "1217", "1463", "1465")] == [SALES] * 4


def test_refresh_only_after_30_days_and_replaces_everything(conn):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake().clients)
    soon = Fake()
    update_property(conn, TODAY + timedelta(days=29), clients=soon.clients)
    assert soon.calls == []
    later, today = Fake(flats=SALES + 5), TODAY + timedelta(days=30)
    update_property(conn, today, clients=later.clients)
    assert later.asked("sales") and later.asked("medians") and later.asked("country")
    assert days(conn) == (date(2018, 1, 1), today) and stored(conn) == SALES + 5


def test_a_failed_refresh_changes_nothing_and_is_tried_again(conn, settings):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake().clients)
    today = TODAY + timedelta(days=40)
    report = update_property(conn, today, clients=Fake(fail=True).clients)
    assert list(report.errors) == ["Rejestr cen: Wrocław"]
    assert days(conn) == (date(2018, 1, 1), TODAY) and stored(conn) == SALES
    assert reports.property_coverage(settings.db_path)["error"].tolist() == ["brak połączenia z serwerem"]
    again = Fake()
    assert not update_property(conn, today, clients=again.clients).errors and again.asked("sales")
    assert reports.property_coverage(settings.db_path)["error"].isna().all()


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
    fake = Fake(place="121701_1.0001")
    report = update_property(conn, TODAY, clients=fake.clients)
    assert fake.asked("name") == [("name", "121701_1.0001")] and report.names == 1
    areas = reports.property_areas(settings.db_path, "1217")
    assert areas.to_dict("records") == [{"code": "121701_1.0001", "name": "Obręb 0001", "flats": SALES}]
    assert reports.property_areas(settings.db_path, "0264").empty
    with conn:
        conn.execute("UPDATE property_places SET name = '005'")
    assert reports.property_areas(settings.db_path, "1217").empty

    add_item(conn, "city", county="1061")  # Łódź: districts, areas are only numbers
    fake = Fake(place="106102_9.0001")
    update_property(conn, TODAY, clients=fake.clients)
    assert fake.asked("name") == []


def test_a_failure_of_the_names_is_no_error(conn):
    add_item(conn, county="1217")
    fake = Fake(place="121701_1.0001")

    def broken(area):
        raise PropertyError("x")

    clients = PropertyClients(fake.sales, fake.medians, fake.country, broken, pause=lambda seconds: None)
    assert not update_property(conn, TODAY, clients=clients).errors


def test_coverage_shows_the_stored_days_and_the_last_error(conn, settings):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake().clients)
    add_item(conn, "other", county="1465")
    update_property(conn, TODAY, clients=Fake(fail=True).clients)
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
    assert report.fetched and progress[0] == ("property", "Wrocław", 0, FILE_STEPS + 2)


def test_the_market_update_ends_with_property_prices(settings, conn):
    go_online(settings)
    add_item(conn, county="0264")
    fake, progress = Fake(fail=True), []
    report = update_market(
        settings, today=TODAY, property_clients=fake.clients, cpi_fetch=lambda: [(2026, 10, 100.1, 103.0)],
        gold_fetch=lambda start, end: [], fx_fetch=lambda *a: [], progress=lambda *a: progress.append(a),
    )
    assert report.property_prices.series and "Rejestr cen: Wrocław" in report.errors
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
    update_property(conn, TODAY, clients=Fake(place="121701_1.0001").clients)
    reset_data(settings, ResetChoice(exports=False, manual=False, accounts=False, market=True))
    for table in ("property_sales", "property_places", "price_series"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


# ------------------------------------------------------------ answers that cannot be right


def test_an_empty_answer_keeps_the_stored_prices_and_is_an_error(conn, settings):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake().clients)
    count = "SELECT (SELECT COUNT(*) FROM property_sales), (SELECT COUNT(*) FROM price_series)"
    before, covered = tuple(conn.execute(count).fetchone()), days(conn)
    empty = PropertyClients(sales=Fake(flats=0).sales, medians=lambda unit: [], country=lambda: [],
                            name=lambda area: None, pause=lambda seconds: None)
    report = update_property(conn, TODAY + timedelta(days=40), clients=empty)
    assert {"Rejestr cen: Wrocław", "GUS, ceny mieszkań: Wrocław"} <= set(report.errors)
    assert "pusta odpowiedź" in report.errors["Rejestr cen: Wrocław"]
    assert tuple(conn.execute(count).fetchone()) == before and days(conn) == covered  # so it is tried again


@pytest.mark.parametrize(("found", "kept"), [(SALES // 2, False), (SALES // 2 - 1, True)])
def test_a_file_that_lost_most_of_a_county_keeps_the_stored_prices(conn, found, kept):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake().clients)
    report = update_property(conn, TODAY + timedelta(days=40), clients=Fake(flats=found).clients)
    assert ("dużo mniej sprzedaży" in report.errors.get("Rejestr cen: Wrocław", "")) == kept
    assert stored(conn) == (SALES if kept else found) and (days(conn)[1] == TODAY) == kept


def test_a_county_with_hardly_any_sales_may_have_none(conn):
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake(flats=rcn.MIN_STORED - 1).clients)
    report = update_property(conn, TODAY + timedelta(days=40), clients=Fake(flats=0).clients)
    assert not report.errors and stored(conn) == 0


def test_prices_of_the_map_service_stay_until_the_files_replace_them(conn, settings):
    """0021: they lack most of the older sales, so they are asked for again, but nothing is lost offline."""
    add_item(conn, county="0264")
    update_property(conn, TODAY, clients=Fake().clients)
    conn.execute("PRAGMA user_version = 20")
    conn.commit()
    migrate(conn)
    add_item(conn, county="0264")  # 0022 makes the table of items anew; the sync fills it
    assert stored(conn) == SALES and days(conn) is None and cache.coverage(conn, "gus_bdl", "0264")
    assert reports.wealth_without_prices(settings.db_path) == {"flat"}
    report = update_property(conn, TODAY, clients=Fake(flats=0).clients)
    assert "pusta odpowiedź" in report.errors["Rejestr cen: Wrocław"] and stored(conn) == SALES
    fake = Fake(flats=5)  # fewer than half, but the old ones came from another source
    update_property(conn, TODAY, clients=fake.clients)
    assert [call[0] for call in fake.calls] == ["sales"] and stored(conn) == 5
    assert reports.wealth_without_prices(settings.db_path) == set()


def test_a_failed_first_download_still_waits_for_prices(conn, settings):
    add_item(conn, county="0264")
    (item,) = reports.wealth_without_prices(settings.db_path)
    report = update_property(conn, TODAY, clients=Fake(fail=True).clients)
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
    assert during[0] != before and len(set(during)) == 1  # the new CPI at once, but not a new version with every file


# ------------------------------------------------------------ areas for the form, before an item is saved

RURAL, AREA = "1217", "121701_1.0001"  # a county with communes, whose areas have names


def ready(settings, county=RURAL, today=TODAY):
    return reports.county_areas_ready(settings.db_path, county, today=today)


def ask(settings, fake, county=RURAL, today=TODAY, **options):
    return update_county_areas(settings, county, today=today, clients=fake.clients, manual=True, **options)


def test_the_form_gets_the_areas_of_a_county_without_an_item(settings, conn):
    fake, progress = Fake(place=AREA), []
    assert not ready(settings)
    report = ask(settings, fake, progress=lambda *a: progress.append(a))
    assert fake.calls == [("sales", "12", "lokale", [(RURAL, "flat")]), ("name", AREA)]
    assert not report.errors and report.names == 1
    assert progress[0] == ("property", "powiat tatrzański", 0, FILE_STEPS)
    assert list(reports.property_areas(settings.db_path, RURAL)["code"]) == [AREA] and ready(settings)

    again = Fake()
    ask(settings, again)
    assert again.calls == []
    assert auto.last_update(settings.db_path) is None  # the daily update of share prices is not postponed


def test_an_item_saved_later_has_its_prices_at_once(settings, conn):
    ask(settings, Fake(place=AREA))
    add_item(conn, county=RURAL)
    assert reports.wealth_without_prices(settings.db_path) == set()
    fake = Fake(place=AREA)
    update_property_prices(settings, today=TODAY, clients=fake.clients, manual=True)
    assert not fake.asked("sales") and fake.asked("medians") and ready(settings)


def test_an_item_the_register_does_not_value_waits_for_the_published_prices(settings, conn):
    """The form reads only the register; GUS and Eurostat come with "Pobierz ceny" (D-165)."""
    ask(settings, Fake(place=AREA))
    add_item(conn, county=RURAL)
    assert reports.wealth_without_prices(settings.db_path, lacking={"flat"}) == {"flat"}
    assert reports.wealth_without_prices(settings.db_path, lacking={"other"}) == set()
    update_property_prices(settings, today=TODAY, clients=Fake(place=AREA).clients, manual=True)
    assert reports.wealth_without_prices(settings.db_path, lacking={"flat"}) == set()
    add_item(conn, "unknown", county="9999")
    with conn:
        cache.record(conn, "rcn", "9999:flat", TODAY, TODAY)
    assert reports.wealth_without_prices(settings.db_path, lacking={"unknown"}) == set()  # GUS has no such county


def test_a_county_without_an_item_is_not_refreshed(settings, conn):
    ask(settings, Fake(place=AREA))
    later, fake = TODAY + timedelta(days=60), Fake()
    update_market(settings, today=later, manual=True, property_clients=fake.clients, fx_fetch=lambda *a: [],
                  gold_fetch=lambda start, end: [], cpi_fetch=lambda: [(2026, 10, 100.1, 103.0)])
    assert fake.calls == [] and not ready(settings, today=later)
    ask(settings, fake, today=later)  # only the form asks again
    assert fake.asked("sales") and ready(settings, today=later)


def test_areas_offline_only_on_request(settings):
    fake = Fake()
    with pytest.raises(OfflineError):
        update_county_areas(settings, RURAL, today=TODAY, clients=fake.clients)
    assert fake.calls == []
    assert ask(settings, fake).fetched and fake.calls


def test_districts_and_unknown_counties_need_no_download(settings, tmp_path):
    fake = Fake()
    for county in ("1061", "9999"):
        assert ready(settings, county) and not ask(settings, fake, county).errors
    assert fake.calls == []
    assert reports.county_areas_ready(tmp_path / "none.db", "1061") is False
    (tmp_path / "empty.db").touch()
    assert reports.county_areas_ready(tmp_path / "empty.db", RURAL) is False


def test_a_county_without_busy_areas_is_ready(settings):
    fake = Fake(flats=5)
    assert not ask(settings, fake).errors
    assert ready(settings) and not fake.asked("name")


def test_a_failed_download_of_areas_is_reported_and_goes_on_later(settings, conn):
    report = ask(settings, Fake(fail=True))
    assert len(report.errors) == 1 and "brak połączenia z serwerem" in report.errors.values()
    assert not ready(settings)
    add_item(conn, county=RURAL)
    assert reports.wealth_without_prices(settings.db_path) == {"flat"}
    assert not ask(settings, Fake(place=AREA)).errors and ready(settings)
    assert reports.wealth_without_prices(settings.db_path) == set()


def test_names_that_fail_are_asked_for_again_but_unknown_ones_are_not(settings):
    fake = Fake(place=AREA)

    def broken(area):
        raise PropertyError("brak połączenia z serwerem")

    fake.name = broken
    report = ask(settings, fake)
    assert [key.partition(":")[0] for key in report.errors] == ["Nazwy okolic"] and not ready(settings)
    again = Fake()
    again.name = lambda area: None
    assert not ask(settings, again).errors
    assert again.calls == [] and ready(settings)
