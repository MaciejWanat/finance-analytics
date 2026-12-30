"""Page building blocks: header, KPI tiles, empty state (D-012)."""

from __future__ import annotations

import html
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

import pandas as pd
import streamlit as st

from ui.charts import current_mode, detail_chart, is_hourly, is_intraday, show_detail, show_spark, sparkline
from ui.fmt import MINUS, fmt_money, fmt_number, fmt_pct
from ui.live_search import live_search
from ui.theme import TOKENS
from ui.ticker import install_ticker
from ui.touch import install_touch


@dataclass(frozen=True)
class Kpi:
    label: str  # sentence case, no trailing colon
    value: str  # already formatted, e.g. fmt_money_compact(...)
    delta: str | None = None  # signed, e.g. "+3,4%"; say vs what in `help`
    delta_color: Literal["normal", "inverse", "off"] = "normal"
    help: str | None = None
    trend: Sequence[float] | None = None  # sparkline, e.g. last 12 months
    trend_kind: Literal["money", "pct"] = "money"  # hover format: "12 345,67 zł" or "+3,4%"
    trend_water: bool = False  # fill from zero: red below (under water), green above
    # Daily history for the enlarged chart ("Pełny wykres"); the tile gets a button when set.
    series: pd.Series | None = None
    series_start: pd.Timestamp | None = None  # where the enlarged chart opens (the page's period)
    series_note: str | None = None  # a line above the enlarged chart, e.g. what the curve means
    # Today every 5 minutes, appended to a daily `series` in the enlarged chart, so its "1D" button shows the day
    # (D-076). A callable: it is computed only while that chart is open. None, or returning None: daily only.
    series_today: Callable[[], pd.Series | None] | None = None
    # Several small signed badges instead of the one delta, e.g. [("USD +25k", 25000), ("EUR −1,2k", -1200)]:
    # green when the number is positive, red when negative (D-061).
    badges: Sequence[tuple[str, float]] = ()


_CSS = """
<style>
/* KPI tiles: values like "205,4 tys. zł" must fit four tiles in a row. */
[data-testid="stMetricValue"] { font-size: 1.7rem; font-weight: 600; }
[data-testid="stMetricLabel"] p { font-size: 0.85rem; }
/* Each tile is a size container, so a narrow tile (six in a row, a smaller window) shrinks its value
   instead of cutting digits off ("+78 1…"): full size from about 150 px of tile width, never below 1 rem. */
[class*="st-key-kpi_tile"] { container-type: inline-size; }
[class*="st-key-kpi_tile"] [data-testid="stMetricValue"] { font-size: clamp(1rem, 18cqi, 1.7rem); }
/* The sparkline and "Pełny wykres" sit at the bottom of every tile, so they line up across the row however many
   badges a tile has above them (e.g. two currencies on "Wynik na walutach"). */
[class*="st-key-kpi_tile"] > [class*="st-key-kpi_spark_"],
[class*="st-key-kpi_tile"] > :not([class*="st-key-kpi_spark_"]) + [class*="st-key-kpi_open_"] { margin-top: auto; }

/* The parts of a change (`change_parts`): whole amounts like "+1 234 567 zł" do not shrink, so in a narrow window the
   cards go two in a row instead of running into each other. */
[class*="st-key-change_parts"] [data-testid="stColumn"] { min-width: 12rem; }

/* A page's control row next to "Okres" (Portfel: Filtr, Po inflacji): a popover button as tall as the period
   buttons (2 rem), so the row lines up on one centre. */
.st-key-page_controls [data-testid="stPopover"] button { min-height: 2rem; height: 2rem; padding-block: 0; }

/* Live prices lamp in the sidebar (D-069): a slow pulse while the stream is connected. The phase comes from the
   clock (a negative delay), so redrawing the line every few seconds does not restart the pulse. */
@keyframes fa-pulse {
  0%, 100% { opacity: 1; box-shadow: 0 0 0 0 currentColor; }
  60% { opacity: 0.35; box-shadow: 0 0 0 0.3rem transparent; }
}
.fa-pulse { animation: fa-pulse 2.4s ease-in-out infinite; }
@media (prefers-reduced-motion: reduce) { .fa-pulse { animation: none; } }

/* While the page recalculates (D-060): a small floating pill with a spinner at the top, over the
   content, so nothing moves. It appears only after 0.4 s, so quick reruns (typing in a search
   field) do not flash it, and only in a full run: the end-of-run marker (main.py, RUN_END_KEY) is
   stale until the whole script has run, while a live fragment's redraw every few seconds leaves it
   alone (D-069). */
/* A live fragment's redraw (D-069, D-072) does not dim its elements: Streamlit marks them stale while the fragment
   runs, which made the tiles and charts flash every few seconds. A full run (the end-of-run marker is stale) keeps
   the default dimming next to the pill below. */
.stApp:not(:has(.st-key-fa_run_end [data-stale="true"])) [data-testid="stElementContainer"][data-stale="true"] {
  opacity: 1 !important; transition: none !important;
}
@keyframes fa-spin { to { transform: rotate(360deg); } }
@keyframes fa-show { to { opacity: 1; } }
.stApp[data-test-script-state="running"]:has(.st-key-fa_run_end [data-stale="true"])::before,
.stApp[data-test-script-state="running"]:has(.st-key-fa_run_end [data-stale="true"])::after {
  position: fixed; top: 0.9rem; z-index: 1000000; opacity: 0; pointer-events: none;
  animation: fa-show 0.2s ease-out 0.4s forwards;
}
.stApp[data-test-script-state="running"]:has(.st-key-fa_run_end [data-stale="true"])::before {
  content: "Przeliczam…"; left: 50%; transform: translateX(-50%);
  padding: 0.35rem 0.9rem 0.35rem 2.1rem; border-radius: 999px;
  background: rgba(32, 32, 30, 0.88); color: #f6f5f2;  /* one neutral pill, readable on light and dark */
  font-size: 0.85rem; box-shadow: 0 2px 10px rgba(0, 0, 0, 0.18); border: 1px solid rgba(255, 255, 255, 0.14);
}
.stApp[data-test-script-state="running"]:has(.st-key-fa_run_end [data-stale="true"])::after {
  content: ""; left: calc(50% - 3.1rem); top: calc(0.9rem + 0.42rem);
  width: 0.85rem; height: 0.85rem; border-radius: 50%;
  border: 2px solid rgba(255, 255, 255, 0.25); border-top-color: #f6f5f2;
  animation: fa-show 0.2s ease-out 0.4s forwards, fa-spin 0.8s linear infinite;
}
</style>
"""


@dataclass(frozen=True)
class StatusRow:
    name: str
    lamp: Literal["open", "closed", "pre", "post"]  # the current state
    label: str  # muted italic, the next change, e.g. "do zamknięcia"
    value: str  # right-aligned, e.g. "5 h 05 min"
    hover: str | None = None  # native tooltip on the row


def _lamp(state: str, tokens) -> str:
    """A small status lamp whose shape says the state as well as its colour: full (open), empty ring (closed),
    left half (pre-market, before the open), right half (post-market, after the close)."""
    color = {"open": tokens.good, "closed": tokens.ink_muted}.get(state, tokens.caution)
    fill = {"open": color, "closed": "transparent",
            "pre": f"linear-gradient(90deg,{color} 50%,transparent 50%)",
            "post": f"linear-gradient(90deg,transparent 50%,{color} 50%)"}[state]
    return (f"display:inline-block;align-self:center;width:0.6rem;height:0.6rem;border-radius:50%;"
            f"box-sizing:border-box;border:1.5px solid {color};background:{fill}")


def status_list(title: str, rows: Sequence[StatusRow], *, help: str | None = None) -> None:
    """A compact list for the sidebar (D-068): a title with its "?" on one line, then rows in aligned columns
    (lamp, name, label, value right-aligned with tabular digits)."""
    tokens = TOKENS[current_mode()]
    st.caption(title, help=help)
    cells = []
    for row in rows:
        hover = f' title="{html.escape(row.hover)}"' if row.hover else ""
        cells.append(
            f'<span{hover} style="{_lamp(row.lamp, tokens)}"></span>'
            f'<span{hover}>{html.escape(row.name)}</span>'
            f'<span{hover} style="opacity:0.6;font-style:italic">{html.escape(row.label)}</span>'
            f'<span{hover} style="text-align:right">{html.escape(row.value)}</span>'
        )
    st.html(
        '<div style="display:grid;grid-template-columns:auto auto 1fr auto;column-gap:0.5rem;row-gap:0.15rem;'
        "margin-top:-0.85rem;font-size:0.875rem;line-height:1.5;white-space:nowrap;"
        f'font-variant-numeric:tabular-nums">{"".join(cells)}</div>'
    )


LiveState = Literal["streaming", "polling", "connecting", "error", "paused"]
PULSE_SECONDS = 2.4


def live_status(state: LiveState, text: str, *, hover: str | None = None) -> None:
    """The sidebar line for live prices (D-069): a lamp, "Online" and a short state.

    The lamp says the state by shape as well as colour: full green pulsing (stream connected), full green
    (polling), amber ring (connecting), full red (error, retrying), grey ring (markets closed).
    """
    tokens = TOKENS[current_mode()]
    color = {"streaming": tokens.good, "polling": tokens.good, "connecting": tokens.caution, "error": tokens.bad,
             "paused": tokens.ink_muted}[state]
    filled = state in ("streaming", "polling", "error")
    lamp = (f"display:inline-block;flex:none;width:0.6rem;height:0.6rem;border-radius:50%;box-sizing:border-box;"
            f"border:1.5px solid {color};background:{color if filled else 'transparent'};color:{color}")
    pulse = ""
    if state == "streaming":
        phase = time.time() % PULSE_SECONDS
        pulse = ' class="fa-pulse"'
        lamp += f";animation-delay:-{phase:.2f}s"
    title = f' title="{html.escape(hover)}"' if hover else ""
    st.html(
        f'<div{title} style="display:flex;align-items:center;gap:0.5rem;font-size:0.875rem;line-height:1.5;'
        f'color:{tokens.ink_secondary};font-variant-numeric:tabular-nums">'
        f'<span{pulse} style="{lamp}"></span><span><b style="color:{tokens.ink_primary}">Online</b> · '
        f"{html.escape(text)}</span></div>"
    )


def allocation_html(values: pd.Series, colors: dict[str, str], mode: str, whole: str = "portfela") -> str:
    """Today's split of the portfolio (D-096): a thin segmented bar across the width, then each part's figures.

    The bar (8px, a 2px surface gap between the parts, no text) shows the proportions at a glance; under it a grid,
    largest part first, gives each part a swatch in its colour (the legend), its name, its share and its amount.
    `values`: amount per part, largest first; `colors`: the part's colour (it follows the part, never its rank).
    A part at or below zero draws no block on the bar but keeps its figures. `whole`: what the shares are of, in the
    genitive, for the hovers and the label ("portfela", "aktywów").
    """
    tokens = TOKENS[mode]
    total = float(values.sum())
    blocks, cells, names = [], [], []
    for name, value in values.items():
        name, value = str(name), float(value)
        share = value / total if total > 0 else None
        of_total = f", {fmt_pct(share, 1, signed=False)} {whole}" if share is not None else ""
        hover = html.escape(f"{name}: {fmt_money(value, decimals=0)}{of_total}", quote=True)
        color = colors.get(name, tokens.other)
        if value > 0 and total > 0:
            blocks.append(f'<span title="{hover}" style="flex:{share:.6f} 1 0;min-width:3px;background:{color};'
                          'border-radius:4px"></span>')
            names.append(f"{name} {fmt_pct(share, 1, signed=False)}")
        cells.append(
            f'<div title="{hover}" style="min-width:0">'
            f'<div style="display:flex;align-items:center;gap:0.45rem;font-size:0.875rem;color:{tokens.ink_secondary};'
            'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'
            f'<span style="flex:none;width:0.65rem;height:0.65rem;border-radius:3px;background:{color}"></span>'
            f'<span style="overflow:hidden;text-overflow:ellipsis">{html.escape(name)}</span></div>'
            f'<div style="font-size:1.4rem;font-weight:600;line-height:1.3;color:{tokens.ink_primary}">'
            f"{fmt_pct(share, 1, signed=False)}</div>"
            f'<div style="font-size:0.875rem;color:{tokens.ink_muted};font-variant-numeric:tabular-nums">'
            f"{fmt_money(value, decimals=0)}</div></div>"
        )
    # One row for up to six parts; more go into two balanced rows. A narrow page gets two columns.
    columns = len(cells) if len(cells) <= 6 else -(-len(cells) // 2)
    label = html.escape(f"Podział {whole}: " + ", ".join(names), quote=True)
    return (
        "<style>@media (max-width: 640px) { .fa-alloc-grid { grid-template-columns: repeat(2, minmax(0, 1fr)) "
        "!important; } }</style>"
        f'<div role="img" aria-label="{label}" style="display:flex;gap:2px;height:8px;margin:0.4rem 0 1.1rem">'
        f'{"".join(blocks)}</div>'
        f'<div class="fa-alloc-grid" style="display:grid;grid-template-columns:repeat({max(columns, 1)}, '
        f'minmax(0, 1fr));gap:0.9rem 1.5rem">{"".join(cells)}</div>'
    )


def allocation(values: pd.Series, colors: dict[str, str], whole: str = "portfela") -> None:
    """Draw `allocation_html` in the current light or dark mode."""
    st.html(allocation_html(values, colors, current_mode(), whole))


def whole_parts(parts: Sequence[float], total: float) -> list[int]:
    """`parts`, which add up to `total`, in whole units that add up to the rounded total: each is rounded down, and the
    ones with the largest remainders get the missing units. Rounding each on its own could be a unit off."""
    floors = [math.floor(p) for p in parts]
    missing = round(total) - sum(floors)
    order = sorted(range(len(parts)), key=lambda i: parts[i] - floors[i], reverse=True)
    for i in order[: max(missing, 0)]:
        floors[i] += 1
    return floors


@dataclass(frozen=True)
class Part:
    """One part of a change (`change_parts`): where it came from."""

    label: str
    amount: float | None  # signed, PLN; None: nothing to tell yet, shown as "–"
    help: str  # ui/glossary.py
    spent: bool = False  # money put in, not a gain: a colour of its own and no "+" (D-171)


def change_parts(parts: Sequence[Part], total: float | None, *, total_label: str, key: str = "") -> None:
    """Where a change came from: one column per part with its whole złoty, signed and green or red unless it is money
    spent, then the sum they add up to.

    The amounts stand at the bottom of the cards, in one line also when a label wraps. They are rounded together
    (`whole_parts`), so the columns add up to the sum shown under them. `key`: needed for a second one on a page."""
    known = total is not None and all(p.amount is not None for p in parts)
    amounts = whole_parts([p.amount for p in parts], total) if known else [None] * len(parts)
    rows = st.container(key=f"change_parts{key}")
    width = len(parts) if len(parts) <= 4 else 3  # five in a row would be too narrow for the amounts
    columns = [column for _ in range(0, len(parts), width) for column in rows.columns(width)]
    for column, part, amount in zip(columns[: len(parts)], parts, amounts, strict=True):
        with column.container(border=True, height="stretch", gap="small", vertical_alignment="distribute"):
            st.markdown(part.label, help=part.help)
            tone = "neutral" if not amount else "spent" if part.spent else "good" if amount > 0 else "bad"
            st.html(answer_html(fmt_money(amount, decimals=0, signed=not part.spent), tone, current_mode()))
    shown = fmt_money(round(total) if known else None, decimals=0, signed=True)
    st.caption(f"{total_label}: **{shown}**.")


def run_end_marker() -> None:
    """Draw last in every full run: while it is stale, a full rerun is in progress (the "Przeliczam…" pill)."""
    with st.sidebar.container(key=RUN_END_KEY):
        st.html("<span></span>")


def apply_global_styles() -> None:
    """Small CSS refinements on top of the Streamlit theme, the rolling digits of the KPI tiles (D-074) and charts on
    a touch screen (D-137). Call once per run (main.py)."""
    tokens = TOKENS[current_mode()]
    st.html(_CSS + f"<style>:root {{ --fa-good: {tokens.good}; --fa-bad: {tokens.bad}; }}</style>")
    install_ticker()
    install_touch()


def page_header(title: str, caption: str | None = None) -> None:
    st.title(title)
    if caption:
        st.caption(caption)


def section(title: str, caption: str | None = None, *, help: str | None = None) -> None:
    """Section heading; `help` adds a "?" tooltip (use texts from ui/glossary.py)."""
    st.subheader(title, help=help)
    if caption:
        st.caption(caption)


def message_slot():
    """A fixed place for messages shown once (the result of a save or an import), used as `with message_slot():`.

    Streamlit matches elements between runs by their position. A message drawn straight on the page moves everything
    below it when it goes, so during a slow run the old controls stay, greyed out, under the new ones. The slot keeps
    its position with or without a message; empty, it takes no space.
    """
    return st.container()


def _trend_color(kpi: Kpi, delta: str | None) -> str:
    """The sparkline takes the delta's colour; a neutral tile takes the accent (first series colour), not grey."""
    tokens = TOKENS[current_mode()]
    if kpi.delta_color == "off" or not delta:
        return tokens.series[0]
    down = delta.lstrip().startswith("-")
    if kpi.delta_color == "inverse":
        down = not down
    return tokens.bad if down else tokens.good


def _badges_html(badges: Sequence[tuple[str, float]]) -> str:
    """Pill badges in the style of Streamlit's metric delta; the colour follows each number's sign."""
    tokens = TOKENS[current_mode()]
    pills = []
    for text, number in badges:
        color = tokens.good if number > 0 else tokens.bad if number < 0 else tokens.ink_muted
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        pills.append(
            f'<span style="display:inline-block;margin:0 0.2rem 0.2rem 0;padding:0.05rem 0.4rem;'
            f'border-radius:999px;font-size:0.75rem;line-height:1.5;white-space:nowrap;color:{color};'
            f'background:rgba({r},{g},{b},0.15)">{html.escape(text)}</span>'
        )
    return f'<div style="margin-top:-0.6rem">{"".join(pills)}</div>'


def kpi_row(kpis: Sequence[Kpi], columns: int | None = None) -> None:
    """A row of bordered KPI tiles of equal height. Sparklines are our own Plotly charts, because
    Streamlit's built-in metric sparkline shows raw numbers ("-26118") in its hover.

    `columns`: the row's width in tiles, when it is wider than `kpis`; the places after the last tile stay empty, so
    a shorter second row keeps the tile width of the first (e.g. 4 + 3 on Portfel, D-081)."""
    columns = max(columns or len(kpis), len(kpis))
    for column, kpi in zip(st.columns(columns)[: len(kpis)], kpis, strict=True):
        # Streamlit reads the delta's direction from a leading ASCII "-".
        delta = kpi.delta.replace(MINUS, "-") if kpi.delta else None
        with column.container(border=True, height="stretch", gap="small", key=f"kpi_tile_{kpi.label}"):
            st.metric(
                kpi.label,
                kpi.value,
                delta,
                delta_color=kpi.delta_color,
                # A neutral (grey) delta is information, not a direction: no arrow.
                delta_arrow="off" if kpi.delta_color == "off" else "auto",
                help=kpi.help,
            )
            if kpi.badges:
                st.html(_badges_html(kpi.badges))
            if kpi.trend and len(kpi.trend) > 1:
                show_spark(sparkline(kpi.trend, color=_trend_color(kpi, delta), kind=kpi.trend_kind,
                                     mode=current_mode(), water=kpi.trend_water), key=f"kpi_spark_{kpi.label}")
            if kpi.series is not None and len(kpi.series) > 1:
                clicked = st.button(
                    "Pełny wykres", icon=":material/open_in_full:", type="tertiary", key=f"kpi_open_{kpi.label}",
                    help="Otwiera wykres w dużym oknie: przybliżanie kółkiem myszy lub zaznaczeniem, suwak zakresu.",
                )
                # A live fragment redraws the row every few seconds (D-069): the open dialog is drawn again with
                # the new data, or it would close.
                still_open = st.session_state.get(DIALOG_OPEN) and st.session_state.get(DIALOG_KPI) == kpi.label
                if clicked or still_open:
                    _open_detail(kpi, kpi.series_today() if kpi.series_today else None)


@dataclass(frozen=True)
class Answer:
    """One answer card of "Co by było, gdyby…" (D-098): a question, its answer in large type and one sentence."""

    question: str  # sentence case, ends with "?"
    answer: str  # already formatted, e.g. fmt_money(...)
    sentence: str  # one sentence of explanation
    method: str  # how it is computed, in the "?" next to the question (ui/glossary.py)
    tone: Literal["good", "bad", "neutral"] = "neutral"  # the answer's colour: a gain, a loss, or plain
    sub: str | None = None  # a second, smaller figure under the answer, e.g. the worst next to the best
    details: Callable[[], None] | None = None  # drawn in a full-width expander under the row (a table, a list)
    details_label: str = "Szczegóły"  # names its card, as it sits under the whole row


def answer_html(answer: str, tone: str, mode: str, sub: str | None = None) -> str:
    """The answer in large type, green for a gain, red for a loss and cream for money spent, with an optional smaller
    line under it."""
    tokens = TOKENS[mode]
    color = {"good": tokens.good, "bad": tokens.bad, "spent": tokens.spent}.get(tone, tokens.ink_primary)
    under = (f'<div style="font-size:0.875rem;color:{tokens.ink_secondary};font-variant-numeric:tabular-nums">'
             f"{html.escape(sub)}</div>") if sub else ""
    return (f'<div style="font-size:1.6rem;font-weight:600;line-height:1.3;color:{color};'
            f'font-variant-numeric:tabular-nums">{html.escape(answer)}</div>{under}')


def answer_cards(cards: Sequence[Answer], columns: int = 3) -> None:
    """A grid of answer cards (D-098): rows of `columns` bordered cards of equal height. A shorter last row keeps the
    card width of the others. The details of a row's cards follow the row in full-width expanders, in card order:
    a table in a third of the page would be too narrow to read."""
    for first in range(0, len(cards), columns):
        row = cards[first: first + columns]
        for column, card in zip(st.columns(columns)[: len(row)], row, strict=True):
            with column.container(border=True, height="stretch", gap="small"):
                st.markdown(f"**{card.question}**", help=card.method)
                st.html(answer_html(card.answer, card.tone, current_mode(), card.sub))
                st.caption(card.sentence)
        for card in row:
            if card.details is not None:
                with st.expander(card.details_label):
                    card.details()


RUN_END_KEY = "fa_run_end"  # the marker drawn last in every full run (main.py); the pill CSS keys on it
DIALOG_OPEN = "dialog_open"  # main.py does not rerun the whole app while a dialog is open (it would close it)
DIALOG_KPI = "dialog_kpi"  # the label of the tile whose dialog is open
# What a page's own window shows while it is open (`ui.wealth_add`). It outlives a full run, so main.py forgets it when
# the user goes to another page.
PAGE_DIALOG = "page_dialog"
MARK_COLUMN = " "  # the unnamed first column of `table(marks=...)`
MARK = "●"


def _close_detail() -> None:
    st.session_state[DIALOG_OPEN] = False


def _open_detail(kpi: Kpi, today: pd.Series | None = None) -> None:
    if PAGE_DIALOG in st.session_state:
        return  # Streamlit allows one dialog in a run, and the page's own is open
    st.session_state[DIALOG_OPEN] = True
    st.session_state[DIALOG_KPI] = kpi.label

    @st.dialog(kpi.label, width="large", on_dismiss=_close_detail)
    def detail() -> None:
        if kpi.series_note:
            st.caption(kpi.series_note)
        hourly = today is not None and is_hourly(today.index)
        st.caption("Przybliżaj kółkiem myszy albo zaznaczając obszar; dwuklik przywraca cały widok."
                   + (" Wybrany okres ma punkty co godzinę, bez weekendów." if hourly
                      else " „1D” pokazuje dzisiejszy dzień co 5 minut." if today is not None else ""))
        show_detail(detail_chart(kpi.series, name=kpi.label, mode=current_mode(), kind=kpi.trend_kind,
                                 start=kpi.series_start, today=today), key=f"kpi_detail_{kpi.label}",
                    # Zoom survives live redraws; another period (its start, daily or within a day) starts afresh.
                    view=f"{kpi.series_start}|{is_intraday(kpi.series.index)}")

    detail()


def filter_rows(df: pd.DataFrame, query: str) -> pd.DataFrame:
    """Rows whose text cells contain `query`, ignoring case; numbers and lists are not searched."""
    text = df.select_dtypes(include=["object", "string"])
    text = text.loc[:, [c for c in text.columns if not text[c].map(lambda v: isinstance(v, list)).any()]]
    if text.empty:
        return df
    hits = text.apply(lambda col: col.astype(str).str.contains(query, case=False, regex=False, na=False))
    return df[hits.any(axis=1)]


def text_width(texts: Sequence[str]) -> int:
    """Pixel width of a column that shows the longest of the texts (header included): about 6.8 px a character
    plus padding, between 80 and 480 px. No texts give the minimum."""
    longest = max((len(str(text)) for text in texts), default=0)
    return min(480, max(80, math.ceil(6.8 * longest + 20)))


def table(
    df: pd.DataFrame,
    *,
    numbers: dict[str, int] | None = None,
    signed: Sequence[str] = (),
    datetimes: Sequence[str] = (),
    percents: Sequence[str] = (),
    percent_decimals: dict[str, int] | None = None,
    trends: Sequence[str] = (),
    labels: dict[str, str] | None = None,
    helps: dict[str, str] | None = None,
    missing_labels: dict[str, str] | None = None,
    search: str | None = None,
    height: Literal["auto", "content"] = "auto",
    marks: Sequence[str] | None = None,
    plus: Sequence[str] = (),
    fit: Sequence[str] = (),
) -> None:
    """A dataframe with Polish number formatting that still sorts numerically.

    height: "auto" shows at most ten rows and scrolls; "content" shows every row (D-082).

    fit: text columns as wide as their longest text or header (see text_width), so a long name is not cut.

    search: a unique key; adds a "Szukaj" field above the table that keeps only the rows
    whose text columns contain the typed text (case-insensitive), e.g. "am" -> AMD.

    numbers: column -> decimals; signed: columns coloured green/red by sign;
    datetimes: columns shown as YYYY-MM-DD HH:MM; percents: fractions shown as +3,4%;
    percent_decimals: percent column -> decimals, 1 by default (e.g. 2 for a bond rate of 5,65%);
    trends: columns holding lists of numbers, drawn as sparklines;
    labels: column -> header text; helps: column -> tooltip on the header (texts from
    ui/glossary.py). Empty cells show as "–" instead of None/NaN, unless a column has
    an explicit label in missing_labels.

    plus: number or percent columns shown with "+" before a positive value but in ink, not green or red: a
    difference from a target, which is neither a gain nor a loss (e.g. the share of a class against a model).

    marks: one colour per row: a first, unnamed column with a dot in that colour, the key of a chart's series
    (the text next to it stays in ink).
    """
    tokens = TOKENS[current_mode()]
    labels = labels or {}
    if marks is not None:
        df = df.copy()
        df.insert(0, MARK_COLUMN, [MARK] * len(df))
    marks = list(marks) if marks is not None else None
    if search:
        query = live_search(search, "Szukaj: ticker, nazwa, rachunek…")  # filters while typing (D-057)
        if query:
            total = len(df)
            df = filter_rows(df, query)
            st.caption(f"Pasuje {len(df)} z {total}." if len(df) else f"Nic nie pasuje do „{query}”.")
    # Rename instead of column_config labels: Streamlit drops Styler display values
    # for columns that have a column_config entry.
    df = df.rename(columns=labels)
    numbers = {labels.get(col, col): d for col, d in (numbers or {}).items()}
    signed = [labels.get(col, col) for col in signed]
    datetimes = [labels.get(col, col) for col in datetimes]
    percents = [labels.get(col, col) for col in percents]
    percent_decimals = {labels.get(col, col): d for col, d in (percent_decimals or {}).items()}
    trends = [labels.get(col, col) for col in trends]
    plus = {labels.get(col, col) for col in plus}
    missing_labels = {labels.get(col, col): text for col, text in (missing_labels or {}).items()}
    # One format() call: each call with a dict resets every column it does not name.
    formatters: dict[str, object] = {
        col: (lambda v, d=d, sg=col in plus: v if isinstance(v, str) else fmt_number(v, d, signed=sg))
        for col, d in numbers.items()
    }
    formatters |= {col: (lambda v: v if isinstance(v, str) else v.strftime("%Y-%m-%d %H:%M")) for col in datetimes}
    decimals = {col: percent_decimals.get(col, 1) for col in percents}
    formatters |= {col: (lambda v, sg=col in signed or col in plus, d=decimals[col]: v
                         if isinstance(v, str) else fmt_pct(v, d, signed=sg))
                   for col in percents}
    formatters |= {col: (lambda v: str(v)) for col in df.columns if col not in formatters and col not in trends}
    source = df.copy()  # the values as given: the sign colours come from them
    formatted = {*numbers, *datetimes, *percents, *trends}
    # Streamlit paints an empty cell as a grey "None" whatever the Styler shows, so a labelled column with gaps
    # becomes text, formatted here; so does a column of nothing but gaps (e.g. XIRR of a week), which has no order to
    # lose. Mixing the label into the numbers instead makes Arrow refuse the column and Streamlit log a traceback on
    # every run while it converts it.
    empty = {col: "–" for col in formatted.difference(trends) if col in df and len(df) and df[col].isna().all()}
    for column, text in (empty | missing_labels).items():
        if column in df and df[column].isna().any():
            df[column] = [text if pd.isna(v) else formatters[column](v) for v in df[column]]
    # Streamlit paints empty text cells as a grey "None"; show a dash instead. Numeric columns
    # keep their gaps (na_rep below).
    text_columns = [col for col in df.select_dtypes(include=["object", "string"]).columns if col not in formatted]
    df[text_columns] = df[text_columns].astype(object).where(df[text_columns].notna(), "–")
    styler = df.style.format(formatters, na_rep="–")

    def sign_color(value: object) -> str:
        if isinstance(value, (int, float)) and value == value and value:
            return f"color: {tokens.good if value > 0 else tokens.bad}"
        return ""

    if signed:
        styler = styler.apply(lambda column: [sign_color(v) for v in source[column.name]], subset=list(signed))
    if marks is not None:
        styler = styler.apply(lambda column: [f"color: {color}" for color in marks], subset=[MARK_COLUMN])
    # Header tooltips: a help-only Column keeps the Styler's formatted values.
    tooltip = {labels.get(col, col): text for col, text in (helps or {}).items()}
    widths = {labels.get(col, col): text_width([labels.get(col, col), *(str(v) for v in df[labels.get(col, col)])])
              for col in fit if labels.get(col, col) in df}
    config: dict[str, object] = {col: st.column_config.Column(help=text, width=widths.get(col))
                                 for col, text in tooltip.items()}
    config |= {col: st.column_config.Column(width=width) for col, width in widths.items() if col not in config}
    for col in trends:  # sparkline columns are the one place column_config shapes the display
        config[col] = st.column_config.LineChartColumn(col, width="small", help=tooltip.get(col))
    st.dataframe(styler, hide_index=True, width="stretch", height=height, column_config=config)


def empty_state(title: str, body: str, *, icon: str = ":material/inbox:", steps: Sequence[str] = ()) -> None:
    with st.container(border=True):
        st.markdown(f"#### {icon} {title}")
        st.markdown(body)
        if steps:
            st.markdown("\n".join(f"{i}. {step}" for i, step in enumerate(steps, start=1)))
