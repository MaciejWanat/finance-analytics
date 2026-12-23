"""The forms of "Majątek": adding, changing and removing items and debts and their amounts (D-143, D-144, D-146).

Each writes the user's files, then syncs and reruns the page. Which fields an item has depends on its kind and on how
it is valued (`sources.assets.AUTO_FIELDS`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd
import streamlit as st

from finance_analytics import reports
from finance_analytics.config import Settings
from finance_analytics.market import offers as car_market
from finance_analytics.sources import assets as asset_files
from finance_analytics.sources.places import commune_of, communes, counties, place_label
from finance_analytics.sources.sync import sync
from ui.components import section
from ui.fmt import fmt_date, fmt_money, fmt_number, plural
from ui.glossary import G

EARLIEST = date(1900, 1, 1)  # date fields would otherwise reach only ten years back
KIND_LABELS = {
    "flat": "Mieszkanie", "house": "Dom", "garage": "Garaż", "premises": "Lokal", "plot": "Działka budowlana",
    "farmland": "Ziemia rolna", "car": "Samochód", "gold": "Złoto fizyczne", "pension": "PPK, PPE lub OFE",
    "other": "Inne",
}
SOIL_LABELS = {None: "nie wiem", "good": "dobra", "medium": "średnia", "poor": "słaba"}
AUTO_BY_DEFAULT = ("flat", "garage", "premises", "farmland", "gold")  # the rest start from a value typed by hand
SQUARE_METRES = 10_000  # in a hectare
OFFERS_NOTE = ("Kliknięcie wyśle do Otomoto markę, model i rok, a aplikacja przeczyta jedną stronę z najnowszymi "
               "ofertami. Nic nie pobiera się samo.")
ASKING_NOTE = ("To ceny, o jakie proszą sprzedający, zwykle wyższe od tych, za które auto się sprzedaje. Nie "
               "uwzględniają przebiegu ani stanu Twojego auta, więc popraw kwotę, jeśli trzeba.")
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


def paths(settings: Settings) -> tuple[Path, Path]:
    """assets.yaml and asset_values.csv."""
    return asset_files.assets_file(settings.config_dir), asset_files.values_file(settings.manual_dir)


def run_sync(settings: Settings, message: str) -> None:
    result = sync(settings)
    st.session_state["wealth_round"] = st.session_state.get("wealth_round", 0) + 1  # the forms start empty again
    st.session_state["wealth_message"] = (message, result.errors)
    st.rerun()


def show_error(problem: object) -> None:
    text = str(problem)
    st.error(text[:1].upper() + text[1:], icon=":material/error:")


def money(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))


def number(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def labels_of(items: asset_files.ItemsResult) -> dict[str, str]:
    """Item id -> its name, with the id when two hand-written items share a name."""
    every = [*items.assets, *items.debts]
    names = [item.name for item in every]
    return {item.id: item.name if names.count(item.name) == 1 else f"{item.name} ({item.id})" for item in every}


# ------------------------------------------------------------------------------------------ offers
# The prices sellers ask on Otomoto, read only on a click (D-155). `place` names the spot on the page: its button, its
# answer and the work in progress live in the session state under it.
def offers_button(draw: Callable[..., bool], place: str) -> bool:
    """The button; True in the run that has to ask (then call `ask_offers`). Two runs, as on "Dane rynkowe"."""
    asking = f"offers_asking_{place}"
    busy = st.session_state.get(asking, False)
    draw("Sprawdzam ceny…" if busy else "Sprawdź ceny ofert", icon="spinner" if busy else ":material/search:",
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


def share_input(column, key: str, value: float = 100.0) -> float:
    return column.number_input("Twój udział (%)", min_value=min(0.01, value), max_value=100.0, value=value, step=5.0,
                               format="%.2f", key=key, help=G["wealth_share"])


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


def place_input(column, settings: Settings, county: str | None, key: str, value: str | None = None) -> str | None:
    """The whole county, a commune or district, or an area of one; `value` stays offered even without its sales."""
    options: dict[str | None, str] = {None: "całe miasto lub powiat"}
    if county:
        names = area_names(settings, county)
        for commune, name in communes(county).items():
            options[commune] = name
            options |= {code: place_label(code, names) for code in names if commune_of(code) == commune}
        options |= {code: place_label(code, names) for code in names if code not in options}
        if value and value.startswith(county) and value not in options:
            options[value] = place_label(value, names)
    codes = list(options)
    return column.selectbox("Dzielnica lub okolica (opcjonalnie)", codes,
                            index=codes.index(value) if value in codes else 0, format_func=options.get,
                            key=f"{key}_{county}", help=G["wealth_place"])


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
        values["place"] = place_input(right, settings, county, key("place"), item and item.place)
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


def missing_field(kind: str, values: dict[str, object]) -> str | None:
    """What to ask for first, in plain words; the file checks the rest."""
    wanted = {"county": "wybierz miasto lub powiat",
              "area": "wpisz powierzchnię" if kind == "farmland" else "wpisz metraż",
              "grams": "wpisz wagę czystego złota w gramach", "make": "wpisz markę auta",
              "model": "wpisz model auta", "year": "wpisz rok produkcji"}
    return next((text for field, text in wanted.items() if field in values and values[field] is None), None)


def known_inputs(kind: str, prefix: str, suffix: str) -> tuple[float | None, date | None]:
    """The value the owner knows, and its day; a house, a plot and a car cannot do without."""
    required = kind in asset_files.KNOWN_REQUIRED
    label = "Znana wartość (całość)" if required else "Znasz wartość? (opcjonalnie, całość)"
    place = f"{prefix}_{suffix}"
    if st.session_state.pop(f"offers_new_{place}", False):  # before the fields are drawn, or they cannot be set
        answer = st.session_state[f"offers_{place}"][1]
        st.session_state[f"{prefix}_known_{suffix}"] = rounded(answer.median)
        st.session_state[f"{prefix}_known_day_{suffix}"] = answer.day
    left, right = st.columns(2)
    known = left.number_input(label, min_value=0.0, value=None, step=1000.0, format="%.2f",
                              placeholder="np. cena zakupu", key=f"{prefix}_known_{suffix}", help=G["wealth_known"])
    day = right.date_input("Z jakiego dnia jest ta wartość", value=None, min_value=EARLIEST, max_value=date.today(),
                           format="DD.MM.YYYY", key=f"{prefix}_known_day_{suffix}", help=G["wealth_known"])
    return known, day


def known_problem(kind: str, known: float | None, day: date | None) -> str | None:
    if kind in asset_files.KNOWN_REQUIRED and (known is None or day is None or known <= 0):
        return "wpisz wartość, którą znasz (np. cenę zakupu), i jej datę"
    if (known is None) != (day is None) or (known is not None and known <= 0):
        return "znaną wartość wpisz razem z jej datą (kwota większa od zera) albo zostaw oba pola puste"
    return None


# ------------------------------------------------------------------------------------------ adding
def asset_form(settings: Settings, round_: int) -> None:
    with st.container(border=True):
        st.markdown("#### :material/add_home: Dodaj składnik")
        st.caption("Coś, co masz: nieruchomość, ziemia, samochód, złoto, PPK albo cokolwiek innego. Większość "
                   "aplikacja może wycenić z publicznych cen.")
        # Outside the form, so that the fields below follow them at once.
        first, second = st.columns([2, 3])
        kind = first.selectbox("Rodzaj", list(KIND_LABELS), format_func=KIND_LABELS.get, key=f"asset_kind_{round_}",
                               help=G["wealth_kind"])
        method, county = "manual", None
        if kind in asset_files.AUTO_KINDS:
            with second:
                method = method_input(kind, f"asset_method_{kind}_{round_}",
                                      "auto" if kind in AUTO_BY_DEFAULT else "manual")
        if method == "auto":
            if "county" in asset_files.AUTO_FIELDS[kind]:
                county = county_input(f"asset_county_{round_}")
            auto_asset_form(settings, kind, county, round_)
        else:
            manual_asset_form(settings, kind, round_)


def name_input(column, round_: int) -> str:
    return column.text_input("Nazwa", placeholder="krótka nazwa, po której to poznasz", max_chars=60,
                             key=f"asset_name_{round_}", help=G["wealth_name"])


def auto_asset_form(settings: Settings, kind: str, county: str | None, round_: int) -> None:
    """An item valued from public prices: what tells its value, and what the owner knows about it."""
    items_path, values_path = paths(settings)
    with st.form(f"wealth_auto_{kind}_{round_}", border=False):
        left, right = st.columns([3, 1])
        name = name_input(left, round_)
        share = share_input(right, f"asset_share_{round_}")
        values = valuation_inputs(settings, kind, county, "asset", f"{kind}_{round_}")
        since = st.date_input("Mam od", value=None, min_value=EARLIEST, max_value=date.today(), format="DD.MM.YYYY",
                              key=f"asset_since_{round_}", help=G["wealth_since"])
        known, day, found, asking = None, None, None, False
        if kind != "gold":
            known, day = known_inputs(kind, "asset", str(round_))
        if kind == "car":
            found = known_from_offers(f"asset_{round_}", values)
        st.caption(SENT.get(kind, SENT["county"]))
        with st.container(horizontal=True):
            # The first button of a form is also the one Enter clicks, so it must not be the one that asks.
            submitted = st.form_submit_button("Dodaj składnik", type="primary", icon=":material/add:")
            if kind == "car":
                asking = offers_button(st.form_submit_button, f"asset_{round_}")
    if asking:
        ask_offers(f"asset_{round_}", values["make"], values["model"], values["year"])
    if not submitted:
        return
    problem = missing_field(kind, values)
    if not problem and since is None:
        problem = "wpisz, od kiedy to masz („Mam od”)"
    if not problem and kind != "gold":
        problem = known_problem(kind, known, day)
    if problem:
        show_error(problem)
        return
    try:
        item = asset_files.add_asset(items_path, name, kind, share=Decimal(str(share)), since=since, method="auto",
                                     **values)
    except ValueError as exc:
        show_error(exc)
        return
    if known is not None:
        asset_files.append_amount(values_path, item.id, day, money(known), known_note(found, day))
    run_sync(settings, f"Dodano składnik „{item.name}”.")


def manual_asset_form(settings: Settings, kind: str, round_: int) -> None:
    items_path, values_path = paths(settings)
    with st.form(f"wealth_asset_{round_}", border=False):
        name = name_input(st, round_)
        left, middle, right = st.columns(3)
        currency = left.selectbox("Waluta", asset_files.CURRENCIES, key=f"asset_currency_{round_}",
                                  help=G["wealth_currency"])
        share = share_input(middle, f"asset_share_{round_}")
        since = right.date_input("Mam od (opcjonalnie)", value=None, min_value=EARLIEST, max_value=date.today(),
                                 format="DD.MM.YYYY", key=f"asset_since_{round_}", help=G["wealth_since"])
        left, right = st.columns(2)
        value = left.number_input("Wartość dzisiaj (całość)", min_value=0.0, value=None, step=1000.0,
                                  format="%.2f", placeholder="np. 650000", key=f"asset_value_{round_}",
                                  help=G["wealth_amount"])
        day = right.date_input("Data wartości", value=date.today(), min_value=EARLIEST, max_value=date.today(),
                               format="DD.MM.YYYY", key=f"asset_day_{round_}", help=G["wealth_date"])
        st.caption("Wpisz wartość całej rzeczy, nie swojej części: udział aplikacja policzy sama. Bez daty „mam od” "
                   "rzecz pojawi się na wykresie dopiero od dnia wpisanej wartości.")
        submitted = st.form_submit_button("Dodaj składnik", type="primary", icon=":material/add:")
    if submitted:
        if value is None or day is None:
            show_error("wpisz wartość i jej datę")
            return
        try:
            item = asset_files.add_asset(items_path, name, kind, currency=currency, share=Decimal(str(share)),
                                         since=since)
        except ValueError as exc:
            show_error(exc)
            return
        asset_files.append_amount(values_path, item.id, day, money(value))
        run_sync(settings, f"Dodano składnik „{item.name}”.")


def debt_form(settings: Settings, items: asset_files.ItemsResult, round_: int) -> None:
    items_path, values_path = paths(settings)
    names = labels_of(items)
    with st.container(border=True):
        st.markdown("#### :material/credit_card: Dodaj dług")
        st.caption("Kredyt albo pożyczka, którą spłacasz.")
        with st.form(f"wealth_debt_{round_}", border=False):
            left, right = st.columns([3, 2])
            name = left.text_input("Nazwa długu", placeholder="np. Kredyt hipoteczny", max_chars=60,
                                   key=f"debt_name_{round_}", help=G["wealth_name"])
            linked = right.selectbox("Na co jest ten dług", [None, *[a.id for a in items.assets]],
                                     format_func=lambda i: names.get(i, "bez powiązania"), key=f"debt_linked_{round_}",
                                     help=G["wealth_linked"])
            left, right = st.columns(2)
            currency = left.selectbox("Waluta", asset_files.CURRENCIES, key=f"debt_currency_{round_}",
                                      help=G["wealth_currency"])
            share = share_input(right, f"debt_share_{round_}")
            left, right = st.columns(2)
            balance = left.number_input("Saldo do spłaty (całość)", min_value=0.0, value=None, step=1000.0,
                                        format="%.2f", placeholder="np. 420000", key=f"debt_balance_{round_}",
                                        help=G["wealth_amount"])
            day = right.date_input("Data salda", value=date.today(), min_value=EARLIEST, max_value=date.today(),
                                   format="DD.MM.YYYY", key=f"debt_day_{round_}", help=G["wealth_date"])
            submitted = st.form_submit_button("Dodaj dług", type="primary", icon=":material/add:")
        if submitted:
            if balance is None or day is None:
                show_error("wpisz saldo i jego datę")
                return
            try:
                item = asset_files.add_debt(items_path, name, currency=currency, share=Decimal(str(share)),
                                            asset_id=linked)
            except ValueError as exc:
                show_error(exc)
                return
            asset_files.append_amount(values_path, item.id, day, money(balance))
            run_sync(settings, f"Dodano dług „{item.name}”.")


def amount_form(settings: Settings, items: asset_files.ItemsResult, round_: int) -> None:
    names = labels_of(items)
    with st.container(border=True):
        st.markdown("#### :material/edit_note: Zapisz nową wartość")
        st.caption("Nowa wartość rzeczy albo nowe saldo długu. Obowiązuje do kolejnego wpisu, a przy wycenie "
                   "automatycznej zmienia się od tego dnia razem z cenami. Przy złocie liczonym z ceny NBP wpisane "
                   "kwoty nie są brane pod uwagę.")
        with st.form(f"wealth_amount_{round_}", border=False):
            left, middle, right = st.columns([3, 2, 2])
            item_id = left.selectbox("Składnik albo dług", list(names), format_func=names.get,
                                     key=f"amount_item_{round_}")
            day = middle.date_input("Data", value=date.today(), min_value=EARLIEST, max_value=date.today(),
                                    format="DD.MM.YYYY", key=f"amount_day_{round_}", help=G["wealth_date"])
            amount = right.number_input("Kwota (całość)", min_value=0.0, value=None, step=1000.0, format="%.2f",
                                        key=f"amount_value_{round_}", help=G["wealth_amount"])
            note = st.text_input("Notatka (opcjonalnie)", max_chars=120, key=f"amount_note_{round_}")
            st.caption("Wpisz wartość całej rzeczy, nie swojej części: udział aplikacja policzy sama.")
            submitted = st.form_submit_button("Zapisz wartość", type="primary", icon=":material/add:")
        if submitted:
            if amount is None or day is None:
                show_error("wpisz datę i kwotę")
                return
            save_amount(settings, items, item_id, day, amount, note.strip())


def save_amount(settings: Settings, items: asset_files.ItemsResult, item_id: str, day: date, amount: float,
                note: str) -> None:
    values_path = paths(settings)[1]
    problem = asset_files.check_amount(item_id, day, money(amount), items.ids, date.today())
    if asset_files.ignored_zero(next((a for a in items.assets if a.id == item_id), None), money(amount)):
        problem = asset_files.ZERO_HINT
    taken = {(a.item_id, a.day) for a in asset_files.read_amounts(values_path, items.ids).amounts}
    if not problem and (item_id, day) in taken:
        problem = f"kwota na dzień {fmt_date(day)} już jest zapisana; zmień ją w tabeli poniżej"
    if problem:
        show_error(problem)
        return
    asset_files.append_amount(values_path, item_id, day, money(amount), note)
    run_sync(settings, f"Zapisano wartość „{labels_of(items)[item_id]}” na dzień {fmt_date(day)}.")


def offers_form(settings: Settings, items: asset_files.ItemsResult, round_: int) -> None:
    """A new value of a car the user still has, from what sellers ask today for one like it."""
    today = date.today()
    cars = {item.id: car for item in items.assets if item.kind == "car" and (item.until is None or item.until > today)
            and (car := car_market.car_key(item.make, item.model, item.year))}
    if not cars:
        return
    names = labels_of(items)
    with st.container(border=True):
        st.markdown("#### :material/directions_car: Ceny ofert auta")
        st.caption(f"Ile chcą dziś sprzedający za takie auto: ta sama marka, model i rok. {OFFERS_NOTE}")
        item_id = st.selectbox("Samochód", list(cars), format_func=names.get, key="offers_item")
        car, place = cars[item_id], f"{item_id}_{round_}"
        with st.container(horizontal=True):
            asking = offers_button(st.button, place)
            offers_link(car)
        if asking:
            ask_offers(place, *car)
        found = offers_answer(place, car)
        if not found:
            return
        with st.form(f"wealth_offers_{place}", border=False):
            amount = st.number_input(f"Wartość na {fmt_date(found.day)} (całość)", min_value=0.0,
                                     value=rounded(found.median), step=500.0, format="%.2f",
                                     key=f"offers_amount_{place}", help=G["wealth_offers"])
            submitted = st.form_submit_button("Zapisz wartość auta", type="primary", icon=":material/add:")
        if submitted:
            if amount is None:
                show_error("wpisz kwotę")
            else:
                save_amount(settings, items, item_id, found.day, amount, offers_note(found))


def amounts_editor(settings: Settings, items: asset_files.ItemsResult) -> None:
    """Every entered amount as an editable table, as the balances on "Gotówka" (D-053)."""
    section("Zapisane wartości", "Kliknij komórkę, żeby ją zmienić. Wiersz dodasz na dole tabeli, a usuniesz, "
            "zaznaczając go i klikając ikonę kosza. Na koniec kliknij „Zapisz zmiany”.", help=G["wealth_edit"])
    values_path = paths(settings)[1]
    names = labels_of(items)
    ids = {label: item_id for item_id, label in names.items()}
    # From the file itself, not from the database: saving replaces the whole file, so a row it has and the table does
    # not would be lost (D-151). A file changed meanwhile gives a new table, never edits applied to other rows.
    found = asset_files.read_amounts(values_path, items.ids, date.today())
    rows = sorted(found.amounts, key=lambda a: (a.day, names[a.item_id]))
    original = pd.DataFrame([(names[a.item_id], a.day, float(a.amount), a.note) for a in rows],
                            columns=["item", "day", "value", "notes"]).astype({"value": float})
    file_errors = found.errors
    edit_round = st.session_state.get("wealth_edit_round", 0)
    content = hashlib.sha256(values_path.read_bytes() if values_path.exists() else b"").hexdigest()[:12]
    edited = st.data_editor(
        original, key=f"wealth_editor_{edit_round}_{content}", num_rows="dynamic", hide_index=True, width="stretch",
        disabled=bool(file_errors),
        column_config={
            "item": st.column_config.SelectboxColumn("Składnik albo dług", options=list(ids), required=True),
            "day": st.column_config.DateColumn("Data", format="DD.MM.YYYY", min_value=EARLIEST,
                                               max_value=date.today(), required=True, help=G["wealth_date"]),
            "value": st.column_config.NumberColumn("Kwota (całość, w walucie)", format="%.2f", min_value=0.0,
                                                   required=True, help=G["wealth_amount"]),
            "notes": st.column_config.TextColumn("Notatka", max_chars=120),
        },
    )
    changed = not edited.reset_index(drop=True).equals(original)
    before = st.session_state.get("wealth_edited")  # what the last run showed: the round, the file, unsaved edits
    st.session_state["wealth_edited"] = (edit_round, content, changed)
    if before and before[0] == edit_round and before[1] != content and before[2]:
        st.warning("Plik z wartościami zmienił się, zanim zapisano zmiany w tabeli, więc wczytano go na nowo. Wprowadź "
                   "je jeszcze raz.", icon=":material/warning:")
    if file_errors:
        st.warning("Plik z wartościami ma błędne wiersze (szczegóły na dole strony). Popraw je w pliku CSV albo wgraj "
                   "plik na stronie Importy; do tego czasu edycja w tabeli jest wyłączona, żeby ich nie skasować.",
                   icon=":material/warning:")
    with st.container(horizontal=True):
        save = st.button("Zapisz zmiany", type="primary", icon=":material/save:",
                         disabled=not changed or bool(file_errors))
        undo = st.button("Cofnij zmiany", icon=":material/undo:", disabled=not changed)
    if save:
        rows = [(ids.get(r.item), r.day if pd.notna(r.day) else None, r.value,
                 r.notes if isinstance(r.notes, str) else "") for r in edited.itertuples(index=False)]
        clean, errors = asset_files.check_table(rows, items.ids, date.today())
        if errors:
            for message in errors:
                show_error(message)
        else:
            asset_files.write_amounts(values_path, clean)
            st.session_state["wealth_edit_round"] = edit_round + 1
            run_sync(settings, f"Zapisano wartości: {plural(len(clean), 'wiersz', 'wiersze', 'wierszy')}.")
    if undo:
        st.session_state["wealth_edit_round"] = edit_round + 1
        st.rerun()
    st.caption(f"Plik `{values_path}`.")


def valuation_changes(item: asset_files.AssetConfig, method: str, values: dict[str, object]) -> dict[str, object]:
    """The fields of the way of valuing that differ from the file; those of the other way, or of no use, are cleared."""
    used = values if method == "auto" else {}
    new = {"method": method} | {field: used.get(field) for field in asset_files.VALUATION_FIELDS}
    # A loss left at the default stays out of a file that did not have it.
    if item.method == "auto" and item.yearly_loss is None and new["yearly_loss"] == asset_files.DEFAULT_YEARLY_LOSS:
        new["yearly_loss"] = None
    return {field: value for field, value in new.items() if value != getattr(item, field)}


# ------------------------------------------------------------------------------------------ changing
def change_form(settings: Settings, items: asset_files.ItemsResult, round_: int) -> None:
    """Change an item or remove it with its amounts."""
    items_path, values_path = paths(settings)
    names = labels_of(items)
    every = {item.id: item for item in (*items.assets, *items.debts)}
    with st.container(border=True):
        st.markdown("#### :material/tune: Zmień lub usuń składnik")
        item_id = st.selectbox("Który", list(every), format_func=names.get, key="wealth_change_item")
        item = every[item_id]
        is_asset = isinstance(item, asset_files.AssetConfig)
        key = f"{item_id}_{round_}"
        saved = [a for a in asset_files.read_amounts(values_path, items.ids).amounts if a.item_id == item_id]
        can_auto = is_asset and item.kind in asset_files.AUTO_KINDS
        method, county, auto_item = "manual", None, None
        if can_auto:
            method = method_input(item.kind, f"change_method_{key}", item.method)
            auto_item = item if item.method == "auto" else None
        if method == "auto" and "county" in asset_files.AUTO_FIELDS[item.kind]:
            county = county_input(f"change_county_{key}", auto_item and auto_item.county)
        # A house, a plot or a car switched to automatic without any value: ask for one here.
        ask_known = method == "auto" and item.kind in asset_files.KNOWN_REQUIRED and not any(a.amount for a in saved)
        with st.form(f"wealth_change_{key}", border=False):
            left, right = st.columns([3, 1])
            name = left.text_input("Nazwa", value=item.name, max_chars=60, key=f"change_name_{key}",
                                   help=G["wealth_name"])
            share = share_input(right, f"change_share_{key}", float(item.share))
            values, known, day, found, asking = {}, None, None, None, False
            if method == "auto":
                values = valuation_inputs(settings, item.kind, county, "change", key, auto_item)
                if ask_known:
                    known, day = known_inputs(item.kind, "change", key)
                    if item.kind == "car":
                        found = known_from_offers(f"change_{key}", values)
                        st.caption(SENT["car"])
            elif auto_item:
                st.caption("Po przejściu na wpisywanie liczą się tylko wpisane wartości. Nową dodasz w „Zapisz nową "
                           "wartość”.")
            if is_asset:
                left, right = st.columns(2)
                since = left.date_input("Mam od", value=item.since, **date_limits(item.since),
                                        format="DD.MM.YYYY", key=f"change_since_{key}", help=G["wealth_since"])
                until = right.date_input("Sprzedane (dzień)", value=item.until, **date_limits(item.until),
                                         format="DD.MM.YYYY", key=f"change_until_{key}",
                                         help=G["wealth_until"])
                # A date field that starts with a date cannot be emptied, hence the boxes.
                clear_since = (method != "auto" and item.since is not None
                               and left.checkbox("Usuń datę „mam od”", key=f"change_no_since_{key}"))
                clear_until = item.until is not None and right.checkbox("Nadal to mam", key=f"change_no_until_{key}")
            else:
                options = [None, *[a.id for a in items.assets]]
                linked = st.selectbox("Na co jest ten dług", options,
                                      index=options.index(item.asset_id) if item.asset_id in options else 0,
                                      format_func=lambda i: names.get(i, "bez powiązania"),
                                      key=f"change_linked_{key}", help=G["wealth_linked"])
            with st.container(horizontal=True):
                submitted = st.form_submit_button("Zapisz składnik", icon=":material/save:")  # Enter clicks the first
                if ask_known and item.kind == "car":
                    asking = offers_button(st.form_submit_button, f"change_{key}")
        if asking:
            ask_offers(f"change_{key}", values["make"], values["model"], values["year"])
        if submitted:
            changes: dict[str, object] = {}
            if name.strip() != item.name:
                changes["name"] = name
            if Decimal(str(share)) != item.share:
                changes["share"] = Decimal(str(share))
            if is_asset:
                new_since, new_until = None if clear_since else since, None if clear_until else until
                if new_since != item.since:
                    changes["since"] = new_since
                if new_until != item.until:
                    changes["until"] = new_until
                if can_auto:
                    changes |= valuation_changes(item, method, values)
            elif linked != item.asset_id:
                changes["asset_id"] = linked
            problem = None
            if method == "auto":
                problem = missing_field(item.kind, values) or (known_problem(item.kind, known, day)
                                                               if ask_known else None)
            if problem:
                show_error(problem)
            elif not changes and known is None:
                st.info("Nic się nie zmieniło.", icon=":material/info:")
            else:
                try:
                    if changes:
                        asset_files.update_item(items_path, item_id, **changes)
                except ValueError as exc:
                    show_error(exc)
                else:
                    if known is not None:
                        asset_files.append_amount(values_path, item_id, day, money(known), known_note(found, day))
                    run_sync(settings, f"Zapisano „{name.strip()}”.")

        count = len(saved)
        linked_debts = [d.name for d in items.debts if d.asset_id == item_id]
        extra = f" Powiązane długi ({', '.join(linked_debts)}) zostaną, bez powiązania." if linked_debts else ""
        confirmed = st.checkbox(
            f"Tak, usuń „{names[item_id]}” razem z {plural(count, 'kwotą', 'kwotami', 'kwotami')}.{extra}",
            key=f"wealth_remove_{key}",
        )
        st.caption("Usunięcia nie da się cofnąć. Sprzedaną rzecz lepiej oznaczyć datą sprzedaży: zostaje w historii.")
        if st.button("Usuń składnik", icon=":material/delete:", disabled=not confirmed):
            try:
                asset_files.remove_item(items_path, values_path, item_id)
            except ValueError as exc:
                show_error(exc)
            else:
                run_sync(settings, f"Usunięto „{names[item_id]}”.")


def forms(settings: Settings, items: asset_files.ItemsResult) -> None:
    round_ = st.session_state.get("wealth_round", 0)
    if problem := asset_files.values_problem(paths(settings)[1]):
        # An item would be saved and its amount not.
        show_error(f"{problem} Do tego czasu dodawanie i zmiany są wyłączone.")
        return
    asset_form(settings, round_)
    debt_form(settings, items, round_)
    if items.ids:
        amount_form(settings, items, round_)
        offers_form(settings, items, round_)
    st.caption(":material/table_view: Wartości możesz też pobrać i wgrać jako plik CSV na stronie **Importy**.")
    if items.ids:
        amounts_editor(settings, items)
        change_form(settings, items, round_)
