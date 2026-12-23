"""Asking prices of cars (D-155): a made-up page of offers, no network."""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from conftest import ROOT

from finance_analytics.market import offers
from finance_analytics.market.offers import Offers, OffersError, car_key, car_offers, offers_url

CAR = ("marka", "model-x", 2019)
DAY = date(2026, 12, 23)


@pytest.fixture(autouse=True)
def nobody_asked_yet(monkeypatch):
    monkeypatch.setattr(offers, "_today", {})


def offer(price: float, make: str = "marka", model: str = "model-x", year: int = 2019, currency: str = "PLN") -> dict:
    told = {"make": make, "model": model, "year": str(year), "mileage": "100000"}
    return {"node": {"title": "SEKRET tytuł", "parameters": [{"key": k, "value": v} for k, v in told.items()],
                     "price": {"amount": {"units": price, "currencyCode": currency}, "isGross": True}}}


def page(edges: list[dict], *, total: int | None = None, car: str = "marka|model-x") -> str:
    applied = [{"name": "category_id", "value": "29"}, {"name": "make_model_generation", "value": car}]
    search = {"totalCount": len(edges) if total is None else total, "edges": edges, "appliedFilters": applied}
    state = {"1": {"data": json.dumps({"filters": []})}, "2": {"data": json.dumps({"advertSearch": search})}}
    data = json.dumps({"props": {"pageProps": {"urqlState": state}}})
    return (f'<!DOCTYPE html><html><body><p>Oferty</p><script id="__NEXT_DATA__" type="application/json">{data}'
            "</script></body></html>")


def answer(text: str = "", status: int = 200, calls: list | None = None):
    def get(url, **options):
        if calls is not None:
            calls.append((url, options))
        return SimpleNamespace(status_code=status, content=text.encode())
    return get


PRICES = [30_000, 40_000, 50_000, 60_000, 90_000]


def test_the_median_and_the_middle_half():
    found = car_offers(CAR, get=answer(page([offer(p) for p in PRICES], total=192)), today=DAY)
    assert found == Offers(CAR, DAY, 5, 192, 40_000, 50_000, 60_000)


def test_one_plain_request_for_the_page_the_link_opens():
    calls = []
    car_offers(CAR, get=answer(page([offer(p) for p in PRICES]), calls=calls), today=DAY)
    ((url, options),) = calls
    assert url == offers_url(CAR)
    assert url.startswith("https://www.otomoto.pl/osobowe/marka/model-x/od-2019?")
    assert options["headers"] == {"User-Agent": "finance-analytics"} and set(options) == {"headers", "timeout"}


def test_a_car_is_asked_about_once_a_day():
    calls = []
    get = answer(page([offer(p) for p in PRICES]), calls=calls)
    first = car_offers(CAR, get=get, today=DAY)
    assert car_offers(CAR, get=get, today=DAY) is first and len(calls) == 1
    car_offers(("marka", "model-x", 2020), get=answer(page([offer(p, year=2020) for p in PRICES])), today=DAY)
    assert car_offers(CAR, get=get, today=DAY + timedelta(days=1)).day == DAY + timedelta(days=1) and len(calls) == 2


def test_other_cars_and_other_currencies_do_not_count():
    others = [offer(1, make="inna"), offer(1, model="model-y"), offer(1, year=2018), offer(1, currency="EUR"), offer(0),
              offer(-5), offer(float("nan")), offer(float("inf"))]
    found = car_offers(CAR, get=answer(page([*others, *[offer(p) for p in PRICES]])), today=DAY)
    assert (found.count, found.low, found.median, found.high) == (5, 40_000, 50_000, 60_000)


def test_an_unknown_model_is_not_taken_for_the_whole_make():
    """The service drops a model it does not know and lists every car of the make."""
    with pytest.raises(OffersError, match="nie zna takiej marki i modelu"):
        car_offers(CAR, get=answer(page([offer(p) for p in PRICES], car="marka")), today=DAY)


@pytest.mark.parametrize("count", [0, 1, 4])
def test_too_few_offers_give_no_price(count):
    with pytest.raises(OffersError, match=f"Za mało ofert.*jest {count}, potrzeba 5"):
        car_offers(CAR, get=answer(page([offer(p) for p in PRICES[:count]])), today=DAY)


@pytest.mark.parametrize(("status", "told"), [
    (403, "nie wpuszcza teraz programów"), (429, "nie wpuszcza teraz programów"), (500, "błędem HTTP 500"),
])
def test_a_refusal_ends_it(status, told):
    calls = []
    with pytest.raises(OffersError, match=told):
        car_offers(CAR, get=answer(status=status, calls=calls), today=DAY)
    assert len(calls) == 1  # no second try, no other way in


def test_a_failed_connection_does_not_repeat_the_request_in_its_message():
    def get(url, **options):
        raise ConnectionError(url)

    with pytest.raises(OffersError) as failed:
        car_offers(CAR, get=get, today=DAY)
    assert str(failed.value) == "Brak połączenia z Otomoto."


@pytest.mark.parametrize("text", [
    "", "<html>Potwierdź, że nie jesteś robotem</html>", '<script id="__NEXT_DATA__">{</script>',
    '<script id="__NEXT_DATA__">[]</script>', '<script id="__NEXT_DATA__">{"props": null}</script>',
    '<script id="__NEXT_DATA__">{"props": {"pageProps": {"urqlState": {"1": {"data": "null"}}}}}</script>',
    '<script id="__NEXT_DATA__">{"props": {"pageProps": {"urqlState": {"1": null}}}}</script>',
])
def test_a_changed_page_is_told_apart(text):
    with pytest.raises(OffersError, match="Nie da się odczytać"):
        car_offers(CAR, get=answer(text), today=DAY)


def test_an_impossible_number_of_offers_is_a_broken_page():
    with pytest.raises(OffersError, match="Nie da się odczytać"):
        car_offers(CAR, get=answer(page([offer(p) for p in PRICES], total=float("inf"))), today=DAY)


def test_broken_data_never_breaks_the_app():
    """Any part of the answer replaced by anything: a price or an OffersError, and nothing of the page in it."""
    rng = random.Random(5)
    junk = [None, 0, -1, "x", [], {}, [None], True, 1e400]

    def spoil(value):
        if rng.random() < 0.04:
            return rng.choice(junk)
        if isinstance(value, dict):
            return {k: spoil(v) for k, v in value.items() if rng.random() > 0.01}
        return [spoil(v) for v in value] if isinstance(value, list) else value

    outcomes = set()
    for _ in range(400):
        search = {"totalCount": 9, "edges": [offer(p) for p in PRICES + PRICES],
                  "appliedFilters": [{"name": "make_model_generation", "value": "marka|model-x"}]}
        state = {"props": {"pageProps": {"urqlState": {"1": {"data": json.dumps({"advertSearch": spoil(search)})}}}}}
        offers._today.clear()
        try:
            found = car_offers(CAR, get=answer(f'<script id="__NEXT_DATA__">{json.dumps(state)}</script>'), today=DAY)
            assert found.count >= 5 and 0 < found.low <= found.median <= found.high <= 90_000
            outcomes.add("price")
        except OffersError as exc:
            assert "SEKRET" not in str(exc)
            outcomes.add("error")
    assert outcomes == {"price", "error"}


@pytest.mark.parametrize(("typed", "key"), [
    (("Škoda", "Seria 3", 2019), ("skoda", "seria-3", 2019)),
    (("Mercedes-Benz", "Klasa C", 2020), ("mercedes-benz", "klasa-c", 2020)),
    (("../konto", "a?b&c#d", 2020), ("konto", "a-b-c-d", 2020)),  # nothing typed can change the address
    (("Marka", None, 2019), None), ((None, "Model", 2019), None), (("Marka", "Model", None), None),
    (("!!!", "Model", 2019), None),
])
def test_the_car_in_the_address(typed, key):
    assert car_key(*typed) == key


def test_nothing_asks_for_offers_but_the_forms():
    """Only a click may ask (D-155): no update, no schedule, no command."""
    source = ROOT / "src" / "finance_analytics"
    users = {path.relative_to(source).as_posix() for path in source.rglob("*.py")
             if "car_offers(" in path.read_text(encoding="utf-8")}
    assert users == {"market/offers.py", "app/ui/wealth_forms.py"}
