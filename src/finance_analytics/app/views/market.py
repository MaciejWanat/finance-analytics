"""Market data: what is cached locally, and a button to fetch what is missing."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pandas as pd
import streamlit as st
from ui.charts import current_mode, line_chart, show
from ui.components import empty_state, page_header, section, table
from ui.data import require_database
from ui.fmt import plural
from ui.glossary import G

from finance_analytics import reports
from finance_analytics.config import get_settings
from finance_analytics.market.live import update_twins
from finance_analytics.market.update import update_market
from finance_analytics.portfolio import inflation
from finance_analytics.preferences import load_preferences

page_header("Dane rynkowe", "Ceny instrumentów z Yahoo, kursy walut NBP, inflacja GUS i publiczne ceny do "
                            "wycen „Majątku”, zapisane w lokalnej bazie.")
settings = get_settings()
require_database(settings)


def _has_data() -> bool:
    """Anything that needs market data: instruments (prices, FX), bank balances (FX), bonds (CPI) or "Majątek"."""
    with closing(sqlite3.connect(settings.db_path)) as conn:
        return conn.execute(
            "SELECT (SELECT COUNT(*) FROM instruments) + (SELECT COUNT(*) FROM cash_snapshots) "
            "+ (SELECT COUNT(*) FROM bond_lots) + (SELECT COUNT(*) FROM wealth_items)"
        ).fetchone()[0] > 0


if not _has_data():
    empty_state(
        "Najpierw dodaj dane",
        "Aplikacja pobiera ceny i kursy tylko dla tego, co masz: instrumentów z zaimportowanych rachunków, "
        "walut kont bankowych, obligacji indeksowanych inflacją i składników na stronie „Majątek”.",
        icon=":material/upload_file:",
    )
    st.page_link("views/imports.py", label="Przejdź do importu", icon=":material/arrow_forward:")
    st.stop()

with st.container(border=True):
    st.markdown("#### :material/cloud_download: Aktualizacja")
    st.caption(
        "Do Yahoo i NBP trafiają wyłącznie tickery, kody walut i daty; z GUS pobierany jest publiczny plik "
        "z inflacją. Dla składników „Majątku” wycenianych automatycznie z rejestru cen (GUGiK) pobierany jest plik "
        "całego województwa, a po nazwy okolic wysyłane są kody obrębów; do GUS trafia kod powiatu lub "
        "województwa; z Eurostatu i NBP pobierane są publiczne indeksy i cena złota. "
        "Nic o Twoich rachunkach ani o samych przedmiotach. "
        "Pobierane są tylko brakujące dni; reszta jest już w lokalnej bazie. Ceny "
        "sprzedanych instrumentów pobierane są tylko do dnia sprzedaży."
    )
    offline = not load_preferences(settings).online
    if offline:
        st.info(
            "Tryb offline: aplikacja sama niczego nie pobiera. Możesz jednorazowo pobrać brakujące dane "
            "przyciskiem poniżej; w trybie online odświeżałyby się same.",
            icon=":material/cloud_off:",
        )
    # Two runs: the click only flips a flag, so the button can redraw itself as a disabled
    # spinner before the download starts; the next run does the work and redraws it back.
    updating = st.session_state.get("market_updating", False)
    st.button(
        "Pobieram ceny i kursy…" if updating else "Pobierz brakujące dane",
        type="primary",
        icon="spinner" if updating else ":material/sync:",
        disabled=updating,
        key="market_update",
        on_click=lambda: st.session_state.update(market_updating=True),
    )
    if updating:
        bar = st.progress(0.0, text="Łączę się z Yahoo…")
        sources = {"yahoo": "Ceny z Yahoo", "nbp": "Kursy walut z NBP", "nbp_gold": "Cena złota z NBP",
                   "gus": "Inflacja z GUS", "property": "Ceny do „Majątku”"}

        def _progress(source: str, item: str, done: int, total: int) -> None:
            label = f"{sources[source]}: {item}" if item else sources[source]
            bar.progress(done / total, text=f"{label} ({done + 1} z {total})")

        try:
            # Explicit click (D-031).
            st.session_state["market_report"] = update_market(settings, manual=True, progress=_progress)
            bar.progress(1.0, text="Notowania z ostatnich dni dla estymacji z USA")
            try:
                update_twins(settings)  # D-113
            except Exception as exc:  # the rest is saved; only the estimate waits
                st.session_state["twins_error"] = str(exc)
        finally:
            st.session_state["market_updating"] = False
        st.rerun()

    report = st.session_state.pop("market_report", None)
    if report is not None:
        prices, fx = sum(report.prices.fetched.values()), sum(report.fx.fetched.values())
        cpi_note = (f" oraz inflację za {plural(report.cpi.fetched, 'miesiąc', 'miesiące', 'miesięcy')} (GUS)"
                    if report.cpi.fetched else "")
        if report.gold.fetched:
            cpi_note = f", {plural(report.gold.fetched, 'cenę', 'ceny', 'cen')} złota (NBP)" + cpi_note
        if report.property_prices.fetched:
            sales = sum(report.property_prices.fetched.values())
            cpi_note += f" i {plural(sales, 'sprzedaż', 'sprzedaże', 'sprzedaży')} nieruchomości"
        st.success(
            f"Zapisano {plural(prices, 'notowanie', 'notowania', 'notowań')} dla "
            f"{plural(len(report.prices.fetched), 'instrumentu', 'instrumentów', 'instrumentów')} i "
            f"{plural(fx, 'kurs', 'kursy', 'kursów')} dla "
            f"{plural(len(report.fx.fetched), 'waluty', 'walut', 'walut')}{cpi_note}.",
            icon=":material/check_circle:",
        )
        for key, message in report.errors.items():
            st.warning(f"{key}: {message}", icon=":material/warning:")

    if error := st.session_state.pop("twins_error", None):
        st.warning(f"Nie udało się pobrać notowań dla estymacji z USA: {error}", icon=":material/warning:")

coverage = reports.price_coverage(settings.db_path)
section("Instrumenty", "Ticker w Yahoo powstaje z tickera XTB (.US → bez sufiksu, .UK → .L).")
if coverage.empty:
    st.caption("Brak instrumentów: nie masz jeszcze zaimportowanych rachunków maklerskich.")
else:
    table(
        coverage[["symbol", "ticker", "name", "currency", "exchange", "first", "last", "days", "splits", "error"]],
        numbers={"days": 0, "splits": 0},
        labels={
            "symbol": "XTB", "ticker": "Yahoo", "name": "Instrument", "currency": "Waluta", "exchange": "Giełda",
            "first": "Od", "last": "Do", "days": "Notowania", "splits": "Splity", "error": "Ostatni błąd",
        },
        helps={"symbol": G["ticker"], "ticker": G["yahoo_ticker"], "days": G["quotes"], "splits": G["split"],
               "error": G["last_error"]},
    )

fx = reports.fx_coverage(settings.db_path)
section("Kursy walut NBP", "Kurs średni (tabela A): ile złotych za jednostkę waluty.", help=G["nbp_rate"])
if fx.empty:
    st.caption("Brak kursów. Użyj przycisku „Pobierz brakujące dane”.")
else:
    table(
        fx,
        numbers={"days": 0, "latest": 4},
        labels={"currency": "Waluta", "first": "Od", "last": "Do", "days": "Notowania", "latest": "Ostatni kurs",
                "error": "Ostatni błąd"},
        helps={"days": G["quotes"], "latest": G["nbp_rate"], "error": G["last_error"]},
    )

cpi = reports.cpi_monthly(settings.db_path)
section("Inflacja GUS (CPI)", "Miesięczny wskaźnik cen towarów i usług konsumpcyjnych dla Polski, od 1982 roku.",
        help=G["cpi"])
if cpi.empty:
    st.caption("Brak danych o inflacji. Użyj przycisku „Pobierz brakujące dane”.")
else:
    levels = inflation.price_level_index(cpi.set_index("month")["mom"])
    missing_months = inflation.estimated_months(levels, pd.Timestamp.today())
    table(
        pd.DataFrame([{
            "first": f"{levels.index[0]:%m.%Y}", "last": f"{levels.index[-1]:%m.%Y}", "months": len(levels),
            "last_yoy": float(cpi["yoy"].iloc[-1]) / 100 - 1 if pd.notna(cpi["yoy"].iloc[-1]) else None,
            "estimated": missing_months,
        }]),
        numbers={"months": 0, "estimated": 0},
        percents=["last_yoy"],
        labels={"first": "Od", "last": "Ostatni opublikowany miesiąc", "months": "Liczba miesięcy",
                "last_yoy": "Inflacja r/r w tym miesiącu", "estimated": "Miesiące szacowane"},
        helps={"last_yoy": G["inflation"], "estimated": G["cpi_estimated"]},
    )

KINDS = {"flat": "Mieszkania", "garage": "Garaże", "parking": "Miejsca parkingowe", "premises": "Lokale użytkowe",
         "house": "Domy", "plot": "Działki", "farmland": "Grunty rolne"}

sales = reports.property_coverage(settings.db_path)
if not sales.empty:
    section("Ceny sprzedaży nieruchomości", "Transakcje z Rejestru Cen Nieruchomości, do wycen na stronie „Majątek”.")
    table(
        sales.assign(kind=sales["kind"].map(KINDS))[["name", "kind", "first", "last", "sales", "error"]],
        numbers={"sales": 0},
        labels={"name": "Miasto lub powiat", "kind": "Rodzaj", "first": "Od", "last": "Do", "sales": "Sprzedaże",
                "error": "Ostatni błąd"},
        helps={"error": G["last_error"]},
    )

series = reports.property_series_coverage(settings.db_path)
if not series.empty:
    section("Indeksy i statystyki cen", "Publiczne dane GUS i Eurostatu, którymi przesuwane są wyceny w czasie.")
    table(
        series,
        labels={"name": "Dane", "first": "Od", "last": "Do", "error": "Ostatni błąd"},
        helps={"error": G["last_error"]},
    )

priced = coverage[coverage["days"] > 0]
if not priced.empty or not fx.empty:
    section("Podgląd")
    mode = current_mode()
    left, right = st.columns(2)
    with left:
        if not priced.empty:
            labels = dict(zip(priced["ticker"], priced["symbol"] + " · " + priced["name"].fillna(""), strict=True))
            ticker = st.selectbox("Instrument", list(labels), format_func=labels.get)
            currency = priced.set_index("ticker").loc[ticker, "currency"]
            series = reports.price_series(settings.db_path, ticker).to_frame("Cena")
            show(line_chart(series, mode=mode, height=300, hover=f"%{{y:,.2f}} {currency}", y_tickformat=",.2f"),
                 key="price")
    with right:
        if not fx.empty:
            currency = st.selectbox("Waluta", list(fx["currency"]))
            series = reports.fx_series(settings.db_path, currency).to_frame("Kurs")
            show(line_chart(series, mode=mode, height=300, hover="%{y:,.4f} zł", y_tickformat=",.2f"), key="fx")
