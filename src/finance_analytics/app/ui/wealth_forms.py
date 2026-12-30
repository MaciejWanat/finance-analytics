"""What the two windows of "Majątek" share: the fields of items, debts and amounts, the prices of car offers and saving
(D-143, D-144, D-146). `ui.wealth_add` adds something new (D-156), `ui.wealth_update` changes what is there (D-158).

A save writes the user's files, then syncs and reruns the page. Which fields an item has depends on its kind and on how
it is valued (`sources.assets.AUTO_FIELDS`).
"""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path

import streamlit as st

from finance_analytics import reports
from finance_analytics.config import Settings
from finance_analytics.market import offers as car_market
from finance_analytics.market.network import OfflineError, is_online
from finance_analytics.market.update import update_county_areas, update_running
from finance_analytics.sources import assets as asset_files
from finance_analytics.sources.manual_csv import lock_problem
from finance_analytics.sources.places import commune_of, communes, counties, place_label
from finance_analytics.sources.sync import sync
from ui.components import DIALOG_OPEN, PAGE_DIALOG
from ui.fmt import fmt_money, fmt_number, plural
from ui.glossary import G
from ui.money import money_error, money_input, set_money
from ui.saved_rows import unique_labels

EARLIEST = date(1900, 1, 1)  # date fields would otherwise reach only ten years back
KIND_LABELS = {
    "flat": "Mieszkanie", "house": "Dom", "garage": "Garaż", "premises": "Lokal", "plot": "Działka budowlana",
    "farmland": "Ziemia rolna", "car": "Samochód", "gold": "Złoto fizyczne", "pension": "PPK, PPE lub OFE",
    "other": "Inne",
}
SOIL_LABELS = {None: "nie wiem", "good": "dobra", "medium": "średnia", "poor": "słaba"}
AUTO_BY_DEFAULT = ("flat", "garage", "premises", "farmland", "gold")  # the rest start from a value typed by hand
SQUARE_METRES = 10_000  # in a hectare
ROUND = "wealth_round"  # part of the keys of the fields in both windows; the next number empties them
OFFERS_NOTE = ("Kliknięcie wyśle do Otomoto markę, model i rok, a aplikacja przeczyta jedną stronę z najnowszymi "
               "ofertami. Nic nie pobiera się samo.")
ASKING_NOTE = ("To ceny, o jakie proszą sprzedający, zwykle wyższe od tych, za które auto się sprzedaje. Nie "
               "uwzględniają przebiegu ani stanu Twojego auta, więc popraw kwotę, jeśli trzeba.")
FINISHED_BOX = "To wartość po wykończeniu"  # of a flat bought unfinished from a developer (D-164)
OFFERS_MARK = "Otomoto:"  # starts the note of an amount taken from offers
# What the form says leaves the computer when an item is valued automatically.
SENT = {
    "county": "Z komputera wychodzi tylko kod powiatu i rodzaj nieruchomości. Adresu aplikacja nie potrzebuje, a "
              "reszta zostaje u Ciebie.",
    "gold": "Aplikacja pobiera z NBP same ceny złota. Waga zostaje u Ciebie.",
    "car": "Nie znasz wartości auta? „Sprawdź ceny ofert” wyśle do Otomoto markę, model i rok, a aplikacja przeczyta "
           "jedną stronę z najnowszymi ofertami. Bez tego kliknięcia dane auta zostają u Ciebie: aplikacja pobiera "
           "tylko wskaźnik cen aut używanych dla całej Polski.",
}
AREAS_SENT = "Z komputera wychodzą tylko kod województwa i kody okolic."


def paths(settings: Settings) -> tuple[Path, Path]:
    """assets.yaml and asset_values.csv."""
    return asset_files.assets_file(settings.config_dir), asset_files.values_file(settings.manual_dir)


def open_window(step: str) -> None:
    """What the page's window shows: the types or one of them (`ui.wealth_add`), or `ui.wealth_update`."""
    st.session_state[PAGE_DIALOG] = step


def next_round() -> None:
    st.session_state[ROUND] = st.session_state.get(ROUND, 0) + 1


def close_window() -> None:
    next_round()
    st.session_state.pop(PAGE_DIALOG, None)
    st.session_state[DIALOG_OPEN] = False


def run_sync(settings: Settings, message: str) -> None:
    """After a save: read the files in, close the window and draw the page again."""
    result = sync(settings)
    close_window()
    st.session_state["wealth_message"] = (message, result.errors)
    st.rerun()


def write_problem(settings: Settings) -> str | None:
    """Why nothing can be added to asset_values.csv as it is. Asked again at every save (`save_problem`): a form
    redraws without the rest of the page."""
    problem = asset_files.values_problem(paths(settings)[1])
    return problem and f"{problem} Do tego czasu dodawanie i zmiany są wyłączone."


def save_problem(settings: Settings) -> str | None:
    """Asked before every save: also whether both files can be written now. An item goes into one and its amount into
    the other, so a file open in a spreadsheet would leave the item without its amount (D-165)."""
    return write_problem(settings) or next(filter(None, map(lock_problem, paths(settings))), None)


def show_error(problem: object) -> None:
    text = str(problem)
    st.error(text[:1].upper() + text[1:], icon=":material/error:")


def number(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def labels_of(items: asset_files.ItemsResult) -> dict[str, str]:
    """Item id -> its name, with the id when two hand-written items share a name."""
    return unique_labels({item.id: item.name for item in [*items.assets, *items.debts]})


# ------------------------------------------------------------------------------------------ offers
# The prices sellers ask on Otomoto, read only on a click (D-155). `place` names the spot on the page: its button, its
# answer and the work in progress live in the session state under it.
def offers_button(place: str) -> bool:
    """The button; True in the run that has to ask (then call `ask_offers`). Two runs, as on "Dane rynkowe"."""
    asking = f"offers_asking_{place}"
    busy = st.session_state.get(asking, False)
    st.button("Sprawdzam ceny…" if busy else "Sprawdź ceny ofert", icon="spinner" if busy else ":material/search:",
              disabled=busy, key=f"offers_check_{place}", on_click=lambda: st.session_state.update({asking: True}))
    return busy


def ask_offers(place: str, make: str | None, model: str | None, year: int | None) -> None:
    """Ask for the offers, keep the answer or what went wrong, and draw the page again."""
    car = car_market.car_key(make, model, year)
    try:
        if car is None:
            answer: car_market.Offers | str = "Wpisz markę, model i rok produkcji auta."
        else:
            answer = car_market.car_offers(car)
    except car_market.OffersError as exc:
        answer = str(exc)
    finally:
        st.session_state[f"offers_asking_{place}"] = False
    st.session_state[f"offers_{place}"] = (car, answer)
    st.session_state[f"offers_new_{place}"] = isinstance(answer, car_market.Offers)  # its price is not in a field yet
    st.rerun()


def found_offers(place: str, car: car_market.Car | None) -> car_market.Offers | None:
    """The answer kept for this very car: another make, model or year needs another question."""
    asked, answer = st.session_state.get(f"offers_{place}", (None, None))
    return answer if isinstance(answer, car_market.Offers) and asked == car else None


def rounded(price: float) -> float:
    return float(round(price, -2))


def offers_range(found: car_market.Offers) -> str:
    return f"{fmt_number(rounded(found.low))}-{fmt_money(rounded(found.high), decimals=0)}"


def offers_note(found: car_market.Offers) -> str:
    """What the file keeps next to an amount taken from offers, with plain spaces: a file edited by hand."""
    note = (f"{OFFERS_MARK} {plural(found.count, 'oferta', 'oferty', 'ofert')}, cena środkowa "
            f"{fmt_money(rounded(found.median), decimals=0)}, połowa {offers_range(found)}")
    return note.replace("\xa0", " ")


def offers_answer(place: str, car: car_market.Car | None) -> car_market.Offers | None:
    """What the last click brought: the prices, or why there are none."""
    found = found_offers(place, car)
    if found:
        shown = (f"{plural(found.count, 'najnowsza oferta', 'najnowsze oferty', 'najnowszych ofert')} z {found.total}"
                 if found.total > found.count else plural(found.count, "oferta", "oferty", "ofert"))
        st.info(f"**Cena środkowa: {fmt_money(rounded(found.median), decimals=0)}** ({shown}). Połowa ofert to "
                f"{offers_range(found)}. {ASKING_NOTE}", icon=":material/directions_car:")
    else:
        asked, answer = st.session_state.get(f"offers_{place}", (None, None))
        if isinstance(answer, str) and asked == car:
            st.warning(answer, icon=":material/warning:")
    return found


def offers_link(car: car_market.Car) -> None:
    st.link_button("Otwórz te oferty na Otomoto", car_market.offers_url(car), icon=":material/open_in_new:")


def known_from_offers(place: str, values: dict[str, object]) -> car_market.Offers | None:
    """In a form: what the click brought about the car typed in, with a link to the same list."""
    car = car_market.car_key(values["make"], values["model"], values["year"])
    found = offers_answer(place, car)
    if car and f"offers_{place}" in st.session_state:
        offers_link(car)
    return found


def known_note(found: car_market.Offers | None, day: date) -> str:
    """The note of a known value typed in a form: where it comes from when offers of the same day were checked."""
    return offers_note(found) if found and found.day == day else ""


# ------------------------------------------------------------------------------------------ fields
def date_limits(stored: date | None = None) -> dict[str, date]:
    """Up to today, but a date already in the file, e.g. of a sale agreed for next month, must fit too."""
    days = [EARLIEST, date.today(), *([stored] if stored else [])]
    return {"min_value": min(days), "max_value": max(days)}


def share_input(column, key: str, value: Decimal = Decimal(100)) -> Decimal:
    share = float(value)
    return number(column.number_input("Twój udział (%)", min_value=min(0.01, share), max_value=100.0, value=share,
                                      step=5.0, format="%.2f", key=key, help=G["wealth_share"]))


def method_label(kind: str, method: str) -> str:
    if method == "manual":
        return "Wpisuję wartość sam"
    source = {"gold": "z ceny złota NBP", "car": "z cen aut używanych"}.get(kind, "z cen sprzedaży")
    return f"Automatycznie {source}"


def method_input(kind: str, key: str, value: str) -> str:
    methods = ["auto", "manual"]
    return st.radio("Jak wyceniać", methods, index=methods.index(value), key=key, horizontal=True,
                    format_func=lambda m: method_label(kind, m), help=G["wealth_method"])


def county_input(key: str, value: str | None = None) -> str | None:
    codes = list(counties())
    return st.selectbox("Miasto lub powiat", codes, index=codes.index(value) if value in codes else None,
                        format_func=lambda code: counties()[code].long_label, key=key,
                        placeholder="Zacznij pisać, np. Kraków", help=G["wealth_county"])


def area_names(settings: Settings, county: str) -> dict[str, str]:
    """Cadastral area -> its name, for the areas with enough sales; empty before the download."""
    areas = reports.property_areas(settings.db_path, county)
    return dict(zip(areas["code"], areas["name"], strict=True))


def fetch_areas(slot, settings: Settings, county: str, key: str, saved_county: str | None) -> None:
    """Download what the list of areas of this county lacks, when the user is choosing one (D-157).

    Online at once, but once per county and session; offline, or after a failure, on a click. Without them the item
    can still be saved, for the whole county. `saved_county` is the item's own: a page that opens on it asks nothing by
    itself, and its list may be a month old.
    """
    if reports.county_areas_ready(settings.db_path, county):
        return
    own = county == saved_county
    if own and area_names(settings, county):
        return
    tried: dict[str, str] = st.session_state.setdefault("wealth_areas_tried", {})  # county -> what went wrong
    clicked = st.session_state.pop(f"areas_asked_{key}", False)
    online = is_online(settings)
    note = slot.empty()
    if (clicked or online and not own and county not in tried) and not update_running():
        failure = "Nie udało się pobrać okolic."
        with note.container(), st.spinner(f"Pobieram ceny i okolice, to potrwa do minuty. {AREAS_SENT}"):
            # No progress on the page: drawing would stop the download when the user types meanwhile. For the same
            # reason the answer goes into the dictionary at hand and not through the session state.
            try:
                report = update_county_areas(settings, county, manual=clicked)
                failure = "; ".join(f"{label}: {text}" for label, text in report.errors.items()) or failure
            except (OfflineError, sqlite3.Error) as exc:
                failure = str(exc)
            finally:
                tried[county] = failure
        if reports.county_areas_ready(settings.db_path, county):
            note.empty()
            return
    with note.container():
        if update_running():
            st.caption(":material/sync: Trwa pobieranie cen. Okolice pobierzesz, gdy się skończy.")
        elif county in tried:
            st.warning(f"{tried[county].rstrip('.')}. Możesz zapisać bez okolicy albo spróbować ponownie.",
                       icon=":material/warning:")
        else:
            why = "Lista okolic nie jest jeszcze pobrana." if online else "Offline nic nie pobiera się samo."
            st.caption(f"{why} {AREAS_SENT}")
        st.button("Spróbuj ponownie" if county in tried else "Pobierz okolice", icon=":material/download:",
                  key=f"areas_fetch_{key}", on_click=lambda: st.session_state.update({f"areas_asked_{key}": True}))


def place_input(column, settings: Settings, county: str | None, key: str, value: str | None = None,
                saved_county: str | None = None) -> str | None:
    """The whole county, a commune or district, or an area of one; `value` stays offered even without its sales."""
    options: dict[str | None, str] = {None: "całe miasto lub powiat"}
    select, below = column.container(), column.container()
    if county:
        fetch_areas(below, settings, county, f"{key}_{county}", saved_county)
        names = area_names(settings, county)
        for commune, name in communes(county).items():
            options[commune] = name
            options |= {code: place_label(code, names) for code in names if commune_of(code) == commune}
        options |= {code: place_label(code, names) for code in names if code not in options}
        if value and value.startswith(county) and value not in options:
            options[value] = place_label(value, names)
    codes = list(options)
    return select.selectbox("Dzielnica lub okolica (opcjonalnie)", codes,
                            index=codes.index(value) if value in codes else 0, format_func=options.get,
                            placeholder=options[None], key=f"{key}_{county}", help=G["wealth_place"])


def area_input(column, kind: str, key: str, area: Decimal | None = None) -> Decimal | None:
    """The area in m²; farmland is typed in hectares."""
    low, high = asset_files.AUTO_AREA[kind]
    farm = kind == "farmland"
    unit = SQUARE_METRES if farm else 1
    value = None if area is None or not low <= area <= high else float(area) / unit
    label, help_, example = (("Powierzchnia (ha)", G["wealth_area_farmland"], "np. 2,5") if farm else
                             ("Metraż (m²)", G["wealth_area_premises" if kind == "premises" else "wealth_area"],
                              "np. 52"))
    typed = column.number_input(label, min_value=low / unit, max_value=high / unit, value=value,
                                step=0.1 if farm else 1.0, format="%.4f" if farm else "%.2f", placeholder=example,
                                key=key, help=help_)
    return None if typed is None else number(typed) * unit


def valuation_inputs(settings: Settings, kind: str, county: str | None, prefix: str, suffix: str,
                     item: asset_files.AssetConfig | None = None) -> dict[str, object]:
    """The fields this kind needs besides the county, filled from `item`. Keys are `<prefix>_<field>_<suffix>`."""
    fields = asset_files.AUTO_FIELDS[kind]
    values: dict[str, object] = {"county": county} if "county" in fields else {}

    def key(name: str) -> str:
        return f"{prefix}_{name}_{suffix}"

    if kind == "flat":
        left, right = st.columns([2, 3])
        values["area"] = area_input(left, kind, key("area"), item and item.area)
        values["place"] = place_input(right, settings, county, key("place"), item and item.place, item and item.county)
    elif kind == "premises":
        values["area"] = area_input(st, kind, key("area"), item and item.area)
    elif kind == "farmland":
        left, right = st.columns(2)
        values["area"] = area_input(left, kind, key("area"), item and item.area)
        soils = list(SOIL_LABELS)
        values["soil"] = right.selectbox("Gleba (opcjonalnie)", soils, index=soils.index(item.soil if item else None),
                                         format_func=SOIL_LABELS.get, key=key("soil"), help=G["wealth_soil"])
    elif kind == "gold":
        grams = item.grams if item else None
        typed = st.number_input("Waga czystego złota (g)", min_value=min(0.01, float(grams or 1)),
                                max_value=float(asset_files.MAX_GRAMS), value=None if grams is None else float(grams),
                                step=1.0, format="%.2f", placeholder="np. 31,1 (jedna uncja)", key=key("grams"),
                                help=G["wealth_grams"])
        values["grams"] = number(typed)
    elif kind == "car":
        left, middle, right = st.columns([2, 2, 1])
        values["make"] = left.text_input("Marka", value=(item and item.make) or "", max_chars=40, key=key("make"),
                                         help=G["wealth_make"]).strip() or None
        values["model"] = middle.text_input("Model", value=(item and item.model) or "", max_chars=40,
                                            key=key("model"), help=G["wealth_model"]).strip() or None
        values["year"] = right.number_input(
            "Rok produkcji", min_value=asset_files.FIRST_CAR_YEAR, max_value=date.today().year + 1,
            value=item and item.year, step=1, key=key("year"), help=G["wealth_year"])
        loss = item.yearly_loss if item and item.yearly_loss is not None else asset_files.DEFAULT_YEARLY_LOSS
        values["yearly_loss"] = number(st.number_input(
            "Utrata wartości z wiekiem (% rocznie)", min_value=0.0, max_value=max(99.0, float(loss)), value=float(loss),
            step=1.0, format="%.1f", key=key("loss"), help=G["wealth_loss"]))
        st.caption("Starsze auto jest warte mniej. 12% rocznie to ostrożny środek: po pięciu latach zostaje trochę "
                   "ponad połowa. Możesz to zmienić.")
    return values


def extra_amount(label: str, key: str, value: Decimal | None, example: str, text: str, container) -> Decimal | None:
    typed = money_input(label, key=key, value=value, placeholder=example, help=G[text], container=container)
    return typed or None  # 0 says that there is none, like an empty field


def parking_inputs(method: str, prefix: str, suffix: str, item: asset_files.AssetConfig | None = None
                   ) -> tuple[dict[str, object], str | None]:
    """The parking places of a flat, added to its value (D-170), and what is wrong with them. The field of the amount is
    there from the start and empty means that there is no place (D-173); only a flat valued from sales offers to value
    the places so too. `item`: the flat they are changed for."""
    field, _ = st.columns(2)
    if method == "auto" and st.checkbox(
            "Nie znam kwoty, wyceń z cen sprzedaży", value=bool(item and item.parking_places),
            key=f"{prefix}_parking_sales_{suffix}", help=G["wealth_parking_sales"]):
        places = field.number_input("Ile miejsc", min_value=1, max_value=asset_files.MAX_PARKING_PLACES,
                                    value=(item and item.parking_places) or 1, step=1,
                                    key=f"{prefix}_parking_places_{suffix}", help=G["wealth_parking_places"])
        return {"parking_places": places, "parking": None}, None
    key = f"{prefix}_parking_{suffix}"
    parking = extra_amount("Cena lub wartość miejsca parkingowego", key, item and item.parking, "np. 45 000",
                           "wealth_parking", field)
    return {"parking_places": None, "parking": parking}, money_error(key)


def storage_inputs(prefix: str, suffix: str, item: asset_files.AssetConfig | None = None
                   ) -> tuple[dict[str, object], str | None]:
    """The storage room of a flat: its value, added to the one of the flat (D-170), and its size (D-172)."""
    key, size = f"{prefix}_storage_{suffix}", f"{prefix}_storage_area_{suffix}"
    left, right = st.columns(2)
    storage = extra_amount("Cena lub wartość komórki", key, item and item.storage, "np. 10 000", "wealth_storage", left)
    if item and item.storage_area and size not in st.session_state:
        st.session_state[size] = float(item.storage_area)  # as a `value` it could not be emptied
    area = number(right.number_input("Metraż komórki (m², opcjonalnie)", min_value=0.0, value=None, step=0.5,
                                     max_value=float(asset_files.MAX_STORAGE_AREA), format="%.2f", placeholder="np. 4",
                                     key=size, help=G["wealth_storage_area"])) or None
    problem = money_error(key) or (asset_files.AREA_ALONE if area and storage is None else None)
    return {"storage": storage, "storage_area": area}, problem


def extras_inputs(method: str, prefix: str, suffix: str) -> tuple[dict[str, object], str | None]:
    """In the form of a new flat: its parking place and its storage room, each under a heading of its own."""
    st.markdown("**Miejsce parkingowe (opcjonalnie)**", help=G["wealth_parking_place"])
    parking, problem = parking_inputs(method, prefix, suffix)
    st.markdown("**Komórka lokatorska (opcjonalnie)**")
    storage, storage_problem = storage_inputs(prefix, suffix)
    st.caption("Nie masz miejsca parkingowego albo komórki? Zostaw puste pole. Wpisane kwoty doliczą się do wartości "
               "mieszkania, więc nie wpisuj ich, jeśli kwota mieszkania już je obejmuje.")
    return parking | storage, problem or storage_problem


def missing_field(kind: str, values: dict[str, object]) -> str | None:
    """What to ask for first, in plain words; the file checks the rest."""
    wanted = {"county": "wybierz miasto lub powiat",
              "area": "wpisz powierzchnię" if kind == "farmland" else "wpisz metraż",
              "grams": "wpisz wagę czystego złota w gramach", "make": "wpisz markę auta",
              "model": "wpisz model auta", "year": "wpisz rok produkcji"}
    return next((text for field, text in wanted.items() if field in values and values[field] is None), None)


def known_inputs(kind: str, prefix: str, suffix: str) -> tuple[Decimal | None, date | None]:
    """The value the owner knows, and its day; a house, a plot and a car cannot do without."""
    required = kind in asset_files.KNOWN_REQUIRED
    label = "Znana wartość (całość)" if required else "Znasz wartość? (opcjonalnie, całość)"
    place = f"{prefix}_{suffix}"
    if st.session_state.pop(f"offers_new_{place}", False):  # before the fields are drawn, or they cannot be set
        answer = st.session_state[f"offers_{place}"][1]
        set_money(f"{prefix}_known_{suffix}", rounded(answer.median))
        st.session_state[f"{prefix}_known_day_{suffix}"] = answer.day
    left, right = st.columns(2)
    known = money_input(label, key=f"{prefix}_known_{suffix}", placeholder="np. cena zakupu", help=G["wealth_known"],
                        container=left)
    day = right.date_input("Z jakiego dnia jest ta wartość", value=None, min_value=EARLIEST, max_value=date.today(),
                           format="DD.MM.YYYY", key=f"{prefix}_known_day_{suffix}", help=G["wealth_known"])
    return known, day


def known_problem(kind: str, prefix: str, suffix: str, known: Decimal | None, day: date | None) -> str | None:
    if error := money_error(f"{prefix}_known_{suffix}"):
        return error
    if kind in asset_files.KNOWN_REQUIRED and (known is None or day is None or known <= 0):
        return "wpisz wartość, którą znasz (np. cenę zakupu), i jej datę"
    if (known is None) != (day is None) or (known is not None and known <= 0):
        return "znaną wartość wpisz razem z jej datą (kwota większa od zera) albo zostaw oba pola puste"
    return None


def finish_problem(price: Decimal, price_day: date, value: Decimal, value_day: date) -> str | None:
    """What cannot be right about the value of a finished flat next to the price it was bought for."""
    if value < price:
        return ("wartość z wykończeniem jest niższa od ceny od dewelopera; wpisz wartość całego mieszkania, a nie sam "
                "koszt wykończenia")
    return "data wykończenia musi być późniejsza niż data ceny od dewelopera" if value_day <= price_day else None
