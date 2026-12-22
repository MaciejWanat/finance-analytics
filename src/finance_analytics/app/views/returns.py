"""Returns: TWR, XIRR, drawdowns, monthly returns (D-022) and the composition over time (moved from Portfel, D-092).
"1D": the day of the "Dzisiaj" tile, its curves every 5 minutes (D-070); "1T" and "1M": the curves every hour
(D-097).

The figures are worked out apart from drawing them and kept until something they depend on changes (D-111). **A new
input of these figures must join the key** (`VIEW_KEY`), or the page shows old numbers."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pandas as pd
import streamlit as st
from ui.charts import current_mode, drawdown_chart, line_chart, returns_heatmap, show, stacked_bars
from ui.components import Kpi, empty_state, kpi_row, page_header, section, table
from ui.data import (
    BREAKDOWNS,
    DAILY_POINTS_DAYS,
    HOURLY_RANGES,
    HOURLY_TREND,
    ONE_DAY,
    RANGES,
    composition,
    daily_trend,
    live_key,
    load_intraday,
    load_span,
    load_valuation,
    one_day,
    period_end,
    period_start,
    require_valued_data,
)
from ui.fmt import fmt_date, fmt_money, fmt_pct
from ui.glossary import G
from ui.theme import Mode, color_map

from finance_analytics import reports
from finance_analytics.config import Settings, get_settings
from finance_analytics.market.intraday import coverage
from finance_analytics.market.intraday import version as intraday_version
from finance_analytics.market.network import is_online
from finance_analytics.portfolio import inflation
from finance_analytics.portfolio.attribution import attribute
from finance_analytics.portfolio.intraday import DayWindow, moment_index, pinned
from finance_analytics.portfolio.returns import drawdown, monthly_returns, returns_for, twr_index
from finance_analytics.portfolio.valuation import Valuation

PORTFOLIO = "Cały portfel"
INTRADAY_TREND = "15min"  # sparkline points within one day
CLOCK_STEP = "5min"  # the curves of 1D, 1T and 1M end "now": without a new price they move this often (D-111)
PARTS = {"total": "Razem (TWR)", "price": "Ceny instrumentów", "fx": "Kursy walut", "other": "Pozostałe"}

page_header("Zwroty", "Ile zarabiają Twoje inwestycje, niezależnie od tego, kiedy i ile wpłacałeś.")
settings = get_settings()
require_valued_data(settings, "stopy zwrotu (TWR, XIRR), spadki od szczytu i zwroty miesięczne")
KEY, _ = live_key(settings)
v, _ = load_valuation(settings, key=KEY)

period = st.segmented_control(
    "Okres", RANGES, default="Maks.", key="returns_period", required=True, help=G["periods"]
)
NOW = datetime.now(UTC)
DAY = one_day(settings, v, NOW) if period == ONE_DAY else None
end = period_end(v.total.index[-1], DAY)
start = period_start(period, v.total.index[0], end, day_base=DAY.base if DAY else None)
days = (end - start).days

# ------------------------------------------------------------------------------------------ the figures
# Everything they depend on, as text (exact: `repr` of a float is). The CPI belongs to `KEY.version`; how "Dzisiaj"
# counts its day (D-067, D-124) shows in the day it gives. Within days also the clock and the saved quotes: a fetch
# counts, and so does every new minute, as a price that moved and came back leaves its mark on the curve.
VIEW_KEY = repr([
    KEY, period, start, end,
    (DAY.day, DAY.base, DAY.start, DAY.until, DAY.last) if DAY else None,
    (pd.Timestamp(DAY.end if DAY else NOW).tz_convert("UTC").floor(CLOCK_STEP),
     intraday_version(settings.db_path, NOW)) if DAY or period in HOURLY_RANGES else None,
])


def compute_figures(settings: Settings, v: Valuation, period: str, start: pd.Timestamp, end: pd.Timestamp,
                    day: DayWindow | None, now: datetime) -> SimpleNamespace:
    """What the page draws. Plain containers only: an instance of a class defined on this page would keep the whole
    run of the page in memory, its valuation included."""
    total = v.total
    flows = v.flows.set_index("date")["amount_pln"].sort_index()
    portfolio = returns_for(total, flows, start, end)

    # Same metrics per account: its own value and its own deposits/withdrawals.
    account_values = v.daily.pivot_table(index="date", columns="account", values="value_pln",
                                         aggfunc="sum").fillna(0.0)
    aliases = v.daily.drop_duplicates("account_id").set_index("account_id")["account"]
    flows_named = v.flows.assign(account=v.flows["account_id"].map(aliases))
    account_flows = {
        account: flows_named[flows_named["account"] == account].set_index("date")["amount_pln"].sort_index()
        for account in sorted(account_values.columns)
    }
    per_account = {account: returns_for(account_values[account], own_flows, start, end)
                   for account, own_flows in account_flows.items()}

    # 1D (D-070): the day's curves every 5 minutes, measured from the base close of the daily figures.
    # 1T and 1M (D-097): the curves every hour, the market value pinned to the period's base close; the TWR pinned to
    # the period's daily TWR at its end, so the chart ends where the figures do. Daily points until the quotes reach
    # back to the period start.
    intra = hours = None
    if day is not None:
        intra = load_intraday(settings, v, day)
        intra = intra if len(intra.rows) else None
    elif period in HOURLY_RANGES:
        span_quotes, hours = load_span(settings, v, start, now)
        hours = hours if span_quotes.ready and len(hours.rows) else None
    base_value = float(total.asof(start))
    if intra is not None:
        value = intra.total
        index = pd.concat([pd.Series([base_value], index=[value.index[0] - pd.Timedelta(minutes=5)]),
                           value]) / base_value
        dd = drawdown(index)
    elif hours is not None:
        value = pinned(hours.total, base_value)
        index = pinned(moment_index(value, flows), 1.0, 1 + portfolio.twr)
        dd = drawdown(index)
    else:
        value, index, dd = total[total.index >= start], portfolio.index, portfolio.drawdown

    def trend(series: pd.Series, how: str, decimals: int) -> list[float]:
        """Sparkline points: every 15 minutes in 1D, a few a day in 1T and 1M, else as in `daily_trend`."""
        if intra is None and hours is None:
            return daily_trend(series, (end - start).days, how).round(decimals).tolist()
        points = getattr(series.resample(INTRADAY_TREND if intra is not None else HOURLY_TREND[period]), how)().dropna()
        if hours is not None:
            points = points[points.index.day_of_week < 5]  # like the charts' axes: no weekends
        return points.round(decimals).tolist()

    # The TWR of the portfolio and of each account.
    if intra is not None:
        # Within one day there are no deposits to remove: each curve is its value over its own base close.
        by_account = intra.by("account")
        lines = pd.DataFrame({PORTFOLIO: value / base_value - 1})
        for account in per_account:
            account_base = float(account_values[account].asof(start))
            if account in by_account.columns and account_base:
                lines[account] = by_account[account] / account_base - 1
    elif hours is not None:
        # Each account from its own hourly values and flows, like the portfolio: pinned to its base close and its TWR.
        by_account = hours.by("account")
        lines = pd.DataFrame({PORTFOLIO: index - 1})
        for account, result in per_account.items():
            if account not in by_account.columns:
                continue
            own = pinned(by_account[account], float(account_values[account].asof(start)))
            lines[account] = pinned(moment_index(own, account_flows[account]), 1.0, 1 + result.twr) - 1
    else:
        lines = pd.DataFrame({PORTFOLIO: portfolio.index - 1})
        for account, result in per_account.items():
            lines[account] = result.index - 1

    # Inflation (D-025, D-041): the price level per day, from the saved GUS CPI; nothing without it.
    cpi = reports.cpi_monthly(settings.db_path)
    levels, daily_cpi = inflation.daily_from_cpi(cpi, total.index) if not cpi.empty else (None, None)
    period_inflation = inflation.window_inflation(daily_cpi, start, end) if daily_cpi is not None else None
    real = None
    if period_inflation is not None and day is None:
        cumulative_cpi = inflation.cumulative_inflation(daily_cpi, start)
        nominal = (portfolio.index - 1).reindex(cumulative_cpi.index).dropna()
        cumulative_cpi = cumulative_cpi.reindex(nominal.index)
        real_twr = inflation.real_return(portfolio.twr, period_inflation)
        real = SimpleNamespace(
            twr=real_twr,
            twr_annual=inflation.real_annual(real_twr, (end - start).days),
            # Profit "na czysto" in złoty and the real XIRR: the money-weighted view (D-041).
            # "Maks." counts every deposit, like "Zysk całkowity" on Portfel, so the two amounts agree.
            profit=inflation.real_profit(total, flows, daily_cpi, None if start <= total.index[0] else start, end),
            xirr=(inflation.real_xirr(total, flows, daily_cpi, start, end) if portfolio.xirr is not None else None),
            lines=pd.DataFrame({"Nominalnie (TWR)": nominal,
                                "Realnie (po inflacji)": (1 + nominal) / (1 + cumulative_cpi) - 1,
                                "Inflacja (CPI)": cumulative_cpi}),
            estimated=bool(daily_cpi["estimated"].iloc[-1]),
        )

    # Stocks vs currency (D-023).
    attribution = attribute(v, start, end)
    final = attribution.cumulative.iloc[-1] if not attribution.cumulative.empty else None
    if intra is not None:  # the day every 5 minutes, from its first moment (rates at market, not NBP)
        parts = intra.split()
    elif hours is not None and final is not None:
        # Every hour at market rates, each part pinned to the daily figures at its end (D-097).
        growth = hours.split(flows) + 1
        parts = {name: pinned(growth[name], 1.0, 1 + final[name]) for name in ("total", "price", "fx")}
        parts["other"] = parts["total"] / (parts["price"] * parts["fx"])
        parts = pd.DataFrame(parts) - 1
    else:
        parts = attribution.cumulative

    accounts = pd.DataFrame([
        {"account": name, "value": float(account_values[name].iloc[-1]), "twr": r.twr, "twr_annual": r.twr_annual,
         "xirr": r.xirr, "max_dd": r.drawdown.max_drawdown}
        for name, r in per_account.items()
    ] + [{"account": PORTFOLIO, "value": float(total.iloc[-1]), "twr": portfolio.twr,
          "twr_annual": portfolio.twr_annual, "xirr": portfolio.xirr, "max_dd": dd.max_drawdown}])
    columns = ["account", "value", "twr", "twr_annual", "xirr", "max_dd"]
    if period_inflation is not None:  # real TWR next to the nominal one (D-041)
        def account_inflation(name: str) -> float | None:
            """Inflation from the later of the window start and the account's first day with money."""
            held = account_values[name][account_values[name] != 0] if name != PORTFOLIO else total[total != 0]
            first = max(start, held.index[0]) if not held.empty else start
            return inflation.window_inflation(daily_cpi, first, end)

        rises = [account_inflation(name) for name in accounts["account"]]
        accounts["twr_real"] = [None if rise is None else inflation.real_return(twr, rise)
                                for twr, rise in zip(accounts["twr"], rises, strict=True)]
        columns.insert(3, "twr_real")

    return SimpleNamespace(
        within_day=intra is not None, hourly=hours is not None,
        twr=portfolio.twr, twr_annual=portfolio.twr_annual, xirr=portfolio.xirr, dd=dd,
        twr_trend=trend(index - 1, "last", 4), value_trend=trend(value, "last", 0),
        dd_trend=trend(dd.series, "min", 4), current_trend=trend(dd.series, "last", 4),
        lines=lines, accounts=accounts[columns], account_names=list(per_account),
        cpi_missing=cpi.empty, cpi_months=levels.index if levels is not None else None, inflation=period_inflation,
        real=real,
        final=final, parts=parts.rename(columns=PARTS)[list(PARTS.values())],
        by_currency=attribution.by_currency, by_instrument=attribution.by_instrument,
        monthly=monthly_returns(twr_index(total, flows)),  # always the whole history
        # For the composition within the day; of the rest of the 5-minute rows nothing is drawn.
        rows=intra.rows[["ts", *BREAKDOWNS.values(), "value_pln"]] if intra is not None else None,
    )


# Shared by every tab and read-only.
@st.cache_resource(show_spinner=False, max_entries=8)
def _figures(view_key: str, _settings: Settings, _v: Valuation, _period: str, _start: pd.Timestamp, _end: pd.Timestamp,
             _day: DayWindow | None, _now: datetime) -> SimpleNamespace:
    return compute_figures(_settings, _v, _period, _start, _end, _day, _now)


@st.cache_resource(show_spinner=False, max_entries=8)
def _composition_bars(view_key: str, column: str, mode: Mode, _v: Valuation, _rows: pd.DataFrame | None,
                      _start: pd.Timestamp, _frequency: str) -> tuple[pd.DataFrame, dict[str, str]]:
    """The bars of "Skład portfela w czasie" and the colour of each part; `_rows`: 1D's 5-minute rows."""
    split = composition(_v.daily, column, mode)
    if _rows is not None:
        return split.fold(_rows, "ts").resample("h").last(), split.colors
    return split.wide[split.wide.index >= _start][split.parts].resample(_frequency).last(), split.colors


view = _figures(VIEW_KEY, settings, v, period, start, end, DAY, NOW)
dd = view.dd


def moment(value) -> str:
    return f"{value:%H:%M}" if view.within_day else f"{value:%d.%m %H:%M}" if view.hourly else fmt_date(value)


# ------------------------------------------------------------------------------------------- KPIs
kpi_row(
    [
        Kpi("TWR w okresie", fmt_pct(view.twr),
            delta=f"{fmt_pct(view.twr_annual)} rocznie" if view.twr_annual is not None else None,
            help=G["twr"],
            trend=view.twr_trend, trend_kind="pct"),
        Kpi("XIRR (rocznie)", fmt_pct(view.xirr) if view.xirr is not None else "–",
            delta_color="off",
            delta=None if view.xirr is not None else "dla okresów od roku",
            help=G["xirr"],
            trend=view.value_trend),
        Kpi("Największy spadek", fmt_pct(dd.max_drawdown),
            delta=f"{moment(dd.peak)} → {moment(dd.trough)}" if dd.trough is not None else None,
            delta_color="off",
            help=G["drawdown"] + " "
                 + (f"Odrobiony {moment(dd.recovered)}." if dd.recovered is not None else "Jeszcze nieodrobiony."),
            trend=view.dd_trend, trend_kind="pct"),
        Kpi("Obecnie od szczytu", fmt_pct(dd.current), delta_color="off",
            help=G["drawdown_current"],
            trend=view.current_trend, trend_kind="pct"),
    ]
)

mode = current_mode()

# --------------------------------------------------------------------------------- TWR over time
section(
    "Stopa zwrotu w czasie (TWR)",
    (f"Skumulowana, {fmt_date(DAY.day)} co 5 minut, od zamknięcia {fmt_date(DAY.base)}. 0% oznacza wynik zerowy."
     if view.within_day else f"Skumulowana, od {fmt_date(start)} do {fmt_date(end)}"
     + (" co godzinę" if view.hourly else "") + ". 0% oznacza wynik zerowy."),
    help=G["twr"] + (" " + G["hourly"] if view.hourly else ""),
)
colors = color_map([PORTFOLIO, *view.account_names], mode)
if view.within_day and coverage(settings.db_path, DAY.start, DAY.end) is None:
    st.info("Brak notowań z tego dnia, więc linie są płaskie. W trybie online pobierają się same; offline pobierzesz "
            "je na stronie Portfel przy okresie 1D.", icon=":material/schedule:")
if period in HOURLY_RANGES and not view.hourly:
    st.info("Brak notowań godzinowych z tego okresu, więc wykresy mają punkty dzienne. W trybie online pobierają się "
            "same; offline pobierzesz je na stronie Portfel przy okresie 1T lub 1M.", icon=":material/schedule:")
within = view.within_day or view.hourly
show(line_chart(view.lines, mode=mode, colors=colors, height=360, hover="%{y:.2%}" if within else "%{y:.1%}",
                y_tickformat=".1%" if within else ".0%", until=DAY.until if view.within_day else None), key="twr")

# ------------------------------------------------------------------------------ after inflation
section("Po inflacji", "Zwrot nominalny (TWR) i realny, czyli po odjęciu wzrostu cen według CPI z GUS.",
        help=G["real_return"])
if view.cpi_missing:
    online = is_online(settings)
    empty_state(
        "Brak danych o inflacji",
        "Do zwrotu realnego potrzebny jest indeks CPI z GUS. "
        + ("Pobierz go razem z cenami na stronie Dane rynkowe." if online else
           "W trybie offline aplikacja sama go nie pobiera. Pobierz go na stronie Dane rynkowe albo włącz tryb online "
           "w Ustawieniach."),
        icon=":material/trending_up:",
    )
    if online:
        st.page_link("views/market.py", label="Przejdź do danych rynkowych", icon=":material/arrow_forward:")
    else:
        st.page_link("views/settings.py", label="Przejdź do ustawień", icon=":material/arrow_forward:")
elif period == ONE_DAY:
    st.caption("W ciągu jednego dnia ceny w sklepach praktycznie się nie zmieniają, więc zwrot realny pokazujemy tylko "
               "dla dłuższych okresów.")
else:
    if view.real is None:
        st.caption(f"Dane CPI zaczynają się {fmt_date(view.cpi_months[0])}, więc brakuje inflacji za ten okres.")
    else:
        real = view.real
        annual_note = f" ({fmt_pct(real.twr_annual)} rocznie)" if real.twr_annual is not None else ""
        st.markdown(
            f"Inflacja w okresie **{fmt_pct(view.inflation)}**, zwrot nominalny (TWR) "
            f"**{fmt_pct(view.twr)}**, zwrot realny **{fmt_pct(real.twr)}**{annual_note}.",
            help=G["real_return"],
        )
        if real.profit is not None:
            irr_note = (f", XIRR realny **{fmt_pct(real.xirr)}** rocznie (nominalnie {fmt_pct(view.xirr)})"
                        if real.xirr is not None else "")
            st.markdown(
                f"Zysk realny w okresie **{fmt_money(real.profit.profit, decimals=0, signed=True)}** "
                f"(w złotych z {end:%m.%Y}){irr_note}.",
                help=G["real_profit"] + " " + G["real_xirr"],
            )
        show(line_chart(real.lines, mode=mode, height=320, hover="%{y:.1%}", y_tickformat=".0%"), key="real")
        if real.estimated:
            st.caption(f"Ostatni opublikowany miesiąc CPI: {view.cpi_months[-1]:%m.%Y}. Dla nowszych miesięcy "
                       "przyjmujemy ostatnią inflację rok do roku, więc wynik realny jest przybliżony.",
                       help=G["cpi_estimated"])

# ---------------------------------------------------------------------------- stocks vs currency
final = view.final
section("Akcje czy waluty?", "Skąd wziął się wynik w PLN: ze zmian cen instrumentów, z kursów walut czy z reszty.",
        help=G["attribution"])
if final is None:
    st.caption("Za krótki okres, żeby rozbić wynik.")
else:
    st.markdown(
        f"**{fmt_pct(final['total'])}** w PLN (TWR) = ceny instrumentów **{fmt_pct(final['price'])}** "
        f"× kursy walut **{fmt_pct(final['fx'])}** × pozostałe **{fmt_pct(final['other'])}**",
        help="(1 + wynik w PLN) = (1 + ceny) × (1 + waluty) × (1 + pozostałe). Ceny: zmiana kursów akcji i ETF "
             "w ich walucie. Waluty: zmiana kursu NBP waluty notowania oraz gotówki w walutach. Pozostałe: "
             "dywidendy, odsetki, podatki, opłaty i różnica między ceną zakupu a ceną zamknięcia w dniu zakupu.",
    )
    if view.within_day:
        st.caption("Wykres: od początku dnia co 5 minut, z kursami rynkowymi; liczby wyżej: od zamknięcia "
                   f"{fmt_date(DAY.base)}, z kursami NBP.")
    elif view.hourly:
        st.caption("Wykres: co godzinę, z kursami rynkowymi, dopasowany na końcu do liczb wyżej (kursy NBP).")
    show(line_chart(view.parts, mode=mode, height=320, hover="%{y:.2%}" if within else "%{y:.1%}",
                    y_tickformat=".1%" if within else ".0%", until=DAY.until if view.within_day else None),
         key="attribution")

    st.markdown(
        "**Waluty**: wynik z kursu na pozycjach i gotówce w danej walucie.",
        help="Wynik z kursu zależy od tego, ile w danej walucie miałeś w chwili, gdy kurs się zmieniał. "
             "Może więc mieć inny znak niż zmiana kursu w całym okresie, np. gdy dokupowałeś przy niskim kursie, "
             "a potem kurs wzrósł.",
    )
    table(
        view.by_currency,
        numbers={"pnl_fx": 2},
        percents=["fx_change"],
        signed=["pnl_fx", "fx_change"],
        labels={"currency": "Waluta", "pnl_fx": "Wynik z kursu (zł)", "fx_change": "Zmiana kursu NBP"},
        helps={"pnl_fx": G["fx_sign"], "fx_change": G["nbp_rate"]},
    )
    st.markdown("**Instrumenty**: zmiany liczone za część okresu, w której instrument był w portfelu.")
    table(
        view.by_instrument,
        numbers={"pnl_price": 2, "pnl_fx": 2, "pnl_total": 2},
        percents=["price_change", "fx_change"],
        signed=["pnl_price", "pnl_fx", "pnl_total", "price_change", "fx_change"],
        labels={"symbol": "Ticker", "name": "Instrument", "currency": "Waluta",
                "pnl_price": "Z ceny (zł)", "pnl_fx": "Z waluty (zł)", "pnl_total": "Razem (zł)",
                "price_change": "Zmiana ceny", "fx_change": "Zmiana kursu"},
        helps={"symbol": G["ticker"], "pnl_price": G["part_price"], "pnl_fx": G["part_fx"],
               "price_change": G["price_change"], "fx_change": G["fx_change"]},
    )

section("Spadki od szczytu", "O ile cały portfel był poniżej swojego poprzedniego maksimum (indeks TWR)"
        + (", co 5 minut." if view.within_day else ", co godzinę." if view.hourly else "."),
        help=G["drawdown"])
show(drawdown_chart(dd.series, mode=mode), key="drawdown")

# ------------------------------------------------------------------------------- per account
section("Rachunki", "Każdy rachunek liczony z własnymi wpłatami i wypłatami.")
rates = [column for column in view.accounts.columns if column not in ("account", "value")]  # "twr_real" needs the CPI
table(
    view.accounts,
    numbers={"value": 2},
    percents=rates,
    signed=rates,
    labels={"account": "Rachunek", "value": "Wartość (zł)", "twr": "TWR", "twr_real": "TWR realnie",
            "twr_annual": "TWR rocznie", "xirr": "XIRR", "max_dd": "Maks. spadek"},
    helps={"twr": G["twr"], "twr_real": G["twr_real"], "twr_annual": G["twr_annual"], "xirr": G["xirr"],
           "max_dd": G["drawdown"]},
)

# ---------------------------------------------------------------------------------- monthly grid
section("Zwroty miesięczne", "TWR całego portfela w każdym miesiącu i roku, od początku historii.",
        help=G["monthly_returns"])
grid = view.monthly
left, right = st.columns([5, 1], gap="medium")
with left:
    show(returns_heatmap(grid, mode=mode), key="monthly")
with right:
    table(
        pd.DataFrame({"year": [str(y) for y in grid.index], "r": grid["year"].to_numpy()}),
        percents=["r"], signed=["r"], labels={"year": "Rok", "r": "Zwrot"},
    )

# ------------------------------------------------------------------------------- composition over time
# What the portfolio was made of in the period (D-092, before on Portfel): the value of each part at the end of every
# day, week or month (1D: every hour), split by the control right above the chart.
frequency, frequency_label = (("D", "dnia") if days <= DAILY_POINTS_DAYS
                              else ("W-FRI", "tygodnia") if days <= 100 else ("ME", "miesiąca"))
if view.within_day:
    frequency_label = "godziny"
section("Skład portfela w czasie",
        f"Wartość na koniec każdej {frequency_label}, w PLN." if frequency_label == "godziny"
        else f"Wartość na koniec każdego {frequency_label}, w PLN.", help=G["composition"])
breakdown = st.segmented_control(
    "Podział", list(BREAKDOWNS), default="Klasa aktywów", key="returns_breakdown", required=True, help=G["breakdown"]
)
bars, part_colors = _composition_bars(VIEW_KEY, BREAKDOWNS[breakdown], mode, v, view.rows, start, frequency)
show(stacked_bars(bars, mode=mode, colors=part_colors, height=340), key="composition")
