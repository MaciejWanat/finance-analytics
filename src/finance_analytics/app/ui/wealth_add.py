"""The window that adds something to "Majątek": first the type, then a form with the fields of that type (D-156).

What the window shows is kept in the session under `PAGE_DIALOG`, so a run of the whole page draws it again with what
was typed. It ends when the user closes the window, saves, or goes to another page (`main.py`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import streamlit as st

from finance_analytics.config import Settings
from finance_analytics.sources import assets as asset_files
from ui.components import DIALOG_OPEN, PAGE_DIALOG
from ui.fmt import fmt_money
from ui.glossary import G
from ui.money import money_error, money_input
from ui.wealth_forms import (
    AUTO_BY_DEFAULT,
    EARLIEST,
    FINISHED_BOX,
    KIND_LABELS,
    ROUND,
    SENT,
    ask_offers,
    close_window,
    county_input,
    extras_inputs,
    finish_problem,
    known_from_offers,
    known_inputs,
    known_note,
    known_problem,
    labels_of,
    method_input,
    missing_field,
    next_round,
    offers_button,
    open_window,
    paths,
    run_sync,
    save_problem,
    share_input,
    show_error,
    valuation_inputs,
)

TYPES, DEBT = "types", "debt"  # what the window shows, besides the form of a kind
COLUMNS = 3
MARKETS = {"secondary": "Wtórny (z drugiej ręki)", "primary": "Pierwotny (od dewelopera)"}
STATES = {"finished": "Wykończone", "shell": "Stan deweloperski"}


@dataclass(frozen=True)
class AddType:
    label: str
    title: str  # of its form
    icon: str
    words: str  # under its button


ADD_TYPES = {
    "flat": AddType(KIND_LABELS["flat"], "Dodaj mieszkanie", "apartment", "wycena z cen sprzedaży"),
    "house": AddType(KIND_LABELS["house"], "Dodaj dom", "house", "od wartości, którą znasz"),
    "garage": AddType(KIND_LABELS["garage"], "Dodaj garaż", "garage", "wycena z cen sprzedaży"),
    "premises": AddType(KIND_LABELS["premises"], "Dodaj lokal", "storefront", "sklep, biuro lub usługi"),
    "plot": AddType(KIND_LABELS["plot"], "Dodaj działkę budowlaną", "landscape", "od wartości, którą znasz"),
    "farmland": AddType(KIND_LABELS["farmland"], "Dodaj ziemię rolną", "agriculture", "wycena z cen za hektar"),
    "car": AddType(KIND_LABELS["car"], "Dodaj samochód", "directions_car", "także z cen ofert"),
    "gold": AddType(KIND_LABELS["gold"], "Dodaj złoto fizyczne", "toll", "wycena z ceny NBP"),
    "pension": AddType(KIND_LABELS["pension"], "Dodaj PPK, PPE lub OFE", "work", "wartość z konta"),
    "other": AddType(KIND_LABELS["other"], "Dodaj coś innego", "category", "np. las, biżuteria, sprzęt"),
    DEBT: AddType("Kredyt lub pożyczka", "Dodaj kredyt lub pożyczkę", "credit_card", "to, co spłacasz"),
}


def back_to_types() -> None:
    next_round()  # the next form starts empty
    open_window(TYPES)


def add_window(settings: Settings, items: asset_files.ItemsResult) -> None:
    st.session_state[DIALOG_OPEN] = True

    # One title for both steps: Streamlit takes a window with another title for another window.
    @st.dialog("Dodaj do majątku", width="medium", on_dismiss=close_window)
    def window() -> None:
        step = st.session_state.get(PAGE_DIALOG, TYPES)
        if step == TYPES:
            type_grid()
            return
        round_ = st.session_state.get(ROUND, 0)
        st.button("Zmień typ", icon=":material/arrow_back:", type="tertiary", key="wealth_add_back",
                  on_click=back_to_types)
        chosen = ADD_TYPES[step]
        st.markdown(f"#### :material/{chosen.icon}: {chosen.title}")
        if step == DEBT:
            debt_form(settings, items, round_)
        else:
            asset_form(settings, step, round_)

    window()


def type_grid() -> None:
    st.markdown("Co chcesz dodać?")
    kinds = list(ADD_TYPES)
    for first in range(0, len(kinds), COLUMNS):
        for column, kind in zip(st.columns(COLUMNS), kinds[first: first + COLUMNS], strict=False):
            with column.container(gap="xxsmall"):
                st.button(ADD_TYPES[kind].label, icon=f":material/{ADD_TYPES[kind].icon}:", width="stretch",
                          key=f"wealth_add_{kind}", on_click=open_window, args=(kind,))
                st.caption(ADD_TYPES[kind].words, text_alignment="center")


def asset_form(settings: Settings, kind: str, round_: int) -> None:
    method = "manual"
    if kind in asset_files.AUTO_KINDS:
        method = method_input(kind, f"asset_method_{kind}_{round_}", "auto" if kind in AUTO_BY_DEFAULT else "manual")
    if method == "auto":
        auto_asset_form(settings, kind, round_)
    else:
        manual_asset_form(settings, kind, round_)


def name_input(column, round_: int) -> str:
    return column.text_input("Nazwa", placeholder="krótka nazwa, po której to poznasz", max_chars=60,
                             key=f"asset_name_{round_}", help=G["wealth_name"])


def since_input(column, label: str, round_: int) -> date | None:
    return column.date_input(label, value=None, min_value=EARLIEST, max_value=date.today(), format="DD.MM.YYYY",
                             key=f"asset_since_{round_}", help=G["wealth_since"])


def save_button(round_: int) -> bool:
    """The last step of a form, drawn on the right. No plus: it looks like one more field to add (D-171)."""
    return st.button("Dodaj", type="primary", key=f"wealth_add_save_{round_}")


# ------------------------------------------------------------------------------------------ a flat from a developer
@dataclass(frozen=True)
class DeveloperFlat:
    """What the form asks about a flat of the primary market (D-159)."""

    price: Decimal | None
    price_day: date | None
    finished: bool
    value: Decimal | None  # the price and the cost of the works
    value_day: date | None  # None: the user did not say when it was finished


def market_input(kind: str, round_: int) -> str:
    """Only a flat is asked about: other things have one price."""
    if kind != "flat":
        return "secondary"
    return st.radio("Rynek", list(MARKETS), format_func=MARKETS.get, horizontal=True, key=f"asset_market_{round_}",
                    help=G["wealth_market"])


def developer_inputs(round_: int) -> DeveloperFlat:
    def dated(label: str, day_label: str, name: str, help_: str, example: str) -> tuple[Decimal | None, date | None]:
        left, right = st.columns(2)
        amount = money_input(label, key=f"asset_{name}_{round_}", placeholder=example, help=G[help_], container=left)
        day = right.date_input(day_label, value=None, min_value=EARLIEST, max_value=date.today(), format="DD.MM.YYYY",
                               key=f"asset_{name}_day_{round_}", help=G[f"{help_}_day"])
        return amount, day

    price, price_day = dated("Cena od dewelopera (całość)", "Data tej ceny (opcjonalnie)", "developer",
                             "wealth_developer", "np. 650 000")
    finished = st.radio("Stan mieszkania", list(STATES), format_func=STATES.get, horizontal=True,
                        key=f"asset_state_{round_}", help=G["wealth_state"]) == "finished"
    value, value_day = None, None
    if finished:
        value, value_day = dated("Cena z wykończeniem (całość)", "Od kiedy wykończone (opcjonalnie)", "finished",
                                 "wealth_finished", "np. 800 000")
        cost = f" Na wykończenie wychodzi **{fmt_money(value - price, decimals=0)}**." \
            if price and value and value > price else ""
        st.caption(f"Wpisz cenę od dewelopera razem z kosztem wykończenia, a nie sam koszt prac.{cost}")
    else:
        st.caption("Gdy je wykończysz, dopisz cenę razem z wykończeniem: „Zaktualizuj”, zakładka „Nowa wartość”, "
                   f"z zaznaczonym polem „{FINISHED_BOX}”.")
    return DeveloperFlat(price, price_day, finished, value, value_day)


def developer_amounts(flat: DeveloperFlat, since: date | None, round_: int) -> list[tuple[date, Decimal, str]]:
    """The amounts to save, oldest first. Raises ValueError with what is missing or cannot be right."""
    for name in ("developer", "finished") if flat.finished else ("developer",):
        if error := money_error(f"asset_{name}_{round_}"):
            raise ValueError(error)
    day = flat.price_day or since
    if not flat.price or day is None:
        raise ValueError("wpisz cenę od dewelopera i jej datę (albo „Mam od”)")
    amounts = [(day, flat.price, asset_files.SHELL_NOTE)]
    if flat.finished:
        if not flat.value:
            raise ValueError("wpisz cenę z wykończeniem, a jeśli mieszkanie nie jest wykończone, zaznacz „Stan "
                             "deweloperski”")
        value_day, note = flat.value_day, asset_files.FINISHED_NOTE
        if value_day is None:
            value_day, note = day + timedelta(days=1), asset_files.UNDATED_NOTE
        if problem := finish_problem(flat.price, day, flat.value, value_day):
            raise ValueError(problem)
        if value_day > date.today():
            raise ValueError("cena od dewelopera jest z dzisiaj, a mieszkanie jest już wykończone; popraw jej datę "
                             "albo zaznacz „Stan deweloperski”")
        amounts.append((value_day, flat.value, note))
    return amounts


# ------------------------------------------------------------------------------------------ things
def auto_asset_form(settings: Settings, kind: str, round_: int) -> None:
    """An item valued from public prices: what tells its value, and what the owner knows about it."""
    items_path, values_path = paths(settings)
    left, right = st.columns([3, 1])
    name = name_input(left, round_)
    share = share_input(right, f"asset_share_{round_}")
    county = county_input(f"asset_county_{round_}") if "county" in asset_files.AUTO_FIELDS[kind] else None
    values = valuation_inputs(settings, kind, county, "asset", f"{kind}_{round_}")
    since = since_input(st, "Mam od", round_)
    known, day, found, asking = None, None, None, False
    developer = developer_inputs(round_) if market_input(kind, round_) == "primary" else None
    if kind != "gold" and developer is None:
        known, day = known_inputs(kind, "asset", str(round_))
    extras, extras_problem = extras_inputs("auto", "asset", str(round_)) if kind == "flat" else ({}, None)
    if kind == "car":
        found = known_from_offers(f"asset_{round_}", values)
    st.caption(SENT.get(kind, SENT["county"]))
    with st.container(horizontal=True, horizontal_alignment="distribute" if kind == "car" else "right"):
        if kind == "car":
            asking = offers_button(f"asset_{round_}")
        submitted = save_button(round_)
    if asking:
        ask_offers(f"asset_{round_}", values["make"], values["model"], values["year"])
    if not submitted:
        return
    problem = save_problem(settings) or missing_field(kind, values)
    if not problem and since is None:
        problem = "wpisz, od kiedy to masz („Mam od”)"
    if not problem and kind != "gold" and developer is None:
        problem = known_problem(kind, "asset", str(round_), known, day)
    problem = problem or extras_problem
    if problem:
        show_error(problem)
        return
    amounts = [] if known is None else [(day, known, known_note(found, day))]
    try:
        if developer:
            amounts = developer_amounts(developer, since, round_)
        item = asset_files.add_asset(items_path, name, kind, share=share, since=since, method="auto", **values,
                                     **extras)
    except ValueError as exc:
        show_error(exc)
        return
    for amount in amounts:
        asset_files.append_amount(values_path, item.id, *amount)
    run_sync(settings, f"Dodano składnik „{item.name}”.")


def dated_amount(label: str, day_label: str, key: str, day_key: str) -> tuple[Decimal | None, date | None]:
    """The amount of today, or of the day it was known."""
    left, right = st.columns(2)
    amount = money_input(label, key=key, help=G["wealth_amount"], container=left)
    day = right.date_input(day_label, value=date.today(), min_value=EARLIEST, max_value=date.today(),
                           format="DD.MM.YYYY", key=day_key, help=G["wealth_date"])
    return amount, day


def manual_asset_form(settings: Settings, kind: str, round_: int) -> None:
    items_path, values_path = paths(settings)
    name = name_input(st, round_)
    left, middle, right = st.columns(3)
    currency = left.selectbox("Waluta", asset_files.CURRENCIES, key=f"asset_currency_{round_}",
                              help=G["wealth_currency"])
    share = share_input(middle, f"asset_share_{round_}")
    since = since_input(right, "Mam od (opcjonalnie)", round_)
    field, value, day, developer = f"asset_value_{round_}", None, None, None
    if market_input(kind, round_) == "primary":
        developer = developer_inputs(round_)
    else:
        value, day = dated_amount("Wartość dzisiaj (całość)", "Data wartości", field, f"asset_day_{round_}")
    extras, extras_problem = extras_inputs("manual", "asset", str(round_)) if kind == "flat" else ({}, None)
    st.caption("Wpisz wartość całej rzeczy, nie swojej części: udział aplikacja policzy sama. Bez daty „mam od” "
               "rzecz pojawi się na wykresie dopiero od dnia wpisanej wartości.")
    with st.container(horizontal=True, horizontal_alignment="right"):
        submitted = save_button(round_)
    if not submitted:
        return
    problem = save_problem(settings)
    if not problem and developer is None:
        problem = money_error(field) or ("wpisz wartość i jej datę" if value is None or day is None else None)
    problem = problem or extras_problem
    if problem:
        show_error(problem)
        return
    try:
        amounts = developer_amounts(developer, since, round_) if developer else [(day, value, "")]
        item = asset_files.add_asset(items_path, name, kind, currency=currency, share=share, since=since, **extras)
    except ValueError as exc:
        show_error(exc)
        return
    for amount in amounts:
        asset_files.append_amount(values_path, item.id, *amount)
    run_sync(settings, f"Dodano składnik „{item.name}”.")


def debt_form(settings: Settings, items: asset_files.ItemsResult, round_: int) -> None:
    items_path, values_path = paths(settings)
    names = labels_of(items)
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
    field = f"debt_balance_{round_}"
    balance, day = dated_amount("Saldo do spłaty (całość)", "Data salda", field, f"debt_day_{round_}")
    with st.container(horizontal=True, horizontal_alignment="right"):
        submitted = save_button(round_)
    if not submitted:
        return
    problem = save_problem(settings) or money_error(field)
    if not problem and (balance is None or day is None):
        problem = "wpisz saldo i jego datę"
    if problem:
        show_error(problem)
        return
    try:
        item = asset_files.add_debt(items_path, name, currency=currency, share=share, asset_id=linked)
    except ValueError as exc:
        show_error(exc)
        return
    asset_files.append_amount(values_path, item.id, day, balance)
    run_sync(settings, f"Dodano dług „{item.name}”.")
