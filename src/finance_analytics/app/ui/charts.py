"""Chart builders. Pages create charts only through these functions (D-012).

Form choices follow the data's job:
- one series over time (total value)      -> area_total: 2px line + 10% wash, y fitted
- several series over time (comparison)   -> line_chart
- composition over time (value per part)  -> stacked_bars (e.g. monthly)
- one series during one day (the 1D range) -> intraday_chart: line, wash, dashed previous close (D-070)
Series of moments every hour over several days (1T, 1M, D-097) go to the same builders: dates on the axis, hours in
the hover, weekends left out.
Part-to-whole today is no chart here: `components.allocation` (a thin segmented bar over the parts' figures),
never a donut.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui import live_chart
from ui.fmt import fmt_pct
from ui.theme import PLOTLY_CONFIG, TOKENS, Mode, color_map, template, template_json

HOVER_PLN = "%{y:,.2f} zł"


def _with_pct(series: pd.Series, pct: pd.Series | None, value: str, name: str = "") -> dict:
    """Scatter arguments for a hover of `value`, followed by `pct` (a return since the start, as a fraction) when
    given: "12 345,67 zł · +1,23%" (D-092)."""
    extra = f"<extra>{name}</extra>"
    if pct is None:
        return {"hovertemplate": f"{value}{extra}"}
    return {"customdata": pct.reindex(series.index).to_numpy(dtype=float),
            "hovertemplate": f"{value} · %{{customdata:+.2%}}{extra}"}

# Numeric date formats keep the axis Polish without loading a Plotly locale.
_DATE_TICK_STOPS = [
    # Ticks within a day (zoomed in, "1D" in the big chart). Up to 12 h only: the bounds are inclusive, so a stop
    # ending at one day would also catch daily ticks ("1T") and print 00:00 under every day.
    {"dtickrange": [None, 43_200_000], "value": "%H:%M"},
    {"dtickrange": [86_400_000, "M1"], "value": "%d.%m"},
    {"dtickrange": ["M1", "M12"], "value": "%m.%Y"},
    {"dtickrange": ["M12", None], "value": "%Y"},
]


def _time_axis(fig: go.Figure) -> None:
    """Hours instead of dates, for charts within one day (1D, D-070)."""
    fig.layout.xaxis.tickformatstops = ()  # update_xaxes(tickformatstops=[]) would keep the date stops of _base
    fig.update_xaxes(tickformat="%H:%M", hoverformat="%H:%M")


# The hourly ranges leave out the weekend: from Saturday to Monday nothing but currencies moves (D-097).
WEEKEND_BREAK = [{"bounds": ["sat", "mon"]}]


def _hours_axis(fig: go.Figure) -> None:
    """Dates on the axis and the hour in the hover, without weekends, for charts every hour (1T, 1M, D-097)."""
    fig.update_xaxes(hoverformat="%d.%m %H:%M", rangebreaks=WEEKEND_BREAK)


def _moments(index: pd.Index) -> bool:
    return isinstance(index, pd.DatetimeIndex) and index.tz is not None


def _x(index: pd.Index) -> pd.Index:
    """The x values of a trace: moments as their local wall-clock time. Plotly ignores the UTC offset of a date
    anyway, but writes aware moments to JSON one by one: 83 ms instead of 3 ms for five lines of 1M (D-111)."""
    return index.tz_localize(None) if _moments(index) else index


def is_hourly(index: pd.Index) -> bool:
    """Moments every hour over several days (1T, 1M, D-097): aware, steps of half an hour or more."""
    if not _moments(index) or len(index) < 3:
        return False
    return pd.Series(index).diff().median() >= pd.Timedelta(minutes=30)  # any unit (ns, us)


def is_intraday(index: pd.Index) -> bool:
    """Moments within a day (1D, every 5 minutes) carry a time zone; daily dates do not."""
    return _moments(index) and not is_hourly(index)


def _weekdays(data):
    """Hourly data without Saturday and Sunday: their points would sit in the axis' weekend break and cut the line
    there. Anything else as it is."""
    if data is None or not is_hourly(data.index):
        return data
    return data[data.index.day_of_week < 5]


def _axis_for(fig: go.Figure, index: pd.Index, until: datetime | None = None) -> None:
    """Hours for a day's moments (up to `until`), dates with hours in the hover for hourly ones; dates stay."""
    if is_intraday(index):
        _time_axis(fig)
        if until is not None and len(index):
            fig.update_xaxes(range=[index[0], until])
    elif is_hourly(index):
        _hours_axis(fig)


def current_mode() -> Mode:
    """Light or dark, following the theme the viewer picked in Streamlit."""
    return "dark" if st.context.theme.type == "dark" else "light"


def _rgba(hex_color: str, alpha: float) -> str:
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha})"


def _base(mode: Mode, height: int) -> go.Figure:
    tokens = TOKENS[mode]
    # A constant uirevision keeps the viewer's zoom and pan when a live fragment redraws the chart (D-069).
    fig = go.Figure(layout={"template": template(mode), "height": height, "uirevision": "keep"})
    fig.update_xaxes(
        tickformatstops=_DATE_TICK_STOPS,
        hoverformat="%d.%m.%Y",
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikethickness=1,
        spikedash="solid",
        spikecolor=tokens.baseline,
    )
    fig.update_yaxes(tickformat=",.0f")
    return fig


def area_total(series: pd.Series, *, name: str, mode: Mode, height: int = 360, reference: pd.Series | None = None,
               reference_name: str = "", pct: pd.Series | None = None,
               reference_pct: pd.Series | None = None, hover: str = HOVER_PLN) -> go.Figure:
    """One series over time, e.g. total portfolio value. No legend: the title names it. `reference`: a second line
    to compare with (the S&P 500 shadow portfolio, D-085), dashed, in the second series colour, with a legend.
    `pct`, `reference_pct`: each line's return since the start, added to its hover (D-092).

    The y-axis is fitted to the values (both lines), so a week's move is not a flat line on an axis from zero; the
    wash runs down to the bottom of the plot. Zero stays the floor when the padding would reach it (a history from
    the first deposit), the rule of the enlarged KPI chart (D-076, `live_chart.fitY`)."""
    series, reference = _weekdays(series), _weekdays(reference)
    two_lines = reference is not None and len(reference) > 0  # then the hover names both
    color = TOKENS[mode].series[0]
    fig = _base(mode, height)
    _axis_for(fig, series.index)
    fig.add_trace(
        go.Scatter(
            x=_x(series.index),
            y=series.values,
            name=name,
            mode="lines",
            line={"color": color, "width": 2},
            fill="tozeroy",
            fillcolor=_rgba(color, 0.10),
            **_with_pct(series, pct, hover, name if two_lines else ""),
        )
    )
    if two_lines:
        fig.add_trace(go.Scatter(
            x=_x(reference.index), y=reference.values, name=reference_name, mode="lines",
            line={"color": TOKENS[mode].series[1], "width": 2, "dash": "dot"},
            **_with_pct(reference, reference_pct, hover, reference_name),
        ))
        fig.update_layout(showlegend=True, legend={"orientation": "h", "y": 1.08, "x": 0})
    else:
        fig.update_layout(showlegend=False)
    y_range = _fitted_range([series] if reference is None else [series, reference])
    if y_range is not None:
        fig.update_yaxes(range=y_range)
    return fig


def result_chart(series: pd.Series, *, mode: Mode, height: int = 300, reference: pd.Series | None = None,
                 reference_name: str = "", until: datetime | None = None, pct: pd.Series | None = None,
                 reference_pct: pd.Series | None = None) -> go.Figure:
    """A gain or loss over time, e.g. the result in the period: like the tile's water sparkline, green above the zero
    line and red below it, with the line itself in the first series colour and zero always in sight (D-090).
    `reference`: a second result to compare with (the S&P 500 shadow), dashed, with a legend. Moments within one day
    (1D) get hours on the axis, up to `until`. `pct`, `reference_pct`: each line's return since the start, added to
    its hover (D-092)."""
    series, reference = _weekdays(series), _weekdays(reference)
    tokens = TOKENS[mode]
    color = tokens.series[0]
    fig = _base(mode, height)
    _axis_for(fig, series.index, until)
    values = series.astype(float)
    for part, fill in ((values.clip(upper=0.0), tokens.bad), (values.clip(lower=0.0), tokens.good)):
        if part.abs().sum() > 0:
            fig.add_trace(go.Scatter(x=_x(series.index), y=part.values, mode="lines", line={"width": 0}, fill="tozeroy",
                                     fillcolor=_rgba(fill, 0.18), hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(x=_x(series.index), y=values.values, name="Portfel", mode="lines",
                             line={"color": color, "width": 2}, **_with_pct(series, pct, "%{y:+,.2f} zł")))
    if reference is not None and len(reference):
        fig.add_trace(go.Scatter(
            x=_x(reference.index), y=reference.values, name=reference_name, mode="lines",
            line={"color": tokens.series[1], "width": 2, "dash": "dot"},
            **_with_pct(reference, reference_pct, "%{y:+,.2f} zł", reference_name),
        ))
        fig.update_layout(showlegend=True, legend={"orientation": "h", "y": 1.08, "x": 0})
    else:
        fig.update_layout(showlegend=False)
    fig.add_hline(y=0, line={"color": tokens.baseline, "width": 1})
    zero = pd.Series([0.0], index=series.index[:1])
    y_range = _fitted_range([series, zero] if reference is None else [series, zero, reference])
    if y_range is not None:
        fig.update_yaxes(range=y_range)
    return fig


def _fitted_range(series: Sequence[pd.Series]) -> list[float] | None:
    """[low, high] around the values with 8% padding (as `live_chart.fitY`); zero as the floor when the values never
    go below it and the padding would cross it. None when there is nothing to fit (plotly's autorange then)."""
    values = pd.concat([s.astype(float) for s in series]).replace([float("inf"), float("-inf")], float("nan")).dropna()
    if values.empty:
        return None
    low, high = float(values.min()), float(values.max())
    pad = (high - low) * 0.08 or abs(high) * 0.01 or 1.0
    floor = 0.0 if low >= 0 and low - pad < 0 else low - pad
    return [floor, high + pad]


def line_chart(
    df: pd.DataFrame,
    *,
    mode: Mode,
    colors: dict[str, str] | None = None,
    height: int = 360,
    hover: str = HOVER_PLN,
    y_tickformat: str = ",.0f",
    until: datetime | None = None,
) -> go.Figure:
    """Several series over time. Index: dates, or moments within one day (hours on the axis, up to `until`);
    one column per series, in a stable order."""
    colors = colors or color_map(list(df.columns), mode)
    df = _weekdays(df)
    fig = _base(mode, height)
    _axis_for(fig, df.index, until)
    for column in df.columns:
        fig.add_trace(
            go.Scatter(
                x=_x(df.index),
                y=df[column],
                name=str(column),
                mode="lines",
                line={"color": colors[column], "width": 2},
                hovertemplate=hover,
            )
        )
    fig.update_yaxes(tickformat=y_tickformat)
    fig.update_layout(showlegend=len(df.columns) > 1)
    return fig


def stacked_bars(
    df: pd.DataFrame,
    *,
    mode: Mode,
    colors: dict[str, str] | None = None,
    height: int = 360,
    hover: str = HOVER_PLN,
    negatives_below: bool = False,
) -> go.Figure:
    """Composition over time. Index: periods (or hours within one day); one column per part, in a stable order.

    Segments are separated by a thin line in the surface colour (the "surface gap"),
    and the top of each stack has 4px rounded corners.
    `negatives_below`: parts below zero (e.g. debts) stack downwards from the zero line, the others upwards, instead
    of being taken off the top of the stack.
    """
    tokens = TOKENS[mode]
    colors = colors or color_map(list(df.columns), mode)
    fig = _base(mode, height)
    if is_intraday(df.index):
        _time_axis(fig)
    for column in df.columns:
        fig.add_trace(
            go.Bar(
                x=_x(df.index),
                y=df[column],
                name=str(column),
                marker={"color": colors[column], "line": {"color": tokens.surface, "width": 1}},
                hovertemplate=hover,
            )
        )
    fig.update_xaxes(showspikes=False)
    barmode = "relative" if negatives_below else "stack"
    fig.update_layout(barmode=barmode, barcornerradius=4, showlegend=len(df.columns) > 1)
    return fig


def intraday_chart(
    series: pd.Series, *, baseline: float | None, baseline_label: str, until: datetime, mode: Mode,
    height: int = 340, reference: pd.Series | None = None, reference_name: str = "",
) -> go.Figure:
    """One series during one day, the 1D range (D-070): a 2px line with a 10% wash down to the lowest point (a
    day's moves would vanish on an axis from zero), a dashed line at the previous close (a real threshold, named
    in ink), hours on the axis up to `until`, so the line grows to the right while the day lasts. The hover adds
    the change since that close. `reference`: a second line at the same moments (the S&P 500 shadow, D-091), dashed,
    with a legend, as in `area_total`; its hover too gives the change since that close (D-092)."""
    tokens = TOKENS[mode]
    color = tokens.series[0]
    fig = _base(mode, height)
    _time_axis(fig)
    values = series.astype(float)
    low, high = float(values.min()), float(values.max())
    if reference is not None and len(reference):
        low, high = min(low, float(reference.min())), max(high, float(reference.max()))
    if baseline is not None:
        low, high = min(low, baseline), max(high, baseline)
    pad = (high - low) * 0.12 or abs(high) * 0.002 or 1.0
    floor = low - pad
    fig.add_trace(go.Scatter(x=_x(series.index), y=[floor] * len(series), mode="lines", line={"width": 0},
                             hoverinfo="skip", showlegend=False))
    change = (values / baseline - 1).to_numpy() if baseline else [0.0] * len(values)
    fig.add_trace(go.Scatter(
        x=_x(series.index), y=values, name="Portfel", mode="lines", line={"color": color, "width": 2},
        fill="tonexty", fillcolor=_rgba(color, 0.10), customdata=change,
        hovertemplate=f"{HOVER_PLN} · %{{customdata:+.2%}}<extra></extra>" if baseline else
        f"{HOVER_PLN}<extra></extra>",
    ))
    if reference is not None and len(reference):
        fig.add_trace(go.Scatter(
            x=_x(reference.index), y=reference.values, name=reference_name, mode="lines",
            line={"color": tokens.series[1], "width": 2, "dash": "dot"},
            **_with_pct(reference, reference / baseline - 1 if baseline else None, HOVER_PLN, reference_name),
        ))
        # Plotly reverses the legend of filled ("tonexty") charts; keep the portfolio first.
        fig.update_layout(showlegend=True, legend={"orientation": "h", "y": 1.08, "x": 0, "traceorder": "normal"})
    else:
        fig.update_layout(showlegend=False)
    if baseline is not None:
        fig.add_hline(y=baseline, line={"color": tokens.ink_muted, "width": 1, "dash": "dash"},
                      annotation={"text": baseline_label, "font": {"color": tokens.ink_secondary, "size": 12}},
                      annotation_position="top left")
    fig.update_xaxes(range=[series.index[0], until])
    fig.update_yaxes(range=[floor, high + pad])
    return fig


def drawdown_chart(series: pd.Series, *, mode: Mode, height: int = 220) -> go.Figure:
    """Underwater chart: how far below its previous peak the series is (values <= 0)."""
    color = TOKENS[mode].bad
    series = _weekdays(series)
    deepest = float(-series.min()) if series.notna().any() else 0.0
    decimals = 0 if deepest >= 0.05 else 1 if deepest >= 0.005 else 2  # else several ticks would all read "0%"
    fig = _base(mode, height)
    _axis_for(fig, series.index)
    fig.add_trace(
        go.Scatter(
            x=_x(series.index), y=series.values, name="Spadek od szczytu", mode="lines",
            line={"color": color, "width": 2}, fill="tozeroy", fillcolor=_rgba(color, 0.10),
            hovertemplate=f"%{{y:.{min(decimals + 1, 2)}%}}<extra></extra>",
        )
    )
    fig.update_yaxes(tickformat=f".{decimals}%", rangemode="tozero")
    fig.update_layout(showlegend=False)
    return fig


MONTHS_PL = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"]
_DIVERGING = {  # red (loss) <- neutral grey -> blue (gain); validated diverging pair
    "light": ["#e34948", "#f0efec", "#2a78d6"],
    "dark": ["#e66767", "#383835", "#3987e5"],
}


def returns_heatmap(grid: pd.DataFrame, *, mode: Mode, cap: float = 0.08) -> go.Figure:
    """Monthly returns: rows = years, columns = months; diverging colour around 0.

    The scale is symmetric and capped at +/- `cap`, so one extreme month does not wash
    out the rest. Every cell prints its value; empty months stay blank.
    """
    tokens = TOKENS[mode]
    low, mid, high = _DIVERGING[mode]
    months = grid[list(range(1, 13))]
    text = [[fmt_pct(v, 1) if pd.notna(v) else "" for v in row] for row in months.to_numpy()]
    fig = go.Figure(layout={"template": template(mode), "height": 70 + 38 * len(months)})
    fig.add_trace(
        go.Heatmap(
            z=months.to_numpy(), x=MONTHS_PL, y=[str(y) for y in months.index],
            zmin=-cap, zmax=cap, zmid=0, colorscale=[[0, low], [0.5, mid], [1, high]], showscale=False,
            text=text, texttemplate="%{text}", textfont={"size": 12, "color": tokens.ink_primary},
            xgap=2, ygap=2, hovertemplate="%{x} %{y}: <b>%{text}</b><extra></extra>",
        )
    )
    fig.update_xaxes(side="top", showgrid=False, showline=False, tickformatstops=None)
    fig.update_yaxes(autorange="reversed", showgrid=False, type="category")
    fig.update_layout(hovermode="closest", margin={"l": 8, "r": 8, "t": 30, "b": 8})
    return fig


def category_bars(
    values: pd.Series,
    *,
    mode: Mode,
    colors: dict[str, str] | None = None,
    height: int = 320,
    hover_unit: str = "zł",
) -> go.Figure:
    """Value per part today, one column each (e.g. cash per bank account), with its share.

    Index: part names; values > 0. The column's colour follows the part, never its
    rank; the share of the whole is printed above the column and in the tooltip.
    No legend: the x-axis names every column.
    """
    values = values[values > 0]
    colors = colors or color_map(sorted(str(k) for k in values.index), mode)
    total = float(values.sum()) or 1.0
    shares = values / total
    names = [str(k) for k in values.index]
    fig = go.Figure(layout={"template": template(mode), "height": height})
    fig.add_trace(
        go.Bar(
            x=names, y=values.values, name="",
            marker={"color": [colors[n] for n in names]},
            text=[fmt_pct(s, 0, signed=False) for s in shares], textposition="outside", cliponaxis=False,
            textfont={"color": TOKENS[mode].ink_primary, "size": 13},
            customdata=(shares * 100).to_numpy(),
            hovertemplate=f"<b>%{{y:,.2f}} {hover_unit}</b> · %{{customdata:.1f}}%<extra>%{{x}}</extra>",
        )
    )
    fig.update_yaxes(tickformat=",.0f", rangemode="tozero")
    fig.update_xaxes(type="category", showgrid=False)
    fig.update_layout(showlegend=False, bargap=0.45, barcornerradius=4, hovermode="closest",
                      margin={"t": 30})
    return fig


APART = "__apart__"  # the category of the heading row of `paired_bars`
LABEL_GAP = 10  # px between a part's name and its bars in `paired_bars`
LABEL_ROOM = 150  # px right of the longest bar in `paired_bars`, for its label ("100,0% · 1 234 567 zł")


def paired_bars(
    first: pd.Series,
    second: pd.Series,
    *,
    names: tuple[str, str],
    mode: Mode,
    amounts: pd.Series | None = None,
    apart: str = "",
    apart_note: str = "",
) -> go.Figure:
    """Two shares per part side by side, e.g. the portfolio and a model portfolio per asset class (D-116).

    Index of `first`: the part names in display order, the first on top; values are fractions of a whole. Horizontal
    bars, so long names read; the first series in series colour 1 and the second in colour 2 (the portfolio and its
    reference, as on Portfel), with a legend. `amounts`: PLN per part of the first series, added to its hover and its
    label. Each bar carries its share (and amount) as a label just past its end, in text ink; the axis runs from 0 to
    the longest bar (100 % at most), and the labels go into the room kept right of it.

    The parts `second` lacks (not in its index) move to the end, into a shaded group under a heading row: `apart` in
    bold on the left (e.g. "Poza modelem"), `apart_note` in muted ink across (e.g. what 0 % means there). The second
    series has no bar there, and the first one's bar sits in the middle of its row, not beside an empty place.
    """
    tokens = TOKENS[mode]
    lacking = [k for k in first.index if k not in second.index]
    first = first.reindex([k for k in first.index if k in second.index] + lacking)
    parts = [str(k) for k in first.index]
    grouped = bool(apart) and 0 < len(lacking) < len(parts)
    present = len(parts) - len(lacking)
    order = [*parts[:present], APART, *parts[present:]] if grouped else parts
    # Each bar placed by hand (overlay, an offset per bar): a pair shares its row, a lone bar takes its middle.
    width = 0.35
    alone = [k in lacking for k in first.index]
    fig = go.Figure(layout={"template": template(mode), "height": max(200, 44 * len(order) + 90)})
    money = amounts.reindex(first.index).to_numpy() if amounts is not None else None
    hover_money = " · %{customdata:,.0f} zł" if money is not None else ""
    label = {"textposition": "outside", "cliponaxis": False, "constraintext": "none",
             "outsidetextfont": {"color": tokens.ink_secondary, "size": 12}}
    fig.add_trace(go.Bar(
        y=parts, x=first.to_numpy(), orientation="h", name=names[0], customdata=money, width=width,
        offset=[-width / 2 if a else -width for a in alone], texttemplate=f"%{{x:.1%}}{hover_money}", **label,
        marker={"color": tokens.series[0], "line": {"color": tokens.surface, "width": 1}},
        hovertemplate=f"<b>%{{x:.1%}}</b>{hover_money}<extra>{names[0]}</extra>",
    ))
    fig.add_trace(go.Bar(
        y=parts[:present], x=second.reindex(first.index[:present]).to_numpy(), orientation="h", name=names[1],
        width=width, offset=0.0, marker={"color": tokens.series[1], "line": {"color": tokens.surface, "width": 1}},
        texttemplate="%{x:.1%}", **label,
        hovertemplate=f"<b>%{{x:.1%}}</b><extra>{names[1]}</extra>",
    ))
    labels = {APART: f'<span style="color:{tokens.ink_primary}"><b>{apart}</b></span>'} if grouped else {}
    if grouped:
        # A shaded band from the heading row down, across the names too, so the group reads as one.
        band = {"type": "rect", "yref": "y", "y0": present - 0.5, "y1": len(order) - 0.5, "layer": "below",
                "fillcolor": tokens.gridline, "opacity": 0.6, "line": {"width": 0}}
        fig.add_shape(**band, xref="paper", x0=0, x1=1)
        fig.add_shape(**band, xref="paper", xsizemode="pixel", xanchor=0, x0=-400, x1=0)
        fig.add_shape(type="line", xref="paper", x0=0, x1=1, yref="y", y0=present - 0.5, y1=present - 0.5,
                      line={"color": tokens.baseline, "width": 1})
        if apart_note:
            fig.add_annotation(xref="paper", x=0, xanchor="left", xshift=8, yref="y", y=APART, showarrow=False,
                               text=apart_note, font={"color": tokens.ink_muted, "size": 12})
    longest = max(len(p) for p in [*parts, apart]) if parts else 0
    fig.update_yaxes(type="category", categoryorder="array", categoryarray=order, autorange="reversed",
                     tickmode="array", tickvals=order, ticktext=[labels.get(k, k) for k in order], showgrid=False,
                     ticklabelstandoff=LABEL_GAP)  # the same gap between every name and its bars
    longest_bar = max([float(first.max()), *second.reindex(first.index[:present]).tolist(), 0.01])
    fig.update_xaxes(tickformat=".0%", range=[0, min(longest_bar, 1.0)], showspikes=False)
    # Room for the longest name: automargin alone measures before the page's font is in, and cut its first letters.
    fig.update_layout(barmode="overlay", barcornerradius=4, hovermode="closest", showlegend=True,
                      margin={"l": 7 * longest + 24 + LABEL_GAP, "r": LABEL_ROOM})
    return fig


SPARK_HOVER = {"money": "%{y:,.2f} zł", "pct": "%{y:+.1%}"}


def sparkline(values: Sequence[float], *, color: str, kind: str = "money", mode: Mode, height: int = 56,
              water: bool = False) -> dict:
    """KPI tile sparkline: area down to the lowest point, Polish number format in the hover (12 345,67 zł).

    `water=True` fills from the zero line instead: red below it (under water), green above it.
    A plain dict in Plotly's JSON form, not a `go.Figure`: every tile redraws with every live tick, and the figure
    object would only validate what this function always writes the same way (D-071, D-111). A test validates it.
    """
    tokens = TOKENS[mode]
    y = [float(v) for v in values]
    x = list(range(len(y)))
    line = {"type": "scatter", "x": x, "mode": "lines", "showlegend": False}
    if water:
        traces = [
            {**line, "y": part, "fill": "tozeroy", "fillcolor": _rgba(fill, 0.30), "line": {"width": 0},
             "hoverinfo": "skip"}
            for part, fill in (([min(v, 0.0) for v in y], tokens.bad), ([max(v, 0.0) for v in y], tokens.good))
            if any(part)
        ]
        traces.append({**line, "y": y, "line": {"color": tokens.ink_secondary, "width": 1.5},
                       "hovertemplate": f"{SPARK_HOVER[kind]}<extra></extra>"})
        shapes = [{"type": "line", "xref": "x domain", "x0": 0, "x1": 1, "yref": "y", "y0": 0, "y1": 0,
                   "line": {"color": tokens.baseline, "width": 1}}]
    else:
        floor = min(y)
        traces = [
            {**line, "y": [floor] * len(y), "line": {"width": 0}, "hoverinfo": "skip"},
            {**line, "y": y, "fill": "tonexty", "fillcolor": _rgba(color, 0.18), "line": {"color": color, "width": 2},
             "hovertemplate": f"{SPARK_HOVER[kind]}<extra></extra>"},
        ]
        shapes = []
    return {"data": traces, "layout": {
        "template": template_json(mode), "height": height, "shapes": shapes,
        "margin": {"l": 0, "r": 0, "t": 4, "b": 0}, "hovermode": "x", "showlegend": False,
        "hoverlabel": {"bgcolor": tokens.surface, "bordercolor": tokens.gridline},
        # The axis stays "visible" but bare: Plotly draws the hover line (spike) only on a visible axis.
        "xaxis": {"visible": True, "showticklabels": False, "showgrid": False, "zeroline": False, "showline": False,
                  "ticks": "", "fixedrange": True, "showspikes": True, "spikemode": "across", "spikesnap": "data",
                  "spikethickness": 1, "spikedash": "solid", "spikecolor": tokens.ink_muted},
        "yaxis": {"visible": False, "fixedrange": True},
    }}


DETAIL_HOVER = {"money": "%{y:,.2f} zł", "pct": "%{y:+.2%}"}
# Range buttons of the full chart; "Okres" = the window picked on the page.
_RANGE_BUTTONS = [
    {"count": 1, "label": "1D", "step": "day", "stepmode": "todate"},  # from midnight, like the "Dzisiaj" tile
    {"count": 7, "label": "1T", "step": "day", "stepmode": "backward"},
    {"count": 1, "label": "1M", "step": "month", "stepmode": "backward"},
    {"count": 6, "label": "6M", "step": "month", "stepmode": "backward"},
    {"count": 1, "label": "YTD", "step": "year", "stepmode": "todate"},
    {"count": 1, "label": "1R", "step": "year", "stepmode": "backward"},
    {"count": 3, "label": "3L", "step": "year", "stepmode": "backward"},
    {"label": "Maks.", "step": "all"},
]
DETAIL_CONFIG = {**PLOTLY_CONFIG, "scrollZoom": True, "displayModeBar": True}
SPARK_CONFIG = {**PLOTLY_CONFIG, "displayModeBar": False}


def detail_chart(
    series: pd.Series, *, name: str, mode: Mode, kind: str = "money", start: pd.Timestamp | None = None,
    height: int = 520, today: pd.Series | None = None,
) -> go.Figure:
    """Full history of one KPI for the enlarged view: zoom with the wheel or a box, a range slider
    below and range buttons above (1D, 1T, 1M, 6M, YTD, 1R, 3L, Maks.). Opens on `start` (the page's period) when
    given. A series within one day (1D, D-070) gets hours on the axis and no slider or range buttons.

    `today`: the current day every 5 minutes (aware moments), drawn after the daily history in place of its last
    day, so "1D" shows the day (D-076); in 1T and 1M the period every hour instead, without weekends (D-097). The
    y-axis follows the visible range (`ui.live_chart`), so a day's move or a week's is not a flat line on an axis
    made for years."""
    tokens = TOKENS[mode]
    color = tokens.series[0]
    series, today = _weekdays(series), _weekdays(today)
    fig = _base(mode, height)
    line = {"mode": "lines", "line": {"color": color, "width": 2}, "fill": "tozeroy",
            "fillcolor": _rgba(color, 0.10), "showlegend": False}
    if today is not None and len(today) > 1 and not is_intraday(series.index):
        moments = today.index.tz_convert(datetime.now().astimezone().tzinfo).tz_localize(None)
        daily = series[series.index < moments[0].normalize()]
        fig.add_trace(go.Scatter(x=daily.index, y=daily.values, name=name, **line,
                                 hovertemplate=f"%{{x|%d.%m.%Y}}: {DETAIL_HOVER[kind]}<extra></extra>"))
        # The day starts from the last daily point, so the two parts join.
        x = list(daily.index[-1:]) + list(moments)
        y = list(daily.values[-1:]) + list(today.values)
        fig.add_trace(go.Scatter(x=x, y=y, name=name, **line,
                                 hovertemplate=f"%{{x|%d.%m %H:%M}}: {DETAIL_HOVER[kind]}<extra></extra>"))
        fig.update_layout(hovermode="closest")
        if is_hourly(today.index):
            fig.update_xaxes(rangebreaks=WEEKEND_BREAK)
        last = moments[-1]
    else:
        fig.add_trace(go.Scatter(x=_x(series.index), y=series.values, name=name, **line,
                                 hovertemplate=f"{DETAIL_HOVER[kind]}<extra></extra>"))
        fig.update_layout(hovermode="x")
        last = series.index[-1] if len(series) else None
    fig.update_layout(dragmode="zoom", margin={"t": 48})
    if is_intraday(series.index):
        # A day's moves would vanish on an axis from zero: the line alone, on an axis that fits it.
        _time_axis(fig)
        fig.update_traces(fill="none")
        fig.update_yaxes(tickformat=",.1%" if kind == "pct" else ",.0f", fixedrange=False, rangemode="normal")
        return fig
    fig.update_xaxes(
        rangeslider={"visible": True, "thickness": 0.08, "bgcolor": tokens.surface, "bordercolor": tokens.gridline},
        rangeselector={
            "buttons": _RANGE_BUTTONS, "x": 0, "y": 1.08, "bgcolor": tokens.surface, "activecolor": tokens.gridline,
            "bordercolor": tokens.gridline, "borderwidth": 1, "font": {"color": tokens.ink_secondary, "size": 12},
        },
    )
    if is_hourly(series.index):  # a series every hour (1T, 1M): hours in the hover, no weekends (D-097)
        _hours_axis(fig)
    if start is not None and last is not None and len(series) and not _moments(series.index) \
            and start > series.index[0]:
        fig.update_xaxes(range=[start, last])
    fig.update_yaxes(tickformat=",.0%" if kind == "pct" else ",.0f", fixedrange=False)
    fig.update_layout(meta={"fa_fit_y": True})  # ui.live_chart fits the y-axis to what is visible
    return fig


def _render(fig: go.Figure | dict | live_chart.ReadyFigure, *, key: str | None, config: dict, live: bool) -> None:
    """A live chart updates in place on the next run with the same key (D-072); others are Streamlit's own."""
    if live and key and live_chart.available():
        live_chart.live_plotly(fig, key=key, config=config)
    else:
        figure = fig.figure if isinstance(fig, live_chart.ReadyFigure) else fig
        st.plotly_chart(figure, theme=None, config=config, key=key)


def show_detail(fig: go.Figure, *, key: str, view: str | None = None) -> None:
    """The enlarged KPI chart; live, since an open dialog is redrawn with every live tick. `view` as in `show`."""
    if view is not None:
        fig.update_layout(uirevision=view)
    _render(fig, key=key, config=DETAIL_CONFIG, live=True)


def show_spark(fig: go.Figure | dict, *, key: str) -> None:
    """A KPI tile sparkline; live, since the tiles redraw with every live tick."""
    _render(fig, key=key, config=SPARK_CONFIG, live=True)


def show(fig: go.Figure | live_chart.ReadyFigure, *, key: str | None = None, live: bool = False,
         view: str | None = None) -> None:
    """Render with our own template (theme=None) and the trimmed modebar. `live=True` for a chart in a live fragment:
    it then changes in place instead of being drawn again from scratch (D-072).

    `view` names what the chart shows (e.g. the period). The viewer's zoom and pan survive live redraws of the same
    view; a new view starts from the figure's own axes. Without it Plotly would carry a zoom on "Maks." over to the
    hours of "1D", since the chart is no longer drawn anew. A `ReadyFigure` carries its view already.
    """
    if view is not None:
        fig.update_layout(uirevision=view)
    _render(fig, key=key, config=PLOTLY_CONFIG, live=live)
