from datetime import date

import pandas as pd
import pytest
from ui.fmt import MINUS, NBSP, fmt_date, fmt_money, fmt_money_compact, fmt_number, fmt_pct
from ui.theme import OTHER_LABEL, TOKENS, color_map, template


def test_polish_number_formatting():
    assert fmt_number(12345.678, 2) == f"12{NBSP}345,68"
    assert fmt_number(-1234.5, 1) == f"{MINUS}1{NBSP}234,5"
    assert fmt_number(-0.001, 2) == "0,00"
    assert fmt_number(None) == "–"
    assert fmt_number(float("nan")) == "–"


def test_money_percent_and_date():
    assert fmt_money(12345.6) == f"12{NBSP}345,60{NBSP}zł"
    assert fmt_money(99, "USD") == f"99,00{NBSP}USD"
    assert fmt_money(250, signed=True, decimals=0) == f"+250{NBSP}zł"
    assert fmt_pct(0.034) == "+3,4%"
    assert fmt_pct(-0.0123, 2) == f"{MINUS}1,23%"
    assert fmt_money_compact(1284) == f"1{NBSP}284{NBSP}zł"
    assert fmt_money_compact(129_400) == f"129,4{NBSP}tys.{NBSP}zł"
    assert fmt_money_compact(4_210_000) == f"4,21{NBSP}mln{NBSP}zł"
    assert fmt_date(date(2026, 11, 16)) == "16.11.2026"


def test_color_follows_entity_not_rank():
    full = color_map(["a", "b", "c"], "light")
    filtered = color_map(["a", "c"], "light")
    assert full["a"] == filtered["a"] == TOKENS["light"].series[0]
    # Callers keep keys in a stable order; the slot is the position in that order.
    assert full["c"] == TOKENS["light"].series[2]
    assert filtered["c"] == TOKENS["light"].series[1]


def test_palette_never_cycles():
    keys = [f"s{i}" for i in range(10)]
    colors = color_map(keys, "dark")
    assert len({colors[k] for k in keys[:8]}) == 8
    assert colors["s8"] == colors["s9"] == colors[OTHER_LABEL] == TOKENS["dark"].other


def test_template_uses_polish_separators_and_transparent_background():
    for mode in ("light", "dark"):
        layout = template(mode).layout
        assert layout.separators == ", "
        assert layout.paper_bgcolor == "rgba(0,0,0,0)"
        assert list(layout.colorway) == list(TOKENS[mode].series)


def test_chart_builders_produce_figures():
    from ui.charts import area_total, line_chart, stacked_bars

    idx = pd.date_range("2026-01-01", periods=5, freq="D")
    df = pd.DataFrame({"A": range(5), "B": range(5, 10)}, index=idx)
    assert len(area_total(df["A"], name="A", mode="light").data) == 1
    assert len(line_chart(df, mode="dark").data) == 2
    bars = stacked_bars(df, mode="light")
    assert bars.layout.barmode == "stack"


def test_area_total_fits_the_y_axis_to_the_values():
    from ui.charts import area_total

    idx = pd.date_range("2026-01-01", periods=7, freq="D")
    week = pd.Series([480_000.0, 482_000, 479_000, 485_000, 490_000, 488_000, 491_000], index=idx)
    low, high = area_total(week, name="Portfel", mode="light").layout.yaxis.range
    assert 470_000 < low < 479_000 and 491_000 < high < 500_000  # a week's move, not an axis from zero

    # The reference line counts too, so it is never cut off.
    sp500 = pd.Series(470_000.0, index=idx)
    low, _ = area_total(week, name="Portfel", mode="light", reference=sp500, reference_name="S&P").layout.yaxis.range
    assert low < 470_000

    # A history from the first deposit keeps zero as its floor.
    growth = pd.Series([1_000.0, 50_000, 120_000, 200_000], index=idx[:4])
    assert area_total(growth, name="Portfel", mode="light").layout.yaxis.range[0] == 0


def test_category_bars_one_column_per_part_with_shares():
    from ui.charts import category_bars

    fig = category_bars(pd.Series({"B": 300.0, "A": 100.0, "Z": 0.0}), mode="light")
    (trace,) = fig.data
    assert list(trace.x) == ["B", "A"]  # zero-value parts are dropped
    assert list(trace.text) == ["75%", "25%"]
    assert not fig.layout.showlegend


def test_paired_bars_two_series_per_part_in_the_given_order():
    from ui.charts import APART, paired_bars
    from ui.theme import TOKENS

    own = pd.Series({"Akcje": 0.6, "Złoto": 0.1, "Obligacje": 0.3})
    model = pd.Series({"Akcje": 0.8, "Obligacje": 0.2})
    fig = paired_bars(own, model, names=("Twój portfel", "Model"), mode="dark", amounts=own * 1000,
                      apart="Poza modelem", apart_note="model ich nie ma")
    first, second = fig.data
    assert list(first.y) == ["Akcje", "Obligacje", "Złoto"]  # what the model lacks goes last
    assert list(second.y) == ["Akcje", "Obligacje"] and list(second.x) == [0.8, 0.2]  # no bar where it has none
    # A pair shares its row; a lone bar sits in the middle of its own.
    assert list(first.offset) == [-first.width, -first.width, -first.width / 2] and second.offset == 0
    assert (first.marker.color, second.marker.color) == TOKENS["dark"].series[:2]
    assert fig.layout.showlegend and fig.layout.barmode == "overlay"
    assert "zł" in first.hovertemplate and "zł" not in second.hovertemplate
    # A heading row "Poza modelem" before the group, a line above it and a shaded band behind the group.
    assert list(fig.layout.yaxis.categoryarray) == ["Akcje", "Obligacje", APART, "Złoto"]
    assert "<b>Poza modelem</b>" in fig.layout.yaxis.ticktext[2]
    # Labels past the bars' ends (share, and the amount for the portfolio), on an axis up to the longest bar.
    assert first.textposition == second.textposition == "outside" and not first.cliponaxis
    assert "zł" in first.texttemplate and "zł" not in second.texttemplate
    assert tuple(fig.layout.xaxis.range) == (0, 0.8) and fig.layout.margin.r > 0
    full = paired_bars(pd.Series({"A": 0.9}), pd.Series({"A": 1.0}), names=("a", "b"), mode="light")
    assert tuple(full.layout.xaxis.range) == (0, 1.0)  # 100 % at most
    assert fig.layout.yaxis.ticklabelstandoff == 10  # a gap between the names and the bars, the same on every row
    line = next(s for s in fig.layout.shapes if s.type == "line")
    assert line.y0 == line.y1 == 1.5
    assert {(s.y0, s.y1) for s in fig.layout.shapes if s.type == "rect"} == {(1.5, 3.5)}
    assert [a.text for a in fig.layout.annotations] == ["model ich nie ma"]
    # Nothing lacking, or nothing else: no group.
    for other in (own, model.iloc[:0]):
        plain = paired_bars(own, other, names=("a", "b"), mode="light", apart="x")
        assert not plain.layout.shapes and APART not in plain.layout.yaxis.categoryarray


def test_every_glossary_key_used_by_pages_exists():
    import re

    from conftest import APP
    from ui.glossary import G

    used = set()
    for path in APP.rglob("*.py"):
        used |= set(re.findall(r'G\["([a-z0-9_]+)"\]', path.read_text(encoding="utf-8")))
    assert used, "pages should use the glossary"
    assert used <= set(G), sorted(used - set(G))


def test_duration_and_relative_moment():
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from ui.fmt import fmt_duration, fmt_when

    assert fmt_duration(timedelta(hours=2, minutes=14)) == f"2{NBSP}h 14{NBSP}min"
    assert fmt_duration(timedelta(hours=3, minutes=5)) == f"3{NBSP}h 05{NBSP}min"  # aligned in a column
    assert fmt_duration(timedelta(hours=3)) == f"3{NBSP}h 00{NBSP}min"
    assert fmt_duration(timedelta(days=2, hours=9, minutes=30)) == f"2{NBSP}d 09{NBSP}h"  # a weekend
    assert fmt_duration(timedelta(minutes=44, seconds=1)) == f"45{NBSP}min"  # rounded up
    assert fmt_duration(timedelta(seconds=5)) == f"1{NBSP}min"

    warsaw = ZoneInfo("Europe/Warsaw")
    now = datetime(2026, 11, 20, 23, 0, tzinfo=warsaw)  # Friday
    assert fmt_when(datetime(2026, 11, 20, 23, 30, tzinfo=warsaw), now, warsaw) == "dziś 23:30"
    assert fmt_when(datetime(2026, 11, 21, 15, 30, tzinfo=warsaw), now, warsaw) == "jutro 15:30"
    assert fmt_when(datetime(2026, 11, 23, 15, 30, tzinfo=warsaw), now, warsaw) == "pon. 15:30"
    assert fmt_when(datetime(2026, 12, 1, 15, 30, tzinfo=warsaw), now, warsaw) == "01.12 15:30"


def test_polish_plural():
    from ui.fmt import plural

    words = ("wypłata", "wypłaty", "wypłat")
    assert [plural(n, *words).split(NBSP)[1] for n in (1, 2, 4, 5, 12, 13, 22, 33, 100)] == [
        "wypłata", "wypłaty", "wypłaty", "wypłat", "wypłat", "wypłat", "wypłaty", "wypłaty", "wypłat",
    ]


def test_table_renders_numeric_columns_that_are_all_empty():
    # Regression (D-029): a percent column of only None (e.g. XIRR for windows under a year) is
    # object-typed; it used to be turned into "–" text and then crash the percent formatter.
    from streamlit.testing.v1 import AppTest

    def page():
        import pandas as pd
        from ui.components import table

        table(pd.DataFrame({"account": ["A"], "twr": [0.1], "xirr": [None], "when": [None]}),
              percents=["twr", "xirr"], datetimes=["when"])

    at = AppTest.from_function(page, default_timeout=30).run()
    assert not at.exception
    shown = at.dataframe[0].value  # as text: Streamlit paints an empty cell as "None"
    assert shown["xirr"].tolist() == shown["when"].tolist() == ["–"] and shown["twr"].tolist() == [0.1]


@pytest.mark.parametrize(("deepest", "ticks"), [(0.136, ".0%"), (0.011, ".1%"), (0.004, ".2%"), (0.0, ".2%")])
def test_the_drawdown_axis_tells_its_ticks_apart(deepest, ticks):
    """Within a day or a week the drawdown is a fraction of a percent: whole percents would read "0%, 0%, 0%, −1%"."""
    from ui.charts import drawdown_chart

    series = pd.Series([0.0, -deepest, -deepest / 2], index=pd.date_range("2026-12-21", periods=3))
    figure = drawdown_chart(series, mode="light")
    assert figure.layout.yaxis.tickformat == ticks and (ticks == ".0%" or ".2%" in figure.data[0].hovertemplate)


def test_table_can_label_an_unknown_numeric_value(monkeypatch):
    """The labelled cells reach the browser as text, so Arrow takes the table as it is: no automatic fix-up, which
    Streamlit logs with a traceback on every run."""
    import streamlit.dataframe_util as util
    from streamlit.testing.v1 import AppTest

    fixed = []
    original = util.fix_arrow_incompatible_column_types
    monkeypatch.setattr(util, "fix_arrow_incompatible_column_types",
                        lambda df, *a, **k: fixed.append(list(df.columns)) or original(df, *a, **k))

    def page():
        import pandas as pd
        from ui.components import table

        table(pd.DataFrame({"cost": [None, 123.0], "rate": [0.05, None], "gap": [-2.5, None]}), numbers={"cost": 2,
              "gap": 0}, percents=["rate"], signed=["rate", "gap"],
              missing_labels={"cost": "unknown", "rate": "okres krótszy niż rok", "gap": "–"})

    at = AppTest.from_function(page, default_timeout=30).run()
    assert not at.exception
    assert not fixed
    shown = at.dataframe[0].value
    assert shown["cost"].tolist() == ["unknown", "123,00"]
    assert shown["rate"].tolist() == ["+5,0%", "okres krótszy niż rok"]
    assert shown["gap"].tolist() == ["\u22122", "–"]  # a typographic minus, as everywhere


def test_table_percent_decimals_keep_the_official_bond_rate():
    """A bond rate of 5,65% must not be shown as 5,7%; other percent columns keep one decimal."""
    import pandas as pd
    import streamlit as st
    from ui import components

    captured = []
    original = st.dataframe
    st.dataframe = lambda styler, **kwargs: captured.append(styler)  # the Styler holds the display values
    try:
        components.table(pd.DataFrame({"rate": [0.0565, 0.06], "real": [0.0123, 0.02]}), percents=["rate", "real"],
                         percent_decimals={"rate": 2})
    finally:
        st.dataframe = original
    html = captured[0].to_html()
    assert "5,65%" in html and "6,00%" in html
    assert "1,2%" in html and "2,0%" in html


def test_detail_chart_opens_on_the_period_and_formats_the_hover():
    import pandas as pd
    from ui.charts import detail_chart

    days = pd.date_range("2024-01-01", "2026-11-13", freq="D")
    series = pd.Series(range(len(days)), index=days, dtype=float)
    start = pd.Timestamp("2026-01-01")
    fig = detail_chart(series, name="Wynik", mode="dark", start=start)
    assert fig.layout.xaxis.rangeslider.visible
    assert [b.label for b in fig.layout.xaxis.rangeselector.buttons] == ["1D", "1T", "1M", "6M", "YTD", "1R", "3L",
                                                                        "Maks."]
    assert fig.layout.meta["fa_fit_y"]  # the y-axis follows the visible range (D-076)
    assert pd.Timestamp(fig.layout.xaxis.range[0]) == start
    assert fig.data[0].hovertemplate.startswith("%{y:,.2f} zł")
    pct = detail_chart(series / 100, name="TWR", mode="light", kind="pct")
    assert pct.data[0].hovertemplate.startswith("%{y:+.2%}") and pct.layout.xaxis.range is None


def test_table_search_keeps_matching_rows_only():
    from ui.components import filter_rows

    df = pd.DataFrame({"symbol": ["XYZ.US", "AMD.US", "VUAA.UK"], "name": ["Xyz Corp", "Advanced Micro", "S&P 500"],
                       "value": [1.0, 2.0, 3.0], "trend": [[1, 2], [3, 4], [5, 6]]})
    assert filter_rows(df, "xy")["symbol"].tolist() == ["XYZ.US"]
    assert filter_rows(df, ".us")["symbol"].tolist() == ["XYZ.US", "AMD.US"]
    assert filter_rows(df, "micro")["symbol"].tolist() == ["AMD.US"]
    assert filter_rows(df, "zzz").empty


def test_live_fragments_slow_down_while_markets_are_quiet():
    """D-071: the user's pace while an exchange is in session, 60 s while only currencies trade, 5 min when
    nothing trades, nothing offline."""
    from datetime import UTC, datetime, timedelta

    from ui.data import live_every

    from finance_analytics.preferences import Preferences

    online = Preferences(network="online", live_source="stream", stream_seconds=5)
    wednesday_noon = datetime(2026, 11, 18, 11, 0, tzinfo=UTC)  # Xetra, London and the GPW in session
    wednesday_night = datetime(2026, 11, 19, 3, 0, tzinfo=UTC)  # US post-market over (01:00 UTC): currencies only
    saturday = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
    assert live_every(online, wednesday_noon) == timedelta(seconds=5)
    assert live_every(online, wednesday_night) == timedelta(seconds=60)
    assert live_every(online, saturday) == timedelta(minutes=5)
    assert live_every(Preferences(), wednesday_noon) is None


def test_health_tiles_formatting_and_colours():
    from ui.health import HealthTile, fmt_bytes, fmt_cpu, health_html

    assert fmt_cpu(3.14) == "3,1%"
    assert fmt_cpu(None) == "–"
    assert fmt_bytes(412 * 2**20) == f"412{NBSP}MB"
    assert fmt_bytes(int(1.4 * 2**30)) == f"1,4{NBSP}GB"
    assert fmt_bytes(None) == "–"
    tokens = TOKENS["light"]
    page = health_html([HealthTile("Procesor", "30,0%", "średnio 1 min", "high"),
                        HealthTile("Wątki", "12", "<b>", "info")], tokens)
    assert tokens.bad in page and "wysokie" in page  # colour and the word
    assert "&lt;b&gt;" in page  # texts are escaped


def test_global_styles_install_the_page_scripts_once_per_run():
    """The invisible scripts that roll changed KPI digits (D-074) and let a finger scroll the page over a chart
    (D-137) are mounted by apply_global_styles (main.py)."""
    from streamlit.testing.v1 import AppTest

    def page():
        from ui.components import Kpi, apply_global_styles, kpi_row

        apply_global_styles()
        kpi_row([Kpi("Wartość portfela", "12,3 tys. zł", trend=[1.0, 2.0])])

    at = AppTest.from_function(page).run()
    assert not at.exception, at.exception
    assert len(at.get("bidi_component")) == 2


def test_no_chart_offers_to_upload_its_data(monkeypatch):
    """D-136: plotly.js has a "Share chart..." button, on by default, that sends the figures to Plotly's server."""
    import streamlit as st
    from ui import charts, live_chart

    from finance_analytics.config import APP_DIR

    configs = []
    monkeypatch.setattr(live_chart, "available", lambda: True)
    monkeypatch.setattr(live_chart, "live_plotly", lambda fig, *, key, config: configs.append(config))
    monkeypatch.setattr(st, "plotly_chart", lambda fig, **options: configs.append(options["config"]))
    series = pd.Series([1.0, 2.0], index=pd.to_datetime(["2025-01-06", "2025-01-07"]))
    fig = charts.area_total(series, name="Wartość", mode="light")
    charts.show(fig, key="page")
    charts.show(fig, key="live", live=True)
    charts.show_detail(fig, key="detail")
    charts.show_spark(fig, key="spark")
    assert len(configs) == 4
    assert all(c["showSendToCloud"] is False and c["plotlyServerURL"] == "" for c in configs)
    # Every page draws its charts through ui.charts, so with these settings.
    direct = [p.name for p in APP_DIR.rglob("*.py")
              if any(call in p.read_text(encoding="utf-8") for call in ("st.plotly_chart(", "live_plotly(fig, key"))]
    assert direct == ["charts.py"]


def test_kpi_row_can_leave_empty_places_after_the_last_tile():
    """D-081: a shorter second row (4 + 3) keeps the tile width of the first."""
    from streamlit.testing.v1 import AppTest

    def page():
        from ui.components import Kpi, kpi_row

        kpi_row([Kpi(f"Kafelek {n}", "1 zł") for n in range(3)], columns=4)

    at = AppTest.from_function(page).run()
    assert not at.exception, at.exception
    assert len(at.columns) == 4 and len(at.metric) == 3


def test_table_can_show_every_row():
    """D-082: "Bieżące pozycje" shows all rows instead of ten and a scrollbar."""
    from streamlit.testing.v1 import AppTest

    def page():
        import pandas as pd
        from ui.components import table

        table(pd.DataFrame({"symbol": [f"S{n}" for n in range(30)]}), height="content")

    at = AppTest.from_function(page).run()
    assert not at.exception, at.exception
    assert len(at.dataframe) == 1 and len(at.dataframe[0].value) == 30


def test_detail_chart_puts_today_every_5_minutes_after_the_daily_history():
    """D-076: "1D" in the enlarged chart shows today's 5-minute curve, joined to the daily history."""
    from datetime import datetime

    import pandas as pd
    from ui.charts import detail_chart

    days = pd.date_range("2026-11-01", "2026-11-18", freq="D")
    daily = pd.Series(range(len(days)), index=days, dtype=float)
    local = datetime.now().astimezone().tzinfo
    moments = pd.date_range("2026-11-18 00:00", "2026-11-18 12:00", freq="5min").tz_localize(local)
    today = pd.Series(100.0, index=moments)
    fig = detail_chart(daily, name="Wartość", mode="light", today=today)
    history, day = fig.data
    assert pd.Timestamp(history.x[-1]) == pd.Timestamp("2026-11-17")  # today's daily point gives way to the curve
    assert pd.Timestamp(day.x[0]) == pd.Timestamp("2026-11-17") and len(day.x) == len(moments) + 1  # joined
    assert "%H:%M" in day.hovertemplate and fig.layout.hovermode == "closest"
    only_daily = detail_chart(daily, name="Wartość", mode="light", today=None)
    assert len(only_daily.data) == 1


def test_one_week_period_starts_seven_days_back():
    """D-078: "1T" is measured from the close seven days before the last day, never before the data starts."""
    import pandas as pd
    from ui.data import RANGES, period_start

    end = pd.Timestamp("2026-11-18")
    assert RANGES[:3] == ["1D", "1T", "1M"]
    assert period_start("1T", pd.Timestamp("2020-01-01"), end) == pd.Timestamp("2026-11-11")
    assert period_start("1T", pd.Timestamp("2026-11-15"), end) == pd.Timestamp("2026-11-15")


def test_table_plus_shows_the_sign_without_the_colours_of_a_gain():
    """A difference from a target (D-116) is neither good nor bad: "+" and "−", but in ink."""
    from streamlit.testing.v1 import AppTest

    def page():
        import pandas as pd
        import streamlit as st
        from ui import components

        shown, original = [], st.dataframe
        st.dataframe = lambda styler, **kw: shown.append(styler.to_html()) or original(styler, **kw)
        try:
            components.table(pd.DataFrame({"diff": [0.036, -0.036], "shift": [2500.0, -2500.0]}),
                             percents=["diff"], numbers={"shift": 0}, plus=["diff", "shift"])
        finally:
            st.dataframe = original
        st.session_state["html"] = shown[0]

    at = AppTest.from_function(page, default_timeout=30).run()
    assert not at.exception
    html = at.session_state["html"]
    assert all(text in html for text in ("+3,6%", "\u22123,6%", "+2\u00a0500", "\u22122\u00a0500"))
    assert "color:" not in html


def test_table_marks_put_a_coloured_dot_before_each_row():
    from streamlit.testing.v1 import AppTest

    def page():
        import pandas as pd
        from ui.components import table

        table(pd.DataFrame({"name": ["A", "B"], "twr": [0.1, -0.2]}), percents=["twr"], signed=["twr"],
              marks=["#2a78d6", "#eb6834"])

    at = AppTest.from_function(page, default_timeout=30).run()
    assert not at.exception
    frame = at.dataframe[0].value
    assert list(frame.columns)[:2] == [" ", "name"] and frame.iloc[:, 0].tolist() == ["●", "●"]


def test_text_width_follows_the_longest_text_within_limits():
    from ui.components import text_width

    assert text_width(["Nazwa", "AB"]) == 80  # short: the minimum
    assert text_width(["x" * 20]) == 156  # 6.8 px a character + 20 px of padding
    assert text_width(["x" * 60]) == 428  # a name of the longest allowed length
    assert text_width(["x" * 200]) == 480  # very long: the maximum
    assert text_width([]) == 80  # no rows


def test_table_fit_sets_the_width_and_keeps_the_help():
    from streamlit.testing.v1 import AppTest

    def page():
        import pandas as pd
        import streamlit as st
        from ui import components

        seen = {}
        original = st.dataframe
        st.dataframe = lambda styler, **kw: seen.update(config=kw["column_config"]) or original(styler, **kw)
        try:
            components.table(pd.DataFrame({"name": ["A" * 40, "B"], "value": [1.0, 2.0]}),
                             numbers={"value": 0}, labels={"name": "Nazwa", "value": "Wartość"},
                             helps={"name": "Opis nazwy"}, fit=["name"])
        finally:
            st.dataframe = original
        st.session_state["config"] = {col: dict(cfg) for col, cfg in seen["config"].items()}

    at = AppTest.from_function(page, default_timeout=30).run()
    assert not at.exception
    config = at.session_state["config"]
    assert set(config) == {"Nazwa"}
    assert config["Nazwa"]["width"] == 292 and config["Nazwa"]["help"] == "Opis nazwy"


def test_intraday_chart_takes_a_reference_line_with_a_legend():
    from datetime import datetime

    from ui.charts import intraday_chart

    idx = pd.date_range("2026-12-11 09:00", periods=4, freq="5min", tz="Europe/Warsaw")
    curve = pd.Series([100.0, 101.0, 102.0, 101.5], index=idx)
    until = datetime.fromisoformat("2026-12-12T00:00:00+01:00")
    plain = intraday_chart(curve, baseline=100.0, baseline_label="x", until=until, mode="light")
    assert not plain.layout.showlegend
    ref = pd.Series([100.0, 99.0, 98.0, 97.0], index=idx)
    fig = intraday_chart(curve, baseline=100.0, baseline_label="x", until=until, mode="dark", reference=ref,
                         reference_name="S&P 500")
    assert fig.layout.showlegend and fig.data[-1].name == "S&P 500"
    assert fig.layout.yaxis.range[0] < 97.0  # the reference is never cut off


def test_result_chart_keeps_zero_in_sight_and_splits_gains_from_losses():
    from ui.charts import result_chart

    idx = pd.date_range("2026-01-01", periods=5, freq="D")
    result = pd.Series([0.0, 3_000, 5_000, -2_000, 4_000], index=idx)
    fig = result_chart(result, mode="light")
    assert len(fig.data) == 3  # loss wash, gain wash, the line
    assert not fig.layout.showlegend
    gains = pd.Series([0.0, 5_000, 6_000, 7_000, 8_000], index=idx)
    low, high = result_chart(gains, mode="dark").layout.yaxis.range
    assert low <= 0 < 8_000 < high
    with_ref = result_chart(gains, mode="light", reference=gains * 1.5, reference_name="S&P 500")
    assert with_ref.layout.showlegend and with_ref.layout.yaxis.range[1] > 12_000


def test_main_chart_hovers_add_the_return_since_the_start():
    """D-092: the hover of the main chart gives the amount and each line's return since the period start."""
    from datetime import datetime

    from ui.charts import area_total, intraday_chart, result_chart

    idx = pd.date_range("2026-01-01", periods=3, freq="D")
    result = pd.Series([0.0, 100.0, -50.0], index=idx)
    pct = pd.Series([0.0, 0.01, -0.005], index=idx)
    fig = result_chart(result, mode="light", pct=pct, reference=result * 2, reference_name="S&P 500",
                       reference_pct=pct * 2)
    line, ref = fig.data[-2], fig.data[-1]
    assert line.customdata.tolist() == [0.0, 0.01, -0.005] and "%{customdata:+.2%}" in line.hovertemplate
    assert ref.customdata.tolist() == [0.0, 0.02, -0.01] and "S&P 500" in ref.hovertemplate
    assert "customdata" not in result_chart(result, mode="light").data[-1].hovertemplate  # nothing to add
    value = area_total(result + 1000, name="Portfel", mode="dark", pct=pct)
    assert value.data[0].customdata.tolist() == [0.0, 0.01, -0.005]
    moments = pd.date_range("2026-12-11 09:00", periods=2, freq="5min", tz="Europe/Warsaw")
    day = intraday_chart(pd.Series([100.0, 101.0], index=moments), baseline=100.0, baseline_label="x",
                         until=datetime.fromisoformat("2026-12-12T00:00:00+01:00"), mode="light",
                         reference=pd.Series([100.0, 98.0], index=moments), reference_name="S&P 500")
    assert day.data[-1].customdata.tolist() == pytest.approx([0.0, -0.02])  # the reference since the close too


def test_composition_folds_past_eight_parts_and_keeps_colours_by_part():
    from ui.data import composition
    from ui.theme import ASSET_CLASS_LABELS

    days = pd.to_datetime(["2026-01-01", "2026-01-02"])
    symbols = [f"S{i}" for i in range(10)]
    rows = pd.DataFrame([{"date": d, "symbol": s, "asset_class": "stock", "value_pln": 100.0 + 10 * i}
                         for d in days for i, s in enumerate(symbols)])
    parts = composition(rows, "symbol", "light")
    assert len(parts.parts) == 8 and parts.parts[-1] == OTHER_LABEL
    assert parts.parts[:-1] == sorted(parts.parts[:-1])  # alphabetical: the colour follows the part
    assert list(parts.today.index[[0, -1]]) == ["S9", OTHER_LABEL]  # largest first; "Inne" (330 zł) last (D-096)
    assert parts.today.sum() == pytest.approx(rows[rows.date == days[1]].value_pln.sum())
    assert parts.wide[OTHER_LABEL].iloc[-1] == pytest.approx(100 + 110 + 120)  # the three smallest
    by_class = composition(rows.assign(asset_class=["stock", "etf"] * 10), "asset_class", "dark")
    assert set(by_class.parts) == {ASSET_CLASS_LABELS["stock"], ASSET_CLASS_LABELS["etf"]}
    assert by_class.colors[ASSET_CLASS_LABELS["etf"]] == TOKENS["dark"].series[1]  # fixed class order, D-040
    # Crypto (D-118): a colour of its own, slot 7 (slot 6 is too close to the bonds), and the older classes kept theirs.
    expected = {"stock": 0, "etf": 1, "bond": 2, "precious_metals": 3, "cash": 4, "crypto": 6}
    assert {c: TOKENS["dark"].series.index(by_class.colors[ASSET_CLASS_LABELS[c]]) for c in expected} == expected
    assert by_class.colors[OTHER_LABEL] == TOKENS["dark"].other
    # Rows of another grain (1D) fall into the same parts, the rest into "Inne".
    hourly = rows[rows.date == days[1]].rename(columns={"date": "ts"})
    folded = parts.fold(hourly, "ts")
    assert list(folded.columns) == parts.parts
    assert folded[OTHER_LABEL].iloc[0] == pytest.approx(330)


def test_allocation_puts_each_parts_figures_under_a_thin_bar():
    """D-096: a thin bar (blocks only for parts above zero) and, largest first, a swatch, name, share and amount."""
    from ui.components import allocation_html

    values = pd.Series({"ETF": 600.0, "Akcje <A&B>": 300.0, "Gotówka": 100.0, "Pusta": 0.0})
    colors = {"ETF": "#111111", "Akcje <A&B>": "#222222", "Gotówka": "#333333", "Pusta": "#444444"}
    out = allocation_html(values, colors, "dark")
    assert "height:8px" in out and out.count("border-radius:4px") == 3  # no block for the part at zero
    assert "flex:0.600000 1 0" in out and "background:#111111" in out
    assert "Akcje &lt;A&amp;B&gt;" in out and "<A&B>" not in out  # names are escaped
    shown = [fmt_pct(0.6, 1, signed=False), fmt_pct(0.3, 1, signed=False), fmt_pct(0.1, 1, signed=False)]
    assert [out.index(s) for s in shown] == sorted(out.index(s) for s in shown)  # in the given order, largest first
    assert fmt_money(600, decimals=0) in out and f"{fmt_pct(0.6, 1, signed=False)} portfela" in out  # the hover
    assert TOKENS["dark"].ink_primary in out
    assert "repeat(4, minmax(0, 1fr))" in out  # one row for up to six parts
    eight = pd.Series({f"P{i}": 10.0 - i for i in range(8)})
    assert "repeat(4, minmax(0, 1fr))" in allocation_html(eight, {}, "light")  # two rows of four


def test_hourly_charts_hide_weekends_and_drop_their_points():
    """D-097: 1T and 1M every hour; the axis jumps from Friday to Monday, with the hour in the hover."""
    from ui.charts import is_hourly, result_chart

    hours = pd.date_range("2026-12-10", "2026-12-15", freq="h", tz="Europe/Warsaw")  # Thursday to Tuesday
    assert is_hourly(hours) and is_hourly(hours.as_unit("us"))  # whatever unit pandas picked
    assert not is_hourly(pd.date_range("2026-12-10", periods=50, freq="5min", tz="Europe/Warsaw"))  # 1D
    assert not is_hourly(pd.date_range("2026-12-10", periods=50, freq="D"))  # daily
    result = pd.Series(range(len(hours)), index=hours, dtype=float)
    fig = result_chart(result, mode="light", reference=result * 2, reference_name="S&P 500",
                       pct=result / 100)
    assert fig.layout.xaxis.rangebreaks[0].bounds == ("sat", "mon")
    assert fig.layout.xaxis.hoverformat == "%d.%m %H:%M"
    line = fig.data[-2]
    shown = pd.DatetimeIndex(line.x)
    assert (shown.day_of_week < 5).all() and len(shown) == (hours.day_of_week < 5).sum()
    assert line.customdata.tolist() == (result[hours.day_of_week < 5] / 100).tolist()
    daily = result_chart(pd.Series([0.0, 1.0, 2.0], index=pd.date_range("2026-12-10", periods=3)), mode="light")
    assert not daily.layout.xaxis.rangebreaks


def test_answer_card_colours_the_answer_by_its_tone_and_escapes_it():
    """D-098: the answer of a card in large type, green for a gain, red for a loss, plain otherwise."""
    from ui.components import answer_html

    for mode in ("light", "dark"):
        tokens = TOKENS[mode]
        assert f"color:{tokens.good}" in answer_html("+1 234 zł", "good", mode)
        assert f"color:{tokens.bad}" in answer_html("−5 zł", "bad", mode)
        plain = answer_html("październik 2027", "neutral", mode, sub="za 10 miesięcy")
        assert f"color:{tokens.ink_primary}" in plain and "za 10 miesięcy" in plain
    assert "&lt;b&gt;" in answer_html("<b>", "neutral", "light")


def test_answer_cards_draw_a_question_an_answer_and_details():
    from streamlit.testing.v1 import AppTest

    def page():
        import streamlit as st
        from ui.components import Answer, answer_cards

        answer_cards([
            Answer("Ile?", "+10 zł", "Tyle.", "Metoda.", tone="good", details=lambda: st.write("tabela")),
            Answer("Kiedy?", "maj 2030", "Wtedy.", "Metoda."),
            Answer("Co jeszcze?", "–", "Nic.", "Metoda."),
            Answer("Czwarte?", "1", "Jedno.", "Metoda."),
        ])

    at = AppTest.from_function(page).run()
    assert not at.exception
    assert [m.value for m in at.markdown if m.value.startswith("**")] == ["**Ile?**", "**Kiedy?**", "**Co jeszcze?**",
                                                                         "**Czwarte?**"]
    assert len(at.expander) == 1 and at.caption[0].value == "Tyle."


def test_the_app_version_shows_in_the_sidebar_and_on_settings(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    from finance_analytics import __version__
    from finance_analytics.config import APP_DIR, DATA_DIR_ENV

    monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path / "data"))
    at = AppTest.from_file(str(APP_DIR / "main.py"), default_timeout=60).run()
    assert not at.exception, at.exception
    footer = at.sidebar.caption[-1].value.splitlines()  # drawn by main.py, so on every page
    assert "Dane zostają na tym komputerze" in footer[0] and footer[1].endswith(f"Wersja {__version__}")
    at = AppTest.from_file(str(APP_DIR / "views" / "settings.py"), default_timeout=60).run()
    assert not at.exception, at.exception
    assert any(f"Wersja aplikacji: {__version__}" in c.value for c in at.caption)


@pytest.mark.parametrize(("app_cpu", "machine_cpu", "line"), [
    (8.0, 30.0, "Zużycie w normie."),
    (8.0, 92.0, "obciążają inne programy: zajmują 90,0% procesora"),  # 8 % of a core is 2 % of four
    (80.0, 92.0, "Wysokie zużycie."),  # the app's own load comes first
])
def test_settings_tell_the_apps_cpu_from_other_programs(tmp_path, monkeypatch, app_cpu, machine_cpu, line):
    from types import SimpleNamespace

    from streamlit.testing.v1 import AppTest

    from finance_analytics import diagnostics
    from finance_analytics.config import APP_DIR, DATA_DIR_ENV

    clock = SimpleNamespace(t=0.0)
    process = SimpleNamespace(
        cpu_times=lambda: SimpleNamespace(user=clock.t * app_cpu / 100, system=0.0), threads=list,
        memory_info=lambda: SimpleNamespace(rss=300 * 2**20), memory_percent=lambda: 2.5, num_threads=lambda: 12)
    monitor = diagnostics.ResourceMonitor(process, cpu_count=4, clock=lambda: clock.t, warmup=0,
                                          machine_cpu=lambda: machine_cpu)
    monitor.sample()
    clock.t = 5.0
    monitor.sample()
    monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path / "data"))
    monkeypatch.setattr(diagnostics, "get_monitor", lambda: monitor)
    at = AppTest.from_file(str(APP_DIR / "views" / "settings.py"), default_timeout=60).run()
    assert not at.exception, at.exception
    tiles = next(h.proto.body for h in at.get("html") if "Procesor: aplikacja" in h.proto.body)
    assert "Procesor: komputer" in tiles and fmt_number(machine_cpu, 1) in tiles
    assert any(line in m.value for m in [*at.success, *at.warning, *at.error])


def test_stacked_bars_can_stack_parts_below_zero_downwards():
    """D-143: debts go under the zero line instead of being taken off the top of the stack."""
    from ui.charts import stacked_bars

    frame = pd.DataFrame({"Portfel": [10.0], "Długi": [-4.0]}, index=pd.to_datetime(["2026-01-31"]))
    assert stacked_bars(frame, mode="light").layout.barmode == "stack"  # the existing charts stay as they were
    assert stacked_bars(frame, mode="light", negatives_below=True).layout.barmode == "relative"


def test_area_total_takes_its_own_hover():
    from ui.charts import area_total

    series = pd.Series([1.0, 2.0], index=pd.date_range("2026-01-01", periods=2))
    fig = area_total(series, name="Rzeczy", mode="light", hover="%{y:,.0f} zł", reference=series / 2,
                     reference_name="Po długach")
    assert [line.hovertemplate for line in fig.data] == ["%{y:,.0f} zł<extra>Rzeczy</extra>",
                                                         "%{y:,.0f} zł<extra>Po długach</extra>"]
    # The title names a single line.
    assert area_total(series, name="Rzeczy", mode="light").data[0].hovertemplate.endswith("<extra></extra>")


def test_wealth_parts_keep_their_colours_and_debts_are_not_red():
    from ui.theme import WEALTH_GROUP_LABELS, WEALTH_GROUP_SLOTS, wealth_colors

    from finance_analytics.portfolio.net_worth import GROUP_ORDER

    assert set(WEALTH_GROUP_LABELS) == set(GROUP_ORDER)
    for mode in ("light", "dark"):
        colors = wealth_colors(mode)
        assert set(colors) == set(WEALTH_GROUP_LABELS.values())
        assert colors[OTHER_LABEL] == TOKENS[mode].other
        assert len(set(colors.values())) == len(colors)
        assert colors["Długi"] not in (TOKENS[mode].bad, TOKENS[mode].series[7])
    assert list(WEALTH_GROUP_SLOTS.values()) == sorted(WEALTH_GROUP_SLOTS.values())


def test_allocation_names_what_its_shares_are_of():
    from ui.components import allocation_html

    values = pd.Series({"Portfel": 3.0, "Ziemia": 1.0})
    assert "Podział portfela" in allocation_html(values, {}, "light")
    out = allocation_html(values, {}, "light", "aktywów")
    assert "Podział aktywów" in out and "aktywów" in out and "portfela" not in out


def test_whole_parts_add_up_to_the_rounded_total():
    from ui.components import whole_parts

    assert sum(whole_parts([0.4, 0.4, 0.4, 0.4], 1.6)) == 2
    assert whole_parts([1000.0, -2500.0, 0.0], -1500.0) == [1000, -2500, 0]
    assert sum(whole_parts([-0.3, -0.3, -0.3], -0.9)) == -1


def test_change_parts_show_signed_amounts_and_dashes_when_unknown():
    from streamlit.testing.v1 import AppTest

    def page():
        from ui.components import Part, change_parts

        change_parts([Part("Wynik", 100.4, "a"), Part("Reszta", -30.0, "b")], 70.4, total_label="Razem")
        change_parts([Part("Wynik", None, "a")], None, total_label="Razem", key="_unknown")

    at = AppTest.from_function(page).run()
    assert not at.exception, at.exception
    assert [">+100" in at.get("html")[0].proto.body, ">−30" in at.get("html")[1].proto.body] == [True, True]
    assert [c.value.rsplit("**", 2)[1] for c in at.caption] == [f"+70{NBSP}zł", "–"]
    assert len(at.columns) == 3
    # The amounts stand at the bottom, so a label that wraps does not push its own below the others.
    cards = [next(iter(column.children.values())).proto.flex_container for column in at.columns]
    assert {card.Justify.Name(card.justify) for card in cards} == {"SPACE_BETWEEN"}


def test_money_spent_is_neither_green_nor_red():
    """D-171: no "+", a colour of its own, and a minus only when more was sold than bought."""
    from streamlit.testing.v1 import AppTest

    def page():
        from ui.components import Part, change_parts

        change_parts([Part(name, amount, "a", spent=True) for name, amount in (("a", 700.0), ("b", -50.0), ("c", 0.0))],
                     650.0, total_label="Razem")

    at = AppTest.from_function(page).run()
    assert not at.exception, at.exception
    spent, back, nothing = (e.proto.body for e in at.get("html"))
    tokens = TOKENS["light"]
    assert f"color:{tokens.spent}" in spent and f">700{NBSP}zł<" in spent
    assert f"color:{tokens.spent}" in back and f">−50{NBSP}zł<" in back
    assert f"color:{tokens.ink_primary}" in nothing


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_the_colour_of_money_spent_can_be_read(mode):
    def luminance(color: str) -> float:
        parts = [int(color[i: i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    darker, lighter = sorted(map(luminance, (TOKENS[mode].spent, TOKENS[mode].surface)))
    assert (lighter + 0.05) / (darker + 0.05) >= 4.5


def test_five_parts_go_in_two_rows():
    from streamlit.testing.v1 import AppTest

    def page():
        from ui.components import Part, change_parts

        change_parts([Part(name, 1.0, "a") for name in "abcde"], 5.0, total_label="Razem")

    at = AppTest.from_function(page).run()
    assert not at.exception, at.exception
    assert [len(column.markdown) for column in at.columns] == [1, 1, 1, 1, 1, 0]
