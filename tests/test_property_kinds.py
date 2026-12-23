"""The other kinds of "Majątek" (D-146): garages, premises, houses, parcels, farmland, cars and gold; all faked."""

from __future__ import annotations

import json
from datetime import date

import pytest
from test_property_market import TODAY, Fake, Response, add_item, collection, conn, member, serve, settings

from finance_analytics import reports
from finance_analytics.market import auto, cache
from finance_analytics.market import property as rcn
from finance_analytics.market.property import PropertyClients, PropertyError, Sale, update_property
from finance_analytics.market.update import update_property_prices

__all__ = ["conn", "settings"]  # fixtures of the flats' tests
QUARTERS = 36


def auto_item(conn, kind, item=None, county="0264", since="2020-01-01", until=None):
    with conn:
        conn.execute(
            "INSERT INTO wealth_items (id, side, name, kind, currency, share, since, until, method, county) "
            "VALUES (?, 'asset', ?, ?, 'PLN', 1, ?, ?, 'auto', ?)",
            (item or kind, item or kind, kind, since, until, county),
        )


# ---------------------------------------------------------------- the register


def row(number=1, *, price=None, deal=None, day="2026-02-10", **fields):
    values = {"TRAN_LOKALNY_ID_IIP": deal or f"deal-{number}", "DOK_DATA": day, **fields}
    if price is not None:
        values["TRAN_CENA_BRUTTO"] = price
    return member(**values)


def fetch(kind, *members):
    get, calls = serve(Response(collection(*members)))
    found = rcn.fetch_sales("0264", date(2026, 1, 1), date(2026, 3, 31), kind, get=get)
    return found, calls[0][1]


def test_garages_need_no_size():
    sales, params = fetch(
        "garage",
        row(1, LOK_CENA_BRUTTO=45000, LOK_ID_LOKALU="026401_1.0001.1_BUD.1_LOK"),
        row(2, LOK_CENA_BRUTTO=45000, LOK_POW_UZYT=16),
        row(3, LOK_CENA_BRUTTO=900),  # below 1 000 zl
        row(4, LOK_CENA_BRUTTO=600000),
    )
    assert [(s.price, s.area, s.kind) for s in sales] == [(45000, None, "garage"), (45000, 16, "garage")]
    assert params["typeNames"] == "ms:lokale" and ">garaz<" in params["filter"] and ">rynekWtorny<" in params["filter"]


def test_premises_are_shops_or_offices_with_a_price_per_m2():
    sales, params = fetch(
        "premises",
        row(1, LOK_CENA_BRUTTO=400000, LOK_POW_UZYT=80),
        row(2, LOK_CENA_BRUTTO=400000),  # no size
        row(3, LOK_CENA_BRUTTO=20000, LOK_POW_UZYT=80),  # 250 zl per m2
    )
    assert [(s.price, s.area, s.kind) for s in sales] == [(400000, 80, "premises")]
    assert "<fes:Or>" in params["filter"]
    assert ">handlowoUslugowa<" in params["filter"] and ">biurowa<" in params["filter"]


def test_houses_are_priced_by_a_transaction_of_one_row():
    sales, params = fetch(
        "house",
        row(1, price=650000, BUD_ID_BUDYNKU="026401_1.0001.5_BUD", BUD_POW_UZYT=120, BUD_CENA_BRUTTO=1),
        row(2, price=900000, deal="two"), row(3, price=900000, deal="two"),
        row(4, price=20000),
    )
    assert [(s.price, s.area, s.place, s.kind) for s in sales] == [(650000, None, "026401_1.0001", "house")]
    assert sales[0].object != 0
    assert params["typeNames"] == "ms:budynki"
    assert ">nieruchomoscGruntowaZabudowana<" in params["filter"] and ">mieszkalny<" in params["filter"]
    assert "rynekWtorny" not in params["filter"]


def parcel(number, size, price, use="inne", plan="", **more):
    return row(number, price=price, DZI_ID_DZIALKI=f"026401_1.0001.{number}/1", DZI_POW_EWID=size,
               DZI_SPOSOB_UZYT=use, DZI_PRZEZN_WMPZP=plan, **more)


def parcels(scale):
    """Ten plots of 1000 m2 and then the cases; sizes written as hectares times `scale`."""
    plots = [parcel(i, 0.1 * scale, 100000) for i in range(10)]
    return [
        *plots,
        parcel(20, 2 * scale, 120000, "gruntyRolne"),
        parcel(21, 2 * scale, 130000, "gruntyRolne", "teren zabudowy mieszkaniowej"),  # building land: 2 ha, no plot
        parcel(22, 0.3 * scale, 90000, "gruntyRolne"),  # arable but under 1 ha: a plot
        parcel(23, 0.01 * scale, 9000),  # 100 m2
        parcel(24, 0.1 * scale, 100000, deal="two"), parcel(25, 0.1 * scale, 100000, deal="two"),
    ]


@pytest.mark.parametrize("scale", [1, 10000])
def test_parcels_split_into_plots_and_farmland_in_either_unit(scale):
    sales, params = fetch("land", *parcels(scale))
    assert params["typeNames"] == "ms:dzialki" and ">nieruchomoscGruntowaNiezabudowana<" in params["filter"]
    assert all(s.kind == "land" for s in sales) and len(sales) == 14  # the two of one transaction are left out
    found = rcn.classify_land(sales)
    assert [(s.kind, s.area) for s in found if s.kind == "farmland"] == [("farmland", 20000)]
    assert sorted(s.area for s in found if s.kind == "plot") == [1000] * 10 + [3000]


def test_too_few_parcels_to_tell_the_unit():
    sales, _ = fetch("land", *parcels(1)[:9])
    assert rcn.classify_land(sales) is None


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

    def sales(self, county, start, end, query="flat"):
        flats = super().sales(county, start, end, query)
        if query == "land":
            plots = [Sale(end, 100000.0, 0.1, "", i + 1, "land") for i in range(12)]
            return [*plots, Sale(end, 120000.0, 2.0, "", 99, "land", True)]
        return [s._replace(kind=query) for s in flats]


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
    assert not report.errors and counted(conn) == {"farmland": QUARTERS}
    assert fake.asked("land_prices") == [("land_prices", "030200000000")]
    assert not fake.asked("medians") and not fake.asked("country") and not fake.asked("sales")
    series = [r[0] for r in conn.execute("SELECT series FROM price_series ORDER BY series")]
    assert series == ["gus:farmland:02:all", "gus:farmland:02:good"]
    assert cache.coverage(conn, "gus_bdl", "farmland:02") and report.fetched == {"Wrocław": QUARTERS}
    assert conn.execute("SELECT DISTINCT area FROM property_sales").fetchone()[0] == 20000
    stored = reports.property_series_coverage(settings.db_path)
    assert list(stored["name"]) == ["Ceny gruntów rolnych: woj. dolnośląskie (GUS)"]


def test_plots_and_farmland_share_a_download_and_a_later_one_reads_all_again(conn):
    auto_item(conn, "plot")
    fake = Kinds()
    update_property(conn, TODAY, clients=fake.clients)
    assert len(fake.asked("land")) == QUARTERS and "farmland" not in counted(conn)
    auto_item(conn, "farmland")
    fake = Kinds()
    update_property(conn, TODAY, clients=fake.clients)
    assert len(fake.asked("land")) == QUARTERS
    assert counted(conn) == {"farmland": QUARTERS, "plot": 12 * QUARTERS, "flat": QUARTERS}
    later = Kinds()
    update_property(conn, date(2026, 12, 20), clients=later.clients)
    assert [call[2] for call in later.asked("land")][0] == date(2025, 10, 1)
    assert counted(conn)["farmland"] >= QUARTERS


def test_a_refresh_with_too_few_parcels_to_tell_the_unit_keeps_the_stored_ones(conn):
    auto_item(conn, "plot")
    update_property(conn, TODAY, clients=Kinds().clients)
    before = counted(conn)["plot"]

    class Few(Kinds):
        def sales(self, county, start, end, query="flat"):
            return super().sales(county, start, end, query)[:1]

    report = update_property(conn, date(2026, 12, 20), clients=Few().clients)
    assert not report.errors and counted(conn)["plot"] == before
    assert cache.coverage(conn, "rcn", "0264:plot")[1] == date(2026, 12, 20)  # asked, so not again tomorrow


def test_a_failed_download_of_parcels_saves_nothing_and_marks_both_kinds(conn, settings):
    auto_item(conn, "plot")
    auto_item(conn, "farmland")
    fake = Kinds(fail_from=date(2019, 1, 1))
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
