"""Portfolio: value of everything in PLN, day by day.

In online mode the headline (KPI tiles and the value chart) and the positions table are live fragments: they
redraw with the newest quotes (`Preferences.redraw_seconds`), without rerunning the rest of the page (D-069).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import streamlit as st
from ui.charts import area_total, current_mode, intraday_chart, result_chart, show
from ui.components import DIALOG_OPEN, Kpi, allocation, kpi_row, page_header, section, table
from ui.data import (
    BREAKDOWNS,
    DAILY_POINTS_DAYS,
    FULL_RUN,
    HOURLY_RANGES,
    HOURLY_TREND,
    ONE_DAY,
    RANGES,
    composition,
    live_every,
    load_benchmark,
    load_index_day,
    load_intraday,
    load_span,
    load_valuation,
    one_day,
    period_start,
    portfolio_filter,
    require_valued_data,
)
from ui.fmt import fmt_date, fmt_money, fmt_money_compact, fmt_pct
from ui.glossary import G
from ui.theme import ASSET_CLASS_LABELS

from finance_analytics import reports
from finance_analytics.config import get_settings
from finance_analytics.market.intraday import coverage, update_intraday
from finance_analytics.market.live import live_symbols
from finance_analytics.portfolio import inflation
from finance_analytics.portfolio.attribution import daily_sources, fx_pnl
from finance_analytics.portfolio.benchmark import compare, compare_day
from finance_analytics.portfolio.intraday import Intraday, moment_days, moment_flows, moment_index, pinned
from finance_analytics.portfolio.returns import (
    period_return,
    period_xirr,
    position_local_results,
    position_result_trends,
    twr_index,
    underwater,
    xirr_curve,
)
from finance_analytics.portfolio.slicing import without_accounts
from finance_analytics.portfolio.today import day_breakdown, position_day_returns, today_result
from finance_analytics.portfolio.valuation import market_days
from finance_analytics.preferences import Preferences, PreferencesError, load_preferences, save_preferences

# What the main chart shows (D-092): the result in the period, or the value with deposits.
RESULT, VALUE = "Wynik", "Wartość"
INDEX_NAME = "S&P 500 za te same wpłaty"

page_header("Portfel", "Jak radzi sobie Twój portfel na tle S&P 500 i z czego się składa.")
settings = get_settings()
require_valued_data(settings, "wartość portfela w czasie, podział na rachunki i klasy aktywów oraz bieżące pozycje")
try:
    preferences = load_preferences(settings)
except PreferencesError:  # the sidebar reports a broken settings file
    preferences = Preferences()
# Fast while an exchange is in session, slow while markets are quiet (D-071).
LIVE_EVERY = live_every(preferences)
STREAMING = preferences.streaming  # the stream says "na żywo" without the time of the last price (D-069)
# ------------------------------------- period, portfolio filter and inflation switch (scope the whole page)
def remember_period() -> None:
    """Portfel opens on the last period chosen (D-093): saved with the other preferences. Not over a broken settings
    file (the sidebar reports it, and saving would overwrite what the user wrote), and a failed write only loses the
    memory, not the choice."""
    try:
        saved = load_preferences(settings)
        if saved.period != st.session_state.get("period"):
            save_preferences(settings, saved.model_copy(update={"period": st.session_state.get("period")}))
    except (PreferencesError, OSError):
        pass


period_col, controls_col = st.columns([3, 2], vertical_alignment="bottom")
with period_col:
    period = st.segmented_control("Okres", RANGES, default=preferences.period if preferences.period in RANGES
                                  else "Maks.", key="period", required=True, on_change=remember_period,
                                  help=G["periods"] + " " + G["period_remembered"])
# Filtr and Po inflacji side by side at the right edge, centred on one line; the switch is drawn below, once the CPI
# is known, into the same row.
controls = controls_col.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center",
                                  gap="medium", key="page_controls")
with controls:
    PART = portfolio_filter(settings)  # D-085, D-087: only this page is filtered
v, live_at = load_valuation(settings, part=PART)
total = v.total

# Inflation (D-025, D-058): the price level per day, from the saved GUS CPI; nothing without it.
cpi = reports.cpi_monthly(settings.db_path)
daily_cpi = inflation.daily_from_cpi(cpi, total.index)[1] if not cpi.empty else None

with controls:
    # The note on estimated months lives in the help, not on the page: a line that comes and goes with
    # the switch would move everything below it (D-060).
    real_help = G["real_view_no_cpi"] if daily_cpi is None else G["real_view"] + (
        " Ostatnie miesiące, bez opublikowanego CPI, są liczone z ostatniej inflacji r/r."
        if daily_cpi["estimated"].iloc[-1] else "")
    real_view = st.toggle("Po inflacji", key="real_view", disabled=daily_cpi is None, help=real_help,
                          width="content")
real_view = bool(real_view and daily_cpi is not None)

end = total.index[-1]
# Every amount in the złoty of the last day: value, flows and costs times level(end) / level(day). With "Po
# inflacji" the formulas below stay the same; only their inputs change (D-058). The real XIRR uses it either way.
cpi_factor = None
if daily_cpi is not None:
    level = daily_cpi["level"].reindex(total.index)
    level = level.where(level > 0).ffill().bfill()
    cpi_factor = level.iloc[-1] / level
    # Polish prices did not rise more than five-fold, nor fall by four fifths, within one portfolio's life: a
    # factor outside that range means broken CPI data, and using it would turn every figure into nonsense.
    if cpi_factor.isna().any() or not cpi_factor.between(0.2, 5).all():
        cpi_factor = None
        if real_view:
            st.warning("Dane o inflacji (CPI z GUS) w bazie wyglądają na uszkodzone, więc pokazuję wartości "
                       "nominalne. Pobierz je ponownie na stronie Dane rynkowe.", icon=":material/warning:")
            real_view = False
factor = cpi_factor if real_view else None
UNIT = "w dzisiejszych złotych" if real_view else "w PLN"
# "1D" (D-070): the day of the "Dzisiaj" tile, every 5 minutes; daily figures are measured from its base close.
DAY = one_day(settings, v) if period == ONE_DAY else None
start = period_start(period, total.index[0], end, day_base=DAY.base if DAY else None)
INTRADAY_TREND = "15min"  # sparkline points within one day
HOURLY = period in HOURLY_RANGES  # 1T and 1M: the curves every hour (D-097)
MOVES = ["value_pln", "fx_pln", "px_pln", "rate_pln", "fx_move", "px_move"]  # what "Po inflacji" scales
# What the value chart shows: a new period or unit resets its zoom; live redraws keep it (D-072).
CHART_VIEW = f"{period}|{real_view}"
# Bank accounts (D-102): their balances are in the value, but they are not money put into investments, so the
# deposits, "Zysk do wpłat" and the S&P 500 comparison leave them out.
_banks = reports.bank_accounts(settings.db_path)
BANK_IDS, BANK_ALIASES = frozenset(_banks["id"]), frozenset(_banks["alias"])


def investments(intra: Intraday | None) -> Intraday | None:
    """The 1D or hourly rows without the bank accounts (D-102)."""
    if not BANK_ALIASES or intra is None:
        return intra
    return Intraday(intra.rows[~intra.rows["account"].isin(BANK_ALIASES)], intra.missing)


def day_values(v, window):
    """The 1D rows of a valuation, in today's złoty with "Po inflacji" (the factor of that day)."""
    intra = load_intraday(settings, v, window)
    if factor is not None and len(intra.rows):
        scale = float(factor.get(window.day, 1.0))
        intra.rows[MOVES] *= scale
    return intra


def hour_values(v):
    """The 1T or 1M rows of a valuation every hour (D-097), in today's złoty with "Po inflacji" (each moment by the
    factor of its day). None until the saved quotes reach back to the period start."""
    quotes, intra = load_span(settings, v, start)
    if not quotes.ready or len(intra.rows) == 0:
        return quotes, None
    if factor is not None:
        days = moment_days(pd.DatetimeIndex(intra.rows["ts"]))
        intra.rows[MOVES] = intra.rows[MOVES].mul(factor.reindex(days).fillna(1.0).to_numpy(), axis=0)
    return quotes, intra


def weekdays(series: pd.Series) -> pd.Series:
    """Without Saturday and Sunday, like the hourly charts' axes (D-097)."""
    return series[series.index.day_of_week < 5]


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


def scaled(v):
    """(daily, total, flows, lots) of a valuation, in today's złoty with "Po inflacji" (D-058)."""
    daily, total, lots = v.daily, v.total, v.lots
    flows = v.flows.set_index("date")["amount_pln"].sort_index()
    if factor is not None:
        total = total * factor.reindex(total.index).fillna(1.0)
        flows = flows * factor.reindex(flows.index).fillna(1.0).to_numpy()
        daily = daily.assign(value_pln=daily["value_pln"] * daily["date"].map(factor).fillna(1.0))
        lots = lots.assign(cost_pln=lots["cost_pln"] * lots["open_date"].map(lambda d: factor.asof(d)).fillna(1.0))
    return daily, total, flows, lots


def live_valuation():
    """The valuation for a live fragment: the full run's one, or a fresh one with the newest quotes on the
    fragment's own timer runs. A new day (midnight) reruns the whole page, so every block moves to it; so does a
    change of pace (an exchange opens or the last one closes, D-071), unless a chart dialog is open."""
    if st.session_state.get(FULL_RUN, True):
        return v, live_at
    fresh, fresh_at = load_valuation(settings, live_run=True, part=PART)
    if fresh.total.index[-1] != end:
        st.rerun(scope="app")
    if live_every(preferences) != LIVE_EVERY and not st.session_state.get(DIALOG_OPEN):
        st.rerun(scope="app")
    return fresh, fresh_at


# Today (D-063, D-067): the result of the last day, counted from midnight (the default) or by US sessions (with US
# instruments held).
by_us_session = preferences.today_tile == "us_session" and reports.holds_us_listed(settings.db_path)


def _short(amount: float) -> str:
    """'+26k' / '+1,2k' / '−523': short enough for two currencies in one tile delta."""
    if abs(amount) >= 10_000:
        text = f"{amount / 1000:+.0f}k"
    elif abs(amount) >= 1000:
        text = f"{amount / 1000:+.1f}k".replace(".", ",")
    else:
        text = f"{amount:+.0f}"
    return text.replace("-", "−")


@st.cache_data(show_spinner=False, max_entries=8)
def xirr_history(values: pd.Series, flows: pd.Series, first: pd.Timestamp, freq: str, since: pd.Timestamp) -> pd.Series:
    """The rate from the first day (D-095) up to the day before the last: it does not move with live quotes, so live
    redraws reuse it and add only the last day."""
    return xirr_curve(values, flows, first, freq, since=since)


@st.fragment(run_every=LIVE_EVERY)
def headline() -> None:
    """KPI tiles and the main chart; live in online mode (D-069)."""
    v, live_at = live_valuation()
    _, wealth, _, _ = scaled(v)
    # The investments (D-102, D-103): the portfolio without the bank accounts. Every tile but "Wartość portfela", and
    # the result chart, are about them; the value tile and chart keep the bank cash. With nothing but bank accounts
    # the whole stands in.
    vi = without_accounts(v, BANK_IDS)
    only_banks = vi.daily.empty
    if only_banks:
        vi = v

    def invested(intra: Intraday | None) -> Intraday | None:
        return intra if only_banks else investments(intra)

    _, total, flows, _ = scaled(vi)
    total = total.reindex(wealth.index, fill_value=0.0)
    window = total[total.index >= start]
    wealth_window = wealth[wealth.index >= start]
    mode = current_mode()
    day = one_day(settings, v) if DAY is not None else None  # its end moves with the clock
    whole_day = day_values(v, day) if day is not None else None
    intra = invested(whole_day)
    curve_all = whole_day.total if whole_day is not None else None
    curve = intra.total.reindex(curve_all.index, fill_value=0.0) if intra is not None else None
    # 1T and 1M (D-097): every hour, the market value pinned to the period's base close; None until the quotes
    # reach back to the start (the daily points meanwhile).
    hour_quotes, whole_hours = hour_values(v) if HOURLY else (None, None)
    hours = invested(whole_hours)
    hcurve_all = pinned(whole_hours.total, float(wealth_window.iloc[0])) if whole_hours is not None else None
    market = hours.total.reindex(whole_hours.total.index, fill_value=0.0) if hours is not None else None
    hcurve = pinned(market, float(window.iloc[0])) if hours is not None else None
    # ------------------------------------------------------------------------------------------- KPIs
    value_now = total.iloc[-1]
    in_window = flows[(flows.index > start) & (flows.index <= end)].sum()
    result = value_now - window.iloc[0] - in_window
    index = twr_index(total, flows)
    twr_period = period_return(index, start, end)
    contributed = flows.sum()

    # Every tile gets a sparkline over the selected period, so the tiles line up and read alike.
    cumulative_flows = flows.groupby(level=0).sum().reindex(total.index, fill_value=0.0).cumsum()
    span = (end - start).days
    step = "D" if span <= DAILY_POINTS_DAYS else "W-FRI" if span <= 180 else "ME"

    def trend(series: pd.Series, decimals: int = 0) -> list[float]:
        if series.index.tz is not None and HOURLY:  # every hour (1T, 1M): a few points a day, no weekends
            return weekdays(series.resample(HOURLY_TREND[period]).last().dropna()).round(decimals).tolist()
        if series.index.tz is not None:  # within one day (1D)
            return series.resample(INTRADAY_TREND).last().dropna().round(decimals).tolist()
        return series[series.index >= start].resample(step).last().dropna().round(decimals).tolist()

    daily_result = total - window.iloc[0] - (cumulative_flows - cumulative_flows.asof(start))
    period_result = daily_result
    # How far below the money put in the investments have been (D-049, D-102): (value - deposits) / deposits.
    uw = underwater(total, cumulative_flows, start)
    in_window_ratio = daily_ratio = uw.series[uw.series.index >= start].dropna()
    lowest = (f"min. {fmt_pct(uw.worst)} ({uw.day:%m.%Y})" if uw.worst is not None and uw.worst < 0
              else "nigdy poniżej wpłat" if uw.worst is not None else None)
    ratio_help = (G["profit_ratio"]
                  + (f" Najniżej {fmt_date(uw.day)}: {fmt_pct(uw.worst)}, czyli "
                     f"{fmt_money(uw.profit, decimals=0, signed=True)} względem wpłat." if uw.day is not None else "")
                  + (" Wpłaty i wartości w dzisiejszych złotych." if real_view else ""))
    # Currency gain or loss (D-059): what foreign holdings earned or lost on the NBP rate alone, day by day.
    fx_daily = fx_pnl(vi)
    if factor is not None:
        fx_daily = fx_daily.mul(factor.reindex(fx_daily.index).fillna(1.0), axis=0)
    fx_window = fx_daily[(fx_daily.index > start) & (fx_daily.index <= end)]
    fx_by_currency = fx_window.sum().sort_values(key=abs, ascending=False)
    fx_total = float(fx_by_currency.sum())
    fx_cumulative = fx_window.sum(axis=1).cumsum()
    contributed_ratio = None
    if curve is not None:
        # Within one day the curves come from the 5-minute values; the tile numbers stay the daily ones, measured
        # from the same close (D-070), except the currency result: it is the market rates since the start of the
        # day, like its chart, not NBP today against NBP yesterday (fixed at noon), which could even differ in sign
        # (D-091).
        period_result = curve - window.iloc[0] - in_window
        fx_cumulative = intra.fx_part
        by_currency = (intra.rows[intra.rows["currency"] != "PLN"].groupby(["ts", "currency"])["fx_pln"].sum()
                       .unstack(fill_value=0.0))
        fx_by_currency = ((by_currency.iloc[-1] - by_currency.iloc[0]) if len(by_currency)
                          else pd.Series(dtype=float)).sort_values(key=abs, ascending=False)
        fx_total = float(fx_by_currency.sum())
        deposits = cumulative_flows.iloc[-1]
        contributed_ratio = (curve - deposits) / deposits if deposits > 0 else None
        in_window_ratio = contributed_ratio if contributed_ratio is not None else in_window_ratio
    deposits_hours = None
    if hcurve is not None:
        # Every hour (D-097): the curves from the hourly values; the deposits of a day enter at its first hour. The
        # tile numbers stay the daily ones: the value curve ends at today's valuation, and the currency curve (rates
        # at market, every hour) is pinned like it, from zero to the tile's amount at NBP rates, so it is measured
        # from the same base as "Wynik w okresie".
        paid = moment_flows(hcurve.index, flows).cumsum()
        period_result = hcurve - window.iloc[0] - paid
        fx_cumulative = pinned(hours.fx_part, 0.0, fx_total)
        deposits_hours = float(cumulative_flows.asof(start)) + paid
        in_window_ratio = ((hcurve - deposits_hours) / deposits_hours).where(deposits_hours > 0).dropna()

    # The tile shows the two currencies that mattered most as coloured badges; the help lists all of them.
    fx_badges = [(f"{currency} {_short(amount)}", float(amount)) for currency, amount in fx_by_currency.head(2).items()]
    fx_help = G["fx_result" if curve is None else "fx_result_day"] + "".join(
        f" {currency}: {fmt_money(amount, decimals=0, signed=True)}." for currency, amount in fx_by_currency.items())
    # Today (D-063, D-067): the result of the last day, counted from midnight (the default) or by US sessions (with US
    # instruments held). When that day is not today the tooltip names it (no badge: the user found it noisy, D-067).
    tile = today_result(total, flows, market_days(v), by_us_session=by_us_session, now=datetime.now(UTC))
    session, today, session_returns = tile.day, tile.change, tile.per_day
    today_badges = [(fmt_money(today[0], decimals=0, signed=True), today[0])] if today else []
    # Where today's result came from (D-088): positions without the currency move, bonds, currencies and the rest;
    # first the result without currencies, the number the user cares about most.
    sources = nominal_sources = daily_sources(vi)
    if factor is not None:
        sources = sources.mul(factor.reindex(sources.index).fillna(1.0), axis=0)
    parts = day_breakdown(sources, tile)
    breakdown = ""
    if parts is not None:
        base_value = float(total.asof(tile.base))
        fx_return = parts["fx"] / base_value if base_value > 0 else 0.0
        without_fx = (1 + today[1]) / (1 + fx_return) - 1 if fx_return > -1 else None
        lines = [("Akcje, ETF i metale", parts["market"], (v.daily["kind"] == "position").any()),
                 ("Obligacje", parts["bonds"], (v.daily["kind"] == "bond").any()),
                 ("Waluty", parts["fx"], True),
                 ("Inne (dywidendy, odsetki, opłaty)", parts["other"], abs(parts["other"]) >= 0.5)]
        breakdown = (f"**Bez walut: {fmt_money(today[0] - parts['fx'], decimals=0, signed=True)}"
                     + (f" ({fmt_pct(without_fx, 2)})" if without_fx is not None else "") + "**\n\n"
                     + "".join(f"- {label}: {fmt_money(amount, decimals=0, signed=True)}\n"
                               for label, amount, shown in lines if shown)
                     + "\n")
    today_help = (breakdown + G["today"] + (G["today_us_session"] if by_us_session else G["today_calendar_day"])
                  + (f" Teraz widać sesję z {fmt_date(session)}." if session < end else "")
                  + (" Ceny na żywo ze strumienia." if live_at and STREAMING
                     else f" Ceny na żywo z {live_at.astimezone():%H:%M}." if live_at
                     else " Ceny z ostatnich pobranych notowań.")
                  + (" Kwota w dzisiejszych złotych." if real_view else ""))
    today_note = ("Wynik każdej sesji giełdy w USA w procentach (TWR), razem z ruchami walut i innych giełd od "
                  "poprzedniej sesji, bez wpłat i wypłat. Na kafelku: ostatni miesiąc." if by_us_session else
                  "Wynik każdej sesji w procentach (TWR dnia), bez wpłat i wypłat. Dni bez notowań (weekendy, święta) "
                  "są pominięte. Na kafelku: ostatni miesiąc.")
    # The enlarged charts' "1D" (D-076): today every 5 minutes after the daily history, the same curves as the 1D
    # period. Computed only while a chart is open (`Kpi.series_today`), so live redraws do not pay for it.
    today_parts: dict = {}

    def today_curves():
        if "intra" not in today_parts:
            d = one_day(settings, v)
            today_parts["intra"] = day_values(v, d) if coverage(settings.db_path, d.start, d.end) is not None else None
        intra_today = today_parts["intra"]
        return intra_today if intra_today is not None and len(intra_today.rows) else None

    def from_today(make, hourly: pd.Series | None = None):
        if curve is not None:  # the 1D period: the series are within the day already
            return None
        if hcurve is not None:  # 1T and 1M: the period every hour after the daily history (D-097)
            return lambda: hourly

        def build():
            curves = today_curves()
            return make(curves) if curves is not None else None
        return build

    # "Czy pobiłeś giełdę?" (D-080, D-090): the portfolio against the same money put into the S&P 500 on the same
    # days, with the portfolio's own currency mix, so exchange rates count the same on both sides. Computed in
    # nominal złoty (the index is nominal); with "Po inflacji" the gap is then put in today's złoty. Only the
    # investments go into the index (D-102): salaries and spending do not buy or sell it. On the value chart the
    # shadow holds the same bank balances as the portfolio.
    nominal_total = vi.total.reindex(v.total.index, fill_value=0.0)
    nominal_flows = vi.flows.set_index("date")["amount_pln"].sort_index()
    bank_nominal = v.total - nominal_total
    index_usd = load_benchmark(settings, v.total.index, in_pln=False)
    vs = vs_day = vs_hours = None
    if not only_banks:
        vs = compare(nominal_total, nominal_flows, index_usd, start, fx_daily=nominal_sources["fx"])
    # 1D (D-091): the same shadow every 5 minutes, from the S&P 500's own moves since the start of the day and the
    # portfolio's currency moves at market rates, so the tile and both charts follow the day as it goes.
    if curve is not None and not only_banks:
        vs_day = compare_day(curve, load_index_day(settings, day), intra.fx_part)
    if hcurve is not None and not only_banks:
        # 1T and 1M (D-097): the same shadow every hour, from the S&P 500's hourly bars and the portfolio's currency
        # moves at market rates; deposits buy it at the first hour of their day.
        level = hour_quotes.index.dropna()
        level = level[level > 0]
        if len(level):
            level = level.reindex(level.index.union(hcurve.index.tz_convert("UTC"))).ffill()
            level = pd.Series(level.reindex(hcurve.index.tz_convert("UTC")).to_numpy(), index=hcurve.index)
            # Like 1D's: the market values from the market value at the start, so the gap leaves out the start's
            # NBP-vs-market difference; the shadow is then drawn with the same pin as the portfolio.
            fx_steps = hours.rows.groupby("ts")["fx_move"].sum().reindex(hcurve.index).fillna(0.0)
            vs_hours = compare(market, moment_flows(market.index, flows), level, market.index[0], fx_daily=fx_steps)
    if vs_hours is not None and len(vs_hours.gap) > 1:
        gap = vs_hours.gap
        gap_now = float(gap.iloc[-1])
        daily_gap = None
        if vs is not None and len(vs.gap) > 1:
            daily_gap = vs.gap * factor.reindex(vs.gap.index).fillna(1.0) if factor is not None else vs.gap
        market_tile = Kpi(
            "Czy pobiłeś giełdę?", "Tak" if vs_hours.beaten else "Nie",
            delta=("+" if gap_now > 0 else "") + fmt_money_compact(gap_now),
            help=G["beat_market"]
            + f" Różnica: {fmt_money(gap_now, decimals=0, signed=True)}"
            + (" w dzisiejszych złotych" if real_view else "")
            + f". W tym okresie Twój portfel bez wpływu walut zarobił {fmt_pct(vs_hours.own_return, 2)}, a S&P 500 "
              f"{fmt_pct(vs_hours.index_return, 2)} w dolarach. " + G["beat_market_hours"],
            trend=trend(gap), trend_water=True,
            series=daily_gap if daily_gap is not None else gap, series_start=start,
            series_today=(lambda: gap) if daily_gap is not None else None,
            series_note="Twój portfel minus portfel-cień, który za te same wpłaty na inwestycje, w te same dni, "
                        "kupował indeks "
                        "S&P 500 w tych samych walutach co Ty; w wybranym okresie co godzinę. Powyżej zera wygrywasz "
                        "z indeksem, poniżej przegrywasz.")
    elif vs_day is not None:
        gap = vs_day.gap(curve)
        gap_now = float(gap.iloc[-1])
        first = float(curve.iloc[0])
        own = (float(curve.iloc[-1]) / first) / (1 + float(intra.fx_part.iloc[-1]) / first) - 1
        market_tile = Kpi(
            "Czy pobiłeś giełdę?", "Tak" if gap_now > 0.005 else "Nie",
            delta=("+" if gap_now > 0 else "") + fmt_money_compact(gap_now),
            help=G["beat_market"]
            + f" Różnica: {fmt_money(gap_now, decimals=0, signed=True)}"
            + (" w dzisiejszych złotych" if real_view else "")
            + f". Dziś Twój portfel bez wpływu walut zarobił {fmt_pct(own, 2)}, a S&P 500 "
              f"{fmt_pct(vs_day.index_return, 2)} w dolarach. " + G["beat_market_day"],
            trend=trend(gap), trend_water=True, series=gap,
            series_note="Twój dzisiejszy wynik minus wynik portfela-cienia w S&P 500 w tych samych walutach co Ty, co "
                        "5 minut. Powyżej zera wygrywasz z indeksem, poniżej przegrywasz.")
    elif vs is not None and len(vs.gap) > 1:
        gap = vs.gap * factor.reindex(vs.gap.index).fillna(1.0) if factor is not None else vs.gap
        gap_now = float(gap.iloc[-1])
        market_tile = Kpi(
            "Czy pobiłeś giełdę?", "Tak" if vs.beaten else "Nie",
            delta=("+" if gap_now > 0 else "") + fmt_money_compact(gap_now),
            help=G["beat_market"]
            + f" Różnica: {fmt_money(gap_now, decimals=0, signed=True)}"
            + (" w dzisiejszych złotych" if real_view else "")
            + f". W tym okresie Twój portfel bez wpływu walut zarobił {fmt_pct(vs.own_return)}, a S&P 500 "
              f"{fmt_pct(vs.index_return)} w dolarach."
            + (f" Stan na zamknięcie indeksu z {fmt_date(gap.index[-1])}." if gap.index[-1] < end else ""),
            trend=gap.resample(step).last().dropna().round(0).tolist(), trend_water=True,
            series=gap, series_start=start,
            series_note="Twój portfel minus portfel-cień, który za te same wpłaty na inwestycje, w te same dni, "
                        "kupował indeks "
                        "S&P 500 (z dywidendami) w tych samych walutach co Ty, więc kursy działają na obu tak samo. "
                        "Powyżej zera wygrywasz z indeksem, poniżej przegrywasz.")
    elif only_banks:  # nothing but bank accounts: nothing to put into the index
        market_tile = Kpi("Czy pobiłeś giełdę?", "–", delta="brak inwestycji", delta_color="off",
                          help=G["beat_market_no_investments"])
    else:
        # Quotes up to the period start but no close after it (1D before the US close): wait, do not ask to download.
        waiting = index_usd[index_usd.index <= start].notna().any()
        market_tile = Kpi("Czy pobiłeś giełdę?", "–",
                          delta="czeka na zamknięcie" if waiting else "brak notowań S&P 500", delta_color="off",
                          help=G["beat_market_waiting" if waiting else "beat_market_missing"])
    # "Rocznie od początku" (D-095): the money-weighted annual rate from the first day to today, the same in
    # every period, so a short period is never put on a yearly basis (the period's own rate is on Zwroty). With
    # "Po inflacji" the amounts are in today's złoty, so it is the real rate; the delta gives the other. Of the
    # investments (D-103): before their first deposit they are worth nothing, which XIRR leaves out.
    first = total.index[0]
    rate = period_xirr(total, flows, first, end)
    xirr_tile = Kpi("Rocznie od początku", "–", delta="brak wyniku", delta_color="off",
                    help=G["xirr_inception"] + " " + G["xirr_inception_none"])
    if rate is not None:
        other_text = None
        if real_view:
            other = period_xirr(nominal_total, nominal_flows, first, end)
            other_text = f"nominalnie {fmt_pct(other)}" if other is not None else None
        elif cpi_factor is not None:
            other = period_xirr(total * cpi_factor.reindex(total.index).fillna(1.0),
                                flows * cpi_factor.reindex(flows.index).fillna(1.0).to_numpy(), first, end)
            other_text = f"realnie {fmt_pct(other)}" if other is not None else None
        # The sparkline: the same rate at the end of every step of the period; within one day the last month, day
        # by day, as it hardly moves in a day.
        since, freq = (end - pd.Timedelta(days=30), "D") if curve is not None else (start, step)
        history = xirr_history(total.iloc[:-1], flows[flows.index < end], first, freq, since)
        rates = pd.concat([history[history.index < end], pd.Series([rate], index=[end])])
        xirr_tile = Kpi(
            "Rocznie od początku", fmt_pct(rate), delta=other_text, delta_color="off", help=G["xirr_inception"],
            trend=rates.round(4).tolist(), trend_kind="pct", trend_water=True, series=rates, series_start=since,
            series_note="Roczny zwrot (XIRR) od pierwszej wpłaty do końca każdego "
                        + {"D": "dnia", "W-FRI": "tygodnia"}.get(freq, "miesiąca")
                        + ". Nie zależy od wybranego okresu: zmienia się tylko z wynikiem i wpłatami.")
    deposits_now = float(cumulative_flows.iloc[-1])
    moments = curve is not None or hcurve is not None  # the curves are moments, not days
    fx_before_today = float(fx_cumulative.iloc[-2]) if not moments and len(fx_cumulative) > 1 else 0.0
    every = ("co 5 minut." if curve is not None else "dzień po dniu, w wybranym okresie co godzinę."
             if hcurve is not None else "dzień po dniu.")
    # The daily check (D-092): value, today, the period's result and the S&P 500; then currencies, the money put in,
    # profit vs deposits and the annual rate from the first day (D-095). Two rows of four, so every label stays
    # readable; "Dzisiaj (model USA)" (D-094) will go after "Dzisiaj".
    tiles = [
        Kpi("Wartość portfela", fmt_money_compact(wealth.iloc[-1]),
            delta=fmt_money_compact(wealth.iloc[-1] - wealth_window.iloc[0]).replace("−", "-"),
            help="Wartość wszystkich rachunków, razem z gotówką w bankach. Pod spodem przyrost wartości w wybranym "
                 "okresie, razem z wpłatami i zmianami sald w bankach (procent byłby mylący przy małej wartości "
                 "początkowej). Pozostałe kafelki liczą tylko inwestycje, bez kont bankowych.",
            trend=trend(curve_all if curve_all is not None else hcurve_all if hcurve_all is not None else wealth),
            series=curve_all if curve_all is not None else wealth, series_start=start,
            series_today=from_today(lambda c: c.total, hcurve_all),
            series_note=f"Wartość wszystkich rachunków, razem z kontami bankowymi, {UNIT}, {every}"),
        Kpi("Dzisiaj", fmt_pct(today[1], 2) if today else "–",
            delta=None if today else "brak poprzedniej sesji", delta_color="off", badges=today_badges,
            help=today_help,
            trend=session_returns[session_returns.index > end - pd.Timedelta(days=30)].round(5).tolist(),
            trend_kind="pct", trend_water=True, series=session_returns, series_start=start, series_note=today_note),
        Kpi("Wynik w okresie", fmt_money(result, decimals=0, signed=True),
            delta=f"{fmt_pct(twr_period)} TWR" + (" realnie" if real_view else ""),
            help=G["result_period"],
            trend=trend(period_result), trend_water=True,
            series=period_result if curve is not None else daily_result[daily_result.index >= start],
            series_today=from_today(lambda c: invested(c).total - window.iloc[0] - in_window, period_result),
            series_note="Zysk lub strata inwestycji od początku wybranego okresu, bez wpłat i wypłat i bez kont "
                        "bankowych. Inny okres wybierzesz nad kafelkami."),
        market_tile,
        Kpi("Wynik na walutach", fmt_money(fx_total, decimals=0, signed=True) if len(fx_by_currency) else "–",
            delta=None if fx_badges else "brak walut obcych", delta_color="off", badges=fx_badges, help=fx_help,
            trend=trend(fx_cumulative) if moments
            else fx_cumulative.resample(step).last().dropna().round(0).tolist(), trend_water=True,
            series=fx_cumulative,
            series_today=None if hcurve is not None else from_today(lambda c: fx_before_today + invested(c).fx_part),
            series_note="Zysk (+) lub strata (−) na samych kursach walut, narastająco od początku okresu: wartość "
                        + ("w walucie razy zmiana kursu rynkowego, co 5 minut." if curve is not None
                           else "w walucie razy zmiana kursu rynkowego, co godzinę; koniec to kwota z kafelka, z "
                                "kursów NBP." if hcurve is not None
                           else "w walucie razy zmiana kursu NBP, dzień po dniu.")),
        Kpi("Wpłacony kapitał", fmt_money_compact(contributed), delta_color="off",
            delta=fmt_money_compact(in_window) + " w okresie" if in_window else None,
            help=G["contributed"] + (" Każda wpłata przeliczona na dzisiejsze złote." if real_view else ""),
            trend=trend(pd.Series(contributed, index=curve.index) if curve is not None
                        else deposits_hours if deposits_hours is not None else cumulative_flows),
            series=cumulative_flows, series_start=start,
            series_note="Suma wpłat minus wypłaty na inwestycje (XTB, obligacje), narastająco. Salda kont bankowych "
                        "się nie liczą.",
            series_today=from_today(lambda c: pd.Series(deposits_now, index=c.total.index), deposits_hours)),
        Kpi("Zysk do wpłat", fmt_pct(uw.current) if uw.current is not None else "–",
            delta=lowest, delta_color="off", help=ratio_help,
            trend=trend(in_window_ratio, 4) if moments
            else in_window_ratio.resample(step).last().dropna().round(4).tolist(),
            trend_kind="pct", trend_water=True, series=in_window_ratio if curve is not None else daily_ratio,
            series_today=(from_today(lambda c: (invested(c).total - deposits_now) / deposits_now, in_window_ratio)
                          if deposits_now > 0 else None),
            series_note="(Wartość inwestycji − wpłaty) / wpłaty, dzień po dniu, bez kont bankowych. Poniżej zera "
                        "inwestycje były warte mniej niż wpłacone na nie pieniądze."),
        xirr_tile,
    ]
    kpi_row(tiles[:4])
    kpi_row(tiles[4:])

    # ------------------------------------------------------------------------------------- main chart
    # One chart (D-092): the result in the period by default, or the value with deposits; the S&P 500 shadow on
    # request. The heading follows the measure, so it is read before the control under it is drawn.
    measure = st.session_state.get("main_measure", RESULT)
    unit = UNIT[0].upper() + UNIT[1:]
    live_note = (" Dzisiejsza wartość na żywo." if live_at and STREAMING
                 else f" Dzisiejsza wartość na żywo: ceny z {live_at.astimezone():%H:%M}." if live_at else "")
    if day is None:
        span = f"od {window.index[0]:%d.%m.%Y} do {end:%d.%m.%Y}" + (" co godzinę" if hcurve is not None else "")
        hourly_help = " " + G["hourly"] if hcurve is not None else ""
        if measure == VALUE:
            section("Wartość portfela", f"{unit}, {span}, razem z wpłatami i kontami bankowymi.{live_note}",
                    help=G["portfolio_value"] + hourly_help)
        else:
            section("Wynik w okresie", f"{unit}: zysk lub strata inwestycji {span}, bez wpłat i wypłat.{live_note}",
                    help=G["result_period"] + hourly_help)
    else:
        flat = f" Bez notowań w ciągu dnia (linia płaska): {', '.join(intra.missing)}." if intra.missing else ""
        span = f"{fmt_date(day.day)} co 5 minut, względem zamknięcia {fmt_date(day.base)}"
        if measure == VALUE:
            section("Wartość portfela", f"{unit}, razem z kontami bankowymi, {span}.{live_note}{flat}",
                    help=G["intraday"])
        else:
            section("Wynik w okresie", f"{unit}: zysk lub strata inwestycji {span}.{live_note}{flat}",
                    help=G["result_period"] + " " + G["intraday"])
    # The S&P 500 as a reference: the shadow portfolio of the market tile (D-085, D-090); in 1D its 5-minute version
    # (D-091). The hover adds each line's return since the period start (D-092): TWR on daily data; within a day the
    # result over the base close. "Wynik" is the investments' (D-103); on "Wartość" the shadow holds the same bank
    # balances as the portfolio, so both lines are the whole wealth and their gap is still the tile's (D-102).
    base = float(window.iloc[0])
    shadow = shadow_value = shadow_result = shadow_pct = None
    if hcurve is not None:
        # Every hour (D-097): the TWR over the hours, its end pinned to the period's daily TWR of the tile.
        result_series = period_result
        result_pct = pinned(moment_index(hcurve, flows), 1.0, 1 + twr_period) - 1
        if vs_hours is not None:
            shadow = vs_hours.shadow + (hcurve - market).reindex(vs_hours.shadow.index)
            shadow_value = shadow + (hcurve_all - hcurve).reindex(shadow.index)
            shadow_result = shadow - base - paid.reindex(shadow.index)
            shadow_pct = vs_hours.growth - 1
    elif day is None:
        result_series = period_result[period_result.index >= start]
        result_pct = (index / float(index.asof(start)) - 1).reindex(result_series.index)
        if vs is not None:
            growth = vs.growth
            if factor is not None:  # one złoty of the shadow in today's złoty, over its first day's
                growth = growth * factor.reindex(growth.index).fillna(1.0) / float(factor.asof(start))
            scale = factor.reindex(vs.shadow.index).fillna(1.0) if factor is not None else 1.0
            shadow = vs.shadow * scale
            shadow_value = (vs.shadow + bank_nominal.reindex(vs.shadow.index)) * scale
            paid = (cumulative_flows - cumulative_flows.asof(start)).reindex(shadow.index).ffill()
            shadow_result = shadow - float(shadow.iloc[0]) - paid
            shadow_pct = growth - 1
    else:
        result_series = period_result
        result_pct = period_result / base if base else None
        if vs_day is not None:
            # Both start from the portfolio's first point of the day; the result is measured like the portfolio's.
            shadow = vs_day.shadow
            shadow_value = shadow + (curve_all - curve)
            shadow_result = shadow - base - in_window
            shadow_pct = shadow_result / base if base else None
    missing_index = (" Brak dzisiejszych notowań S&P 500: pobierają się razem z notowaniami Twoich instrumentów."
                     if day is not None else
                     " Brak notowań S&P 500 w tym okresie; pobierz je na stronie Dane rynkowe.")
    # Both controls stay in every period and state, so the chart never moves (D-060).
    with st.container(horizontal=True, vertical_alignment="bottom", gap="medium", key="main_chart_controls"):
        measure = st.segmented_control("Pokaż", [RESULT, VALUE], default=RESULT, key="main_measure", required=True,
                                       help=G["main_measure"])
        with_index = st.toggle("S&P 500 dla porównania", key="sp500_line", disabled=shadow is None,
                               help=G["sp500_reference"] + (missing_index if shadow is None else ""))
    with_index = bool(with_index and shadow is not None)
    view = f"{CHART_VIEW}|{measure}|{with_index}"
    if day is not None and coverage(settings.db_path, day.start, day.end) is None:
        if preferences.online:
            st.info("Dzisiejsze notowania pobierają się w tle; wykres pojawi się za chwilę.",
                    icon=":material/schedule:")
        else:
            st.info("Brak notowań z tego dnia. W trybie offline aplikacja sama ich nie pobiera; możesz pobrać je "
                    "jednorazowo przyciskiem.", icon=":material/cloud_off:")
            fetch_today_button()
        return
    if measure == VALUE and day is None:
        show(area_total(hcurve_all if hcurve_all is not None else wealth_window, name="Portfel", mode=mode,
                        height=340, reference=shadow_value if with_index else None, reference_name=INDEX_NAME,
                        pct=result_pct,
                        reference_pct=shadow_pct),
             key="main", live=True, view=view)
    elif measure == VALUE:
        wealth_base = float(wealth_window.iloc[0])
        show(intraday_chart(curve_all, baseline=wealth_base, until=day.until, mode=mode, height=340,
                            baseline_label=f"Zamknięcie {day.base:%d.%m}: {fmt_money(wealth_base, decimals=0)}",
                            reference=shadow_value if with_index else None, reference_name=INDEX_NAME),
             key="main", live=True, view=view)
    else:
        show(result_chart(result_series, mode=mode, height=340, reference=shadow_result if with_index else None,
                          reference_name=INDEX_NAME, until=day.until if day else None, pct=result_pct,
                          reference_pct=shadow_pct),
             key="main", live=True, view=view)
    if HOURLY and hcurve is None:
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
parts = composition(scaled(v)[0], BREAKDOWNS[breakdown], current_mode())
allocation(parts.today, parts.colors)

# ------------------------------------------------------------------------------- current holdings
section("Bieżące pozycje", "Wartość po ostatniej cenie i kursie waluty (w trybie online na żywo); koszt po kursie NBP "
        "z dnia zakupu" + (", przeliczony na dzisiejsze złote." if real_view else "."), help=G["position"])


@st.fragment(run_every=LIVE_EVERY)
def positions() -> None:
    """The holdings table; live in online mode (D-069)."""
    v, _ = live_valuation()
    daily, total, flows, lots = scaled(v)
    value_now = total.iloc[-1]
    last_day = daily[(daily["date"] == end) & (daily["kind"] == "position")]
    holdings = last_day.groupby(["account", "symbol", "name", "asset_class", "currency"], as_index=False).agg(
        qty=("qty", "sum"), price=("price", "last"), value=("value_pln", "sum")
    )
    open_lots = lots[lots["close_date"].isna()].assign(account=lambda d: d["account_id"].map(
        daily.drop_duplicates("account_id").set_index("account_id")["account"]))
    cost = open_lots.groupby(["account", "symbol"])["cost_pln"].sum(min_count=1)  # all unknown -> unknown, not 0
    holdings["cost"] = [cost.get((a, s)) for a, s in zip(holdings["account"], holdings["symbol"], strict=True)]
    holdings["pnl"] = holdings["value"] - holdings["cost"]
    # The result % is the move of the instrument in its own currency, without the currency rate (the user's choice);
    # the amount stays in PLN. Nominal, also with "Po inflacji". An unknown or non-positive cost gives "–".
    local = position_local_results(v.daily, v.lots, v.fx, end)
    holdings["pnl_pct"] = [local.get((a, s)) for a, s in zip(holdings["account"], holdings["symbol"], strict=True)]
    holdings["share"] = holdings["value"] / value_now
    # Today per position (the same day and base close as the "Dzisiaj" tile): the change of one unit's price in its
    # own currency, without the currency rate.
    tile = today_result(total, flows, market_days(v), by_us_session=by_us_session, now=datetime.now(UTC))
    today = position_day_returns(daily, tile.base, min(tile.day, end))
    holdings["today"] = [today.get((a, s)) for a, s in zip(holdings["account"], holdings["symbol"], strict=True)]
    # The 90-day trend is the result (value minus the cost of the lots held that day), so a purchase
    # does not bend the line (D-054).
    trends = position_result_trends(daily, lots, end)
    holdings["trend"] = [trends.get((a, s), []) for a, s in zip(holdings["account"], holdings["symbol"], strict=True)]
    holdings["asset_class"] = holdings["asset_class"].map(ASSET_CLASS_LABELS).fillna(holdings["asset_class"])
    holdings = holdings.sort_values("value", ascending=False)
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
