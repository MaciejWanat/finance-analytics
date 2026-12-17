"""Portfolio: value of everything in PLN, day by day.

In online mode the headline (KPI tiles and the value chart) and the positions table are live fragments: they
redraw with the newest quotes (`Preferences.redraw_seconds`), without rerunning the rest of the page (D-069). What
they show is computed, and kept while nothing changes, in `ui/portfolio_view.py` (D-111); this page draws it.
"""

from __future__ import annotations

from datetime import UTC, datetime

import streamlit as st
from ui.charts import current_mode, show
from ui.components import DIALOG_OPEN, allocation, kpi_row, page_header, section, table
from ui.data import (
    BREAKDOWNS,
    FULL_RUN,
    ONE_DAY,
    RANGES,
    composition,
    day_of,
    live_every,
    live_key,
    load_valuation,
    period_start,
    portfolio_filter,
    portfolio_twins,
    require_valued_data,
    twins_quoted,
)
from ui.glossary import G
from ui.portfolio_view import RESULT, VALUE, PageState, headline_view, positions_view, price_level, scaled

from finance_analytics import reports
from finance_analytics.config import get_settings
from finance_analytics.market.intraday import update_intraday
from finance_analytics.market.live import live_symbols
from finance_analytics.preferences import Preferences, PreferencesError, load_preferences, save_preferences

page_header("Portfel", "Jak radzi sobie Twój portfel na tle S&P 500 i z czego się składa.")
settings = get_settings()
require_valued_data(settings, "wartość portfela w czasie, podział na rachunki i klasy aktywów oraz bieżące pozycje")
try:
    preferences = load_preferences(settings)
except PreferencesError:  # the sidebar reports a broken settings file
    preferences = Preferences()
# Fast while an exchange is in session, slow while markets are quiet (D-071).
LIVE_EVERY = live_every(preferences)


# ------------------------- period, portfolio filter, estimate and inflation switches (scope the whole page)
def remember(name: str) -> None:
    """Portfel opens on the last period chosen (D-093) and with "Estymacja z USA" as it was left (D-115): the widget
    `name` is saved as the preference of that name. Not over a broken settings file (the sidebar reports it, and
    saving would overwrite what the user wrote), and a failed write only loses the memory, not the choice."""
    chosen = st.session_state.get(name)
    try:
        saved = load_preferences(settings)
        if getattr(saved, name) != chosen:
            save_preferences(settings, saved.model_copy(update={name: chosen}))
    except (PreferencesError, OSError):
        pass


# The widths let all the buttons of Okres and the three controls stand in one row from about 1360 px of the window.
period_col, controls_col = st.columns([11, 10], vertical_alignment="bottom")
with period_col:
    period = st.segmented_control("Okres", RANGES, default=preferences.period if preferences.period in RANGES
                                  else "Maks.", key="period", required=True, on_change=remember, args=("period",),
                                  help=G["periods"] + " " + G["period_remembered"])
# Filtr, Estymacja z USA and Po inflacji side by side at the right edge, centred on one line. In a narrow window the
# two switches go below Filtr together. The last one is drawn later, once the CPI is known, into the same place.
controls = controls_col.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center",
                                  gap="medium", key="page_controls")
with controls:
    PART = portfolio_filter(settings)  # D-085, D-087: only this page is filtered
    switches = st.container(horizontal=True, vertical_alignment="center", gap="small", width="content")
with switches:
    # European ETFs moved by their US twins after Europe closes, or reality (D-113): only this page too.
    TWINS = portfolio_twins(settings)
    quoted = bool(TWINS.held) and twins_quoted(settings, TWINS)
    if quoted:
        estimate_help = (G["us_estimate"] + " Odpowiedniki: " + ", ".join(f"{t.symbol} → {t.twin}" for t in TWINS.held)
                         + "." + (f" Bez odpowiednika: {', '.join(TWINS.without)}." if TWINS.without else ""))
    else:
        estimate_help = G["us_estimate_no_twins" if not TWINS.held else "us_estimate_no_quotes_online"
                          if preferences.online else "us_estimate_no_quotes_offline"]
    if quoted:  # as left last time, also after a restart (D-115)
        ESTIMATE = st.toggle("Estymacja z USA", value=preferences.us_estimate, key="us_estimate", help=estimate_help,
                             on_change=remember, args=("us_estimate",), width="content")
    else:  # off while it cannot work, under its own key: the saved choice waits for the quotes
        ESTIMATE = st.toggle("Estymacja z USA", value=False, key="us_estimate_unavailable", disabled=True,
                             help=estimate_help, width="content")
KEY, live_at = live_key(settings, estimate=ESTIMATE)
v, _ = load_valuation(settings, part=PART, key=KEY)
total = v.total

# Inflation (D-025, D-058): the price level per day, from the saved GUS CPI; nothing without it.
LEVEL = price_level(KEY, total.index)

with switches:
    # The note on estimated months lives in the help, not on the page: a line that comes and goes with
    # the switch would move everything below it (D-060).
    real_help = G["real_view_no_cpi"] if LEVEL is None else G["real_view"] + (
        " Ostatnie miesiące, bez opublikowanego CPI, są liczone z ostatniej inflacji r/r." if LEVEL.estimated else "")
    real_view = st.toggle("Po inflacji", key="real_view", disabled=LEVEL is None, help=real_help, width="content")
if real_view and LEVEL is not None and LEVEL.broken:
    st.warning("Dane o inflacji (CPI z GUS) w bazie wyglądają na uszkodzone, więc pokazuję wartości "
               "nominalne. Pobierz je ponownie na stronie Dane rynkowe.", icon=":material/warning:")
real_view = bool(real_view and LEVEL is not None and not LEVEL.broken)

end = total.index[-1]
# "1D" (D-070): the day of the "Dzisiaj" tile, every 5 minutes; daily figures are measured from its base close.
by_us_session = preferences.today_tile == "us_session" and reports.holds_us_listed(settings.db_path)  # D-063, D-067
DAY = day_of(v, by_us_session=by_us_session, now=datetime.now(UTC)) if period == ONE_DAY else None
STATE = PageState(
    period=period, start=period_start(period, total.index[0], end, day_base=DAY.base if DAY else None), end=end,
    real=real_view, part=PART, mode=current_mode(), by_us_session=by_us_session, streaming=preferences.streaming,
)


def fetch_hours_button() -> None:
    """Offline the hourly quotes of 1T and 1M come only on request (D-031, D-097), like the 1D button."""
    busy = st.session_state.get("hourly_fetching", False)
    if st.button("Pobierz notowania godzinowe", icon="spinner" if busy else ":material/download:", disabled=busy,
                 help=G["hourly_fetch"], key="hourly_fetch"):
        st.session_state["hourly_fetching"] = True
        st.rerun(scope="fragment")
    if busy:
        try:
            update_intraday(settings, live_symbols(settings), manual=True, hourly=True)
        except Exception as exc:  # the network or Yahoo refused: say so, keep the page
            st.session_state["hourly_error"] = str(exc)
        finally:
            st.session_state["hourly_fetching"] = False
        st.rerun(scope="fragment")
    if error := st.session_state.pop("hourly_error", None):
        st.warning(f"Nie udało się pobrać notowań: {error}", icon=":material/sync_problem:")


def fetch_today_button() -> None:
    """Offline the 1D quotes come only on request (D-031): a two-run button with a spinner (ui-guidelines §6)."""
    busy = st.session_state.get("intraday_fetching", False)
    if st.button("Pobierz dzisiejsze notowania", icon="spinner" if busy else ":material/download:", disabled=busy,
                 help=G["intraday_fetch"], key="intraday_fetch"):
        st.session_state["intraday_fetching"] = True
        st.rerun(scope="fragment")
    if busy:
        try:
            update_intraday(settings, live_symbols(settings), manual=True)
        except Exception as exc:  # the network or Yahoo refused: say so, keep the page
            st.session_state["intraday_error"] = str(exc)
        finally:
            st.session_state["intraday_fetching"] = False
        st.rerun(scope="fragment")
    if error := st.session_state.pop("intraday_error", None):
        st.warning(f"Nie udało się pobrać notowań: {error}", icon=":material/sync_problem:")


def live_now():
    """What a live fragment shows: the key of the full run, or a fresh one with the newest quotes on the fragment's
    own timer runs, and when the newest quote came. A new day (midnight) reruns the whole page, so every block moves
    to it; so does a change of pace (an exchange opens or the last one closes, D-071), unless a chart dialog is
    open."""
    if st.session_state.get(FULL_RUN, True):
        return KEY, live_at
    key, fresh_at = live_key(settings, estimate=ESTIMATE)
    if key.today != KEY.today:
        st.rerun(scope="app")
    if live_every(preferences) != LIVE_EVERY and not st.session_state.get(DIALOG_OPEN):
        st.rerun(scope="app")
    return key, fresh_at


@st.fragment(run_every=LIVE_EVERY)
def headline() -> None:
    """KPI tiles and the main chart; live in online mode (D-069)."""
    key, quoted_at = live_now()
    view = headline_view(settings, STATE, key, quoted_at)
    kpi_row(view.tiles[:4])
    kpi_row(view.tiles[4:])
    # The heading follows the measure, so it is read before the control under it is drawn.
    title, caption, tooltip = view.headings[st.session_state.get("main_measure", RESULT)]
    section(title, caption, help=tooltip)
    # Both controls stay in every period and state, so the chart never moves (D-060).
    with st.container(horizontal=True, vertical_alignment="bottom", gap="medium", key="main_chart_controls"):
        measure = st.segmented_control("Pokaż", [RESULT, VALUE], default=RESULT, key="main_measure", required=True,
                                       help=G["main_measure"])
        with_index = st.toggle("S&P 500 dla porównania", key="sp500_line", disabled=not view.has_index,
                               help=G["sp500_reference"] + ("" if view.has_index else view.missing_index))
    if view.day_without_quotes:
        if preferences.online:
            st.info("Dzisiejsze notowania pobierają się w tle; wykres pojawi się za chwilę.",
                    icon=":material/schedule:")
        else:
            st.info("Brak notowań z tego dnia. W trybie offline aplikacja sama ich nie pobiera; możesz pobrać je "
                    "jednorazowo przyciskiem.", icon=":material/cloud_off:")
            fetch_today_button()
        return
    show(view.chart(measure, bool(with_index and view.has_index)), key="main", live=True)
    if view.hours_missing:
        # Under the chart, so the controls above it never move (D-060).
        if preferences.online:
            st.caption("Notowania godzinowe pobierają się w tle; do tego czasu wykresy mają punkty dzienne.")
        else:
            st.caption("Wykresy mają punkty dzienne: brak notowań godzinowych z tego okresu. W trybie offline "
                       "aplikacja sama ich nie pobiera; możesz pobrać je jednorazowo przyciskiem.")
            fetch_hours_button()


headline()

# ------------------------------------------------------------------------------------ allocation today
# What the money is in today (D-092), whatever the period, split by the control right above it: a thin bar over each
# part's share and amount, which reads well across the whole width (D-096). The composition over time is on Zwroty.
section("Alokacja dziś", "Udział każdej części w dzisiejszej wartości portfela.",
        help=G["allocation"] + " " + G["asset_class"])
breakdown = st.segmented_control(
    "Podział", list(BREAKDOWNS), default="Klasa aktywów", key="breakdown", required=True, help=G["breakdown"]
)
parts = composition(scaled(v, LEVEL.factor if real_view else None)[0], BREAKDOWNS[breakdown], current_mode(),
                    only_today=True)
allocation(parts.today, parts.colors)

# ------------------------------------------------------------------------------- current holdings
section("Bieżące pozycje", "Wartość po ostatniej cenie i kursie waluty (w trybie online na żywo); koszt po kursie NBP "
        "z dnia zakupu" + (", przeliczony na dzisiejsze złote." if real_view else ".")
        + (" Kursy ETF-ów z odpowiednikiem w USA są szacowane." if ESTIMATE else ""), help=G["position"])


@st.fragment(run_every=LIVE_EVERY)
def positions() -> None:
    """The holdings table; live in online mode (D-069)."""
    holdings = positions_view(settings, STATE, live_now()[0])
    table(
        holdings[["symbol", "account", "name", "asset_class", "qty", "price", "currency", "value", "share", "cost",
                  "pnl", "pnl_pct", "today", "trend"]],
        numbers={"qty": 4, "price": 2, "value": 2, "cost": 2, "pnl": 2},
        percents=["share", "pnl_pct", "today"],
        signed=["pnl", "pnl_pct", "today"],
        trends=["trend"],
        search="positions",
        height="content",  # every position at once, no scrolling inside the table (D-082)
        missing_labels={"cost": "nieznany"},
        labels={
            "account": "Rachunek", "symbol": "Ticker", "name": "Instrument", "asset_class": "Klasa", "qty": "Ilość",
            "price": "Kurs",
            "currency": "Waluta", "value": "Wartość (zł)", "share": "Udział", "cost": "Koszt (zł)",
            "pnl": "Wynik (zł)", "pnl_pct": "Wynik %", "today": "Dzisiaj %", "trend": "90 dni",
        },
        helps={"symbol": G["ticker"], "asset_class": G["asset_class"], "price": G["last_price"], "cost": G["cost"],
               "pnl": G["pnl"], "pnl_pct": G["pnl_pct_local"], "today": G["position_today"], "share": G["share"],
               "trend": G["trend_90"]},
    )


positions()

if v.warnings:
    with st.expander(f":material/warning: Uwagi do wyceny ({len(v.warnings)})"):
        for warning in v.warnings:
            st.markdown(f"- {warning}")
