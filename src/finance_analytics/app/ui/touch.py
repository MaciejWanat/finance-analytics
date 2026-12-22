"""Charts on a touch screen (D-136, D-137).

plotly.js takes every touch that starts on a chart for its own zoom and cancels the browser's scrolling, so a page
made mostly of charts could hardly be scrolled with a finger. A small script (an invisible Streamlit component,
installed once per page, like `ui.ticker`) keeps such touches from it: the page scrolls, and a tap still reaches the
chart as the mouse events a browser sends after it, so it shows the values and works the legend. It covers our live
charts and Streamlit's own alike. The enlarged chart in a dialog keeps the zoom with a finger.

Also hidden here: the chart toolbar, which plotly.js keeps always visible without a hover, over the legend and the
range buttons.

Everything applies only with `(hover: none)`, the condition plotly.js uses: a phone or a tablet, not a laptop that has
a touch screen next to a mouse.
"""

from __future__ import annotations

import streamlit as st

KEY = "fa_touch"

_JS = """
export default function () {
  if (window.__faTouch) return;
  window.__faTouch = true;
  const touchOnly = window.matchMedia("(hover: none)");
  // Captured above the chart, so before its own listeners; passive: the browser may start scrolling at once.
  document.addEventListener("touchstart", (event) => {
    const target = event.target;
    if (!touchOnly.matches || !target.closest) return;
    if (target.closest(".js-plotly-plot") && !target.closest('[role="dialog"]')) event.stopPropagation();
  }, { capture: true, passive: true });
}
"""

_CSS = """
.st-key-fa_touch { display: none; }
@media (hover: none) { .js-plotly-plot .modebar { display: none; } }
"""

_component = st.components.v2.component(KEY, js=_JS, css=_CSS, isolate_styles=False)


def install_touch() -> None:
    """Mount the (invisible) script once per full run."""
    _component(key=KEY)
