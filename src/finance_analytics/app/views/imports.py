"""Imports: add XTB exports (a folder, a zip or single files, D-044), see accounts, operations, positions and issues."""

from __future__ import annotations

import zipfile
from datetime import date
from pathlib import PurePosixPath

import streamlit as st
from ui.components import empty_state, message_slot, page_header, section, table
from ui.data import require_database
from ui.fmt import fmt_date, fmt_money, plural
from ui.glossary import G
from ui.manual_data import manual_data_section

from finance_analytics import reports
from finance_analytics.config import get_settings
from finance_analytics.preferences import PreferencesError, load_preferences
from finance_analytics.sources.inbox import InboxResult, check_inbox
from finance_analytics.sources.sync import is_export_name, store_xtb_file, sync, zip_export_files
from finance_analytics.sources.xtb.parser import XtbFormatError

LEDGER_LABELS = {
    "DEPOSIT": "Wpłata", "WITHDRAWAL": "Wypłata", "BUY": "Kupno", "SELL": "Sprzedaż",
    "DIVIDEND": "Dywidenda", "WHT": "Podatek u źródła", "INTEREST": "Odsetki",
    "INTEREST_TAX": "Podatek od odsetek", "FEE": "Opłata", "OTHER": "Inne",
}
ACCOUNT_KIND = {"IKE": "IKE", "IKZE": "IKZE", None: "zwykły"}

page_header("Importy", "Eksporty z XTB, pliki CSV z danymi wpisanymi ręcznie i to, co z nich trafiło do lokalnej bazy.")
settings = get_settings()

require_database(settings)


def _report_inbox(result: InboxResult | None) -> None:
    if result is None:
        return
    if result.error:
        st.warning(result.error, icon=":material/warning:")
        return
    copied = plural(len(result.copied), "nowy plik", "nowe pliki", "nowych plików")
    if result.sync is not None and result.sync.errors:
        st.warning(f"Zaimportowano {copied}, ale są błędy ({len(result.sync.errors)}); szczegóły niżej.",
                   icon=":material/warning:")
    elif result.copied:
        st.success(f"Zaimportowano {copied}.", icon=":material/check_circle:")
    else:
        st.success("Brak nowych plików w folderze skrzynki.", icon=":material/check_circle:")
    for path, reason in result.skipped:
        st.warning(f"{path.name}: {reason}")


def _report_sync(result) -> None:
    if result.errors:
        st.error(f"Zaimportowano z błędami: {len(result.errors)}. Szczegóły niżej.", icon=":material/error:")
    elif result.rebuilt:
        st.toast("Baza przebudowana z plików.", icon=":material/check_circle:")
    else:
        st.toast("Bez zmian: pliki są już zaimportowane.", icon=":material/info:")


with st.container(border=True):
    st.markdown("#### :material/upload_file: Dodaj eksport XTB")
    st.caption(
        "Wskaż folder eksportu z xStation albo pojedyncze pliki: .zip zapisany przez xStation lub pliki .xlsx "
        "(np. `USD_…xlsx`). Pliki zostają na tym komputerze: trafiają do `data/raw/xtb/` i do lokalnej bazy."
    )
    # A new widget key after each import empties the pickers: imported files disappear from them.
    upload_round = st.session_state.get("xtb_upload_round", 0)
    folder_col, files_col = st.columns(2, gap="medium")
    with folder_col:
        folder_uploads = st.file_uploader(
            ":material/folder_open: Folder eksportu", type=["xlsx", "zip"], accept_multiple_files="directory",
            key=f"xtb_folder_{upload_round}", help=G["import_folder"],
        )
    with files_col:
        file_uploads = st.file_uploader(
            ":material/draft: Pojedyncze pliki (.zip lub .xlsx)", type=["xlsx", "zip"], accept_multiple_files=True,
            key=f"xtb_upload_{upload_round}", help=G["import_files"],
        )
    uploads = [*(folder_uploads or []), *(file_uploads or [])]
    with message_slot():
        if summary := st.session_state.pop("xtb_upload_summary", None):
            st.success(summary, icon=":material/check_circle:")
        for message in st.session_state.pop("xtb_upload_failed", []):
            st.error(message, icon=":material/error:")
    left, right = st.columns([2, 3])
    # Two runs: the click only flips a flag, so the button redraws as a disabled spinner
    # before the work starts; the same run then imports or rebuilds, and the next one redraws it back.
    importing = st.session_state.get("xtb_importing", False)
    rebuilding = st.session_state.get("xtb_rebuilding", False)
    busy = importing or rebuilding
    left.button(
        "Importuję…" if importing else "Importuj",
        type="primary",
        disabled=busy or not uploads,
        icon="spinner" if importing else ":material/download:",
        key="xtb_import",
        on_click=lambda: st.session_state.update(xtb_importing=True),
    )
    right.button(
        "Przebudowuję bazę…" if rebuilding else "Przebuduj bazę z plików",
        disabled=busy,
        icon="spinner" if rebuilding else ":material/sync:",
        help="fa rebuild",
        key="xtb_rebuild",
        on_click=lambda: st.session_state.update(xtb_rebuilding=True),
    )
    if importing:
        stored, known, failed = 0, 0, []
        try:
            for upload in uploads:
                base = PurePosixPath(upload.name.replace("\\", "/")).name  # a folder upload may carry its path
                if not is_export_name(base):
                    continue  # e.g. an Excel lock file inside the folder
                try:
                    files = (list(zip_export_files(upload.getvalue(), base)) if base.lower().endswith(".zip")
                             else [(base, base, upload.getvalue())])
                except (zipfile.BadZipFile, XtbFormatError) as exc:
                    failed.append(f"{base}: to nie jest poprawny plik .zip z eksportem ({exc}).")
                    continue
                if not files:
                    failed.append(f"{base}: w pliku .zip nie ma plików .xlsx.")
                for shown, name, data in files:
                    try:
                        _, written = store_xtb_file(name, data, settings)
                        stored += written
                        known += not written
                    except XtbFormatError as exc:
                        failed.append(f"{shown}: {exc}. Ten plik nie został zaimportowany.")
            st.session_state["last_sync"] = sync(settings)
            if stored or known:
                st.session_state["xtb_upload_summary"] = (
                    f"Nowe: {plural(stored, 'plik', 'pliki', 'plików')}; już zaimportowane wcześniej: {known}."
                )
            st.session_state["xtb_upload_failed"] = failed
            st.session_state["xtb_upload_round"] = upload_round + 1
        finally:
            st.session_state["xtb_importing"] = False
        st.rerun()
    if rebuilding:
        try:
            st.session_state["last_sync"] = sync(settings, force=True)
        finally:
            st.session_state["xtb_rebuilding"] = False
        st.rerun()
    try:
        inbox_dir = load_preferences(settings).inbox_dir
    except PreferencesError:
        inbox_dir = None
    if inbox_dir:
        st.caption(f"Skrzynka: `{inbox_dir}`. Nowe eksporty z tego folderu importują się same.")
        if st.button("Sprawdź folder teraz", icon=":material/refresh:"):
            _report_inbox(check_inbox(settings))

manual_data_section(settings)

if "last_sync" in st.session_state:
    _report_sync(st.session_state.pop("last_sync"))

issues = reports.issues(settings.db_path)
errors = issues[issues["severity"] == "error"]
for message in errors["message"]:
    st.error(message, icon=":material/error:")
warnings = issues[issues["severity"] == "warning"]
if not warnings.empty:
    with st.expander(f":material/warning: Ostrzeżenia z importu ({len(warnings)})"):
        for message in warnings["message"]:
            st.markdown(f"- {message}")

overview = reports.accounts_overview(settings.db_path)
if overview.empty:
    empty_state(
        "Nie ma jeszcze zaimportowanych rachunków",
        "Dodaj pliki powyżej albo zaimportuj cały folder poleceniem `fa import xtb <folder>`.",
        icon=":material/account_balance:",
    )
    st.stop()

section("Rachunki", "Saldo gotówki to suma operacji w walucie rachunku.")
accounts_view = overview.assign(
    rodzaj=overview["tax_wrapper"].fillna("").map(lambda w: ACCOUNT_KIND.get(w or None, w)),
    numer=overview["external_no"].map(lambda n: f"…{n[-3:]}" if isinstance(n, str) and n else ""),
    zakres=[
        f"{fmt_date(date.fromisoformat(a))} – {fmt_date(date.fromisoformat(b))}" if isinstance(a, str) else "–"
        for a, b in zip(overview["date_from"], overview["date_to"], strict=True)
    ],
    gotowka=[fmt_money(v, c) for v, c in zip(overview["cash"], overview["currency"], strict=True)],
)
table(
    accounts_view[["alias", "rodzaj", "currency", "numer", "zakres", "files", "operations", "open_positions",
                   "closed_positions", "gotowka"]],
    labels={
        "alias": "Rachunek", "rodzaj": "Rodzaj", "currency": "Waluta", "numer": "Numer", "zakres": "Okres",
        "files": "Pliki", "operations": "Operacje", "open_positions": "Pozycje otwarte",
        "closed_positions": "Zamknięte", "gotowka": "Gotówka",
    },
    helps={"rodzaj": f'{G["account_kind"]} {G["ike"]} {G["ikze"]}', "gotowka": G["account_cash"],
           "open_positions": G["position"]},
)

section("Szczegóły rachunku")
labels = dict(zip(overview["id"], overview["alias"], strict=True))
account_id = st.selectbox("Rachunek", list(labels), format_func=labels.get, label_visibility="collapsed")
currency = overview.set_index("id").loc[account_id, "currency"]
ops_tab, open_tab, closed_tab = st.tabs(["Operacje gotówkowe", "Pozycje otwarte", "Pozycje zamknięte"])

with ops_tab:
    ledger = reports.cash_ledger(settings.db_path, account_id)
    kinds = st.multiselect(
        "Typ operacji",
        sorted(ledger["type"].unique(), key=list(LEDGER_LABELS).index),
        format_func=LEDGER_LABELS.get,
        placeholder="Wszystkie typy",
        help=f'Filtruj operacje po typie. {G["wht"]}',
    )
    shown = ledger[ledger["type"].isin(kinds)] if kinds else ledger
    table(
        shown.assign(typ=shown["type"].map(LEDGER_LABELS))[["ts", "typ", "symbol", "name", "amount", "comment"]],
        numbers={"amount": 2},
        signed=["amount"],
        datetimes=["ts"],
        labels={
            "ts": "Czas (UTC)", "typ": "Typ", "symbol": "Ticker", "name": "Instrument",
            "amount": f"Kwota ({currency})", "comment": "Komentarz",
        },
        helps={"symbol": G["ticker"], "amount": "Wpływ (+) lub wypływ (−) gotówki w walucie rachunku."},
        search="cash_operations",
    )

position_labels = {
    "symbol": "Ticker", "name": "Instrument", "volume": "Ilość", "open_time": "Otwarcie (UTC)",
    "open_price": "Cena otwarcia", "close_time": "Zamknięcie (UTC)", "close_price": "Cena zamknięcia",
    "purchase_value": f"Koszt ({currency})", "sale_value": f"Sprzedaż ({currency})", "result": f"Wynik ({currency})",
}
with open_tab:
    opened = reports.positions(settings.db_path, account_id, open_only=True)
    table(
        opened[["symbol", "name", "volume", "open_time", "open_price", "purchase_value"]],
        numbers={"volume": 4, "open_price": 2, "purchase_value": 2},
        datetimes=["open_time"],
        labels=position_labels,
        helps={"symbol": G["ticker"], "purchase_value": G["cost"]},
        missing_labels={"purchase_value": "nieznany"},
        search="open_positions",
    )
with closed_tab:
    closed = reports.positions(settings.db_path, account_id, open_only=False)
    if closed.empty:
        st.caption("Brak zamkniętych pozycji w zaimportowanych plikach.")
    else:
        closed = closed.assign(result=closed["sale_value"] - closed["purchase_value"])
        table(
            closed[["symbol", "name", "volume", "open_time", "open_price", "close_time", "close_price",
                    "purchase_value", "sale_value", "result"]],
            numbers={"volume": 4, "open_price": 2, "close_price": 2, "purchase_value": 2, "sale_value": 2,
                     "result": 2},
            signed=["result"],
            datetimes=["open_time", "close_time"],
            labels=position_labels,
            search="closed_positions",
        )
