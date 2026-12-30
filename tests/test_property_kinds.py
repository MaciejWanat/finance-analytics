"""The other kinds of "Majątek" (D-146): garages, premises, houses, parcels, farmland, cars and gold; all faked."""

from __future__ import annotations

import json
from datetime import date

import pytest
from test_property_market import SALES, TODAY, Fake, Response, add_item, conn, serve, settings

from finance_analytics import reports
from finance_analytics.market import auto, cache
from finance_analytics.market import property as rcn
from finance_analytics.market.property import PropertyClients, PropertyError, Sale, update_property
from finance_analytics.market.register import LAND_SAMPLE
from finance_analytics.market.update import update_property_prices

__all__ = ["conn", "settings"]  # fixtures of the flats' tests


def auto_item(conn, kind, item=None, county="0264", since="2020-01-01", until=None):
    with conn:
        conn.execute(
            "INSERT INTO wealth_items (id, side, name, kind, currency, share, since, until, method, county) "
            "VALUES (?, 'asset', ?, ?, 'PLN', 1, ?, ?, 'auto', ?)",
            (item or kind, item or kind, kind, since, until, county),
        )


# ------------------------------------------------------- GUS and Eurostat


def test_land_prices_by_soil():
    answer = {"results": [{"id": 4902, "values": [{"year": "2025", "val": 71000}, {"year": "2026", "val": 0}]}]}
    get, calls = serve(Response(json.dumps(answer).encode()))
    assert rcn.fetch_land_prices("030200000000", get=get) == [("good", date(2025, 12, 31), 71000.0)]
    assert [value for name, value in calls[0][1] if name == "var-id"] == ["4899", "4902", "4905", "4908"]


def test_used_cars_by_month():
    answer = {
        "id": ["coicop18", "time"], "size": [1, 3], "value": {"1": 101.7, "2": 99},
        "dimension": {"time": {"category": {"index": {"1996-01": 0, "2025-12": 1, "2026-02": 2}}}},
    }
    get, calls = serve(Response(json.dumps(answer).encode()))
    assert rcn.fetch_used_cars(get=get) == [(date(2025, 12, 31), 101.7), (date(2026, 2, 28), 99.0)]
    url, params = calls[0]
    assert url.endswith("/prc_hicp_minr") and params["coicop18"] == "CP07112" and params["unit"] == "I15"


# ---------------------------------------------------------------------- update


class Kinds(Fake):
    """Answers each query with rows of its kind; parcels in hectares, one field and the rest plots."""

    def found(self, query, until):
        if query != "land":
            return super().found(query, until)
        plots = [Sale(until, 100000.0, 0.1, "", i + 1, "land") for i in range(12)]
        return [*plots, Sale(until, 120000.0, 2.0, "", 99, "land", True)]


def counted(conn):
    return dict(conn.execute("SELECT kind, COUNT(*) FROM property_sales GROUP BY kind").fetchall())


@pytest.mark.parametrize("kind", ["garage", "premises", "house", "plot"])
def test_a_kind_moved_by_flats_needs_them_too(conn, kind):
    auto_item(conn, kind)
    fake = Kinds()
    report = update_property(conn, TODAY, clients=fake.clients)
    assert not report.errors and set(counted(conn)) == {kind, "flat"}
    assert fake.asked("medians") and fake.asked("country") and not fake.asked("land_prices")


def test_farmland_needs_the_parcels_and_the_prices_of_the_voivodeship(conn, settings):
    auto_item(conn, "farmland")
    fake = Kinds()
    report = update_property(conn, TODAY, clients=fake.clients)
    assert not report.errors and counted(conn) == {"farmland": 1}
    assert fake.asked("land_prices") == [("land_prices", "030200000000")]
    assert not fake.asked("medians") and not fake.asked("country")
    assert fake.asked("sales") == [("sales", "02", "dzialki", [("0264", "land")])]
    series = [r[0] for r in conn.execute("SELECT series FROM price_series ORDER BY series")]
    assert series == ["gus:farmland:02:all", "gus:farmland:02:good"]
    assert cache.coverage(conn, "gus_bdl", "farmland:02") and report.fetched == {"Wrocław": 1}
    assert conn.execute("SELECT DISTINCT area FROM property_sales").fetchone()[0] == 20000
    stored = reports.property_series_coverage(settings.db_path)
    assert list(stored["name"]) == ["Ceny gruntów rolnych: woj. dolnośląskie (GUS)"]


def test_plots_and_farmland_share_a_download_and_a_later_one_reads_all_again(conn):
    auto_item(conn, "plot")
    update_property(conn, TODAY, clients=Kinds().clients)
    assert counted(conn) == {"plot": 12, "flat": SALES}
    auto_item(conn, "farmland")
    fake = Kinds()
    update_property(conn, TODAY, clients=fake.clients)
    assert fake.asked("sales") == [("sales", "02", "dzialki", [("0264", "land")])]
    assert counted(conn) == {"farmland": 1, "plot": 12, "flat": SALES}


def test_the_parking_places_of_a_flat_are_downloaded_only_when_asked_for(conn, settings):
    auto_item(conn, "flat")
    fake = Kinds()
    update_property(conn, TODAY, clients=fake.clients)
    assert fake.asked("sales") == [("sales", "02", "lokale", [("0264", "flat")])]
    assert reports.wealth_without_prices(settings.db_path) == set()
    with conn:
        conn.execute("UPDATE wealth_items SET parking_places = 1")
    assert reports.wealth_without_prices(settings.db_path) == {"flat"}
    fake = Kinds()
    report = update_property(conn, TODAY, clients=fake.clients)  # the same file again, with one more question
    assert fake.asked("sales") == [("sales", "02", "lokale", [("0264", "flat"), ("0264", "parking")])]
    assert not report.errors and set(counted(conn)) == {"flat", "parking"}
    assert reports.wealth_without_prices(settings.db_path) == set()


def test_a_failed_download_of_parking_places_names_them(conn):
    auto_item(conn, "flat")
    with conn:
        conn.execute("UPDATE wealth_items SET parking_places = 1")

    def failing(*args):
        raise PropertyError("brak połączenia z serwerem")

    report = update_property(conn, TODAY, clients=PropertyClients(
        sales=failing, medians=lambda unit: [], country=lambda: [], name=lambda area: None))
    assert "Rejestr cen (miejsca parkingowe): Wrocław" in report.errors


def test_garages_shops_and_flats_come_from_one_file(conn):
    for kind in ("garage", "premises", "house"):
        auto_item(conn, kind)
    fake = Kinds()
    update_property(conn, TODAY, clients=fake.clients)
    assert fake.asked("sales") == [
        ("sales", "02", "lokale", [("0264", "flat"), ("0264", "garage"), ("0264", "premises")]),
        ("sales", "02", "budynki", [("0264", "house")]),
    ]


def test_a_refresh_with_too_few_parcels_to_tell_the_unit_keeps_the_stored_ones(conn):
    auto_item(conn, "plot")
    update_property(conn, TODAY, clients=Kinds().clients)
    before = counted(conn)["plot"]

    class Few(Kinds):
        def found(self, query, until):
            found = super().found(query, until)
            return found[:LAND_SAMPLE - 1] if query == "land" else found

    report = update_property(conn, date(2026, 12, 20), clients=Few().clients)
    assert not report.errors and counted(conn)["plot"] == before
    assert cache.coverage(conn, "rcn", "0264:plot")[1] == date(2026, 12, 20)  # asked, so not again tomorrow


def test_a_failed_download_of_parcels_saves_nothing_and_marks_both_kinds(conn, settings):
    auto_item(conn, "plot")
    auto_item(conn, "farmland")
    fake = Kinds(fail=True)
    report = update_property(conn, TODAY, clients=fake.clients)
    assert "Rejestr cen (działki i grunty): Wrocław" in report.errors and "plot" not in counted(conn)
    coverage = reports.property_coverage(settings.db_path).set_index("kind")
    assert coverage.loc["plot", "error"] and coverage.loc["farmland", "sales"] == 0


def test_a_car_needs_only_the_index_of_used_cars(conn, settings):
    auto_item(conn, "car", county=None)
    fake = Kinds()
    report = update_property(conn, TODAY, clients=fake.clients)
    assert fake.calls == [("used_cars",)] and report.series == 1
    assert cache.coverage(conn, "eurostat", "used_cars")
    stored = reports.property_series_coverage(settings.db_path)
    assert list(stored["name"]) == ["Ceny samochodów używanych w Polsce (Eurostat)"]
    again = Kinds()
    update_property(conn, TODAY, clients=again.clients)
    assert again.calls == []


def test_a_failed_index_is_shown_by_its_name(conn, settings):
    auto_item(conn, "car", county=None)

    def broken():
        raise PropertyError("brak połączenia z serwerem")

    report = update_property(conn, TODAY, clients=PropertyClients(used_cars=broken))
    assert list(report.errors) == ["Eurostat, ceny samochodów"]
    stored = reports.property_series_coverage(settings.db_path)
    assert list(stored["error"]) == ["brak połączenia z serwerem"]


def test_gold_is_asked_for_by_the_button_from_the_day_it_was_got(conn, settings):
    auto_item(conn, "gold", county=None, since="2019-05-10")
    asked, progress = [], []

    def gold(start, end):
        asked.append((start, end))
        return [(date(2026, 11, 13), 400.0)]

    report = update_property_prices(settings, today=TODAY, clients=Kinds().clients, gold_fetch=gold, manual=True,
                                    progress=lambda *a: progress.append(a))
    assert asked == [(date(2019, 5, 3), TODAY)] and report.gold == 1 and not report.errors
    assert progress == [("property", "cena złota", 0, 1)]
    assert auto.last_update(settings.db_path) is None  # the daily update of share prices is not postponed


def test_sold_gold_is_asked_for_until_its_history_is_there(conn, settings):
    auto_item(conn, "gold", county=None, since="2015-05-10", until="2020-05-10")
    assert reports.wealth_without_prices(settings.db_path) == {"gold"}  # so the page shows its button
    asked = []
    update_property_prices(settings, today=TODAY, clients=Kinds().clients, manual=True,
                           gold_fetch=lambda start, end: asked.append(start) or [(date(2015, 5, 11), 140.0)])
    assert asked == [date(2015, 5, 3)]
    assert reports.wealth_without_prices(settings.db_path) == set()
    report = update_property_prices(settings, today=TODAY, clients=Kinds().clients, manual=True,
                                    gold_fetch=lambda *a: pytest.fail("asked"))
    assert report.gold == 0


def test_the_market_update_fetches_gold_older_than_the_portfolio(conn, settings):
    from finance_analytics.market.update import update_market

    auto_item(conn, "gold", county=None, since="2019-05-10")
    asked = []
    update_market(
        settings, today=TODAY, manual=True, property_clients=Kinds().clients, fx_fetch=lambda *a: [],
        cpi_fetch=lambda: [(2026, 10, 100.1, 103.0)],
        gold_fetch=lambda start, end: asked.append(start) or [],
    )
    assert asked == [date(2019, 5, 3)]


def test_coverage_lists_every_kind(conn, settings):
    auto_item(conn, "garage", county="0264")
    update_property(conn, TODAY, clients=Kinds().clients)
    coverage = reports.property_coverage(settings.db_path)
    assert list(coverage["kind"]) == ["flat", "garage"] and list(coverage["name"]) == ["Wrocław"] * 2
    names = list(reports.property_series_coverage(settings.db_path)["name"])
    assert names == ["Ceny mieszkań w Polsce (Eurostat)", "Ceny mieszkań za m²: Wrocław (GUS)"]


def test_flats_of_an_item_are_not_doubled_by_another_kind(conn):
    add_item(conn, county="0264")
    auto_item(conn, "garage")
    assert [(n.county, n.kind) for n in rcn.needed_property(conn)] == [("0264", "flat"), ("0264", "garage")]
