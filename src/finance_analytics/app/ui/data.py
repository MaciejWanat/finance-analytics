"""Shared page data: guard states and the cached valuation used by analysis pages."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from finance_analytics import reports
from finance_analytics.config import Settings
from finance_analytics.market.feed import fx_trading, markets_active
from finance_analytics.market.intraday import quote_lookup, read_intraday
from finance_analytics.market.intraday import version as intraday_version
from finance_analytics.market.live import read_live
from finance_analytics.portfolio.appraisal import Appraisal, appraisal_version, appraise_all
from finance_analytics.portfolio.benchmark import (
    BENCHMARK_CURRENCY,
    BENCHMARK_TICKER,
    INTRADAY_TICKER,
    IndexToNow,
    index_in_pln,
    index_to_now,
)
from finance_analytics.portfolio.estimate import (
    KEPT_DAYS,
    Twin,
    apply_factors,
    estimated_quotes,
    past_factors,
    prices_now,
)
from finance_analytics.portfolio.intraday import (
    DayWindow,
    Intraday,
    Span,
    SpanTotals,
    by_us_day,
    day_total,
    day_window,
    intraday_values,
    moment_days,
    span_totals,
    span_values,
    span_window,
)
from finance_analytics.portfolio.net_worth import (
    NetWorth,
    load_wealth,
    value_net_worth,
    wealth_version,
    with_appraisals,
)
from finance_analytics.portfolio.slicing import Slice, slice_live, slice_valuation
from finance_analytics.portfolio.today import today_result
from finance_analytics.portfolio.valuation import (
    MODEL_VERSION,
    NO_RATES,
    Valuation,
    apply_live,
    data_version,
    load_inputs,
    market_days,
    value_portfolio,
)
from finance_analytics.preferences import Preferences, PreferencesError, load_preferences
from finance_analytics.sources.instruments import is_hedged
from finance_analytics.sources.sync import rows_due
from ui.components import empty_state
from ui.glossary import G
from ui.saved_rows import sync_edited_files
from ui.theme import ASSET_CLASS_LABELS, OTHER_LABEL, Mode, asset_class_colors, color_map

RANGES = ["1D", "1T", "1M", "3M", "YTD", "1R", "3L", "Maks."]
ONE_DAY = "1D"  # the day of the "Dzisiaj" tile, every 5 minutes (D-070)
HOURLY_RANGES = ("1T", "1M")  # every hour, from the hourly bars (D-097)
# Sparkline points of the hourly ranges: a few per day is all a tile's width shows.
HOURLY_TREND = {"1T": "2h", "1M": "6h"}
DAILY_POINTS_DAYS = 14  # a period this short (1T) gets daily composition bars, not weekly (D-078)
DAILY_TREND_DAYS = 366  # a period up to this long (1R) gets daily points in sparklines, a longer one weekly (D-139)
# The portfolio filter of Portfel (D-085, D-087): asset classes and instruments, kept in the session.
FILTER_CLASSES = "filter_classes"
FILTER_SYMBOLS = "filter_symbols"
# True while the whole app script runs (main.py); a fragment's own timer run sees False (D-069).
FULL_RUN = "full_app_run"
# Ways to split the portfolio into parts: "Alokacja dziś" on Portfel, the composition history on Zwroty (D-092).
BREAKDOWNS = {"Klasa aktywów": "asset_class", "Rachunek": "account", "Instrument": "symbol", "Waluta": "currency"}
MAX_PARTS = 8  # the palette's eight colours; past them the smallest parts fold into "Inne"


def part_labels(rows: pd.DataFrame, column: str) -> pd.Series:
    """The part each valuation row belongs to: its value in `column`, asset classes by their Polish name."""
    if column == "asset_class":
        return rows[column].map(ASSET_CLASS_LABELS).fillna(rows[column])
    return rows[column]


@dataclass(frozen=True)
class Composition:
    """The portfolio's value per part: one column per part, at most `MAX_PARTS`, each with its colour."""

    wide: pd.DataFrame  # value in PLN, one row per day, one column per part in `parts` order
    parts: list[str]  # alphabetical, so a colour follows its part; "Inne" last when parts were folded
    colors: dict[str, str]
    column: str  # the valuation column the parts come from

    @property
    def today(self) -> pd.Series:
        """The value of each part on the last day, largest first; the folded "Inne" last, whatever its size."""
        latest = self.wide.iloc[-1][self.parts].sort_values(ascending=False)
        return pd.concat([latest.drop(OTHER_LABEL, errors="ignore"), latest.filter([OTHER_LABEL])])

    def fold(self, rows: pd.DataFrame, index: str) -> pd.DataFrame:
        """Other valuation rows (e.g. the 5-minute rows of 1D, `index="ts"`) split into the same parts, the rest of
        them in "Inne"."""
        wide = (rows.assign(part=part_labels(rows, self.column))
                .pivot_table(index=index, columns="part", values="value_pln", aggfunc="sum").fillna(0.0))
        if OTHER_LABEL in self.parts:
            named = [p for p in self.parts if p != OTHER_LABEL]
            wide[OTHER_LABEL] = wide.drop(columns=named, errors="ignore").sum(axis=1)
        return wide.reindex(columns=self.parts, fill_value=0.0)


def composition(daily: pd.DataFrame, column: str, mode: Mode, *, only_today: bool = False) -> Composition:
    """The daily valuation rows split by `column` (a value of `BREAKDOWNS`). Past `MAX_PARTS`, the parts largest on
    the last day stay and the rest fold into "Inne". Asset classes keep a fixed colour per class (D-040); other parts
    take the palette in alphabetical order, so a colour follows its part, never its rank. `only_today`: just the last
    day, with the same parts and colours as the whole history has."""
    labels = part_labels(daily, column)
    rows = daily.assign(part=labels)
    if only_today:
        rows = rows[rows["date"] == rows["date"].max()]
    wide = rows.pivot_table(index="date", columns="part", values="value_pln", aggfunc="sum").fillna(0.0)
    if only_today:  # parts no longer held keep their place, so the others keep their colours
        wide = wide.reindex(columns=sorted(labels.dropna().unique()), fill_value=0.0)
    latest = wide.iloc[-1].sort_values(ascending=False)
    parts = sorted(latest.index)
    if len(parts) > MAX_PARTS:
        kept = sorted(p for p in latest.index[: MAX_PARTS - 1] if p != OTHER_LABEL)
        wide[OTHER_LABEL] = wide.drop(columns=kept).sum(axis=1)
        wide, parts = wide[kept + [OTHER_LABEL]], kept + [OTHER_LABEL]
    if column == "asset_class":
        colors = asset_class_colors(mode)
    else:
        colors = color_map([p for p in parts if p != OTHER_LABEL], mode)
    return Composition(wide=wide, parts=parts, colors=colors, column=column)


def period_end(end: pd.Timestamp, day: DayWindow | None) -> pd.Timestamp:
    """The last day of a period: `end`, the last day of the data, or in 1D (`day`, from `one_day`) the last one that
    counts towards the "Dzisiaj" tile. Between two US sessions that is the last session, not this morning (D-124)."""
    return end if day is None or day.last is None else min(day.last, end)


def period_start(
    period: str, first: pd.Timestamp, end: pd.Timestamp, *, day_base: pd.Timestamp | None = None
) -> pd.Timestamp:
    """First day of a period ending at `end`, never before the data starts. "1D" starts at `day_base`, the close
    the "Dzisiaj" tile is measured from (`one_day`), or the day before `end`."""
    if period == ONE_DAY:
        return max(day_base if day_base is not None else end - pd.Timedelta(days=1), first)
    start = {
        "1T": end - pd.Timedelta(days=7),
        "1M": end - pd.DateOffset(months=1),
        "3M": end - pd.DateOffset(months=3),
        "YTD": pd.Timestamp(end.year, 1, 1) - pd.Timedelta(days=1),  # measured from last year's close
        "1R": end - pd.DateOffset(years=1),
        "3L": end - pd.DateOffset(years=3),
        "Maks.": first,
    }[period]
    return max(start, first)


def trend_step(days: int) -> str:
    """How often a sparkline of daily data over `days` has a point (D-139)."""
    return "D" if days <= DAILY_TREND_DAYS else "W-FRI"


def daily_trend(series: pd.Series, days: int, how: str = "last") -> pd.Series:
    """Sparkline points of daily data over a period of `days` (D-139): every weekday up to a year, then one a week
    (`how`: which value of the week). A tile is about 200 px wide, so fewer points than that draw visible corners.
    Without weekends, like the hourly periods; the first and the last day always stay: the start and today."""
    step = trend_step(days)
    if step != "D":
        return getattr(series.resample(step), how)().dropna()
    series = series.dropna()
    keep = np.asarray(series.index.day_of_week < 5).copy()
    keep[:1] = keep[-1:] = True
    return series[keep]


def require_database(settings: Settings) -> None:
    """Stop the page with instructions when the local database does not exist yet. Reads the files in again first when
    a row dated in the future was skipped and its day has come (D-154): every page counts it from that day."""
    if not settings.db_path.exists():
        empty_state(
            "Brak lokalnej bazy danych",
            f"Aplikacja nie znalazła bazy w katalogu danych `{settings.data_dir}`. Utwórz ją jednym poleceniem:",
            icon=":material/database:",
            steps=["W terminalu, w katalogu projektu, uruchom `fa init`.", "Odśwież tę stronę."],
        )
        st.stop()
    sync_edited_files(settings, rows_due(settings))


def require_valued_data(settings: Settings, purpose: str) -> None:
    """Show the right empty state and stop the page if there is nothing to value yet."""
    require_database(settings)
    if reports.accounts_overview(settings.db_path).empty:
        empty_state(
            "Nie ma jeszcze danych do pokazania",
            f"Po zaimportowaniu historii konta z XTB albo dodaniu obligacji zobaczysz tu {purpose}.",
            icon=":material/upload_file:",
            steps=[
                "W xStation wyeksportuj historię konta: powstanie folder z podfolderami kont.",
                "Zaimportuj go na stronie **Importy** albo poleceniem `fa import xtb <folder>`.",
                "Obligacje skarbowe dodasz na stronie **Obligacje**.",
            ],
        )
        st.page_link("views/imports.py", label="Przejdź do importu", icon=":material/arrow_forward:")
        st.stop()
    with closing(sqlite3.connect(settings.db_path)) as conn:
        has_prices = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0] > 0
        # Bonds are valued without market data (D-026); prices matter only once there are positions.
        has_positions = conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0] > 0
    if has_positions and not has_prices:
        online = load_preferences(settings).online
        empty_state(
            "Brakuje cen i kursów walut",
            "Do wyceny w PLN potrzebne są notowania instrumentów i kursy NBP. Pobierz je jednym kliknięciem "
            "na stronie Dane rynkowe"
            + ("." if online else " (w trybie offline to jednorazowe pobranie; aplikacja sama nic nie pobiera)."),
            icon=":material/candlestick_chart:",
        )
        st.page_link("views/market.py", label="Przejdź do danych rynkowych", icon=":material/arrow_forward:")
        st.stop()


# How often live fragments redraw while markets are quiet (D-071): prices stand still, only rates may move.
FX_ONLY_REDRAW_SECONDS = 60  # no exchange in session, currencies trade (weekday nights)
CLOSED_REDRAW_SECONDS = 300  # nothing trades (weekends): only the clock moves (the 1D axis, a new day)


def live_every(preferences: Preferences, now: datetime | None = None) -> timedelta | None:
    """The redraw interval of live fragments: the user's setting while some exchange is in session (pre- and
    post-market included), slower while only currencies trade or nothing does, so a quiet page costs almost
    nothing (D-071). None offline: nothing changes by itself."""
    if not preferences.online:
        return None
    now = now or datetime.now(UTC)
    if markets_active(now):
        return timedelta(seconds=preferences.redraw_seconds)
    quiet = FX_ONLY_REDRAW_SECONDS if fx_trading(now) else CLOSED_REDRAW_SECONDS
    return timedelta(seconds=max(preferences.redraw_seconds, quiet))


# The history, valued once per data version and day without live quotes (D-071). A resource, not data: it is
# read-only for its users (`apply_live` copies what it changes), so it is not copied on every live redraw.
@st.cache_resource(show_spinner=False, max_entries=2)
def _history(db_path: str, version: tuple, today: date, model: int) -> Valuation:
    return value_portfolio(load_inputs(Path(db_path)), today)


@dataclass(frozen=True)
class Estimate:
    """"Estymacja z USA" (D-113) as a part of the key: the past days' factors, named by their digest. Today's estimated
    prices are among the key's live prices."""

    digest: str
    factors: pd.DataFrame = field(repr=False, compare=False)  # day x ticker (`estimate.past_factors`)
    twins: tuple[Twin, ...] = field(repr=False, compare=False)


# The history with the past days corrected (D-113); read-only like the real one.
@st.cache_resource(show_spinner=False, max_entries=1)
def _estimated_history(db_path: str, version: tuple, today: date, model: int, digest: str,
                       _estimate: Estimate) -> Valuation:
    return apply_factors(_history(db_path, version, today, model), _estimate.factors)


def _base(db_path: str, version: tuple, today: date, model: int, estimate: Estimate | None) -> Valuation:
    """What live quotes are put on: the history, as it was or estimated."""
    if estimate is None:
        return _history(db_path, version, today, model)
    return _estimated_history(db_path, version, today, model, estimate.digest, estimate)


# Live quotes change the key every few seconds (D-069): keep only the latest valuations in memory, shared and read-only
# like the history (D-111). Each one is the cached history with the quotes put on its last day (D-071); only where that
# shortcut could differ is the whole history valued again.
@st.cache_resource(show_spinner=False, max_entries=2)
def _valuation(db_path: str, version: tuple, today: date, live: tuple, model: int, digest: str | None,
               _estimate: Estimate | None) -> Valuation:
    live_prices, live_fx = (dict(part) for part in live)
    fast = apply_live(_base(db_path, version, today, model, _estimate), live_prices, live_fx)
    if fast is not None:
        return fast
    whole = value_portfolio(load_inputs(Path(db_path)), today, live_prices=live_prices, live_fx=live_fx)
    return apply_factors(whole, _estimate.factors) if _estimate else whole


def _keep(key: str) -> None:
    """Copy a filter widget's value to its session key: Streamlit forgets a widget's state on a page that does not
    draw it, the copy survives a visit to another page."""
    st.session_state[key] = list(st.session_state[f"_{key}"])


def _clear_filter() -> None:
    for key in (FILTER_CLASSES, FILTER_SYMBOLS):
        st.session_state[key] = []


def filter_text(part: Slice) -> str:
    """'Akcje, ETF · NVDA.US' for the tooltip of an active filter."""
    classes = [ASSET_CLASS_LABELS.get(c, c) for c in ASSET_CLASS_LABELS if c in part.classes]
    classes += sorted(c for c in part.classes if c not in ASSET_CLASS_LABELS)
    return " · ".join(text for text in (", ".join(classes), ", ".join(sorted(part.symbols))) if text)


def portfolio_filter(settings: Settings) -> Slice:
    """The "Filtr" popover of Portfel (D-085, D-087): asset classes and instruments, OR within a field, AND between.
    Returns the part it keeps; empty: everything. While it is on, the button shows how many items it keeps and
    its tooltip names them."""
    options = reports.filter_options(settings.db_path) if settings.db_path.exists() else pd.DataFrame()
    if options.empty:
        return Slice()
    present = set(options["asset_class"])
    classes = [c for c in ASSET_CLASS_LABELS if c in present] + sorted(present - set(ASSET_CLASS_LABELS))
    chosen = [c for c in st.session_state.get(FILTER_CLASSES, []) if c in classes]
    offered = options[options["asset_class"].isin(chosen)] if chosen else options
    names = dict(zip(offered["symbol"], offered["name"], strict=True))
    picked = [s for s in st.session_state.get(FILTER_SYMBOLS, []) if s in names]
    st.session_state[FILTER_CLASSES], st.session_state[FILTER_SYMBOLS] = chosen, picked
    st.session_state[f"_{FILTER_CLASSES}"], st.session_state[f"_{FILTER_SYMBOLS}"] = chosen, picked
    part = Slice(frozenset(chosen), frozenset(picked))
    # A narrow button: the count on it, what it keeps in its tooltip.
    label = f"Filtr ({len(chosen) + len(picked)})" if part.active else "Filtr"
    with st.popover(label, icon=":material/filter_alt:", type="primary" if part.active else "secondary",
                    use_container_width=False, help=f"Tylko: {filter_text(part)}" if part.active else None):
        st.multiselect("Klasa aktywów", classes, key=f"_{FILTER_CLASSES}", on_change=_keep, args=(FILTER_CLASSES,),
                       format_func=lambda c: ASSET_CLASS_LABELS.get(c, c), placeholder="Wszystkie",
                       help=G["portfolio_filter"])
        st.multiselect("Instrument", list(names), key=f"_{FILTER_SYMBOLS}", on_change=_keep, args=(FILTER_SYMBOLS,),
                       format_func=lambda s: s if names[s] == s else f"{s} · {names[s]}", placeholder="Wszystkie")
        if part.active:
            st.button("Wyczyść filtr", icon=":material/filter_alt_off:", on_click=_clear_filter,
                      use_container_width=True)
    return part


# The filtered part of the history, once per data version: read-only like the history, live quotes are put on it.
@st.cache_resource(show_spinner=False, max_entries=2)
def _sliced_history(db_path: str, version: tuple, today: date, model: int, digest: str | None, classes: tuple,
                    symbols: tuple, _estimate: Estimate | None) -> Valuation:
    return slice_valuation(_base(db_path, version, today, model, _estimate),
                           Slice(frozenset(classes), frozenset(symbols)))


@st.cache_resource(show_spinner=False, max_entries=2)
def _sliced(db_path: str, version: tuple, today: date, live: tuple, model: int, digest: str | None, classes: tuple,
            symbols: tuple, _estimate: Estimate | None) -> Valuation:
    whole = _valuation(db_path, version, today, live, model, digest, _estimate)
    kept = _sliced_history(db_path, version, today, model, digest, classes, symbols, _estimate)
    return slice_live(whole, Slice(frozenset(classes), frozenset(symbols)),
                      _base(db_path, version, today, model, _estimate), kept, *(dict(quotes) for quotes in live))


@dataclass(frozen=True)
class LiveKey:
    """What a valuation depends on: the key of its cache, and of everything computed from it."""

    db_path: str
    version: tuple  # `data_version`
    today: date
    live: tuple  # the live prices and rates used, sorted
    model: int = MODEL_VERSION
    estimate: Estimate | None = None  # "Estymacja z USA" (D-113); None: reality

    @property
    def digest(self) -> str | None:
        return self.estimate.digest if self.estimate else None

    @property
    def history(self) -> tuple:
        """The key of what live quotes do not change."""
        return self.db_path, self.version, self.today, self.model, self.digest


def live_key(settings: Settings, *, live: bool = True, estimate: bool = False) -> tuple[LiveKey, datetime | None]:
    """The key of the valuation as of now, and when its newest live quote came (None without live quotes). `estimate`:
    with the European ETFs moved by their US twins after Europe closes (D-113)."""
    live_prices, live_fx, live_at = {}, {}, None
    if live and load_preferences(settings).online:
        live_prices, live_fx, live_at = read_live(settings.db_path)
    version, today, layer = data_version(settings.db_path), date.today(), None
    if estimate:
        layer, prices = _estimate(settings, version, today, live_prices)
        live_prices = {**live_prices, **prices}
    quotes = (tuple(sorted(live_prices.items())), tuple(sorted(live_fx.items())))
    return LiveKey(str(settings.db_path), version, today, quotes, estimate=layer), live_at


@dataclass(frozen=True)
class Twins:
    """The European ETFs of the portfolio and what "Estymacja z USA" can do with them (D-113)."""

    pairs: tuple[Twin, ...]  # with a twin and a known price currency, ever held
    held: tuple[Twin, ...]  # of them, those held now
    without: tuple[str, ...]  # held ETFs listed in Europe without a twin
    closes: dict[str, pd.Series] = field(repr=False, compare=False)  # ticker -> its saved closes of the last weeks


@st.cache_resource(show_spinner=False, max_entries=2)
def _twins(db_path: str, version: tuple, today: date) -> Twins:
    etfs = reports.european_etfs(Path(db_path))
    known = etfs[etfs["twin"].notna() & etfs["ticker"].notna() & etfs["currency"].notna()]
    pairs = {row.symbol: Twin(row.symbol, row.ticker, row.currency, row.twin, is_hedged(row.symbol, row.name))
             for row in known.itertuples(index=False)}
    held = set(etfs.loc[etfs["held"] == 1, "symbol"])
    closes = reports.saved_closes(Path(db_path), sorted({t.ticker for t in pairs.values()}),
                                  today - timedelta(days=KEPT_DAYS + 14))
    return Twins(
        pairs=tuple(pairs.values()), held=tuple(t for s, t in pairs.items() if s in held),
        without=tuple(etfs.loc[(etfs["held"] == 1) & etfs["twin"].isna(), "symbol"]),
        closes={ticker: group.set_index("date")["close"] for ticker, group in closes.groupby("ticker")},
    )


def portfolio_twins(settings: Settings) -> Twins:
    """The ETFs "Estymacja z USA" is about, once per data version."""
    return _twins(str(settings.db_path), data_version(settings.db_path), date.today())


def twins_quoted(settings: Settings, twins: Twins) -> bool:
    """Whether any US twin has a saved quote to estimate from."""
    now = datetime.now(UTC)
    with quote_lookup(settings.db_path) as lookup:
        return any(lookup(twin.twin, now) is not None for twin in twins.held)


# Past days change only with a fetch of bars or new closes; `quotes` (`intraday.version`) and `version` say so.
@st.cache_resource(show_spinner=False, max_entries=2)
def _past_estimate(db_path: str, version: tuple, today: date, quotes: tuple) -> Estimate:
    twins = _twins(db_path, version, today)
    days = pd.date_range(end=pd.Timestamp(today) - pd.Timedelta(days=1), periods=KEPT_DAYS, freq="D")
    with quote_lookup(Path(db_path)) as lookup:
        factors = past_factors(twins.pairs, days, {t: s.index for t, s in twins.closes.items()},
                               datetime.now().astimezone().tzinfo, lookup)
    named = repr((list(factors.columns), factors.index.tolist(), factors.to_numpy().tolist()))
    return Estimate(hashlib.sha256(named.encode()).hexdigest(), factors, twins.pairs)


def _estimate(settings: Settings, version: tuple, today: date, live_prices: dict) -> tuple[Estimate, dict[str, float]]:
    """The estimate of the past days, and today's estimated prices."""
    db_path, now = str(settings.db_path), datetime.now(UTC)
    past = _past_estimate(db_path, version, today, intraday_version(settings.db_path, settled(now)))
    last = {ticker: (closes.index[-1], float(closes.iloc[-1]))
            for ticker, closes in _twins(db_path, version, today).closes.items()}
    with quote_lookup(settings.db_path) as lookup:
        return past, prices_now(past.twins, now, live_prices, last, lookup)


def cached_valuation(key: LiveKey, part: Slice) -> Valuation:
    """The valuation of `part` under `key`. Shared between pages and sessions: never change it in place."""
    args = (key.db_path, key.version, key.today, key.live, key.model, key.digest)
    if part.active:
        return _sliced(*args, tuple(sorted(part.classes)), tuple(sorted(part.symbols)), key.estimate)
    return _valuation(*args, key.estimate)


def history_valuation(key: LiveKey, part: Slice) -> Valuation:
    """The valuation of `part` without live quotes. With `on_history(key)`, `cached_valuation` is the same on every
    day but the last. Shared like it."""
    if part.active:
        return _sliced_history(key.db_path, key.version, key.today, key.model, key.digest, tuple(sorted(part.classes)),
                               tuple(sorted(part.symbols)), key.estimate)
    return _base(key.db_path, key.version, key.today, key.model, key.estimate)


def on_history(key: LiveKey) -> bool:
    """Whether the valuation under `key` is the history with the quotes put on its last day (`apply_live`), not a
    new one of the whole history. Only then may figures computed once from the history be reused."""
    base = _base(key.db_path, key.version, key.today, key.model, key.estimate)
    return cached_valuation(key, Slice()).lots is base.lots


def load_valuation(
    settings: Settings, *, stop_if_empty: bool = True, part: Slice | None = None, live: bool = True,
    key: LiveKey | None = None,
) -> tuple[Valuation, datetime | None]:
    """The daily valuation (cached per data version), with live quotes in online mode (D-021).

    An empty valuation stops the page with a note, unless the page handles it (`stop_if_empty=False`).
    `part`: the valuation of that part of the portfolio only (the filter of Portfel, D-085, D-087); a filter that
    keeps nothing stops the page with a note. `live=False`: the daily valuation without live quotes, for a page that
    is cached per data version ("Co by było, gdyby…", D-098). `key`: the quotes to use, when the page has read them
    already (`live_key`).
    """
    part, live_at = part or Slice(), None
    if key is None:
        key, live_at = live_key(settings, live=live)
    with st.spinner("Liczę wycenę portfela…"):
        valuation = cached_valuation(key, part)
    if part.active and valuation.total.empty and stop_if_empty:
        st.info("Filtr nie obejmuje niczego, co było w portfelu. Zmień go albo wyczyść.",
                icon=":material/filter_alt_off:")
        st.stop()
    if valuation.total.empty and stop_if_empty:
        if any(w.startswith(NO_RATES) for w in valuation.warnings):
            st.info("Nie da się jeszcze niczego wycenić: brakuje kursów NBP dla walut Twoich kont. Pobierz je na "
                    "stronie Dane rynkowe.", icon=":material/currency_exchange:")
        else:
            st.info("Brak pozycji i operacji do wyceny.")
        st.stop()
    return valuation, live_at


# The flats valued from sale prices: once per downloaded prices, items and day. Read-only, so not copied.
@st.cache_resource(show_spinner=False, max_entries=2)
def _appraisals(db_path: str, prices: tuple, today: date, wealth: tuple) -> dict[str, Appraisal]:
    return appraise_all(Path(db_path), load_wealth(Path(db_path)), today)


# The net worth, day by day: once per data version, items and amounts, prices and live quotes. Read-only like the
# valuation.
@st.cache_resource(show_spinner=False, max_entries=2)
def _net_worth(db_path: str, version: tuple, today: date, live: tuple, model: int, wealth: tuple, prices: tuple,
               _valuation: Valuation, _estimates: dict[str, Appraisal]) -> NetWorth:
    inputs = with_appraisals(load_wealth(Path(db_path)), _estimates)
    return value_net_worth(inputs, _valuation.total, today)


def load_net_worth(settings: Settings) -> tuple[Valuation, NetWorth, dict[str, Appraisal]]:
    """The valuation of the whole portfolio (maybe empty), the net worth built on it (D-143) and the estimates of the
    items valued automatically, by item id (D-145)."""
    key, _ = live_key(settings)
    valuation, _ = load_valuation(settings, stop_if_empty=False, key=key)
    with st.spinner("Liczę majątek…"):
        wealth, prices = wealth_version(settings.db_path), appraisal_version(settings.db_path)
        estimates = _appraisals(key.db_path, prices, key.today, wealth)
        worth = _net_worth(key.db_path, key.version, key.today, key.live, key.model, wealth, prices, valuation,
                           estimates)
    return valuation, worth, estimates


@st.cache_data(show_spinner=False, max_entries=4)
def _benchmark(db_path: str, version: tuple, first: pd.Timestamp, last: pd.Timestamp) -> pd.Series:
    close = reports.price_series(Path(db_path), BENCHMARK_TICKER)
    calendar = pd.date_range(first, last, freq="D")
    return index_in_pln(close, reports.fx_series(Path(db_path), BENCHMARK_CURRENCY), calendar)


def load_benchmark(settings: Settings, calendar: pd.DatetimeIndex) -> pd.Series:
    """The S&P 500 (total return) in PLN on every day of `calendar` up to its last close (D-080). Cached per data
    version, so live redraws do not read it again. All NaN when it was never downloaded."""
    return _benchmark(str(settings.db_path), data_version(settings.db_path), calendar[0], calendar[-1])


@st.cache_data(show_spinner=False, max_entries=4)
def _index_closes(db_path: str, version: tuple) -> tuple[pd.Series, pd.DatetimeIndex]:
    return (reports.price_series(Path(db_path), BENCHMARK_TICKER),
            reports.unconfirmed_days(Path(db_path), BENCHMARK_TICKER))


def load_index_to_now(settings: Settings, calendar: pd.DatetimeIndex, now: datetime, *, live: bool) -> IndexToNow:
    """The S&P 500 (total return) in dollars on every day of `calendar`, for "Czy pobiłeś giełdę?", which holds it
    in the portfolio's currencies (D-169): the closes, cached per data version, then the quotes up to `now` (D-167), a
    few index lookups on every run. `live`: the valuation has live prices too; without them only the closes count."""
    close, unconfirmed = _index_closes(str(settings.db_path), data_version(settings.db_path))
    with quote_lookup(settings.db_path) as lookup:
        return index_to_now(close, unconfirmed, lookup if live else None, calendar, now)


def one_day(settings: Settings, v: Valuation, now: datetime | None = None) -> DayWindow:
    """The "1D" window: the day of the "Dzisiaj" tile, counted from midnight or by US sessions (D-067, D-070)."""
    try:
        today_tile = load_preferences(settings).today_tile
    except PreferencesError:  # the sidebar reports a broken settings file
        today_tile = "calendar_day"
    by_us_session = today_tile == "us_session" and reports.holds_us_listed(settings.db_path)
    return day_of(v, by_us_session=by_us_session, now=now or datetime.now(UTC))


def day_of(v: Valuation, *, by_us_session: bool, now: datetime) -> DayWindow:
    """`one_day` for a given way to count the day."""
    flows = v.flows.set_index("date")["amount_pln"].sort_index()
    tile = today_result(v.total, flows, market_days(v), by_us_session=by_us_session, now=now)
    return day_window(tile.day, by_us_session=by_us_session, now=now)


def settled(now: datetime) -> datetime:
    """The start of the current hour: live quotes are still being saved after it, only a fetch changes those before.
    A minute late, so a quote written right at the turn of the hour is not missed."""
    return pd.Timestamp(now - timedelta(minutes=1)).tz_convert("UTC").floor("h").to_pydatetime()


# The quotes before the current hour, which only a fetch changes (`intraday.version`). A resource: live redraws join the
# newest quotes to it without copying it first, and nothing changes it in place (D-111).
@st.cache_resource(show_spinner=False, max_entries=4)
def _older_quotes(db_path: str, start: datetime, until: datetime, version: tuple, coarse: bool) -> pd.DataFrame:
    return read_intraday(Path(db_path), start, until, coarse_before=until if coarse else None)


def _saved_quotes(settings: Settings, start: datetime, end: datetime, now: datetime, *, coarse: bool) -> pd.DataFrame:
    """`read_intraday` from `start` to `end`: the rows before the current hour from the cache, the current hour's read
    on every call. `coarse`: of the older ones only those on full and half hours (1T, 1M, D-097). US prices are on
    their New York day, as in the valuation (`by_us_day`, D-133)."""
    cut = settled(now)
    older = _older_quotes(str(settings.db_path), start, min(cut, end), intraday_version(settings.db_path, cut), coarse)
    recent = read_intraday(settings.db_path, cut, end, lookback=timedelta(0)) if end >= cut else None
    if recent is None or recent.empty:
        return by_us_day(older, end)
    if older.empty:
        return by_us_day(recent, end)
    return by_us_day(pd.concat([older.iloc[:older.index.searchsorted(recent.index[0])], recent]), end)


def load_day_quotes(settings: Settings, window: DayWindow, now: datetime | None = None) -> pd.DataFrame:
    """The saved 5-minute and live quotes of `window` and of the 5 days before it: UTC moments x tickers."""
    return _saved_quotes(settings, window.start, window.end, now or datetime.now(UTC), coarse=False)


def quotes_of(quotes: pd.DataFrame, ticker: str) -> pd.Series:
    """One ticker of the saved quotes; empty when nothing was saved."""
    return quotes[ticker] if ticker in quotes.columns else pd.Series(dtype=float)


def index_day(quotes: pd.DataFrame) -> pd.Series:
    """The S&P 500 every 5 minutes (and live) in `load_day_quotes`, so a day before the US open starts from the
    previous close (D-091). Empty when nothing was saved."""
    return quotes_of(quotes, INTRADAY_TICKER)


def load_intraday(settings: Settings, v: Valuation, window: DayWindow, quotes: pd.DataFrame | None = None,
                  estimate: Estimate | None = None) -> Intraday:
    """The portfolio every 5 minutes within `window`, from the saved intraday quotes (D-070); with the `estimate` that
    `v` was valued with (D-113)."""
    quotes = quotes if quotes is not None else load_day_quotes(settings, window)
    return intraday_values(v, window, estimated_quotes(quotes, estimate.twins) if estimate else quotes)


def load_day_total(settings: Settings, v: Valuation, window: DayWindow, quotes: pd.DataFrame | None = None,
                   estimate: Estimate | None = None, *, leave_out: frozenset[str] = frozenset()) -> pd.Series:
    """`load_intraday(...).total` without the accounts in `leave_out`, cheaper: only the sum at each moment (D-117)."""
    quotes = quotes if quotes is not None else load_day_quotes(settings, window)
    return day_total(v, window, estimated_quotes(quotes, estimate.twins) if estimate else quotes, leave_out=leave_out)


@dataclass(frozen=True)
class SpanQuotes:
    span: Span
    quotes: pd.DataFrame  # UTC moments x tickers, as `read_intraday`
    ready: bool  # the quotes reach back to the span's start (else the page keeps its daily points)

    @property
    def index(self) -> pd.Series:
        """The S&P 500 (price index, D-091) at the saved moments; empty when it was never fetched."""
        return quotes_of(self.quotes, INTRADAY_TICKER)


# Tolerated gap between the span's start and its oldest quote: a weekend, or a weekend and a holiday.
SPAN_SLACK = timedelta(days=3)


def load_span_quotes(settings: Settings, v: Valuation, first: pd.Timestamp, now: datetime | None = None) -> SpanQuotes:
    """The quotes of 1T or 1M (D-097): from the end of `first` to now. The older ones, on full and half hours, come
    from the cache until a fetch adds some (`intraday.version`); the last hour's are read on every live redraw."""
    now = now or datetime.now(UTC)
    span = span_window(first, v.total.index[-1], now)
    quotes = _saved_quotes(settings, span.start, span.end, now, coarse=True)
    oldest = quotes.index.min() if len(quotes) else None
    return SpanQuotes(span, quotes, oldest is not None and oldest <= pd.Timestamp(span.start) + SPAN_SLACK)


def load_span(settings: Settings, v: Valuation, first: pd.Timestamp, now: datetime | None = None,
              estimate: Estimate | None = None) -> tuple[SpanQuotes, Intraday]:
    """The portfolio every hour from the end of `first` to now (1T, 1M, D-097); with the `estimate` that `v` was valued
    with (D-113)."""
    sq = load_span_quotes(settings, v, first, now)
    return sq, span_values(v, sq.span, estimated_quotes(sq.quotes, estimate.twins) if estimate else sq.quotes)


def load_span_totals(settings: Settings, v: Valuation, first: pd.Timestamp, now: datetime | None = None,
                     estimate: Estimate | None = None, *,
                     leave_out: frozenset[str] = frozenset(),
                     until: pd.Timestamp | None = None) -> tuple[SpanQuotes, SpanTotals]:
    """`load_span` summed at each moment, also without the accounts in `leave_out`: for live redraws (D-111). `until`:
    the last day whose quotes count, when the valuation has no newer prices (D-167): the curves are scaled to end at
    its values, so newer quotes would shift all the hours before them."""
    sq = load_span_quotes(settings, v, first, now)
    if until is not None and len(sq.quotes):
        sq = replace(sq, quotes=sq.quotes[moment_days(sq.quotes.index.tz_convert(sq.span.start.tzinfo)) <= until])
    quotes = estimated_quotes(sq.quotes, estimate.twins) if estimate else sq.quotes
    return sq, span_totals(v, sq.span, quotes, leave_out=leave_out)
