"""The window that changes what is already in "Majątek" (D-158): the user chooses an item or a debt, and everything
about it is there in tabs: a new value or balance, the amounts entered so far, of a flat its parking place and its
storage room (D-171, D-173), its data, and removing it.

As the window of `ui.wealth_add`, it is kept in the session under `PAGE_DIALOG`. Every tab is drawn on each run, so what
was typed in one stays while the user looks at another.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import streamlit as st

from finance_analytics.config import Settings
from finance_analytics.market import offers as car_market
from finance_analytics.sources import assets as asset_files
from ui.components import DIALOG_OPEN, PAGE_DIALOG
from ui.fmt import fmt_date, fmt_money, plural
from ui.glossary import G
from ui.money import money_error, money_input, set_money
from ui.saved_rows import saved_rows_editor
from ui.wealth_add import TYPES, add_window
from ui.wealth_forms import (
    EARLIEST,
    FINISHED_BOX,
    OFFERS_NOTE,
    ROUND,
    SENT,
    ask_offers,
    close_window,
    county_input,
    date_limits,
    finish_problem,
    known_from_offers,
    known_inputs,
    known_note,
    known_problem,
    labels_of,
    method_input,
    missing_field,
    offers_answer,
    offers_button,
    offers_link,
    open_window,
    parking_inputs,
    paths,
    rounded,
    run_sync,
    save_problem,
    share_input,
    show_error,
    storage_inputs,
    valuation_inputs,
    write_problem,
)

UPDATE = "update"  # what PAGE_DIALOG holds while this window is open
EXTRA_TABS = PARKING_TAB, STORAGE_TAB = "Parking", "Komórka"  # only of a flat (D-173)

Item = asset_files.AssetConfig | asset_files.DebtConfig


def edit_buttons(settings: Settings, items: asset_files.ItemsResult) -> None:
    """"Dodaj" and "Zaktualizuj". They only say what to open: `edit_window` draws it at the start of the next run."""
    problem = write_problem(settings)
    with st.container(horizontal=True):
        st.button("Dodaj", type="secondary" if items.ids else "primary", icon=":material/add:",
                  key="wealth_add", help=G["wealth_add"], disabled=problem is not None,
                  on_click=open_window, args=(TYPES,))
        if items.ids:
            st.button("Zaktualizuj", icon=":material/edit:", key="wealth_update", help=G["wealth_update"],
                      disabled=problem is not None, on_click=open_window, args=(UPDATE,))
    if problem:
        show_error(problem)


def edit_window(settings: Settings, items: asset_files.ItemsResult) -> None:
    """The window of the button that was clicked, while it is open."""
    step = st.session_state.get(PAGE_DIALOG)
    if step == UPDATE and items.ids:
        update_window(settings, items)
    elif step and step != UPDATE:
        add_window(settings, items)


def update_window(settings: Settings, items: asset_files.ItemsResult) -> None:
    st.session_state[DIALOG_OPEN] = True

    @st.dialog("Zaktualizuj majątek", width="medium", on_dismiss=close_window)
    def window() -> None:
        every: dict[str, Item] = {item.id: item for item in (*items.assets, *items.debts)}
        item_id = st.selectbox("Co chcesz zaktualizować?", list(every), format_func=labels_of(items).get,
                               index=0 if len(every) == 1 else None, placeholder="Wybierz rzecz albo dług",
                               key="wealth_update_item")
        if item_id is None:
            return
        item, key = every[item_id], f"{item_id}_{st.session_state.get(ROUND, 0)}"
        found = asset_files.read_amounts(paths(settings)[1], items.ids, date.today())
        debt = isinstance(item, asset_files.DebtConfig)
        flat = not debt and item.kind == "flat"
        value, history, *extras, data, remove = st.tabs(["Nowe saldo" if debt else "Nowa wartość", "Historia kwot",
                                                         *(EXTRA_TABS if flat else ()), "Dane", "Usuń"])
        saved = [amount for amount in found.amounts if amount.item_id == item_id]
        with value:
            amount_form(settings, item, key, saved)
        with history:
            amounts_editor(settings, items, item_id, key, found)
        if flat:
            with extras[0]:
                parking_form(settings, item, key)
            with extras[1]:
                storage_form(settings, item, key)
        with data:
            change_form(settings, items, item, key, saved)
        with remove:
            remove_form(settings, items, item_id, key, len(saved))

    window()


# ------------------------------------------------------------------------------------------ a new amount
def amount_form(settings: Settings, item: Item, key: str, saved: list[asset_files.Amount]) -> None:
    debt = isinstance(item, asset_files.DebtConfig)
    auto = not debt and item.method == "auto"
    if auto and item.kind == "gold":
        st.info("Wartość złota liczy się sama: waga razy cena z NBP. Wpisane kwoty nie są brane pod uwagę.",
                icon=":material/info:")
    if saved:
        last = max(saved, key=lambda amount: amount.day)
        st.caption(f"Ostatnio wpisane: **{fmt_money(last.amount, item.currency)}** z {fmt_date(last.day)}.")
    field, day_field, place = f"amount_value_{key}", f"amount_day_{key}", f"amount_{key}"
    car = None
    if auto and item.kind == "car" and (item.until is None or item.until > date.today()):
        car = car_market.car_key(item.make, item.model, item.year)
    if st.session_state.pop(f"offers_new_{place}", False):  # before the fields are drawn, or they cannot be set
        answer = st.session_state[f"offers_{place}"][1]
        set_money(field, rounded(answer.median))
        st.session_state[day_field] = answer.day
    sold = None if debt or item.until is None or item.until > date.today() else max(item.until, EARLIEST)
    if day_field not in st.session_state:
        st.session_state[day_field] = sold or date.today()
    left, right = st.columns(2)
    amount = money_input("Ile zostało do spłaty (całość)" if debt else "Ile to jest warte (całość)", key=field,
                         help=G["wealth_offers"] if car else G["wealth_amount"], container=left)
    day = right.date_input("Na jaki dzień", min_value=EARLIEST, max_value=date.today(), format="DD.MM.YYYY",
                           key=day_field, help=G["wealth_date"])
    found = None
    if car:
        found = offers_answer(place, car)
        with st.container(horizontal=True):
            asking = offers_button(place)
            offers_link(car)
        st.caption(f"Nie wiesz, ile wpisać? Sprawdź, ile chcą dziś sprzedający za takie auto. {OFFERS_NOTE}")
        if asking:
            ask_offers(place, *car)
    shell = None if debt else bought_unfinished(saved)
    finished = shell is not None and st.checkbox(FINISHED_BOX, key=f"amount_finished_{key}",
                                                 help=G["wealth_finish_box"])
    note = st.text_input("Notatka (opcjonalnie)", max_chars=100, key=f"amount_note_{key}")
    st.caption("Wpisz całą kwotę, nie swoją część: udział aplikacja policzy sama. "
               + ("Saldo obowiązuje do następnego wpisu." if debt else
                  f"Sprzedane {fmt_date(sold)}: cenę sprzedaży wpisz z tą datą." if sold else
                  "Od tego dnia wartość zmienia się razem z cenami." if auto and item.kind != "gold" else
                  "Wartość obowiązuje do następnego wpisu.")
               + (f" Kwota dotyczy samego mieszkania: te z zakładek „{PARKING_TAB}” i „{STORAGE_TAB}” doliczą się same."
                  if not debt and item.has_extras else ""))
    if st.button("Zapisz saldo" if debt else "Zapisz wartość", type="primary", icon=":material/save:",
                 key=f"amount_save_{key}"):
        if amount is None or day is None:
            show_error(money_error(field) or "wpisz datę i kwotę")
        elif finished and (problem := finish_problem(shell.amount, shell.day, amount, day)):
            show_error(problem)
        elif finished:
            marked = ", ".join(filter(None, [asset_files.FINISHED_NOTE, note.strip()]))
            save_amount(settings, item.id, day, amount, marked)
        else:
            save_amount(settings, item.id, day, amount, note.strip() or known_note(found, day))


def bought_unfinished(saved: list[asset_files.Amount]) -> asset_files.Amount | None:
    """The developer's price of a flat whose value once finished is not known yet (D-164)."""
    if any(amount.note.strip().startswith(asset_files.FINISHED_NOTE) for amount in saved):
        return None
    prices = [amount for amount in saved if amount.note.strip().startswith(asset_files.SHELL_NOTE)]
    return max(prices, key=lambda amount: amount.day, default=None)


def day_taken(day: date) -> str:
    return f"kwota na dzień {fmt_date(day)} już jest zapisana; zmień ją w zakładce „Historia kwot”"


def save_amount(settings: Settings, item_id: str, day: date, amount: Decimal, note: str) -> None:
    items_path, values_path = paths(settings)
    items = asset_files.load_items(items_path)  # the form may have stood open while the file was changed by hand
    asset = next((a for a in items.assets if a.id == item_id), None)
    problem = (save_problem(settings) or asset_files.check_amount(item_id, day, amount, items.ids, date.today())
               or asset_files.late_problem(asset, day))
    if not problem and asset_files.ignored_zero(asset, amount):
        problem = asset_files.ZERO_HINT
    if not problem and (item_id, day) in {(a.item_id, a.day)
                                          for a in asset_files.read_amounts(values_path, items.ids).amounts}:
        problem = day_taken(day)
    if problem:
        show_error(problem)
        return
    asset_files.append_amount(values_path, item_id, day, amount, note)
    what = "saldo" if item_id in {debt.id for debt in items.debts} else "wartość"
    run_sync(settings, f"Zapisano {what} „{labels_of(items)[item_id]}” na dzień {fmt_date(day)}.")


# ------------------------------------------------------------------------------------------ the amounts so far
def amounts_editor(settings: Settings, items: asset_files.ItemsResult, item_id: str, key: str,
                   found: asset_files.AmountsResult) -> None:
    """The amounts of one item as an editable table. The file holds those of all items, so a save puts the others back
    as they are; any row the reader cannot use locks the table."""
    st.caption("Kliknij komórkę, żeby ją zmienić. Wiersz usuniesz, zaznaczając go i klikając ikonę kosza. Na koniec "
               "kliknij „Zapisz zmiany”.", help=G["wealth_edit"])
    values_path = paths(settings)[1]
    others = [(a.item_id, a.day, a.amount, a.note) for a in found.amounts if a.item_id != item_id]
    saved_rows_editor(
        values_path, [(a.item_id, a.day, a.amount, a.note) for a in found.amounts if a.item_id == item_id],
        found.errors, labels_of(items), state=f"wealth_{key}", what=("kwoty", "kwotami"), only=item_id,
        columns={
            "day": st.column_config.DateColumn("Data", format="DD.MM.YYYY", min_value=EARLIEST,
                                               max_value=date.today(), required=True, help=G["wealth_date"]),
            "value": st.column_config.NumberColumn("Kwota (całość)", format="%.2f", min_value=0.0,
                                                   required=True, help=G["wealth_amount"]),
        },
        file_columns=asset_files.AMOUNT_COLUMNS,
        check=lambda rows: asset_files.check_table(rows, items.ids, date.today()),
        write=lambda path, rows: asset_files.write_amounts(path, [*others, *rows]),
        saved=lambda message: run_sync(settings, message),
    )
    st.caption(":material/table_view: Kwoty wszystkich rzeczy naraz pobierzesz i wgrasz jako plik CSV na stronie "
               "**Importy**.")


# ------------------------------------------------------------------------------------------ what belongs to a flat
def parking_form(settings: Settings, flat: asset_files.AssetConfig, key: str) -> None:
    st.caption("Wpisz, ile zapłaciłeś za miejsce parkingowe albo ile jest dziś warte. Kwota doliczy się do wartości "
               "mieszkania. Nie masz miejsca albo kwota mieszkania już je obejmuje? Zostaw puste pole.",
               help=G["wealth_parking_place"])
    save_extra(settings, flat, f"parking_save_{key}", "miejsce parkingowe",
               *parking_inputs(flat.method, "change", key, flat))


def storage_form(settings: Settings, flat: asset_files.AssetConfig, key: str) -> None:
    st.caption("Wpisz, ile zapłaciłeś za komórkę albo ile jest dziś warta. Kwota doliczy się do wartości mieszkania. "
               "Nie masz komórki albo kwota mieszkania już ją obejmuje? Zostaw puste pole.")
    save_extra(settings, flat, f"storage_save_{key}", "komórkę", *storage_inputs("change", key, flat))


def save_extra(settings: Settings, flat: asset_files.AssetConfig, key: str, what: str, fields: dict[str, object],
               problem: str | None) -> None:
    """The button under the fields of a parking place or of a storage room, and what it does."""
    if not st.button(f"Zapisz {what}", type="primary", icon=":material/save:", key=key):
        return
    changes = {field: value for field, value in fields.items() if value != getattr(flat, field)}
    problem = save_problem(settings) or problem
    if problem:
        show_error(problem)
    elif not changes:
        st.info("Nic się nie zmieniło.", icon=":material/info:")
    else:
        try:
            asset_files.update_item(paths(settings)[0], flat.id, **changes)
        except ValueError as exc:
            show_error(exc)
        else:
            run_sync(settings, f"Zapisano {what}: „{flat.name}”.")


# ------------------------------------------------------------------------------------------ data
def valuation_changes(item: asset_files.AssetConfig, method: str, values: dict[str, object]) -> dict[str, object]:
    """The fields of the way of valuing that differ from the file; those of the other way, or of no use, are cleared."""
    used = values if method == "auto" else {}
    new = {"method": method} | {field: used.get(field) for field in asset_files.VALUATION_FIELDS}
    # A loss left at the default stays out of a file that did not have it.
    if item.method == "auto" and item.yearly_loss is None and new["yearly_loss"] == asset_files.DEFAULT_YEARLY_LOSS:
        new["yearly_loss"] = None
    return {field: value for field, value in new.items() if value != getattr(item, field)}


def change_form(settings: Settings, items: asset_files.ItemsResult, item: Item, key: str,
                saved: list[asset_files.Amount]) -> None:
    """Its name, share, dates and way of valuing. `key` ends the keys of the fields."""
    items_path, values_path = paths(settings)
    names, item_id = labels_of(items), item.id
    is_asset = isinstance(item, asset_files.AssetConfig)
    can_auto = is_asset and item.kind in asset_files.AUTO_KINDS
    method, county, auto_item = "manual", None, None
    if can_auto:
        method = method_input(item.kind, f"change_method_{key}", item.method)
        auto_item = item if item.method == "auto" else None
    if method == "auto" and "county" in asset_files.AUTO_FIELDS[item.kind]:
        county = county_input(f"change_county_{key}", auto_item and auto_item.county)
    # A house, a plot or a car switched to automatic without any value: ask for one here.
    ask_known = method == "auto" and item.kind in asset_files.KNOWN_REQUIRED and not any(a.amount for a in saved)
    left, right = st.columns([3, 1])
    name = left.text_input("Nazwa", value=item.name, max_chars=60, key=f"change_name_{key}",
                           help=G["wealth_name"])
    share = share_input(right, f"change_share_{key}", item.share)
    values, known, day, found, asking = {}, None, None, None, False
    if method == "auto":
        values = valuation_inputs(settings, item.kind, county, "change", key, auto_item)
        if ask_known:
            known, day = known_inputs(item.kind, "change", key)
            if item.kind == "car":
                found = known_from_offers(f"change_{key}", values)
                st.caption(SENT["car"])
    elif auto_item:
        st.caption("Po przejściu na wpisywanie liczą się tylko wpisane wartości. Nową dodasz w zakładce "
                   "„Nowa wartość”." + (
                       " Miejsce parkingowe wyceniane z cen sprzedaży przestanie się doliczać: jego wartość wpiszesz "
                       f"potem w zakładce „{PARKING_TAB}”." if item.parking_places else ""))
    if is_asset and item.kind == "flat":
        values = {**values, "parking_places": item.parking_places}  # changed in its own tab; needs `method` "auto"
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
        submitted = st.button("Zapisz dane", type="primary", icon=":material/save:", key=f"change_save_{key}")
        if ask_known and item.kind == "car":
            asking = offers_button(f"change_{key}")
    if asking:
        ask_offers(f"change_{key}", values["make"], values["model"], values["year"])
    if submitted:
        changes: dict[str, object] = {}
        if name.strip() != item.name:
            changes["name"] = name
        if share != item.share:
            changes["share"] = share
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
        problem = save_problem(settings)
        if not problem and method == "auto":
            problem = missing_field(item.kind, values) or (
                known_problem(item.kind, "change", key, known, day) if ask_known else None)
        changed = item.model_copy(update={"until": new_until}) if is_asset else item
        if not problem and known is not None:  # as in `save_amount`: a second amount of the day would be skipped
            problem = (day_taken(day) if any(amount.day == day for amount in saved)
                       else asset_files.late_problem(changed, day))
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
                    asset_files.append_amount(values_path, item_id, day, known, known_note(found, day))
                late = [fmt_date(amount.day) for amount in saved
                        if "until" in changes and amount.amount and asset_files.late_problem(changed, amount.day)]
                run_sync(settings, f"Zapisano „{name.strip()}”." + (
                    f" Kwoty po dniu sprzedaży nie liczą się ({', '.join(late)}). Jeśli jest wśród nich cena "
                    "sprzedaży, zmień jej datę w zakładce „Historia kwot”." if late else ""))


def remove_form(settings: Settings, items: asset_files.ItemsResult, item_id: str, key: str, count: int) -> None:
    items_path, values_path = paths(settings)
    name = labels_of(items)[item_id]
    if item_id in {debt.id for debt in items.debts}:
        instead = "Spłacony dług lepiej zostawić i w zakładce „Nowe saldo” wpisać 0 zł."
    else:
        instead = "Sprzedaną rzecz lepiej zostawić i w zakładce „Dane” wpisać dzień sprzedaży."
    st.markdown(f"Usunięcia nie da się cofnąć, a pozycja znika też z historii majątku. {instead}")
    linked_debts = [d.name for d in items.debts if d.asset_id == item_id]
    extra = f" Powiązane długi ({', '.join(linked_debts)}) zostaną, bez powiązania." if linked_debts else ""
    confirmed = st.checkbox(f"Tak, usuń „{name}” razem z {plural(count, 'kwotą', 'kwotami', 'kwotami')}.{extra}",
                            key=f"wealth_remove_{key}")
    if st.button("Usuń na stałe", icon=":material/delete:", disabled=not confirmed, key=f"wealth_remove_save_{key}"):
        if problem := save_problem(settings):
            show_error(problem)
            return
        try:
            asset_files.remove_item(items_path, values_path, item_id)
        except ValueError as exc:
            show_error(exc)
        else:
            run_sync(settings, f"Usunięto „{name}”.")
