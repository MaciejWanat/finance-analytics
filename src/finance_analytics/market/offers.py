"""What sellers ask for cars like the user's: one page of Otomoto, read when the user clicks (D-155).

The terms of the service allow taking a small part of its list and not a repeated, systematic one, hence the rules:
- only a click asks, never a page that opens, the daily update or "Pobierz ceny". So there is no online check: offline
  mode stops automatic calls only (D-031);
- one ordinary list page (`robots.txt` allows it), the newest 32 offers, once a day for a car;
- only their number, median and middle half are kept. No offer is stored, shown or logged;
- a refusal is final: nothing here tries to look like a browser or to get around a block.
Make, model and year leave the computer, nothing else.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date

import numpy as np

from finance_analytics.market.http import http_get
from finance_analytics.sources.accounts import slug

HEADERS = {"User-Agent": "finance-analytics"}  # generic, no personal data
MIN_OFFERS = 5  # fewer say too little about a price
MAX_PRICE = 100_000_000  # PLN; more is a slip
REFUSED = (401, 403, 429, 503)
_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)

Car = tuple[str, str, int]  # make and model as the service writes them in an address, year


class OffersError(RuntimeError):
    """No price; its message is Polish and holds nothing of the answer."""


@dataclass(frozen=True)
class Offers:
    """Asking prices in PLN, with VAT."""

    car: Car
    day: date
    count: int  # offers behind the prices
    total: int  # all offers of such a car
    low: float  # a quarter of them ask less
    median: float
    high: float  # a quarter of them ask more


def car_key(make: str | None, model: str | None, year: int | None) -> Car | None:
    """('Škoda', 'Seria 3', 2019) -> ('skoda', 'seria-3', 2019); None when something is missing."""
    make, model = slug(make or ""), slug(model or "")
    return (make, model, int(year)) if make and model and year else None


def offers_url(car: Car) -> str:
    """The list of undamaged cars of one make, model and year, newest first: what the link opens and the app reads."""
    make, model, year = car
    return (f"https://www.otomoto.pl/osobowe/{make}/{model}/od-{year}?search%5Bfilter_float_year%3Ato%5D={year}"
            "&search%5Bfilter_enum_damaged%5D=0&search%5Border%5D=created_at%3Adesc")


_today: dict[Car, Offers] = {}  # answers of today: a second click on the same day asks nobody


def car_offers(car: Car, *, get=http_get, today: date | None = None) -> Offers:
    """Ask for the offers of `car`; only ever because the user clicked. Raises OffersError."""
    today = today or date.today()
    known = _today.get(car)
    if known and known.day == today:
        return known
    try:
        response = get(offers_url(car), headers=HEADERS, timeout=30)
    except OSError as exc:  # every error of `requests` is one; its text may quote the whole request
        raise OffersError("Brak połączenia z Otomoto.") from exc
    if response.status_code in REFUSED:
        raise OffersError("Otomoto nie wpuszcza teraz programów. Otwórz oferty w przeglądarce.")
    if response.status_code != 200:
        raise OffersError(f"Otomoto odpowiedziało błędem HTTP {response.status_code}. Otwórz oferty w przeglądarce.")
    found = _summary(car, today, response.content.decode("utf-8", errors="replace"))
    _today[car] = found
    return found


def _summary(car: Car, today: date, page: str) -> Offers:
    make, model, year = car
    try:
        search = _search(page)
        # An unknown make or model is dropped in silence, and the list then holds other cars.
        recognised = ("make_model_generation", f"{make}|{model}") in {
            (f["name"], f["value"]) for f in search["appliedFilters"]}
        prices = _prices(car, search["edges"]) if recognised else []
        total = int(search["totalCount"])
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError) as exc:
        raise OffersError("Nie da się odczytać strony Otomoto, pewnie się zmieniła. Otwórz oferty w "
                          "przeglądarce.") from exc
    if not recognised:
        raise OffersError("Otomoto nie zna takiej marki i modelu. Otwórz oferty w przeglądarce, sprawdź, jak ta strona "
                          "je nazywa (np. „Mercedes-Benz”, „Seria 3”), i popraw markę lub model.")
    if len(prices) < MIN_OFFERS:
        raise OffersError(f"Za mało ofert takiego auta z {year} roku, żeby policzyć cenę środkową (jest {len(prices)}, "
                          f"potrzeba {MIN_OFFERS}).")
    low, median, high = (float(v) for v in np.percentile(prices, [25, 50, 75]))
    return Offers(car, today, len(prices), max(total, len(prices)), low, median, high)


def _search(page: str) -> dict:
    """The result of the search, from the data the page carries for its own scripts."""
    found = _DATA.search(page)
    if not found:
        raise ValueError("no data")
    for entry in json.loads(found[1])["props"]["pageProps"]["urqlState"].values():
        data = json.loads(entry.get("data") or "{}") or {}
        if data.get("advertSearch"):
            return data["advertSearch"]
    raise ValueError("no search")


def _prices(car: Car, edges: list[dict]) -> list[float]:
    """The prices of the offers that really are of this make, model and year. A price a company gives without VAT comes
    with the tax added, as the page shows it."""
    make, model, year = car
    prices = []
    for edge in edges:
        offer = edge["node"]
        told = {p["key"]: p["value"] for p in offer["parameters"]}
        amount = offer["price"]["amount"]
        price = float(amount["units"])
        if ((told.get("make"), told.get("model"), told.get("year")) == (make, model, str(year))
                and amount["currencyCode"] == "PLN" and 0 < price < MAX_PRICE):
            prices.append(price)
    return prices
