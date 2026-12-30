"""Chart look: palette, Plotly template and chart config (D-012).

The categorical palette is the validated reference palette: fixed slot order, light
and dark steps chosen separately, CVD-checked against the surfaces below. Light-mode
contrast is below 3:1 for three slots, so charts always ship a legend and pages a
table view.

Rules:
- colours follow the entity (an account, an instrument), never its rank; use color_map()
- never cycle the palette; past 8 series fold into "Inne" (other)
- text uses ink tokens, never a series colour
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import plotly.graph_objects as go

Mode = Literal["light", "dark"]

OTHER_LABEL = "Inne"
# Polish names of the asset classes (instruments.asset_class, plus bonds and cash), in their display order.
ASSET_CLASS_LABELS = {
    "stock": "Akcje", "etf": "ETF", "bond": "Obligacje", "precious_metals": "Metale szlachetne", "cash": "Gotówka",
    "crypto": "Krypto", "other": OTHER_LABEL,
}
# Polish names of the classes of the model portfolios (D-116), as the source calculator names them.
MODEL_CLASS_LABELS = {
    "equity_global": "Akcje globalne", "equity_developed": "Akcje rynków rozwiniętych",
    "equity_emerging": "Akcje rynków wschodzących", "equity_us": "Akcje USA", "equity_pl": "Akcje polskie",
    "bonds_global": "Obligacje globalne", "bonds_us": "Obligacje USA", "bonds_us_long": "Obligacje skarbowe USA 20+",
    "bonds_us_mid": "Obligacje skarbowe USA 7–10 lat", "bonds_pl": "Obligacje polskie", "edo": "EDO",
    "gold": "Złoto", "commodities": "Surowce", "deposit": "Gotówka", "us_bills": "Bony skarbowe USA",
    "crypto": "Krypto", "outside": "Poza modelem", "unclassed": "Bez klasy",
}
# Polish names of the parts of the net worth (`net_worth.GROUP_ORDER`, D-143), in the order they are stacked and listed.
WEALTH_GROUP_LABELS = {
    "portfolio": "Portfel", "property": "Nieruchomości", "land": "Ziemia", "gold": "Złoto", "car": "Samochody",
    "pension": "PPK, PPE i OFE", "other": OTHER_LABEL, "debt": "Długi",
}
MODEL_PROFILE_LABELS = {"cautious": "Ostrożne", "moderate": "Umiarkowane", "aggressive": "Agresywne", None: "Własne"}
FONT_FAMILY ='"Source Sans Pro", "Source Sans 3", system-ui, -apple-system, "Segoe UI", sans-serif'


@dataclass(frozen=True)
class Tokens:
    surface: str
    ink_primary: str
    ink_secondary: str
    ink_muted: str
    gridline: str
    baseline: str
    border: str
    other: str  # the folded "Inne" series
    good: str  # positive change (text)
    bad: str  # negative change (text)
    caution: str  # an in-between state, e.g. pre-market (a status dot, not text)
    spent: str  # money put in, neither a gain nor a loss (text, D-171)
    series: tuple[str, ...]


TOKENS: dict[Mode, Tokens] = {
    "light": Tokens(
        surface="#fcfcfb",
        ink_primary="#0b0b0b",
        ink_secondary="#52514e",
        ink_muted="#898781",
        gridline="#e1e0d9",
        baseline="#c3c2b7",
        border="rgba(11,11,11,0.10)",
        other="#a8a69f",
        good="#006300",
        bad="#d03b3b",
        caution="#d18b00",
        spent="#7a5c00",
        series=("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"),
    ),
    "dark": Tokens(
        surface="#1a1a19",
        ink_primary="#f0efec",
        ink_secondary="#c3c2b7",
        ink_muted="#898781",
        gridline="#2c2c2a",
        baseline="#383835",
        border="rgba(255,255,255,0.10)",
        other="#6b6a65",
        good="#0ca30c",
        bad="#e66767",
        caution="#c98500",
        spent="#ecd9a0",
        series=("#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#0ca30c", "#9085e9", "#e66767"),
    ),
}

# Passed to every chart (config=...): no logo, no clutter, PNG export kept. plotly.js has a "Share chart..." button,
# on by default, which uploads the chart with its data to Plotly's server: off, and no address to send to (D-136).
PLOTLY_CONFIG = {
    "showSendToCloud": False,
    "plotlyServerURL": "",
    "displaylogo": False,
    "modeBarButtonsToRemove": [
        "select2d", "lasso2d", "autoScale2d", "toggleSpikelines",
        "hoverClosestCartesian", "hoverCompareCartesian",
    ],
    "toImageButtonOptions": {"format": "png", "scale": 2},
}


def color_map(keys: list[str], mode: Mode) -> dict[str, str]:
    """Assign palette slots to entities in the given (stable) order.

    Pass keys in a stable order (e.g. sorted account ids), not ranked by value, so a
    filter that hides one series does not repaint the others. Keys beyond the 8th
    slot get the neutral "other" colour; callers should fold them into OTHER_LABEL.
    """
    tokens = TOKENS[mode]
    mapping = {key: tokens.series[i] for i, key in enumerate(keys[: len(tokens.series)])}
    for key in keys[len(tokens.series):]:
        mapping[key] = tokens.other
    mapping[OTHER_LABEL] = tokens.other
    return mapping


# The palette slot of each asset class (D-040): fixed, so a new class never repaints the others. Crypto (D-118) skips
# slot 6: its green is too close to the bonds' teal in dark mode and, for red-green colour blindness, to the ETFs'
# orange; the violet of slot 7 parts from every class but Akcje, which is seldom next to a small crypto part.
ASSET_CLASS_SLOTS = {"stock": 0, "etf": 1, "bond": 2, "precious_metals": 3, "cash": 4, "crypto": 6}


def asset_class_colors(mode: Mode) -> dict[str, str]:
    """The colour of each asset class by its Polish label, "Inne" in the neutral colour."""
    tokens = TOKENS[mode]
    colors = {ASSET_CLASS_LABELS[c]: tokens.series[slot] for c, slot in ASSET_CLASS_SLOTS.items()}
    return colors | {OTHER_LABEL: tokens.other}


# The palette slot of each part of the net worth: fixed, so a part keeps its colour when another appears. The slots
# follow the stacking order, the one the palette was validated in. Debts take the violet, not a red: owing is not a
# loss. "Inne" stays neutral.
WEALTH_GROUP_SLOTS = {"portfolio": 0, "property": 1, "land": 2, "gold": 3, "car": 4, "pension": 5, "debt": 6}


def wealth_colors(mode: Mode) -> dict[str, str]:
    """The colour of each part of the net worth by its Polish label."""
    tokens = TOKENS[mode]
    colors = {WEALTH_GROUP_LABELS[g]: tokens.series[slot] for g, slot in WEALTH_GROUP_SLOTS.items()}
    return colors | {OTHER_LABEL: tokens.other}


def _axis(tokens: Tokens, grid: bool) -> dict:
    return {
        "showgrid": grid,
        "gridcolor": tokens.gridline,
        "gridwidth": 1,
        "zeroline": False,
        "showline": not grid,
        "linecolor": tokens.baseline,
        "linewidth": 1,
        "ticks": "",
        "tickfont": {"color": tokens.ink_muted, "size": 12},
        "title": {"font": {"color": tokens.ink_secondary, "size": 12}},
        "automargin": True,
    }


@lru_cache(maxsize=2)  # built once per mode: live redraws make many charts a second (D-071)
def template(mode: Mode) -> go.layout.Template:
    """The Plotly template of a mode. Shared: a figure copies it, so never change the returned object."""
    tokens = TOKENS[mode]
    return go.layout.Template(
        layout={
            "font": {"family": FONT_FAMILY, "color": tokens.ink_primary, "size": 13},
            "colorway": list(tokens.series),
            "paper_bgcolor": "rgba(0,0,0,0)",
            "plot_bgcolor": "rgba(0,0,0,0)",
            # Polish number format: decimal comma, space as thousands separator.
            "separators": ", ",
            "margin": {"l": 8, "r": 8, "t": 36, "b": 8},
            "xaxis": _axis(tokens, grid=False),
            "yaxis": _axis(tokens, grid=True),
            "legend": {
                "orientation": "h",
                "x": 0,
                "xanchor": "left",
                "y": 1.02,
                "yanchor": "bottom",
                "bgcolor": "rgba(0,0,0,0)",
                "font": {"color": tokens.ink_secondary, "size": 12},
                "title": {"text": ""},
            },
            "hovermode": "x unified",
            "hoverlabel": {
                "bgcolor": tokens.surface,
                "bordercolor": tokens.border,
                "font": {"family": FONT_FAMILY, "color": tokens.ink_primary, "size": 13},
            },
            "spikedistance": -1,
            "bargap": 0.35,
        },
        data={
            "scatter": [go.Scatter(line={"width": 2, "shape": "linear"}, marker={"size": 8})],
            "bar": [go.Bar(marker={"line": {"width": 0}})],
        },
    )


@lru_cache(maxsize=2)
def template_json(mode: Mode) -> dict:
    """`template` as plain JSON data, for charts written as a dict (`charts.sparkline`). Shared: never change it."""
    return template(mode).to_plotly_json()
