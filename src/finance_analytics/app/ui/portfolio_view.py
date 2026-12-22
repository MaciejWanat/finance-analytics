"""What Portfel shows, computed apart from drawing it (D-111).

A live fragment draws everything on every run (D-071), but most runs have nothing new to compute: while polling, prices
come every few minutes and the page redraws every 30 seconds. So the figures are computed here, kept under a key of
everything they depend on, and `views/portfolio.py` only draws them. The kept views are shared by every browser tab.

With the price stream almost every run does have a new price. Then only what the price changes is computed again: the
last day, on top of a history kept per data version (`gains_history`, `positions_history`).

**A new input of these figures must join the key** (`_view_key`), or the page shows old numbers.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from finance_analytics import reports
from finance_analytics.config import Settings
from finance_analytics.market.hours import last_opened_session
from finance_analytics.market.intraday import coverage
from finance_analytics.market.intraday import version as intraday_version
from finance_analytics.market.live import index_quote
from finance_analytics.portfolio import inflation
from finance_analytics.portfolio.attribution import Gains, gains
from finance_analytics.portfolio.benchmark import compare, compare_day
from finance_analytics.portfolio.intraday import (
    Intraday,
    day_window,
    moment_days,
    moment_flows,
    moment_index,
    pinned,
)
from finance_analytics.portfolio.returns import (
    ResultTrends,
    local_results,
    opening_capital,
    period_return,
    period_xirr,
    position_local_costs,
    result_trends,
    twr_index,
    underwater,
    xirr_curve,
)
from finance_analytics.portfolio.slicing import Slice, without_accounts
from finance_analytics.portfolio.today import day_breakdown, day_moves, position_day_returns, today_result
from finance_analytics.portfolio.valuation import Valuation, market_days
from ui.charts import area_total, intraday_chart, result_chart
from ui.components import Kpi
from ui.data import (
    HOURLY_RANGES,
    HOURLY_TREND,
    ONE_DAY,
    LiveKey,
    cached_valuation,
    daily_trend,
    day_of,
    history_valuation,
    index_day,
    load_benchmark,
    load_day_quotes,
    load_day_total,
    load_intraday,
    load_span_totals,
    on_history,
    period_end,
    settled,
    trend_step,
)
from ui.fmt import fmt_date, fmt_money, fmt_money_compact, fmt_pct
from ui.glossary import G
from ui.live_chart import ReadyFigure
from ui.theme import ASSET_CLASS_LABELS, Mode

# What the main chart shows (D-092): the result in the period, or the value with deposits.
RESULT, VALUE = "Wynik", "Wartość"
INDEX_NAME = "S&P 500 za te same wpłaty"
INTRADAY_TREND = "15min"  # sparkline points within one day
MONTH = pd.Timedelta(days=30)
MOVES = ["value_pln", "fx_pln", "px_pln", "rate_pln", "fx_move", "px_move"]  # what "Po inflacji" scales
# The axes of 1D, 1T and 1M end "now". Without a new price they move on this often, not on every redraw.
CLOCK_STEP = "5min"


@dataclass(frozen=True)
class PageState:
    """What Portfel is set to, the same from one full run to the next."""

    period: str
    start: pd.Timestamp
    end: pd.Timestamp
    real: bool  # "Po inflacji", and the CPI is there
    part: Slice
    mode: Mode
    by_us_session: bool  # how "Dzisiaj" counts its day (D-067)
    streaming: bool  # the stream says "na żywo" without the time of the last price (D-069)


# ------------------------------------------------------------------------------------------- once per data version


@dataclass(frozen=True)
class PriceLevel:
    """The CPI over the portfolio's days (D-025, D-058)."""

    factor: pd.Series | None  # level(end) / level(day): what a złoty of that day is in the złoty of the last day
    estimated: bool  # the last months have no published CPI yet
    broken: bool  # the saved CPI is nonsense and is not used


@st.cache_resource(show_spinner=False, max_entries=4)
def _price_level(db_path: str, version: tuple, first: pd.Timestamp, last: pd.Timestamp) -> PriceLevel | None:
    cpi = reports.cpi_monthly(Path(db_path))
    if cpi.empty:
        return None
    calendar = pd.date_range(first, last, freq="D", name="date")
    daily = inflation.daily_from_cpi(cpi, calendar)[1]
    if daily is None:
        return None
    level = daily["level"].reindex(calendar)
    level = level.where(level > 0).ffill().bfill()
    factor = level.iloc[-1] / level
    # Polish prices did not rise more than five-fold, nor fall by four fifths, within one portfolio's life: a
    # factor outside that range means broken CPI data, and using it would turn every figure into nonsense.
    broken = bool(factor.isna().any() or not factor.between(0.2, 5).all())
    return PriceLevel(None if broken else factor, bool(daily["estimated"].iloc[-1]), broken)


def price_level(key: LiveKey, calendar: pd.DatetimeIndex) -> PriceLevel | None:
    """The price level on every day of `calendar`; None without a saved CPI."""
    return _price_level(key.db_path, key.version, calendar[0], calendar[-1])


def _investments(v: Valuation, bank_ids: frozenset) -> tuple[Valuation, bool]:
    """The investments (D-102, D-103): `v` without the bank accounts, and whether there was nothing but them (then the
    whole stands in)."""
    rest = without_accounts(v, bank_ids)
    return (v, True) if rest.daily.empty else (rest, False)


@st.cache_resource(show_spinner=False, max_entries=4)
def _gains_history(history: tuple, classes: tuple, symbols: tuple, _key: LiveKey, _part: Slice) -> Gains:
    banks = frozenset(reports.bank_accounts(Path(_key.db_path))["id"])
    return gains(_investments(history_valuation(_key, _part), banks)[0])


def gains_history(key: LiveKey, part: Slice) -> Gains:
    """The investments' currency gains and daily sources without live quotes; `Gains.with_last_day` adds them."""
    return _gains_history(key.history, tuple(sorted(part.classes)), tuple(sorted(part.symbols)), key, part)


@dataclass(frozen=True)
class PositionsHistory:
    """What live quotes do not change in the holdings table, per (account, symbol)."""

    cost: pd.Series  # of the open lots, in PLN (in today's złoty with "Po inflacji")
    local_cost: pd.Series  # the same in the instrument's currency, always nominal
    trends: ResultTrends


@st.cache_resource(show_spinner=False, max_entries=4)
def _positions_history(history: tuple, classes: tuple, symbols: tuple, real: bool, _key: LiveKey,
                       _part: Slice) -> PositionsHistory:
    v = history_valuation(_key, _part)
    level = price_level(_key, v.total.index) if real else None
    return positions_base(v, level.factor if level else None)


def positions_base(v: Valuation, factor: pd.Series | None) -> PositionsHistory:
    end = v.total.index[-1]
    daily, _, _, lots = scaled(v, factor)
    aliases = daily.drop_duplicates("account_id").set_index("account_id")["account"]
    open_lots = lots[lots["close_date"].isna()]
    open_lots = open_lots.assign(account=open_lots["account_id"].map(aliases))
    return PositionsHistory(
        cost=open_lots.groupby(["account", "symbol"])["cost_pln"].sum(min_count=1),  # all unknown -> unknown, not 0
        local_cost=position_local_costs(v.daily, v.lots, v.fx, end),
        trends=result_trends(daily, lots, end),
    )


def positions_history(key: LiveKey, part: Slice, real: bool) -> PositionsHistory:
    """`positions_base` of the valuation without live quotes."""
    return _positions_history(key.history, tuple(sorted(part.classes)), tuple(sorted(part.symbols)), real, key, part)


# ------------------------------------------------------------------------------------------------------ the key


def _view_key(settings: Settings, state: PageState, key: LiveKey, live_at: datetime | None, now: datetime,
              *, headline: bool) -> str:
    """Everything the figures of a fragment depend on, as text (exact: `repr` of a float is). `headline`: the tiles
    and the chart, which also depend on the period and follow the quotes within the day (the sparkline of "Dzisiaj"
    in every period, D-117); the holdings table does not, so a change of the period leaves it as it is."""
    parts = [key, state.end, state.real, sorted(state.part.classes), sorted(state.part.symbols), state.by_us_session,
             pd.Timestamp(now).floor(CLOCK_STEP), last_opened_session(now) if state.by_us_session else None]
    if headline:
        within_days = state.period == ONE_DAY or state.period in HOURLY_RANGES
        parts += [state.period, state.start, state.mode, state.streaming,
                  (bool(live_at) if state.streaming or live_at is None
                   else f"{live_at.astimezone():%H:%M}"),  # shown in the texts
                  # The live S&P 500 is not among `key.live`, as it values nothing, but the comparison follows it.
                  index_quote(settings.db_path) if within_days else None,
                  intraday_version(settings.db_path, settled(now))]
    return repr(parts)


# -------------------------------------------------------------------------------------------- tiles and main chart


def scaled(v: Valuation, factor: pd.Series | None) -> tuple[pd.DataFrame, pd.Series, pd.Series, pd.DataFrame]:
    """(daily, total, flows, lots) of a valuation, in today's złoty with `factor` ("Po inflacji", D-058)."""
    daily, total, lots = v.daily, v.total, v.lots
    flows = v.flows.set_index("date")["amount_pln"].sort_index()
    if factor is not None:
        total = total * factor.reindex(total.index).fillna(1.0)
        flows = flows * factor.reindex(flows.index).fillna(1.0).to_numpy()
        daily = daily.assign(value_pln=daily["value_pln"] * daily["date"].map(factor).fillna(1.0))
        # `asof` of all dates at once: a filtered part without any lots (bonds, cash) works too.
        bought = factor.asof(pd.DatetimeIndex(lots["open_date"])).fillna(1.0).to_numpy(dtype=float)
        lots = lots.assign(cost_pln=lots["cost_pln"] * bought)
    return daily, total, flows, lots


def weekdays(series: pd.Series) -> pd.Series:
    """Without Saturday and Sunday, like the hourly charts' axes (D-097)."""
    return series[series.index.day_of_week < 5]


def without_weekend(series: pd.Series, day: pd.Timestamp) -> pd.Series:
    """The moments of a day's curve without the Saturday and Sunday before `day` (D-117): a US session counted from
    Friday's close (D-067) would otherwise spend most of a Monday sparkline on a flat weekend. Moments belong to their
    day as in `moment_days` (midnight closes the day before); the first and the last always stay."""
    days = moment_days(series.index)
    keep = np.asarray((days.day_of_week < 5) | (days == day), dtype=bool)
    keep[[0, -1]] = True
    return series[keep]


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


@dataclass(frozen=True)
class Headline:
    """The tiles and the main chart. Read-only and kept for a while: it holds no valuation."""

    tiles: list[Kpi]
    headings: dict[str, tuple[str, str, str]]  # RESULT / VALUE -> the chart section's title, caption and tooltip
    has_index: bool  # the S&P 500 line can be drawn
    missing_index: str  # why not, for the switch's tooltip
    day_without_quotes: bool  # 1D, and nothing is saved for that day
    hours_missing: bool  # 1T or 1M, and the hourly quotes do not reach back to the start
    draw: Callable[[str, bool], go.Figure]
    _figures: dict = field(default_factory=dict)

    def chart(self, measure: str, with_index: bool) -> ReadyFigure:
        """The main chart, drawn and written to JSON once per view."""
        if (measure, with_index) not in self._figures:
            self._figures[measure, with_index] = ReadyFigure(self.draw(measure, with_index))
        return self._figures[measure, with_index]


def headline_view(settings: Settings, state: PageState, key: LiveKey, live_at: datetime | None,
                  now: datetime | None = None) -> Headline:
    """The tiles and the main chart as of `now`, from memory when nothing they depend on has changed."""
    now = now or datetime.now(UTC)
    return _headline(_view_key(settings, state, key, live_at, now, headline=True), settings, state, key, live_at, now)


@st.cache_resource(show_spinner=False, max_entries=8)
def _headline(view_key: str, _settings: Settings, _state: PageState, _key: LiveKey, _live_at: datetime | None,
              _now: datetime) -> Headline:
    return compute_headline(_settings, _state, _key, _live_at, _now)


def compute_headline(settings: Settings, state: PageState, key: LiveKey, live_at: datetime | None,
                     now: datetime) -> Headline:
    part, period, start, end = state.part, state.period, state.start, state.end
    v = cached_valuation(key, part)
    hourly = period in HOURLY_RANGES  # 1T and 1M: the curves every hour (D-097)
    # Every amount in the złoty of the last day: value, flows and costs times level(end) / level(day). With "Po
    # inflacji" the formulas below stay the same; only their inputs change (D-058). The real XIRR uses it either way.
    level_of_prices = price_level(key, v.total.index)
    cpi_factor = level_of_prices.factor if level_of_prices else None
    factor = cpi_factor if state.real else None
    unit = "w dzisiejszych złotych" if state.real else "w PLN"
    # Bank accounts (D-102): their balances are in the value, but they are not money put into investments, so the
    # deposits, "Zysk do wpłat" and the S&P 500 comparison leave them out.
    banks = reports.bank_accounts(settings.db_path)
    bank_aliases = frozenset(banks["alias"])

    def day_values(valuation: Valuation, window, quotes: pd.DataFrame) -> Intraday:
        """The 1D rows of a valuation, in today's złoty with "Po inflacji" (the factor of that day)."""
        values = load_intraday(settings, valuation, window, quotes, key.estimate)
        if factor is not None and len(values.rows):
            values.rows[MOVES] *= float(factor.get(window.day, 1.0))
        return values

    def hour_values(valuation: Valuation):
        """1T or 1M every hour (D-097): the value of everything and of the investments (as `invested`), and what the
        rates changed; in today's złoty with "Po inflacji" (each moment by the factor of its day). None until the saved
        quotes reach back to the period start."""
        quotes, values = load_span_totals(settings, valuation, start, now, key.estimate,
                                          leave_out=frozenset() if only_banks else bank_aliases)
        if not quotes.ready or values.total.empty:
            return quotes, None
        return quotes, values if factor is None else values.restated(factor)

    _, wealth, _, _ = scaled(v, factor)
    # The investments (D-102, D-103): the portfolio without the bank accounts. Every tile but "Wartość portfela", and
    # the result chart, are about them; the value tile and chart keep the bank cash. With nothing but bank accounts
    # the whole stands in.
    vi, only_banks = _investments(v, frozenset(banks["id"]))

    def invested(intra: Intraday | None) -> Intraday | None:
        """The 1D rows without the bank accounts (D-102)."""
        if only_banks or not bank_aliases or intra is None:
            return intra
        return Intraday(intra.rows[~intra.rows["account"].isin(bank_aliases)], intra.missing)

    _, total, flows, _ = scaled(vi, factor)
    total = total.reindex(wealth.index, fill_value=0.0)
    window = total[total.index >= start]
    wealth_window = wealth[wealth.index >= start]
    # Today (D-063, D-067): the result of the last day, counted from midnight (the default) or by US sessions (with US
    # instruments held). When that day is not today the tooltip names it (no badge: the user found it noisy, D-067).
    tile = today_result(total, flows, market_days(v), by_us_session=state.by_us_session, now=now)
    shown_day = day_window(tile.day, by_us_session=state.by_us_session, now=now)
    day = shown_day if period == ONE_DAY else None
    # 1D is the tile's day (D-092), so its result ends where the tile's does: between two US sessions at the last one's
    # close, without this morning, which belongs to the next (D-124).
    last = period_end(end, day)
    day_quotes = load_day_quotes(settings, day, now) if day is not None else None
    whole_day = day_values(v, day, day_quotes) if day is not None else None
    intra = invested(whole_day)
    curve_all = whole_day.total if whole_day is not None else None
    curve = intra.total.reindex(curve_all.index, fill_value=0.0) if intra is not None else None
    # 1T and 1M (D-097): every hour, the market value pinned to the period's base close; None until the quotes
    # reach back to the start (the daily points meanwhile).
    hour_quotes, hours = hour_values(v) if hourly else (None, None)
    hcurve_all = pinned(hours.total, float(wealth_window.iloc[0])) if hours is not None else None
    market = hours.invested.reindex(hours.total.index, fill_value=0.0) if hours is not None else None
    hcurve = pinned(market, float(window.iloc[0])) if hours is not None else None
    # ------------------------------------------------------------------------------------------- KPIs
    # What the result is measured from: the close of the period's start, or the first deposit when the period reaches
    # back to it, so "Maks." is the whole profit (D-058, D-126). 1D is always measured from its base close.
    from_base = day is not None and tile.change is not None
    opening = float(window.iloc[0]) if from_base else opening_capital(total, flows, start)
    in_window = flows[(flows.index > start) & (flows.index <= last)].sum()
    # The curves within a day hold what was held at its end: only the deposits up to that day are in them.
    in_curve = flows[(flows.index > start) & (flows.index <= shown_day.day)].sum()
    result = float(total.asof(last)) - opening - in_window
    index = twr_index(total, flows)
    twr_period = tile.change[1] if from_base else period_return(index, start, last)
    contributed = flows.sum()

    # Every tile gets a sparkline over the selected period, so the tiles line up and read alike.
    cumulative_flows = flows.groupby(level=0).sum().reindex(total.index, fill_value=0.0).cumsum()
    span = (end - start).days

    def trend(series: pd.Series, decimals: int = 0) -> list[float]:
        if series.index.tz is not None and hourly:  # every hour (1T, 1M): a few points a day, no weekends
            return weekdays(series.resample(HOURLY_TREND[period]).last().dropna()).round(decimals).tolist()
        if series.index.tz is not None:  # within one day (1D)
            return series.resample(INTRADAY_TREND).last().dropna().round(decimals).tolist()
        return daily_trend(series[series.index >= start], span).round(decimals).tolist()

    daily_result = total - opening - (cumulative_flows - cumulative_flows.asof(start))
    period_result = daily_result
    # How far below the money put in the investments have been (D-049, D-102): (value - deposits) / deposits.
    uw = underwater(total, cumulative_flows, start)
    in_window_ratio = daily_ratio = uw.series[uw.series.index >= start].dropna()
    lowest = (f"min. {fmt_pct(uw.worst)} ({uw.day:%m.%Y})" if uw.worst is not None and uw.worst < 0
              else "nigdy poniżej wpłat" if uw.worst is not None else None)
    ratio_help = (G["profit_ratio"]
                  + (f" Najniżej {fmt_date(uw.day)}: {fmt_pct(uw.worst)}, czyli "
                     f"{fmt_money(uw.profit, decimals=0, signed=True)} względem wpłat." if uw.day is not None else "")
                  + (" Wpłaty i wartości w dzisiejszych złotych." if state.real else ""))
    # Currency gain or loss (D-059): what foreign holdings earned or lost on the NBP rate alone, day by day.
    # Live quotes change only the last day, so only that day is worked out again (D-111).
    gained = gains_history(key, part).with_last_day(vi) if on_history(key) else gains(vi)
    fx_daily = gained.fx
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
        period_result = curve - opening - in_curve
        fx_cumulative = intra.fx_part
        by_currency = (intra.rows[intra.rows["currency"] != "PLN"].groupby(["ts", "currency"])["fx_pln"].sum()
                       .unstack(fill_value=0.0))
        fx_by_currency = ((by_currency.iloc[-1] - by_currency.iloc[0]) if len(by_currency)
                          else pd.Series(dtype=float)).sort_values(key=abs, ascending=False)
        fx_total = float(fx_by_currency.sum())
        deposits = cumulative_flows.asof(day.day)
        contributed_ratio = (curve - deposits) / deposits if deposits > 0 else None
        in_window_ratio = contributed_ratio if contributed_ratio is not None else in_window_ratio
    deposits_hours = None
    if hcurve is not None:
        # Every hour (D-097): the curves from the hourly values; the deposits of a day enter at its first hour. The
        # tile numbers stay the daily ones: the value curve ends at today's valuation, and the currency curve (rates
        # at market, every hour) is pinned like it, from zero to the tile's amount at NBP rates, so it is measured
        # from the same base as "Wynik w okresie".
        paid = moment_flows(hcurve.index, flows).cumsum()
        period_result = hcurve - opening - paid
        fx_cumulative = pinned(hours.fx_part, 0.0, fx_total)
        deposits_hours = float(cumulative_flows.asof(start)) + paid
        in_window_ratio = ((hcurve - deposits_hours) / deposits_hours).where(deposits_hours > 0).dropna()

    # The tile shows the two currencies that mattered most as coloured badges; the help lists all of them.
    fx_badges = [(f"{currency} {_short(amount)}", float(amount)) for currency, amount in fx_by_currency.head(2).items()]
    fx_help = G["fx_result" if curve is None else "fx_result_day"] + "".join(
        f" {currency}: {fmt_money(amount, decimals=0, signed=True)}." for currency, amount in fx_by_currency.items())
    session, today, session_returns = tile.day, tile.change, tile.per_day
    today_badges = [(fmt_money(today[0], decimals=0, signed=True), today[0])] if today else []
    # The tile's sparkline (D-117): its day every 5 minutes, the curve of 1D (the same day, quotes and holdings), as the
    # result since the base close in the tile's terms. Without 5-minute quotes of that day (offline before a fetch, a
    # day older than the saved quotes) the sessions of the last month, as before.
    day_quoted = coverage(settings.db_path, shown_day.start, shown_day.end) is not None
    today_curve = curve if day_quoted else None
    if day_quoted and today is not None and curve is None:  # 1D has the curve already
        # The same sum as 1D's `curve` (`invested`), without laying out every row at every moment: on every new price.
        today_curve = load_day_total(settings, v, shown_day, load_day_quotes(settings, shown_day, now), key.estimate,
                                     leave_out=frozenset() if only_banks else bank_aliases)
        if factor is not None:  # "Po inflacji", like `day_values`
            today_curve = today_curve * float(factor.get(shown_day.day, 1.0))
    moves = day_moves(today_curve, total, flows, tile, shown_day.day) if today_curve is not None else None
    within_day = moves is not None and len(moves) > 1
    today_trend = (without_weekend(moves, shown_day.day) if within_day
                   else session_returns[session_returns.index > end - pd.Timedelta(days=30)]).round(5).tolist()
    course = "tej sesji" if state.by_us_session else "tego dnia"  # what the sparkline is the course of
    # Where today's result came from (D-088): positions without the currency move, bonds, currencies and the rest;
    # first the result without currencies, the number the user cares about most.
    sources = nominal_sources = gained.sources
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
    today_help = (breakdown + G["today"] + (G["today_us_session"] if state.by_us_session else G["today_calendar_day"])
                  + (f" Teraz widać sesję z {fmt_date(session)}." if session < end else "")
                  + (f" Wykres na kafelku: przebieg {course} co 5 minut." if within_day
                     else " Wykres na kafelku: wynik każdej sesji z ostatniego miesiąca.")
                  + (" Ceny na żywo ze strumienia." if live_at and state.streaming
                     else f" Ceny na żywo z {live_at.astimezone():%H:%M}." if live_at
                     else " Ceny z ostatnich pobranych notowań.")
                  + (" Kwota w dzisiejszych złotych." if state.real else "")
                  + (" " + G["us_estimate_on"] if key.estimate else ""))
    today_note = ("Wynik każdej sesji giełdy w USA w procentach (TWR), razem z ruchami walut i innych giełd od "
                  "poprzedniej sesji, bez wpłat i wypłat." if state.by_us_session else
                  "Wynik każdej sesji w procentach (TWR dnia), bez wpłat i wypłat. Dni bez notowań (weekendy, święta) "
                  "są pominięte.") + (f" Na kafelku: przebieg {course} co 5 minut." if within_day
                                      else " Na kafelku: ostatni miesiąc.")
    # The enlarged charts' "1D" (D-076): today every 5 minutes after the daily history, the same curves as the 1D
    # period. Computed only while a chart is open (`Kpi.series_today`), so live redraws do not pay for it. It takes the
    # valuation from the cache by its key: this view is kept for a while and must not keep old valuations with it.
    def today_curves():
        current, moment = cached_valuation(key, part), datetime.now(UTC)
        window_today = day_of(current, by_us_session=state.by_us_session, now=moment)
        if coverage(settings.db_path, window_today.start, window_today.end) is None:
            return None
        curves = day_values(current, window_today, load_day_quotes(settings, window_today, moment))
        return curves if len(curves.rows) else None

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
    nominal_opening = opening_capital(nominal_total, nominal_flows, start)
    if not only_banks:
        vs = compare(nominal_total, nominal_flows, index_usd, start, fx_daily=nominal_sources["fx"],
                     opening=nominal_opening)
    # 1D (D-091): the same shadow every 5 minutes, from the S&P 500's own moves since the start of the day and the
    # portfolio's currency moves at market rates, so the tile and both charts follow the day as it goes.
    if curve is not None and not only_banks:
        vs_day = compare_day(curve, index_day(day_quotes), intra.fx_part)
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
            fx_steps = hours.fx_move.reindex(hcurve.index).fillna(0.0)
            # In nominal złoty, as on daily data: the index is nominal (D-080). The hourly rows are in today's złoty
            # with "Po inflacji", so they are taken back first and the comparison is restated after (D-127).
            real = (pd.Series(1.0, index=market.index) if factor is None else
                    pd.Series(factor.reindex(moment_days(market.index)).fillna(1.0).to_numpy(), index=market.index))
            market_nominal = market / real
            first_result = float(nominal_total.asof(start)) - nominal_opening  # not zero on the first day only (D-126)
            vs_hours = compare(market_nominal, moment_flows(market.index, nominal_flows), level, market.index[0],
                               fx_daily=fx_steps / real, opening=float(market_nominal.iloc[0]) - first_result)
            if vs_hours is not None and factor is not None:
                real = real.reindex(vs_hours.gap.index)
                vs_hours = replace(vs_hours, gap=vs_hours.gap * real, shadow=vs_hours.shadow * real,
                                   growth=vs_hours.growth * real / float(real.iloc[0]))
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
            + (" w dzisiejszych złotych" if state.real else "")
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
            + (" w dzisiejszych złotych" if state.real else "")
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
            + (" w dzisiejszych złotych" if state.real else "")
            + f". W tym okresie Twój portfel bez wpływu walut zarobił {fmt_pct(vs.own_return)}, a S&P 500 "
              f"{fmt_pct(vs.index_return)} w dolarach."
            + (f" Stan na zamknięcie indeksu z {fmt_date(gap.index[-1])}." if gap.index[-1] < end else ""),
            trend=trend(gap), trend_water=True,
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
        if state.real:
            other = period_xirr(nominal_total, nominal_flows, first, end)
            other_text = f"nominalnie {fmt_pct(other)}" if other is not None else None
        elif cpi_factor is not None:
            other = period_xirr(total * cpi_factor.reindex(total.index).fillna(1.0),
                                flows * cpi_factor.reindex(flows.index).fillna(1.0).to_numpy(), first, end)
            other_text = f"realnie {fmt_pct(other)}" if other is not None else None
        # The sparkline: the same rate at the end of every step of the period; within one day the last month, day
        # by day, as it hardly moves in a day.
        since, freq = (end - MONTH, "D") if curve is not None else (start, trend_step(span))
        # Not in the first month after the first deposit: a few days' result on a yearly basis runs to thousands of
        # percent and would flatten the rest of the curve (D-139). A history under two months shows its last month.
        rate_from = min(total.ne(0).idxmax() + MONTH, end - MONTH)
        first_month_left_out = rate_from > since
        since = max(since, rate_from)
        history = xirr_history(total.iloc[:-1], flows[flows.index < end], first, freq, since)
        rates = pd.concat([history[history.index < end], pd.Series([rate], index=[end])])
        xirr_tile = Kpi(
            "Rocznie od początku", fmt_pct(rate), delta=other_text, delta_color="off", help=G["xirr_inception"],
            trend=daily_trend(rates, span).round(4).tolist(), trend_kind="pct", trend_water=True, series=rates,
            series_start=since,
            series_note="Roczny zwrot (XIRR) od pierwszej wpłaty do końca każdego "
                        + ("dnia" if freq == "D" else "tygodnia")
                        + ". Nie zależy od wybranego okresu: zmienia się tylko z wynikiem i wpłatami."
                        + (" Bez pierwszego miesiąca: wynik kilku dni w skali roku nic jeszcze nie mówi."
                           if first_month_left_out else ""))
    deposits_shown = float(cumulative_flows.asof(shown_day.day))  # in the curves within a day, as `in_curve`
    moments = curve is not None or hcurve is not None  # the curves are moments, not days
    before_shown = pd.Series(dtype=float) if moments else fx_cumulative[fx_cumulative.index <= shown_day.base]
    fx_before_shown = float(before_shown.iloc[-1]) if len(before_shown) else 0.0
    every = ("co 5 minut." if curve is not None else "dzień po dniu, w wybranym okresie co godzinę."
             if hcurve is not None else "dzień po dniu.")
    # The daily check (D-092): value, today, the period's result and the S&P 500; then currencies, the money put in,
    # profit vs deposits and the annual rate from the first day (D-095). Two rows of four, so every label stays
    # readable.
    tiles = [
        Kpi("Wartość portfela", fmt_money_compact(wealth.iloc[-1]),
            delta=fmt_money_compact(float(wealth.asof(last)) - wealth_window.iloc[0]).replace("−", "-"),
            help="Wartość wszystkich rachunków, razem z gotówką w bankach. Pod spodem przyrost wartości w wybranym "
                 "okresie, razem z wpłatami i zmianami sald w bankach (procent byłby mylący przy małej wartości "
                 "początkowej). Pozostałe kafelki liczą tylko inwestycje, bez kont bankowych.",
            trend=trend(curve_all if curve_all is not None else hcurve_all if hcurve_all is not None else wealth),
            series=curve_all if curve_all is not None else wealth, series_start=start,
            series_today=from_today(lambda c: c.total, hcurve_all),
            series_note=f"Wartość wszystkich rachunków, razem z kontami bankowymi, {unit}, {every}"),
        Kpi("Dzisiaj", fmt_pct(today[1], 2) if today else "–",
            delta=None if today else "brak poprzedniej sesji", delta_color="off", badges=today_badges,
            help=today_help, trend=today_trend, trend_kind="pct", trend_water=True, series=session_returns,
            series_start=start, series_note=today_note),
        Kpi("Wynik w okresie", fmt_money(result, decimals=0, signed=True),
            delta=f"{fmt_pct(twr_period)} TWR" + (" realnie" if state.real else ""),
            help=G["result_period"],
            trend=trend(period_result), trend_water=True,
            series=period_result if curve is not None else daily_result[daily_result.index >= start],
            series_today=from_today(lambda c: invested(c).total - opening - in_curve, period_result),
            series_note="Zysk lub strata inwestycji od początku wybranego okresu, bez wpłat i wypłat i bez kont "
                        "bankowych. Inny okres wybierzesz nad kafelkami."),
        market_tile,
        Kpi("Wynik na walutach", fmt_money(fx_total, decimals=0, signed=True) if len(fx_by_currency) else "–",
            delta=None if fx_badges else "brak walut obcych", delta_color="off", badges=fx_badges, help=fx_help,
            trend=trend(fx_cumulative), trend_water=True,
            series=fx_cumulative,
            series_today=None if hcurve is not None else from_today(lambda c: fx_before_shown + invested(c).fx_part),
            series_note="Zysk (+) lub strata (−) na samych kursach walut, narastająco od początku okresu: wartość "
                        + ("w walucie razy zmiana kursu rynkowego, co 5 minut." if curve is not None
                           else "w walucie razy zmiana kursu rynkowego, co godzinę; koniec to kwota z kafelka, z "
                                "kursów NBP." if hcurve is not None
                           else "w walucie razy zmiana kursu NBP, dzień po dniu.")),
        Kpi("Wpłacony kapitał", fmt_money_compact(contributed), delta_color="off",
            delta=fmt_money_compact(in_window) + " w okresie" if in_window else None,
            help=G["contributed"] + (" Każda wpłata przeliczona na dzisiejsze złote." if state.real else ""),
            trend=trend(pd.Series(contributed, index=curve.index) if curve is not None
                        else deposits_hours if deposits_hours is not None else cumulative_flows),
            series=cumulative_flows, series_start=start,
            series_note="Suma wpłat minus wypłaty na inwestycje (XTB, obligacje), narastająco. Salda kont bankowych "
                        "się nie liczą.",
            series_today=from_today(lambda c: pd.Series(deposits_shown, index=c.total.index), deposits_hours)),
        Kpi("Zysk do wpłat", fmt_pct(uw.current) if uw.current is not None else "–",
            delta=lowest, delta_color="off", help=ratio_help,
            trend=trend(in_window_ratio, 4),
            trend_kind="pct", trend_water=True, series=in_window_ratio if curve is not None else daily_ratio,
            series_today=(from_today(lambda c: (invested(c).total - deposits_shown) / deposits_shown, in_window_ratio)
                          if deposits_shown > 0 else None),
            series_note="(Wartość inwestycji − wpłaty) / wpłaty, dzień po dniu, bez kont bankowych. Poniżej zera "
                        "inwestycje były warte mniej niż wpłacone na nie pieniądze."),
        xirr_tile,
    ]

    # ------------------------------------------------------------------------------------- main chart
    # One chart (D-092): the result in the period by default, or the value with deposits; the S&P 500 shadow on
    # request.
    in_unit = unit[0].upper() + unit[1:]
    live_note = (" Dzisiejsza wartość na żywo." if live_at and state.streaming
                 else f" Dzisiejsza wartość na żywo: ceny z {live_at.astimezone():%H:%M}." if live_at else "")
    if key.estimate:
        live_note += " ETF-y z Europy po zamknięciu giełdy szacowane z USA."
    if day is None:
        span = f"od {window.index[0]:%d.%m.%Y} do {end:%d.%m.%Y}" + (" co godzinę" if hcurve is not None else "")
        hourly_help = " " + G["hourly"] if hcurve is not None else ""
        headings = {
            VALUE: ("Wartość portfela", f"{in_unit}, {span}, razem z wpłatami i kontami bankowymi.{live_note}",
                    G["portfolio_value"] + hourly_help),
            RESULT: ("Wynik w okresie",
                     f"{in_unit}: zysk lub strata inwestycji {span}, bez wpłat i wypłat.{live_note}",
                     G["result_period"] + hourly_help),
        }
    else:
        flat = f" Bez notowań w ciągu dnia (linia płaska): {', '.join(intra.missing)}." if intra.missing else ""
        span = f"{fmt_date(day.day)} co 5 minut, względem zamknięcia {fmt_date(day.base)}"
        headings = {
            VALUE: ("Wartość portfela", f"{in_unit}, razem z kontami bankowymi, {span}.{live_note}{flat}",
                    G["intraday"]),
            RESULT: ("Wynik w okresie", f"{in_unit}: zysk lub strata inwestycji {span}.{live_note}{flat}",
                     G["result_period"] + " " + G["intraday"]),
        }
    # The S&P 500 as a reference: the shadow portfolio of the market tile (D-085, D-090); in 1D its 5-minute version
    # (D-091). The hover adds each line's return since the period start (D-092): TWR on daily data; within a day the
    # result over the base close. "Wynik" is the investments' (D-103); on "Wartość" the shadow holds the same bank
    # balances as the portfolio, so both lines are the whole wealth and their gap is still the tile's (D-102).
    base = opening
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
        grown = float(index.asof(start)) if start > index.index[0] else 1.0  # as `period_return`
        result_pct = (index / grown - 1).reindex(result_series.index)
        if vs is not None:
            growth = vs.growth
            if factor is not None:  # one złoty of the shadow in today's złoty, over its first day's
                growth = growth * factor.reindex(growth.index).fillna(1.0) / float(factor.asof(start))
            scale = factor.reindex(vs.shadow.index).fillna(1.0) if factor is not None else 1.0
            shadow = vs.shadow * scale
            shadow_value = (vs.shadow + bank_nominal.reindex(vs.shadow.index)) * scale
            paid = (cumulative_flows - cumulative_flows.asof(start)).reindex(shadow.index).ffill()
            shadow_result = shadow - base - paid
            shadow_pct = growth - 1
    else:
        result_series = period_result
        result_pct = period_result / base if base else None
        if vs_day is not None:
            # Both start from the portfolio's first point of the day; the result is measured like the portfolio's.
            shadow = vs_day.shadow
            shadow_value = shadow + (curve_all - curve)
            shadow_result = shadow - base - in_curve
            shadow_pct = shadow_result / base if base else None
    missing_index = (" Brak dzisiejszych notowań S&P 500: pobierają się razem z notowaniami Twoich instrumentów."
                     if day is not None else
                     " Brak notowań S&P 500 w tym okresie; pobierz je na stronie Dane rynkowe.")

    mode = state.mode

    def draw(measure: str, with_index: bool) -> go.Figure:
        if measure == VALUE and day is None:
            fig = area_total(hcurve_all if hcurve_all is not None else wealth_window, name="Portfel", mode=mode,
                             height=340, reference=shadow_value if with_index else None, reference_name=INDEX_NAME,
                             pct=result_pct, reference_pct=shadow_pct)
        elif measure == VALUE:
            wealth_base = float(wealth_window.iloc[0])
            fig = intraday_chart(curve_all, baseline=wealth_base, until=day.until, mode=mode, height=340,
                                 baseline_label=f"Zamknięcie {day.base:%d.%m}: {fmt_money(wealth_base, decimals=0)}",
                                 reference=shadow_value if with_index else None, reference_name=INDEX_NAME)
        else:
            fig = result_chart(result_series, mode=mode, height=340, reference=shadow_result if with_index else None,
                               reference_name=INDEX_NAME, until=day.until if day else None, pct=result_pct,
                               reference_pct=shadow_pct)
        # What the chart shows: a new period, unit or measure resets its zoom; live redraws keep it (D-072).
        return fig.update_layout(uirevision=f"{period}|{state.real}|{measure}|{with_index}")

    return Headline(
        tiles=tiles, headings=headings, has_index=shadow is not None, missing_index=missing_index,
        day_without_quotes=day is not None and not day_quoted,  # the shown day is 1D's then
        hours_missing=hourly and hcurve is None, draw=draw,
    )


# ---------------------------------------------------------------------------------------------------- positions


def positions_view(settings: Settings, state: PageState, key: LiveKey, now: datetime | None = None) -> pd.DataFrame:
    """The rows of the holdings table as of `now`, largest first; from memory when nothing has changed."""
    now = now or datetime.now(UTC)
    return _positions(_view_key(settings, state, key, None, now, headline=False), state, key, now)


@st.cache_resource(show_spinner=False, max_entries=4)
def _positions(view_key: str, _state: PageState, _key: LiveKey, _now: datetime) -> pd.DataFrame:
    return compute_positions(_state, _key, _now)


def compute_positions(state: PageState, key: LiveKey, now: datetime) -> pd.DataFrame:
    v, end = cached_valuation(key, state.part), state.end
    level = price_level(key, v.total.index) if state.real else None
    factor = level.factor if level else None
    daily, total, flows, _ = scaled(v, factor)
    history = positions_history(key, state.part, state.real) if on_history(key) else positions_base(v, factor)
    last_day = daily[(daily["date"] == end) & (daily["kind"] == "position")]
    holdings = last_day.groupby(["account", "symbol", "name", "asset_class", "currency"], as_index=False).agg(
        qty=("qty", "sum"), price=("price", "last"), value=("value_pln", "sum")
    )
    held = last_day.groupby(["account", "symbol"])[["value_local", "value_pln"]].sum()
    keys = list(zip(holdings["account"], holdings["symbol"], strict=True))

    def per_position(values) -> list:
        return [values.get(position) for position in keys]

    holdings["cost"] = per_position(history.cost)
    holdings["pnl"] = holdings["value"] - holdings["cost"]
    # The result % is the move of the instrument in its own currency, without the currency rate (the user's choice);
    # the amount stays in PLN. Nominal, also with "Po inflacji". An unknown or non-positive cost gives "–".
    holdings["pnl_pct"] = per_position(local_results(held["value_local"], history.local_cost))
    holdings["share"] = holdings["value"] / total.iloc[-1]
    # Today per position (the same day and base close as the "Dzisiaj" tile): the change of one unit's price in its
    # own currency, without the currency rate.
    tile = today_result(total, flows, market_days(v), by_us_session=state.by_us_session, now=now)
    holdings["today"] = per_position(position_day_returns(daily, tile.base, min(tile.day, end)))
    # The 90-day trend is the result (value minus the cost of the lots held that day), so a purchase
    # does not bend the line (D-054).
    trends = history.trends.with_today(held["value_pln"])
    holdings["trend"] = [trends.get(position, []) for position in keys]
    holdings["asset_class"] = holdings["asset_class"].map(ASSET_CLASS_LABELS).fillna(holdings["asset_class"])
    return holdings.sort_values("value", ascending=False)
