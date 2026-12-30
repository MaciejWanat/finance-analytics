"""Net worth: everything the user owns minus what they owe (R-022, D-143, D-144). Values are entered by hand; flats
can instead be valued from public sale prices, each with a range and a confidence (D-145, D-147).

A full run only (no timer). The valuation, the estimates and the net worth are cached per data version, items, prices
and live quotes (`ui.data.load_net_worth`); the change of the period and the figures below are computed on every run.
The first three tiles, the second chart and the shares count everything; the tile "Wartość majątku", the first chart and
"Skąd ta zmiana" only what was typed in here (D-162, D-163, D-171).
"""

from __future__ import annotations

from datetime import date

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
from ui.fmt import fmt_date, fmt_money, fmt_money_compact, fmt_number, fmt_pct, plural
from ui.glossary import G
from ui.saved_rows import sync_edited_files
from ui.theme import WEALTH_GROUP_LABELS, wealth_colors
from ui.wealth_forms import KIND_LABELS, OFFERS_MARK, SQUARE_METRES, area_names, paths
from ui.wealth_update import edit_buttons, edit_window

from finance_analytics import reports
from finance_analytics.config import get_settings
from finance_analytics.market.update import update_property_prices
from finance_analytics.portfolio.appraisal import Appraisal, whole_range
from finance_analytics.portfolio.net_worth import explain_change, gains, typed_extras
from finance_analytics.sources import assets as asset_files
from finance_analytics.sources.places import counties, place_label
from finance_analytics.sources.sync import wealth_changed

PERIODS = ["1M", "3M", "YTD", "1R", "3L", "Maks."]
VIEWS = ["Netto", "Skład"]
THINGS_VIEWS = ["Razem", "Skład"]
STALE_ASSET_DAYS = 365  # an asset's value older than this is worth entering anew
STALE_DEBT_DAYS = 90  # the same for a debt's balance
STALE_CAR_DAYS = 180  # an automatic car's: the index tells nothing about its make and model
WHOLE_PLN = "%{y:,.0f} zł"
THINGS_HEIGHT = 480
DEBT_LABEL = "Dług"
CONFIDENCE_LABELS = {"high": "wysoka", "medium": "średnia", "low": "niska"}
STALE_PRICES_MONTHS = 6
STALE_FARMLAND_MONTHS = 18  # GUS publishes farmland prices once a year
# The words of each kind: its plural genitive and locative, for the sentences about its sales.
KIND_WORDS = {
    "flat": ("mieszkań", "mieszkaniach"), "garage": ("garaży", "garażach"), "premises": ("lokali", "lokalach"),
    "house": ("domów", "domach"), "plot": ("działek", "działkach"),
    "farmland": ("działek rolnych", "działkach rolnych"),
}

page_header("Majątek", "Wszystko, co masz, minus długi: portfel razem z mieszkaniem, ziemią, samochodem i kredytami.")
settings = get_settings()
require_database(settings)
items_path = paths(settings)[0]


def issues(extra: list[str], *, expanded: bool = False) -> None:
    """Problems of both files and of the valuation, at the bottom."""
    saved = reports.wealth_issues(settings.db_path)["message"].tolist()
    notes = list(dict.fromkeys([*saved, *items.errors, *extra]))
    if notes:
        with st.expander(f":material/warning: Uwagi do majątku ({len(notes)})", expanded=expanded):
            for text in notes:
                st.markdown(f"- {text}")


# ------------------------------------------------------------------------------------------ prices
def without_prices() -> list[str]:
    """Names of the automatic items that wait for a download."""
    known = set(reports.wealth_amounts(settings.db_path).query("amount > 0")["item_id"])
    # Without the value it starts from, there is nothing to compute yet.
    return [asset.name for asset in items.assets
            if asset.id in unread and (asset.kind not in asset_files.KNOWN_REQUIRED or asset.id in known)]


def price_box() -> None:
    """The button that downloads the sale prices, when an item waits for them. Two runs, as on "Dane rynkowe"."""
    missing = without_prices()
    fetching = st.session_state.get("wealth_fetching", False)
    if missing or fetching:
        with st.container(border=True):
            st.markdown("#### :material/cloud_download: Ceny do wyceny")
            st.caption(f"Brakuje cen dla: {', '.join(missing)}. Pobierane są tylko publiczne ceny: z komputera "
                       "wychodzi najwyżej to, o jaki powiat i rodzaj nieruchomości chodzi. To może potrwać "
                       "minutę lub dwie.")
            st.button("Pobieram ceny…" if fetching else "Pobierz ceny", type="primary",
                      icon="spinner" if fetching else ":material/download:", disabled=fetching, key="wealth_fetch",
                      on_click=lambda: st.session_state.update(wealth_fetching=True))
            if fetching:
                bar = st.progress(0.0, text="Łączę się…")

                def progress(source: str, item: str, done: int, total: int) -> None:
                    label = f"Pobieram: {item}" if item else "Pobieram ceny"
                    bar.progress(done / total, text=f"{label} ({done + 1} z {total})")

                try:
                    # Explicit click, so it works offline too (D-031).
                    report = update_property_prices(settings, manual=True, progress=progress)
                    st.session_state["wealth_fetch_errors"] = dict(report.errors)
                finally:
                    st.session_state["wealth_fetching"] = False
                st.rerun()
    for key, message in st.session_state.pop("wealth_fetch_errors", {}).items():
        st.warning(f"{key}: {message}", icon=":material/warning:")


# ------------------------------------------------------------------------------------ explanations
def rounded(*amounts: float) -> tuple[list[str], str]:
    """Amounts of an estimate, no more exact than they are: ["545", "735"] and "tys."."""
    if max(amounts) >= 1_000_000:
        return [fmt_number(amount / 1e6, 2) for amount in amounts], "mln"
    return [fmt_number(amount / 1e3) for amount in amounts], "tys."


def value_range(estimate: Appraisal, share: float, extras: float | None = None) -> str | None:
    """The user's part of low-high, rounded: "545-735 tys.". Of the thing itself, or of a flat with what belongs to it,
    when `extras`, the amounts typed in for that, are given."""
    ends = (estimate.low, estimate.high) if extras is None else whole_range(estimate, extras)
    if ends is None or ends[0] is None:
        return None
    (low, high), unit = rounded(ends[0] * share, ends[1] * share)
    return f"{low}-{high} {unit}"


def whole_today(estimate: Appraisal) -> float:
    steps = estimate.steps
    return float(steps.loc[steps["date"] <= pd.Timestamp(date.today()), "amount"].iloc[-1])


def explanation(asset: asset_files.AssetConfig, estimate: Appraisal) -> str:
    """Two or three plain sentences: what the value comes from and how far it was off in a test."""
    if estimate.steps.empty:
        return estimate.problem or "Nie da się jeszcze policzyć wartości: brakuje cen."
    value = whole_today(estimate)
    whole = fmt_money_compact(value)  # an estimate to the złoty would claim too much
    if estimate.basis == "market":
        grams = float(asset.grams)
        text = (f"{fmt_number(grams, 0 if grams % 1 == 0 else 2)} g czystego złota razy cena NBP z "
                f"{fmt_date(estimate.prices_to)} ({fmt_money(value / grams)} za gram) to **{whole}**. To cena samego "
                "kruszcu: skup płaci zwykle mniej, zwłaszcza za biżuterię.")
    else:
        text = known_text(asset, estimate, whole) if estimate.basis == "known" else median_text(asset, estimate, whole)
        text += f" {error_text(asset, estimate)}"
    if estimate.problem:
        text += f" {estimate.problem}"
    return f"{text} {extras_text(asset, estimate)}" if asset.has_extras else text


def parking_today(asset: asset_files.AssetConfig, estimate: Appraisal | None) -> float | None:
    """What the parking places of a flat are worth, typed in or from sales; None without any, or without a value."""
    if asset.parking is not None:
        return float(asset.parking)
    parking = estimate.parking if estimate else None
    return None if parking is None or parking.steps.empty else whole_today(parking)


def storage_label(asset: asset_files.AssetConfig, name: str) -> str:
    """`name` with the size of the room, when it is known."""
    size = asset.storage_area
    return name if size is None else f"{name} ({fmt_number(float(size), 0 if size % 1 == 0 else 2)} m²)"


def extras_text(asset: asset_files.AssetConfig, estimate: Appraisal) -> str:
    """What was added to the value of a flat, and where each amount comes from (D-170)."""
    parking, worth, said = estimate.parking, parking_today(asset, estimate), []
    if asset.parking is not None:
        said.append(f"Miejsce parkingowe: **{fmt_money(worth, decimals=0)}**, kwota wpisana i stała.")
    elif parking is not None and worth is None:
        said.append(f"Miejsca parkingowego nie doliczono. {parking.problem}")
    elif parking is not None:
        place = counties()[asset.county].name
        if parking.place:
            place += f", {place_label(parking.place, area_names(settings, asset.county))}"
        count = asset.parking_places
        what, one = "Miejsce parkingowe", ""
        if count > 1:
            what = plural(count, "miejsce parkingowe", "miejsca parkingowe", "miejsc parkingowych")
            one = f", razy {count}"
        told = (f"{what}: **{fmt_money_compact(worth)}**. To mediana (cena środkowa) miejsc w halach garażowych{one}: "
                f"{plural(parking.compared, 'sprzedaż', 'sprzedaże', 'sprzedaży')} z ostatnich 12 miesięcy, {place}.")
        if parking.error is not None:
            told += (" W połowie przypadków prawdziwa cena różniła się od wyliczonej o mniej niż "
                     f"{fmt_pct(parking.error, 0, signed=False)}.")
        said.append(told)
    if asset.storage is not None:
        per_metre = "" if asset.storage_area is None else \
            f" ({fmt_money(asset.storage / asset.storage_area, decimals=0)} za m²)"
        said.append(f"{storage_label(asset, 'Komórka lokatorska')}: **{fmt_money(asset.storage, decimals=0)}**"
                    f"{per_metre}, kwota wpisana i stała, bo takich sprzedaży jest za mało, żeby ją wycenić.")
    whole = whole_today(estimate) + (worth or 0.0) + float(asset.storage or 0)
    return " ".join([*said, f"Razem z mieszkaniem: **{fmt_money_compact(whole)}**."])


def extras_note(asset: asset_files.AssetConfig, estimate: Appraisal | None) -> str:
    """Under the table: how much of the value of a flat is its parking place and its storage room."""
    worth = parking_today(asset, estimate)
    parts = [f"{what} {fmt_money_compact(amount, asset.currency)}" for what, amount in (
        ("miejsce parkingowe", worth),
        (storage_label(asset, "komórka lokatorska"), asset.storage and float(asset.storage))) if amount]
    missing = asset.parking_places is not None and worth is None
    text = f"{asset.name}: w wartości {'(za całość) ' if asset.share < 100 else ''}jest też {' i '.join(parts)}." \
        if parts else f"{asset.name}:"
    return f"{text} Miejsce parkingowe nie jest doliczone, bo nie ma jeszcze jego ceny." if missing else text


def known_text(asset: asset_files.AssetConfig, estimate: Appraisal, whole: str) -> str:
    """The owner's value, and the prices that moved it."""
    value = f"Twoja wartość {fmt_money(estimate.known, decimals=0)} z {fmt_date(estimate.known_on)}"
    reach = f"{estimate.prices_to:%m.%Y}" if estimate.prices_to is not None else None
    county = counties()[asset.county].name if asset.county in counties() else ""
    moved = None
    if asset.kind == "car" and reach:
        loss = float(asset.yearly_loss if asset.yearly_loss is not None else asset_files.DEFAULT_YEARLY_LOSS)
        text = (f"Podstawą jest {value}, przesunięta tak, jak zmieniały się ceny aut używanych w Polsce (indeks "
                f"Eurostatu do {reach}), i pomniejszana o {fmt_number(loss, 0 if loss % 1 == 0 else 1)}% rocznie, bo "
                f"auto się starzeje. Dziś wychodzi **{whole}** za całość.")
        entered = last.loc[asset.id]
        if entered["date"] == estimate.known_on and str(entered["note"]).startswith(OFFERS_MARK):
            text += " Tę wartość wpisano na podstawie cen ofert, a te są zwykle wyższe od cen sprzedaży."
        return text
    if asset.kind == "farmland" and estimate.source == "gus":
        moved = "ceny ziemi rolnej w województwie według GUS"
    elif estimate.source in ("rcn", "gus"):
        where = "rejestr cen" if estimate.source == "rcn" else "mediany GUS"
        moved = f"ceny mieszkań: {county}, {where}"
    elif estimate.source == "eurostat":
        moved = "ceny mieszkań w całej Polsce, indeks Eurostatu"
    works = finishing[finishing["item_id"] == asset.id]
    if moved and reach and (works["finished_on"] > estimate.known_on).any():
        return (f"Podstawą jest cena razem z wykończeniem: {fmt_money(estimate.known, decimals=0)}. Aplikacja liczy ją "
                f"od {fmt_date(estimate.known_on)}, jakby mieszkanie było od razu gotowe, i przesuwa tak, jak "
                f"zmieniały się {moved} (dane do {reach}). Dziś wychodzi **{whole}** za całość.")
    if moved and reach:
        return (f"Podstawą jest {value}, przesunięta tak, jak zmieniały się {moved} (dane do {reach}). Dziś "
                f"wychodzi **{whole}** za całość.")
    return f"Podstawą jest {value}. Dziś wychodzi **{whole}** za całość."


def median_text(asset: asset_files.AssetConfig, estimate: Appraisal, whole: str) -> str:
    """The median of similar sales, or of GUS where there are too few."""
    county = counties()[asset.county].name
    sales = plural(estimate.compared, "sprzedaż", "sprzedaże", "sprzedaży")
    area = None if asset.area is None else float(asset.area)
    if asset.kind == "garage":
        text = f"Mediana (cena środkowa) garaży to **{whole}**: {sales} z ostatnich 12 miesięcy, {county}."
    elif asset.kind == "farmland":
        hectares = area / SQUARE_METRES
        text = (f"Mediana (cena środkowa) ziemi rolnej to {fmt_money(estimate.unit_price, decimals=0)} za hektar: "
                f"{sales} działek od 1 ha z ostatnich 3 lat, {county}. Razy "
                f"{fmt_number(hectares, 0 if hectares % 1 == 0 else 2)} ha to **{whole}** za całość.")
    else:
        unit = f"{fmt_money(estimate.unit_price, decimals=0)} za m²"
        size = f"Razy {fmt_number(area, 0 if area % 1 == 0 else 2)} m² to **{whole}** za całość."
        if not estimate.compared:
            text = f"W rejestrze jest za mało podobnych sprzedaży, więc wzięto medianę GUS ({county}): {unit}. {size}"
        else:
            flat = asset.kind == "flat"
            spread = 0.25 if flat else 0.5
            low, high = fmt_number(area * (1 - spread)), fmt_number(area * (1 + spread))
            place = f"{county}, {place_label(estimate.place, area_names(settings, asset.county))}" \
                if estimate.place else county
            what = "podobnych mieszkań" if flat else "lokali"
            text = (f"Mediana (cena środkowa) {what} to {unit}: {sales} z ostatnich 12 miesięcy, {place}, o metrażu "
                    f"{low}-{high} m². {size}")
    if estimate.prices_to is not None:
        text += f" Najnowsze ceny są z {estimate.prices_to:%m.%Y}."
    return text


def error_text(asset: asset_files.AssetConfig, estimate: Appraisal) -> str:
    """How the value was checked, or why it could not be."""
    if asset.kind == "car":
        return "Tego nie da się sprawdzić na prawdziwych sprzedażach, dlatego pewność jest niska."
    genitive, locative = KIND_WORDS.get(asset.kind, ("rzeczy", "rzeczach"))
    twice = estimate.basis == "known"
    if estimate.error is None:
        few = f"{genitive} sprzedano tu dwa razy" if twice else "jest tu sprzedaży"
        return f"Za mało {few}, więc nie da się zmierzyć, jak bardzo wycena się myli. Dlatego pewność jest niska."
    tried = f"{locative} sprzedanych dwa razy" if twice else "prawdziwych sprzedażach"
    text = (f"Sprawdzone na {fmt_number(estimate.checked)} {tried}. W połowie przypadków prawdziwa cena różniła się "
            f"od wyliczonej o mniej niż {fmt_pct(estimate.error, 0, signed=False)}: tutaj to "
            f"{value_range(estimate, 1)} zł.")
    if estimate.error_wide is not None:
        (low, high), unit = rounded(estimate.amount * max(1 - estimate.error_wide, 0),
                                    estimate.amount * (1 + estimate.error_wide))
        below = f"poniżej {low} albo " if estimate.error_wide < 1 else ""  # no price is below zero
        text += (f" W jednym na pięć różniła się o więcej niż {fmt_pct(estimate.error_wide, 0, signed=False)}: tutaj "
                 f"to {below}powyżej {high} {unit} zł.")
    return text


def accuracy_text(bases: set[str]) -> str:
    """How the errors above were measured; `bases` of the values that have one."""
    text = ("**Jak sprawdzana jest dokładność.** Aplikacja powtarza to samo wyliczenie dla rzeczy, które naprawdę "
            "sprzedano, i porównuje wynik z ceną sprzedaży.")
    if "known" in bases:
        text += (" Przykład: mieszkanie kupiono za 400 tys. zł, a ceny w mieście wzrosły potem o 50%, więc wyliczenie "
                 "daje 600 tys. zł. Sprzedano je za 660 tys. zł, czyli pomyłka to 10%.")
    if "median" in bases:
        text += (" Gdy nie ma Twojej wartości, cena każdej sprzedaży jest porównywana ze środkową ceną innych, "
                 "podobnych.")
    return text + (" Pomyłki w górę i w dół liczą się tak samo, więc nie mówią, czy Twoja kwota jest za wysoka, czy za "
                   "niska. Rejestr cen nie wie o remontach, dlatego część pomyłek bierze się z nich.")


def explanations() -> None:
    """How every automatic value of a thing still owned came about."""
    today_ = date.today()
    shown = [a for a in items.assets if a.id in estimates and a.method == "auto"
             and (a.until is None or a.until > today_)]
    if shown:
        with st.expander(":material/calculate: Jak powstały wyceny"):
            for asset in shown:
                st.markdown(f"**{asset.name}.** {explanation(asset, estimates[asset.id])}")
            measured = {estimates[a.id].basis for a in shown if estimates[a.id].error is not None}
            if measured:
                st.markdown(accuracy_text(measured))


def source_label(kind: str, estimate: Appraisal) -> str:
    """Where an automatic value comes from and how far its prices go, short enough for the table."""
    source, reach = estimate.source, estimate.prices_to
    if source == "nbp":
        return f"cena NBP z {fmt_date(reach)}"
    name = {"rcn": "ceny sprzedaży", "gus": "GUS" if kind == "farmland" else "mediany GUS",
            "eurostat": "indeks aut" if kind == "car" else "indeks Eurostatu"}[source]
    if estimate.basis == "known" and source == "rcn" and kind != "flat":
        name = "ceny mieszkań"  # what moves a garage, a house or a plot
    return f"{name} do {reach:%m.%Y}"


def edit_area() -> None:
    """The result of the last save and the buttons. Below the figures: most visits only look (D-158)."""
    with message_slot():
        if "wealth_message" in st.session_state:
            message, errors = st.session_state.pop("wealth_message")
            st.success(message, icon=":material/check_circle:")
            if errors:
                st.warning(f"Po przebudowie bazy są problemy z plikami ({len(errors)}); szczegóły na dole strony.",
                           icon=":material/warning:")
    edit_buttons(settings, items)


# ------------------------------------------------------------------------------------------- page
sync_edited_files(settings, wealth_changed(settings))
items = asset_files.load_items(items_path)
edit_window(settings, items)  # before the figures, so that a window does not wait for them
v, nw, estimates = load_net_worth(settings)
unread = reports.wealth_without_prices(
    settings.db_path, lacking={item_id for item_id, estimate in estimates.items() if estimate.problem})
extra_notes = [*nw.warnings, *(v.warnings if v.total.empty else [])]
if items.errors:
    st.warning("Plik assets.yaml ma błędy (szczegóły na dole strony). Popraw je w pliku; do tego czasu część "
               "składników może nie być liczona.", icon=":material/warning:")
with st.container():  # a fixed place: the box comes and goes without moving the page below
    price_box()

if nw.net.empty:
    if items.ids:
        empty_state("Nie ma jeszcze czego pokazać", "Żaden składnik nie ma wartości, którą dałoby się policzyć. "
                    "Dla wycenianych automatycznie pobierz ceny, a resztę wpisz przyciskiem „Zaktualizuj” "
                    "(dom, działka i auto potrzebują znanej wartości); dla waluty obcej potrzebne są też "
                    "kursy NBP ze strony Dane rynkowe.",
                    icon=":material/edit_note:")
    else:
        empty_state(
            "Nie ma jeszcze majątku do pokazania",
            "Zbierz w jednym miejscu to, co masz, i to, co jesteś winien. Nieruchomości, ziemię, złoto i auto "
            "aplikacja może wycenić z publicznych cen, resztę wpisujesz sam. Twoje dane zostają na tym komputerze.",
            icon=":material/real_estate_agent:",
            steps=["Kliknij „Dodaj”, wybierz, co to jest, i wypełnij krótki formularz (dla mieszkania "
                   "wystarczą nazwa, powiat, metraż i data, od kiedy je masz).",
                   "Jeśli spłacasz kredyt, dodaj go tak samo i powiąż z tym, na co jest.",
                   "Portfel z XTB i obligacje doliczą się same po imporcie na stronie **Importy**."],
        )
    edit_area()
    issues(extra_notes, expanded=True)
    st.stop()

# ------------------------------------------------------------------------------------------ figures
period = st.segmented_control("Okres", PERIODS, default="Maks.", key="wealth_period", required=True,
                              help=G["wealth_periods"])
end = nw.net.index[-1]
start = period_start(period, nw.net.index[0], end)
days = (end - start).days
mode = current_mode()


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
    return float(series.iloc[-1] - series.asof(start)) if end > start else None


wealth = reports.wealth_items(settings.db_path)
amounts = reports.wealth_amounts(settings.db_path)
finishing = nw.finishing
own = nw.daily.loc[nw.daily["side"] == "asset", "date"]


def gain_tile() -> Kpi:
    """What the things typed in here gained or lost in the period: the amount of "Zmiana wycen", day by day (D-171)."""
    gained = gains(nw)
    gained = (gained - gained.asof(start)).round(0) + 0.0
    return tile("Wartość majątku", gained[gained.index >= own.min()],
                signed(gained.iloc[-1]) if end > start else "–", None, G["wealth_gain"], water=True,
                note="Zysk albo strata od początku wybranego okresu na rzeczach wpisanych na tej stronie, bez "
                "portfela. Pieniądze wydane na zakup i wykończenie nie są zyskiem, więc się tu nie liczą.")


kpi_row([
    tile("Majątek netto", nw.net, fmt_money_compact(float(nw.net.iloc[-1])), over(nw.net), G["wealth_net"]),
    tile("Aktywa", nw.assets, fmt_money_compact(float(nw.assets.iloc[-1])), over(nw.assets), G["wealth_assets"]),
    tile("Długi", nw.debts, fmt_money_compact(float(nw.debts.iloc[-1])), over(nw.debts), G["wealth_debts"],
         debt=True),
    *([gain_tile()] if len(own) else []),
])
latest = nw.daily[nw.daily["date"] == end].set_index("item_id")["value_pln"]
typed = {a.id: typed_extras(a) for a in items.assets}  # for what belongs to a flat; 0 for anything else
shares = {a.id: float(a.share) / 100 for a in items.assets}
estimated = sum(float(latest[i]) - typed[i] * shares[i] for i, e in estimates.items()
                if i in latest.index and not e.steps.empty)
if estimated:
    st.caption(f"W tym wartości oszacowane z publicznych cen: {fmt_money_compact(estimated)}, czyli "
               f"{fmt_pct(estimated / float(nw.assets.iloc[-1]), 0, signed=False)} aktywów.",
               help=G["wealth_estimated"])

# -------------------------------------------------------------------------------------- over time
by_group = nw.by_group()
parts = [group for group in WEALTH_GROUP_LABELS if group in by_group.columns]


def composition(groups: list[str], since: pd.Timestamp, *, height: int, key: str) -> None:
    """The parts as stacked bars, debts below zero."""
    bars, shown_days = by_group.loc[by_group.index >= since, groups], (end - since).days
    if shown_days > DAILY_POINTS_DAYS:
        bars = bars.resample("W-FRI" if shown_days <= 100 else "ME").last()
        bars.index = bars.index.where(bars.index <= end, end)  # the running week or month ends today
    bars = bars.round(0)
    bars = bars.loc[:, (bars != 0).any()]  # zeros stay: a gap in one part would restart the stack above it at zero
    show(stacked_bars(bars.rename(columns=WEALTH_GROUP_LABELS), mode=mode, colors=wealth_colors(mode), height=height,
                      hover=WHOLE_PLN, negatives_below=True), key=key)


def things_over_time(first: pd.Timestamp) -> None:
    """What was typed in on this page, without the portfolio (D-162). `first`: the first day of any of it."""
    since = max(start, first)  # an empty stretch before the first thing would only squeeze the rest
    things, after_debts = (s[s.index >= since].round(0) + 0.0 for s in (nw.things, nw.net - nw.portfolio))
    owing = bool((things != after_debts).any())
    now = f"Dziś **{fmt_money_compact(things.iloc[-1])}**"
    if owing:
        now += f", a po odjęciu długów **{fmt_money_compact(after_debts.iloc[-1])}**"
    section("Majątek bez portfela w czasie",
            f"Tylko rzeczy wpisane na tej stronie, bez inwestycji i gotówki. {now}.", help=G["wealth_things"])
    chosen = st.segmented_control("Widok", THINGS_VIEWS, default="Razem", key="things_view", required=True,
                                  help=G["wealth_things_view"])
    if since >= end or not things.any():
        st.caption(":material/info: Wykres pojawi się, gdy w wybranym okresie będą co najmniej dwa dni z wpisanymi "
                   "tu rzeczami.")
    elif chosen == "Razem":
        show(area_total(things, name="Wartość rzeczy", mode=mode, height=THINGS_HEIGHT, hover=WHOLE_PLN,
                        reference=after_debts if owing else None, reference_name="Po odjęciu długów"), key="things")
    else:
        composition([group for group in parts if group != "portfolio"], since, height=THINGS_HEIGHT,
                    key="things_parts")


def why_it_changed() -> None:
    """The change of what was typed in on this page, after its debts and without the portfolio (D-163)."""
    first = nw.daily["date"].min()
    # A period that reaches the first thing measures from the day before it, so that thing counts as bought.
    since = start if start > first else first - pd.Timedelta(days=1)
    change = explain_change(nw, since, end)
    owing = bool((nw.daily["side"] == "debt").any())
    section("Skąd ta zmiana", f"Tylko rzeczy {'i długi ' if owing else ''}wpisane na tej stronie, bez inwestycji i "
            f"gotówki. Od {fmt_date(max(start, first))} do dziś.", help=G["wealth_why"])
    shown = [Part("Kupione i sprzedane", change.traded, G["wealth_traded"], spent=True)]
    if len(finishing):
        shown.append(Part("Wykończenie", change.finishing, G["wealth_finishing"], spent=True))
    shown.append(Part("Zmiana wycen", change.valuations, G["wealth_valuations"]))
    if owing:
        shown += [Part("Spłacone długi", change.repaid, G["wealth_repaid"]),
                  Part("Nowe długi", change.borrowed, G["wealth_borrowed"])]
    change_parts(shown, change.total, total_label="Razem, czyli o tyle zmieniła się wartość tych rzeczy"
                 + (" po odjęciu długów" if owing else ""))
    about = wealth.set_index("id")
    for flat in finishing.itertuples(index=False):  # whatever the period: it is asked about long after
        name, currency, share = about.loc[flat.item_id, ["name", "currency", "share"]]
        cost, finished, shell = (fmt_money(x, currency, decimals=0) for x in (flat.cost, flat.finished, flat.shell))
        whole = " (za całość)" if share < 1 else ""
        day = f" ({fmt_date(flat.finished_on)})" if flat.dated else ""
        st.caption(f":material/format_paint: {name}, wykończenie{whole}: **{cost}**, czyli {finished} z wykończeniem"
                   f"{day} minus {shell} ceny od dewelopera ({fmt_date(flat.shell_on)}).")


def first_amounts_note() -> None:
    """Which lines are flat at their start only because nothing earlier was typed in."""
    carried = nw.daily[nw.daily["carried"].astype(bool)]
    if carried.empty:
        return
    names = ", ".join(carried.drop_duplicates("item_id")["name"])
    text = f"Przed pierwszym wpisem przyjęta jest pierwsza wpisana kwota: {names}."
    linked = wealth[(wealth["side"] == "debt") & wealth["linked_id"].notna()]
    early = linked[linked["id"].isin(carried["item_id"])]["name"]
    if len(early):
        text += (f" Majątek netto z tamtego czasu jest zawyżony, bo saldo długu ({', '.join(early)}) było wtedy "
                 "pewnie wyższe.")
    st.caption(f":material/info: {text}")


both_charts = len(own) > 0 and not v.total.empty  # without a portfolio the chart of the whole shows the same
if both_charts:
    things_over_time(own.min())
    first_amounts_note()
if not nw.daily.empty:
    why_it_changed()

section("Majątek w czasie", ("Całość, razem z portfelem. " if both_charts else "")
        + "Netto: aktywa minus długi, dzień po dniu. Skład: części majątku na koniec każdego dnia, tygodnia lub "
        "miesiąca, długi pod zerem.", help=G["wealth_over_time"])
view = st.segmented_control("Widok", VIEWS, default="Netto", key="wealth_view", required=True, help=G["wealth_view"])
if end == start:
    st.caption(":material/info: Wykres pojawi się, gdy historia będzie miała co najmniej dwa dni.")
elif view == "Netto":
    show(area_total(nw.net[nw.net.index >= start].round(0), name="Majątek netto", mode=mode, height=360,
                    hover=WHOLE_PLN), key="wealth_net")
else:
    composition(parts, start, height=360, key="wealth_parts")
if not both_charts:
    first_amounts_note()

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
last = amounts.groupby("item_id").tail(1).set_index("item_id")
valued = set(nw.daily["item_id"])
item_names = dict(zip(wealth["id"], wealth["name"], strict=True))
sold = wealth[wealth["until"].notna() & (wealth["until"] <= today)]
wants_value = {a.id for a in items.assets if a.method == "auto" and a.kind in asset_files.KNOWN_REQUIRED}
rows, stale, old_cars = [], [], []
if not v.total.empty:
    rows.append({"name": "Portfel", "kind": "Inwestycje i gotówka", "share": 1.0,
                 "value": float(nw.portfolio.iloc[-1]), "range": None, "confidence": None,
                 "source": f"portfel na {fmt_date(end)}", "status": "aktualne", "linked": None})
for item in wealth[~wealth["id"].isin(sold["id"])].itertuples(index=False):
    debt = item.side == "debt"
    value = float(latest[item.id]) if item.id in latest.index else None
    entry = last.loc[item.id] if item.id in last.index else None
    source = "–" if entry is None else f"wpisana {fmt_date(entry['date'])}"
    needs_value = entry is None and item.id in wants_value
    estimate = estimates.get(item.id)
    between, confidence = None, None
    if estimate is not None:
        reach = estimate.prices_to
        if not estimate.steps.empty and value is not None:
            between = value_range(estimate, float(item.share), typed[item.id])
            confidence = CONFIDENCE_LABELS[estimate.confidence]
            if reach is not None:
                source = source_label(item.kind, estimate)
        months = STALE_FARMLAND_MONTHS if item.kind == "farmland" and estimate.source == "gus" else STALE_PRICES_MONTHS
        if needs_value:
            status = "wpisz znaną wartość"
        elif item.id in unread:
            status = "ceny do pobrania"
        elif reach is None or estimate.steps.empty:
            status = "za mało danych"
        else:
            old = reach < today - pd.DateOffset(months=months)
            status = f"ceny starsze niż {months} miesięcy" if old else "aktualne"
        if item.kind == "car" and entry is not None and (today - entry["date"]).days > STALE_CAR_DAYS:
            old_cars.append(f"{item.name} (wartość z {fmt_date(entry['date'])})")
    elif entry is None:
        status = "brak wartości"
    else:
        age = (today - entry["date"]).days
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
        "share": float(item.share), "value": None if value is None else -value if debt else value,
        "range": between, "confidence": confidence, "source": source, "status": status,
        "linked": item_names.get(item.linked_id) if debt else None,
    })
columns = ["name", "kind", "share", "value", "range", "confidence", "source", "status", "linked"]
listed = pd.DataFrame(rows, columns=columns)
listed = listed.astype({"share": float, "value": float}).sort_values("value", ascending=False, na_position="last")
whole_shares = ((listed["share"] * 100).round(2) % 1 == 0).all()
if listed["linked"].isna().all():
    listed = listed.drop(columns="linked")  # no debt is linked: the width is better used by the others
table(
    listed,
    numbers={"value": 0},
    percents=["share"],
    percent_decimals={"share": 0 if whole_shares else 2},
    fit=["name"],
    labels={"name": "Nazwa", "kind": "Rodzaj", "share": "Udział", "value": "Wartość (zł)", "range": "Zwykle między",
            "confidence": "Pewność", "source": "Skąd wartość", "status": "Status", "linked": "Na co"},
    helps={"kind": G["wealth_kind"], "share": G["wealth_share"], "value": G["wealth_value"],
           "range": G["wealth_range"], "confidence": G["wealth_confidence"], "source": G["wealth_source"],
           "status": G["wealth_status"], "linked": G["wealth_linked"]},
    height="content",
)
if not sold.empty:
    st.caption("Sprzedane (poza tabelą): "
               + ", ".join(f"{s.name} ({fmt_date(s.until)})" for s in sold.itertuples(index=False)) + ".")
gone = set(sold["id"])
for flat in items.assets:
    if flat.has_extras and flat.id in latest.index and flat.id not in gone:
        st.caption(f":material/garage: {extras_note(flat, estimates.get(flat.id))}")
if stale:
    st.warning(f"Warto wpisać nową kwotę: {', '.join(stale)}. Wartość rzeczy odświeżaj co rok, a saldo długu co "
               f"{STALE_DEBT_DAYS} dni.", icon=":material/schedule:")
if old_cars:
    st.caption(f":material/schedule: Warto sprawdzić, ile dziś kosztują takie auta: {', '.join(old_cars)}. Zrobisz to "
               "przyciskiem „Zaktualizuj”.")
edit_area()

explanations()

issues(extra_notes)
