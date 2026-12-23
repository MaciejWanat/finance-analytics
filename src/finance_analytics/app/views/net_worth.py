"""Net worth: everything the user owns minus what they owe, with the values entered by hand (R-022, D-143, D-144).

A full run only (no timer). The valuation and the net worth are cached per data version, items and live quotes
(`ui.data.load_net_worth`); the change of the period and the figures below are computed on every run.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pandas as pd
import streamlit as st
from ui.charts import area_total, current_mode, show, stacked_bars
from ui.components import (
    Kpi,
    Part,
    allocation,
    change_parts,
    empty_state,
    kpi_row,
    message_slot,
    page_header,
    section,
    table,
)
from ui.data import DAILY_POINTS_DAYS, daily_trend, load_net_worth, period_start, require_database
from ui.fmt import fmt_date, fmt_money_compact, fmt_pct, plural
from ui.glossary import G
from ui.theme import WEALTH_GROUP_LABELS, wealth_colors

from finance_analytics import reports
from finance_analytics.config import get_settings
from finance_analytics.portfolio.net_worth import explain_change
from finance_analytics.sources import assets as asset_files
from finance_analytics.sources.sync import sync

PERIODS = ["1M", "3M", "YTD", "1R", "3L", "Maks."]
VIEWS = ["Netto", "Skład"]
STALE_ASSET_DAYS = 365  # an asset's value older than this is worth entering anew
STALE_DEBT_DAYS = 90  # the same for a debt's balance
EARLIEST = date(1900, 1, 1)  # date fields would otherwise reach only ten years back
WHOLE_PLN = "%{y:,.0f} zł"
KIND_LABELS = {
    "flat": "Mieszkanie", "house": "Dom", "garage": "Garaż", "premises": "Lokal", "plot": "Działka budowlana",
    "farmland": "Ziemia rolna", "car": "Samochód", "gold": "Złoto fizyczne", "pension": "PPK, PPE lub OFE",
    "other": "Inne",
}
DEBT_LABEL = "Dług"

page_header("Majątek", "Wszystko, co masz, minus długi: portfel razem z mieszkaniem, ziemią, samochodem i kredytami.")
settings = get_settings()
require_database(settings)
items_path = asset_files.assets_file(settings.config_dir)
values_path = asset_files.values_file(settings.manual_dir)


def run_sync(message: str) -> None:
    result = sync(settings)
    st.session_state["wealth_round"] = st.session_state.get("wealth_round", 0) + 1  # the forms start empty again
    st.session_state["wealth_message"] = (message, result.errors)
    st.rerun()


def show_error(problem: object) -> None:
    text = str(problem)
    st.error(text[:1].upper() + text[1:], icon=":material/error:")


def money(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))


def labels_of(items: asset_files.ItemsResult) -> dict[str, str]:
    """Item id -> its name, with the id when two hand-written items share a name."""
    every = [*items.assets, *items.debts]
    names = [item.name for item in every]
    return {item.id: item.name if names.count(item.name) == 1 else f"{item.name} ({item.id})" for item in every}


def share_input(column, key: str, value: float = 100.0) -> float:
    return column.number_input("Twój udział (%)", min_value=0.01, max_value=100.0, value=value, step=5.0,
                               format="%.2f", key=key, help=G["wealth_share"])


# ------------------------------------------------------------------------------------------- forms
def asset_form(round_: int) -> None:
    with st.container(border=True):
        st.markdown("#### :material/add_home: Dodaj składnik")
        st.caption("Coś, co masz: nieruchomość, ziemia, samochód, złoto, PPK albo cokolwiek innego. Jeśli masz to od "
                   "dawna, podaj „mam od”: bez tej daty na wykresie pojawi się dopiero od dnia wpisanej wartości.")
        with st.form(f"wealth_asset_{round_}", border=False):
            first, second = st.columns([2, 3])
            kind = first.selectbox("Rodzaj", list(KIND_LABELS), format_func=KIND_LABELS.get, key=f"asset_kind_{round_}",
                                   help=G["wealth_kind"])
            name = second.text_input("Nazwa", placeholder="np. Mieszkanie na Polnej", max_chars=60,
                                     key=f"asset_name_{round_}", help=G["wealth_name"])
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
            st.caption("Wpisz wartość całej rzeczy, nie swojej części: udział aplikacja policzy sama.")
            submitted = st.form_submit_button("Dodaj składnik", type="primary", icon=":material/add:")
        if submitted:
            if value is None or day is None:
                show_error("wpisz wartość i jej datę")
                return
            try:
                item = asset_files.add_asset(items_path, name, kind, currency=currency,
                                             share=Decimal(str(share)), since=since)
            except ValueError as exc:
                show_error(exc)
                return
            asset_files.append_amount(values_path, item.id, day, money(value))
            run_sync(f"Dodano składnik „{item.name}”.")


def debt_form(items: asset_files.ItemsResult, round_: int) -> None:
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
            run_sync(f"Dodano dług „{item.name}”.")


def amount_form(items: asset_files.ItemsResult, round_: int) -> None:
    names = labels_of(items)
    with st.container(border=True):
        st.markdown("#### :material/edit_note: Zapisz nową wartość")
        st.caption("Nowa wartość rzeczy albo nowe saldo długu. Obowiązuje do kolejnego wpisu.")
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
            problem = asset_files.check_amount(item_id, day, money(amount), items.ids, date.today())
            taken = {(a.item_id, a.day) for a in asset_files.read_amounts(values_path, items.ids).amounts}
            if not problem and (item_id, day) in taken:
                problem = f"kwota na dzień {fmt_date(day)} już jest zapisana; zmień ją w tabeli poniżej"
            if problem:
                show_error(problem)
                return
            asset_files.append_amount(values_path, item_id, day, money(amount), note.strip())
            run_sync(f"Zapisano wartość „{names[item_id]}” na dzień {fmt_date(day)}.")


def amounts_editor(items: asset_files.ItemsResult) -> None:
    """Every entered amount as an editable table, as the balances on "Gotówka" (D-053)."""
    section("Zapisane wartości", "Kliknij komórkę, żeby ją zmienić. Wiersz dodasz na dole tabeli, a usuniesz, "
            "zaznaczając go i klikając ikonę kosza. Na koniec kliknij „Zapisz zmiany”.", help=G["wealth_edit"])
    names = labels_of(items)
    ids = {label: item_id for item_id, label in names.items()}
    saved = reports.wealth_amounts(settings.db_path)
    original = saved.assign(
        item=saved["item_id"].map(names), day=saved["date"].dt.date, value=saved["amount"].astype(float),
        notes=saved["note"].fillna(""),
    )[["item", "day", "value", "notes"]].reset_index(drop=True)
    file_errors = asset_files.read_amounts(values_path, items.ids).errors
    edit_round = st.session_state.get("wealth_edit_round", 0)
    edited = st.data_editor(
        original, key=f"wealth_editor_{edit_round}", num_rows="dynamic", hide_index=True, width="stretch",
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
            run_sync(f"Zapisano wartości: {plural(len(clean), 'wiersz', 'wiersze', 'wierszy')}.")
    if undo:
        st.session_state["wealth_edit_round"] = edit_round + 1
        st.rerun()
    st.caption(f"Plik `{values_path}`.")


def change_form(items: asset_files.ItemsResult, round_: int) -> None:
    """Change an item or remove it with its amounts."""
    names = labels_of(items)
    every = {item.id: item for item in (*items.assets, *items.debts)}
    with st.container(border=True):
        st.markdown("#### :material/tune: Zmień lub usuń składnik")
        item_id = st.selectbox("Który", list(every), format_func=names.get, key="wealth_change_item")
        item = every[item_id]
        is_asset = isinstance(item, asset_files.AssetConfig)
        key = f"{item_id}_{round_}"
        with st.form(f"wealth_change_{key}", border=False):
            left, right = st.columns([3, 1])
            name = left.text_input("Nazwa", value=item.name, max_chars=60, key=f"change_name_{key}",
                                   help=G["wealth_name"])
            share = share_input(right, f"change_share_{key}", float(item.share))
            if is_asset:
                left, right = st.columns(2)
                since = left.date_input("Mam od", value=item.since, min_value=EARLIEST, max_value=date.today(),
                                        format="DD.MM.YYYY", key=f"change_since_{key}", help=G["wealth_since"])
                until = right.date_input("Sprzedane (dzień)", value=item.until, min_value=EARLIEST,
                                         max_value=date.today(), format="DD.MM.YYYY", key=f"change_until_{key}",
                                         help=G["wealth_until"])
                # A date field that starts with a date cannot be emptied, hence the boxes.
                clear_since = item.since is not None and left.checkbox("Usuń datę „mam od”",
                                                                       key=f"change_no_since_{key}")
                clear_until = item.until is not None and right.checkbox("Nadal to mam", key=f"change_no_until_{key}")
            else:
                options = [None, *[a.id for a in items.assets]]
                linked = st.selectbox("Na co jest ten dług", options,
                                      index=options.index(item.asset_id) if item.asset_id in options else 0,
                                      format_func=lambda i: names.get(i, "bez powiązania"),
                                      key=f"change_linked_{key}", help=G["wealth_linked"])
            submitted = st.form_submit_button("Zapisz składnik", icon=":material/save:")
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
            elif linked != item.asset_id:
                changes["asset_id"] = linked
            if not changes:
                st.info("Nic się nie zmieniło.", icon=":material/info:")
            else:
                try:
                    asset_files.update_item(items_path, item_id, **changes)
                except ValueError as exc:
                    show_error(exc)
                else:
                    run_sync(f"Zapisano „{name.strip()}”.")

        count = sum(a.item_id == item_id for a in asset_files.read_amounts(values_path, items.ids).amounts)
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
                run_sync(f"Usunięto „{names[item_id]}”.")


def forms(items: asset_files.ItemsResult) -> None:
    round_ = st.session_state.get("wealth_round", 0)
    asset_form(round_)
    debt_form(items, round_)
    if items.ids:
        amount_form(items, round_)
    st.caption(":material/table_view: Wartości możesz też pobrać i wgrać jako plik CSV na stronie **Importy**.")
    if items.ids:
        amounts_editor(items)
        change_form(items, round_)


def issues(extra: list[str], *, expanded: bool = False) -> None:
    """Problems of both files and of the valuation, at the bottom."""
    saved = reports.wealth_issues(settings.db_path)["message"].tolist()
    notes = list(dict.fromkeys([*saved, *items.errors, *extra]))
    if notes:
        with st.expander(f":material/warning: Uwagi do majątku ({len(notes)})", expanded=expanded):
            for text in notes:
                st.markdown(f"- {text}")


# ------------------------------------------------------------------------------------------- page
with message_slot():
    if "wealth_message" in st.session_state:
        message, errors = st.session_state.pop("wealth_message")
        st.success(message, icon=":material/check_circle:")
        if errors:
            st.warning(f"Po przebudowie bazy są problemy z plikami ({len(errors)}); szczegóły na dole strony.",
                       icon=":material/warning:")

items = asset_files.load_items(items_path)
v, nw = load_net_worth(settings)
extra_notes = [*nw.warnings, *(v.warnings if v.total.empty else [])]
if items.errors:
    st.warning("Plik assets.yaml ma błędy (szczegóły na dole strony). Popraw je w pliku; do tego czasu część "
               "składników może nie być liczona.", icon=":material/warning:")

if nw.net.empty:
    if items.ids:
        empty_state("Nie ma jeszcze czego pokazać", "Żaden składnik nie ma wartości, którą dałoby się policzyć. "
                    "Zapisz ją poniżej; dla waluty obcej potrzebne są też kursy NBP ze strony Dane rynkowe.",
                    icon=":material/edit_note:")
    else:
        empty_state(
            "Nie ma jeszcze majątku do pokazania",
            "Zbierz w jednym miejscu to, co masz, i to, co jesteś winien. Wartości wpisujesz sam i zostają na tym "
            "komputerze.",
            icon=":material/real_estate_agent:",
            steps=["Dodaj pierwszy składnik w formularzu poniżej: rodzaj, nazwa i dzisiejsza wartość.",
                   "Jeśli spłacasz kredyt, dodaj go jako dług i powiąż z tym, na co jest.",
                   "Portfel z XTB i obligacje doliczą się same po imporcie na stronie **Importy**."],
        )
    forms(items)
    issues(extra_notes, expanded=True)
    st.stop()

# ------------------------------------------------------------------------------------------ figures
period = st.segmented_control("Okres", PERIODS, default="Maks.", key="wealth_period", required=True,
                              help=G["wealth_periods"])
end = nw.net.index[-1]
start = period_start(period, nw.net.index[0], end)
days = (end - start).days
mode = current_mode()
bank_ids = set(reports.bank_accounts(settings.db_path)["id"])
change = explain_change(nw, v, bank_ids, start, end) if end > start else None


def signed(value: float) -> str:
    return ("+" if round(value) > 0 else "") + fmt_money_compact(value)


def delta_of(value: float | None) -> tuple[str | None, str]:
    """The text and colour mode of a tile's change; no arrow and no colour when there is none."""
    if value is None:
        return None, "off"
    return ("bez zmian", "off") if round(value) == 0 else (signed(value), "normal")


def tile(label: str, series: pd.Series, value: str, delta: float | None, help_: str, *, debt: bool = False,
         water: bool = False, note: str | None = None) -> Kpi:
    text, color = delta_of(delta)
    if debt and color == "normal":
        color = "inverse"
    return Kpi(label, value, delta=text, delta_color=color, help=help_,
               trend=daily_trend(series[series.index >= start], days).round(0).tolist(), trend_water=water,
               series=series.round(0), series_start=start, series_note=note)


def over(series: pd.Series) -> float | None:
    return float(series.iloc[-1] - series.asof(start)) if change else None


since_start = nw.net - nw.net.asof(start)
change_tile = tile("Zmiana w okresie", since_start, signed(change.total) if change else "–", None,
                   G["wealth_change"], water=True, note="Zmiana majątku netto od początku wybranego okresu.")
base = float(nw.net.asof(start))
# A percentage of a tiny or negative base would say nothing.
if change and round(change.total) and base > 0 and abs(change.total / base) <= 10:
    change_tile = replace(change_tile, delta=fmt_pct(change.total / base), delta_color="normal")
kpi_row([
    tile("Majątek netto", nw.net, fmt_money_compact(float(nw.net.iloc[-1])), change.total if change else None,
         G["wealth_net"]),
    tile("Aktywa", nw.assets, fmt_money_compact(float(nw.assets.iloc[-1])), over(nw.assets), G["wealth_assets"]),
    tile("Długi", nw.debts, fmt_money_compact(float(nw.debts.iloc[-1])), over(nw.debts), G["wealth_debts"],
         debt=True),
    change_tile,
])

section("Skąd ta zmiana", help=G["wealth_change"])
change_parts(
    [
        Part("Wynik inwestycji", change.investments if change else None, G["wealth_investments"]),
        Part("Zmiana wycen", change.valuations if change else None, G["wealth_valuations"]),
        Part("Spłacone długi", change.repaid if change else None, G["wealth_repaid"]),
        Part("Pozostałe: odłożone lub wydane", change.rest if change else None, G["wealth_rest"]),
    ],
    change.total if change else None,
)

# -------------------------------------------------------------------------------------- over time
section("Majątek w czasie", "Netto: aktywa minus długi, dzień po dniu. Skład: części majątku na koniec każdego dnia, "
        "tygodnia lub miesiąca, długi pod zerem.", help=G["wealth_over_time"])
view = st.segmented_control("Widok", VIEWS, default="Netto", key="wealth_view", required=True, help=G["wealth_view"])
by_group = nw.by_group()
parts = [group for group in WEALTH_GROUP_LABELS if group in by_group.columns]
if end == start:
    st.caption(":material/info: Wykres pojawi się, gdy historia będzie miała co najmniej dwa dni.")
elif view == "Netto":
    show(area_total(nw.net[nw.net.index >= start].round(0), name="Majątek netto", mode=mode, height=360,
                    hover=WHOLE_PLN), key="wealth_net")
else:
    bars = by_group.loc[by_group.index >= start, parts]
    if days > DAILY_POINTS_DAYS:
        bars = bars.resample("W-FRI" if days <= 100 else "ME").last()
        bars.index = bars.index.where(bars.index <= end, end)  # the running week or month ends today
    bars = bars.round(0)
    bars = bars.loc[:, (bars != 0).any()]  # zeros stay: a gap in one part would restart the stack above it at zero
    show(stacked_bars(bars.rename(columns=WEALTH_GROUP_LABELS), mode=mode, colors=wealth_colors(mode), height=360,
                      hover=WHOLE_PLN, negatives_below=True), key="wealth_parts")

wealth = reports.wealth_items(settings.db_path)
carried = nw.daily[nw.daily["carried"].astype(bool)]
if not carried.empty:
    names = ", ".join(carried.drop_duplicates("item_id")["name"])
    text = f"Przed pierwszym wpisem przyjęta jest pierwsza wpisana kwota: {names}."
    linked = wealth[(wealth["side"] == "debt") & wealth["linked_id"].notna()]
    early = linked[linked["id"].isin(carried["item_id"])]["name"]
    if len(early):
        text += (f" Majątek netto z tamtego czasu jest zawyżony, bo saldo długu ({', '.join(early)}) było wtedy "
                 "pewnie wyższe.")
    st.caption(f":material/info: {text}")

# ------------------------------------------------------------------------------------------ parts
section("Z czego się składa", "Aktywa na dziś. Długów nie ma w tym pasku: pokazują je kafelek „Długi” i tabela.",
        help=G["wealth_composition"])
today_values = by_group[[g for g in parts if g != "debt"]].iloc[-1]
today_values = today_values[today_values > 0].sort_values(ascending=False).rename(WEALTH_GROUP_LABELS)
if today_values.empty:
    st.caption("Dziś nie ma żadnych aktywów z wartością.")
else:
    allocation(today_values, wealth_colors(mode), whole="aktywów")

# ------------------------------------------------------------------------------------------ items
section("Składniki i długi", "Twoja część każdej rzeczy i każdego długu na dziś.")
today = pd.Timestamp(date.today())
amounts = reports.wealth_amounts(settings.db_path)
last = amounts.groupby("item_id").tail(1).set_index("item_id")
latest = nw.daily[nw.daily["date"] == end].set_index("item_id")["value_pln"]
valued = set(nw.daily["item_id"])
item_names = dict(zip(wealth["id"], wealth["name"], strict=True))
sold = wealth[wealth["until"].notna() & (wealth["until"] <= today)]
rows, stale = [], []
if not v.total.empty:
    rows.append({"name": "Portfel", "kind": "Inwestycje i gotówka", "share": 1.0,
                 "value": float(nw.portfolio.iloc[-1]), "date": fmt_date(end), "status": "aktualne", "linked": None})
for item in wealth[~wealth["id"].isin(sold["id"])].itertuples(index=False):
    debt = item.side == "debt"
    value = float(latest[item.id]) if item.id in latest.index else None
    if item.id not in last.index:
        day, status = "–", "brak wartości"
    else:
        entry = last.loc[item.id]
        day, age = fmt_date(entry["date"]), (today - entry["date"]).days
        if debt and entry["amount"] == 0:
            status = "spłacony"
        elif item.id not in valued:
            status = "brak kursu NBP"
        elif age > (STALE_DEBT_DAYS if debt else STALE_ASSET_DAYS):
            status = f"nieaktualne: {age} dni"
            stale.append(f"{item.name} ({plural(age, 'dzień', 'dni', 'dni')} temu)")
        else:
            status = "aktualne"
    rows.append({
        "name": item.name, "kind": DEBT_LABEL if debt else KIND_LABELS.get(item.kind, item.kind),
        "share": float(item.share), "value": None if value is None else -value if debt else value, "date": day,
        "status": status, "linked": item_names.get(item.linked_id) if debt else None,
    })
listed = pd.DataFrame(rows, columns=["name", "kind", "share", "value", "date", "status", "linked"])
listed = listed.astype({"share": float, "value": float}).sort_values("value", ascending=False, na_position="last")
whole_shares = ((listed["share"] * 100).round(2) % 1 == 0).all()
table(
    listed,
    numbers={"value": 0},
    percents=["share"],
    percent_decimals={"share": 0 if whole_shares else 2},
    labels={"name": "Nazwa", "kind": "Rodzaj", "share": "Udział", "value": "Wartość (zł)", "date": "Ostatni wpis",
            "status": "Status", "linked": "Na co"},
    helps={"kind": G["wealth_kind"], "share": G["wealth_share"], "value": G["wealth_value"], "date": G["wealth_date"],
           "status": G["wealth_status"], "linked": G["wealth_linked"]},
    height="content",
)
if not sold.empty:
    st.caption("Sprzedane (poza tabelą): "
               + ", ".join(f"{s.name} ({fmt_date(s.until)})" for s in sold.itertuples(index=False)) + ".")
if stale:
    st.warning(f"Warto wpisać nową kwotę: {', '.join(stale)}. Wartość rzeczy odświeżaj co rok, a saldo długu co "
               f"{STALE_DEBT_DAYS} dni.", icon=":material/schedule:")

# ------------------------------------------------------------------------------------- add / edit
section("Dodawanie i zmiany", "Wpisy trafiają do plików assets.yaml i asset_values.csv na tym komputerze.")
forms(items)
issues(extra_notes)
