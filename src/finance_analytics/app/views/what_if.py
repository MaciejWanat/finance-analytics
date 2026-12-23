"""Co by było, gdyby…: answers to questions about the investments (R-018, D-098 to D-101, D-104).

Every answer is about the investments: the portfolio without bank accounts (D-102). Computed on the daily valuation
without live quotes and cached per data version and choice of controls; not in `main.LIVE_PAGES` (D-098).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st
from ui.charts import HOVER_PLN, current_mode, line_chart, show
from ui.components import Answer, answer_cards, empty_state, page_header, section, table
from ui.data import live_key, load_valuation, period_start, require_valued_data
from ui.fmt import fmt_date, fmt_money, fmt_pct, plural
from ui.glossary import G
from ui.theme import TOKENS

from finance_analytics import reports
from finance_analytics.config import get_settings
from finance_analytics.portfolio import bonds as bond_math
from finance_analytics.portfolio import inflation, insights, scenarios
from finance_analytics.portfolio import tax as tax_rules
from finance_analytics.portfolio.dividends import load_events, payments
from finance_analytics.portfolio.returns import (
    monthly_returns,
    opening_capital,
    period_return,
    period_xirr,
    twr_index,
)
from finance_analytics.portfolio.slicing import without_accounts
from finance_analytics.portfolio.valuation import load_bond_inputs, market_days
from finance_analytics.preferences import Preferences, PreferencesError, load_preferences, save_preferences

PERIODS = ["1M", "3M", "YTD", "1R", "3L", "Maks."]
REAL_TAX, AFTER_TAX = "Rzeczywistość", "Na rękę"
RESULT, VALUE, RETURN = "Wynik", "Wartość", "Zwrot %"
CHART_FORMATS = {  # hover and axis of the chart in section A; the axis drops the decimal of whole per cents
    RESULT: ("%{y:+,.0f} zł", ",.0f"), VALUE: (HOVER_PLN, ",.0f"), RETURN: ("%{y:+,.1%}", ",.1~%"),
}
LABELS = {
    scenarios.PORTFOLIO: "Twój portfel", scenarios.SP500: "S&P 500", scenarios.MSCI: "MSCI World",
    scenarios.WIG20TR: "WIG20TR", scenarios.GOLD: "Złoto", scenarios.BONDS: "Obligacje skarbowe",
    scenarios.SOCK: "Skarpeta",
}
NO_DATA = "brak notowań"
MONTHS = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień", "wrzesień",
          "październik", "listopad", "grudzień"]

page_header("Co by było, gdyby…", "Ile dałyby te same pieniądze gdzie indziej, co zmieniły Twoje decyzje i ile "
            "kosztowały podatki i opłaty. Do tego kilka ciekawostek o Twoich inwestycjach.")
settings = get_settings()
require_valued_data(settings, "odpowiedzi na pytania o Twoje inwestycje")
try:
    preferences = load_preferences(settings)
except PreferencesError:  # the sidebar reports a broken settings file
    preferences = Preferences()


# ------------------------------------------------------------------------------------------- once per data version
@st.cache_resource(show_spinner=False, max_entries=2)
def investments(key: tuple, _v) -> scenarios.Inputs:
    """The investments (D-102) with every known bond series, prepared from hundreds of rows. Shared between runs and
    sessions: never change it in place."""
    db, banks = Path(key[0]), key[-1]
    bonds = load_bond_inputs(db)
    return scenarios.Inputs(without_accounts(_v, banks), reports.tax_wrappers(db), bonds.lots, bonds.params(),
                            bonds.market())


@st.cache_data(show_spinner=False, max_entries=2)
def days_of(key: tuple, _vi) -> tuple[pd.DataFrame | None, pd.DatetimeIndex]:
    """The CPI level on every day of the investments (None without CPI) and their market days (D-063)."""
    cpi = reports.cpi_monthly(Path(key[0]))
    return inflation.daily_from_cpi(cpi, _vi.total.index)[1] if not cpi.empty else None, market_days(_vi)


@st.cache_data(show_spinner=False, max_entries=2)
def dividends_paid(key: tuple, _vi) -> pd.DataFrame:
    paid = payments(*load_events(Path(key[0])))
    return paid[paid["account_id"].isin(_vi.daily["account_id"].unique())]


live_free, _ = live_key(settings, live=False)  # daily, cached per data version (D-098)
v, _ = load_valuation(settings, key=live_free)
# The database, its data version, the day and the model version; the bank accounts left out of every answer.
KEY = (*live_free.history, tuple(sorted(reports.bank_accounts(settings.db_path)["id"])))
inputs = investments(KEY, v)
vi = inputs.v
total = vi.total
if total.empty or not (total.abs() > 0).any():
    empty_state("Brak inwestycji", "Odpowiedzi dotyczą rachunków XTB i obligacji skarbowych, a w danych są tylko konta "
                "bankowe. Zaimportuj historię konta z XTB albo dodaj obligacje.", icon=":material/help:")
    st.stop()

# ------------------------------------------------------------- period, taxes and inflation (scope the whole page)
period_col, taxes_col, real_col = st.columns([3, 1.6, 1], vertical_alignment="bottom")
with period_col:
    period = st.segmented_control("Okres", PERIODS, default="Maks.", key="whatif_period", required=True,
                                  help=G["whatif_periods"] + " " + G["whatif_scope"])
with taxes_col:
    taxes = st.segmented_control("Podatki", [REAL_TAX, AFTER_TAX], default=REAL_TAX, key="whatif_taxes",
                                 required=True, help=G["whatif_taxes"])
after_tax = taxes == AFTER_TAX

daily_cpi, trading_days = days_of(KEY, vi)
cpi_factor = None
if daily_cpi is not None:
    level = daily_cpi["level"].reindex(total.index)
    level = level.where(level > 0).ffill().bfill()
    cpi_factor = level.iloc[-1] / level
    if cpi_factor.isna().any() or not cpi_factor.between(0.2, 5).all():  # broken CPI data, as on Portfel
        cpi_factor = None
with real_col:
    real_view = st.toggle("Po inflacji", key="whatif_real", disabled=cpi_factor is None,
                          help=G["real_view"] if cpi_factor is not None else G["real_view_no_cpi"])
real_view = bool(real_view and cpi_factor is not None)
factor = cpi_factor if real_view else None
UNIT = "w dzisiejszych złotych" if real_view else "w złotych"

end, first = total.index[-1], total.index[0]
start = period_start(period, first, end)
FROM_FIRST = start == first
flows = vi.flows.groupby("date")["amount_pln"].sum().sort_index()
inside = flows[(flows.index > start) & (flows.index <= end)]


def scaled(series: pd.Series) -> pd.Series:
    """Amounts of their own days in today's złoty with "Po inflacji" (D-058)."""
    if factor is None or series.empty:
        return series
    return series * factor.reindex(series.index).ffill().fillna(1.0).to_numpy()


def on_day(amount: float, day: pd.Timestamp) -> float:
    return amount * float(factor.asof(day)) if factor is not None and day >= factor.index[0] else amount


values_shown, flows_shown, inside_shown = scaled(total), scaled(flows), scaled(inside)
start_value = opening_capital(values_shown, flows_shown, start)  # "Maks.": the first deposit (D-126)
paid_in = start_value + float(inside_shown.sum())  # the start value and the net flows, the base of every result
result_now = float(values_shown.iloc[-1]) - paid_in
index = twr_index(values_shown, flows_shown)
twr = period_return(index, start, end)


# ------------------------------------------------------------------------------------------- cached answers
@st.cache_data(show_spinner="Liczę alternatywy…", max_entries=12)
def section_a(key: tuple, start: pd.Timestamp, kind: str, taxes: str, _inputs) -> dict:
    return scenarios.lines(_inputs, start, bond_kind=kind, taxes=taxes)


@st.cache_data(show_spinner="Liczę odpowiedzi…", max_entries=12)
def answers(key: tuple, start: pd.Timestamp, from_first: bool, _inputs, _paid) -> dict:
    db, v = Path(key[0]), _inputs.v
    end = v.total.index[-1]
    by_symbol = _paid.groupby("symbol")[["wht_pln", "gross_pln"]].sum()
    wht = (by_symbol["wht_pln"] / by_symbol["gross_pln"]).where(by_symbol["gross_pln"] > 0).dropna().to_dict()
    flows = v.flows.groupby("date")["amount_pln"].sum().sort_index()
    held = v.daily[v.daily["date"] == end].groupby("account_id")["value_pln"].sum()
    return {
        "sales": insights.unsold(v, start, end, reports.dividend_actions(db), wht),
        "buys": insights.purchases(v, start, end, from_first_day=from_first),
        "timing": insights.timing(v.total, flows, start, end),
        "costs": insights.costs(v, reports.charges(db), _inputs.gains, _inputs.bond_lots, _inputs.params,
                                _inputs.data, _inputs.wrappers, start, end),
        "ikze_value": float(sum(held.get(a, 0.0) for a, w in _inputs.wrappers.items() if w == tax_rules.IKZE)),
    }


# ------------------------------------------------------------------------------- A: the same money elsewhere
section("Gdybym zrobił inaczej",
        f"Te same wpłaty i wypłaty od {fmt_date(start)} do {fmt_date(end)} w innych inwestycjach, {UNIT}, razem ze "
        "zmianami kursów walut.", help=G["whatif_shadow"] + " " + G["whatif_lines"])
bond_kinds = [k for k in bond_math.TYPES if scenarios.first_sale(k, inputs.params) is not None]
unit_col, bond_col = st.columns([3, 1], vertical_alignment="bottom")
with unit_col:
    unit = st.segmented_control("Pokaż", [RESULT, VALUE, RETURN], default=RESULT, key="whatif_unit", required=True,
                                help=G["whatif_unit"])
with bond_col:
    kind = st.selectbox("Typ obligacji", bond_kinds or ["EDO"], key="whatif_bond",
                        index=bond_kinds.index("EDO") if "EDO" in bond_kinds else 0,
                        format_func=lambda k: f"{k} · {bond_math.TYPES[k].name}", help=G["whatif_bond_type"])
lines = section_a(KEY, start, kind, scenarios.AFTER_TAX if after_tax else scenarios.REAL, inputs)

mode = current_mode()
palette = TOKENS[mode].series
colors = {LABELS[key]: palette[i] for i, key in enumerate(scenarios.LINES)}
base = (start_value + inside_shown.cumsum()).reindex(values_shown.index[values_shown.index >= start]).ffill()
base = base.fillna(start_value)
own_growth = index[index.index >= start] / (1.0 if FROM_FIRST else float(index.asof(start)))  # as `period_return`
curves, rows, notes, missing, gaps = {}, [], [], [], []
portfolio_end = lines[scenarios.PORTFOLIO].end_value
short = (end - start).days < 365
for key in scenarios.LINES:
    shadow = lines.get(key)
    label = LABELS[key]
    if shadow is None:
        reason = f"brak serii {kind}" if key == scenarios.BONDS else NO_DATA
        if key != scenarios.BONDS:
            missing.append(label)
        rows.append({"name": label, "value": None, "tax": None, "result": None, "gap": None, "xirr": None,
                     "fx": None, "note": reason, "color": colors[label], "order": float("-inf")})
        continue
    value = scaled(shadow.value)
    if unit == RETURN:
        curves[label] = (own_growth - 1 if key == scenarios.PORTFOLIO
                         else scenarios.cumulative_return(shadow, own_growth, factor))
    else:
        curves[label] = value - base.reindex(value.index) if unit == RESULT else value
    end_value = shadow.end_value
    rate = None if short else period_xirr(pd.Series([start_value, end_value], index=[start, end]), inside_shown,
                                          start, end)
    fx_part = float(scaled(shadow.fx_daily[shadow.fx_daily.index > start]).sum()) \
        if shadow.fx_daily is not None and key in (scenarios.PORTFOLIO, scenarios.SP500, scenarios.MSCI) else None
    note = []
    if shadow.history_missing:  # older quotes not downloaded yet (D-106)
        note.append(f"od {fmt_date(shadow.start)} (brak starszych)")
        gaps.append(f"{label} od {fmt_date(shadow.start)}")
    elif shadow.note:
        note.append(shadow.note.split(",")[0])  # "od 07.01.2019"; the caption says why
        notes.append(f"{label}: {shadow.note}; wcześniej linia pokrywa się z Twoim portfelem.")
    if shadow.max_debt > 0.5:
        note.append(f"zabrakłoby nawet {fmt_money(shadow.max_debt, decimals=0)}")
        notes.append(f"{label}: wartość schodzi poniżej zera, bo w najgorszym momencie na Twoje wypłaty zabrakłoby "
                     f"{fmt_money(shadow.max_debt, decimals=0)} (dług bez odsetek, spłacany z kolejnych wpłat).")
    rows.append({"name": label, "value": end_value, "tax": round(shadow.tax, 2),
                 "result": round(end_value - paid_in, 2),
                 "gap": None if key == scenarios.PORTFOLIO else round(end_value - portfolio_end, 2),
                 "xirr": None if rate is None else round(rate, 6),
                 "fx": fx_part, "note": "; ".join(note) or None, "color": colors[label], "order": end_value})

frame = pd.DataFrame(curves)
hover, y_tickformat = CHART_FORMATS[unit]
show(line_chart(frame, mode=mode, colors={c: colors[c] for c in frame.columns}, height=420, hover=hover,
                y_tickformat=y_tickformat), key="whatif_chart")
captions = [*notes]
if gaps:
    captions.append(f"{', '.join(gaps)}: w danych nie ma starszych notowań, choć ta seria jest starsza, więc do tego "
                    "dnia linia pokrywa się z Twoim portfelem. Pobierz je na stronie Dane rynkowe.")
if missing:
    captions.append(f"{', '.join(missing)}: brak notowań w danych. Pobierz je na stronie Dane rynkowe.")
if after_tax:
    captions.append("Wykres pokazuje wartości przed podatkiem od zysków, a tabela niżej po podatku od sprzedaży "
                    "wszystkiego dziś.")
for text in captions:
    st.caption(text)

ranking = pd.DataFrame(rows).sort_values("order", ascending=False, kind="stable", ignore_index=True)
table(
    ranking.drop(columns=["color", "order"] if after_tax else ["color", "order", "tax"]),
    numbers={"value": 0, "tax": 0, "result": 0, "gap": 0, "fx": 0},
    percents=["xirr"],
    signed=["result", "gap", "fx", "xirr"],
    labels={"name": "Linia", "value": "Na koniec (zł)", "tax": "Podatek (zł)", "result": "Wynik (zł)",
            "gap": "Różnica wobec portfela (zł)",
            "xirr": "Rocznie (XIRR)", "fx": "W tym kurs walut (zł)", "note": "Uwagi"},
    helps={"value": G["whatif_end_value"], "tax": G["whatif_tax"], "result": G["whatif_result"],
           "gap": G["whatif_gap"],
           "xirr": G["whatif_xirr"], "fx": G["whatif_fx"]},
    # Streamlit paints an empty number as a grey "None"; a dash instead (the XIRR of a short period says why).
    missing_labels={"value": "–", "tax": "–", "result": "–", "gap": "–", "fx": "–",
                    "xirr": "okres krótszy niż rok" if short else "–"},
    marks=ranking["color"].tolist(),
    height="content",
)

paid = dividends_paid(KEY, vi)
data = answers(KEY, start, FROM_FIRST, inputs, paid)


def signed(amount: float) -> str:
    return fmt_money(amount, decimals=0, signed=True)


def tone(amount: float | None) -> str:
    return "neutral" if amount is None or abs(amount) < 0.5 else "good" if amount > 0 else "bad"


# ------------------------------------------------------------------------------------------ B: my decisions
section("Moje decyzje", "Co zmieniły Twoje sprzedaże, zakupy i terminy wpłat w wybranym okresie.")
sales = data["sales"]
if sales.empty:
    unsold_card = Answer("Gdybym niczego nie sprzedawał?", "–", "W tym okresie niczego nie sprzedałeś.",
                         G["whatif_unsold"])
else:
    effect = -float(sales["difference"].sum())

    def sales_table() -> None:
        table(sales.assign(effect=-sales["difference"], date=sales["date"].map(fmt_date)).drop(columns=["difference"]),
              numbers={"quantity": 4, "proceeds": 0, "grown": 0, "value_today": 0, "dividends": 0, "effect": 0},
              signed=["effect"],
              labels={"date": "Sprzedaż", "account": "Rachunek", "symbol": "Symbol", "name": "Nazwa",
                      "quantity": "Ilość", "proceeds": "Dostałeś (zł)", "grown": "Dziś przy zwrocie portfela (zł)",
                      "value_today": "Akcje dziś (zł)", "dividends": "Dywidendy (zł)", "effect": "Sprzedaż dała (zł)"})

    unsold_card = Answer(
        "Gdybym niczego nie sprzedawał?", signed(effect),
        f"Tyle {'zyskałeś' if effect >= 0 else 'straciłeś'} na "
        f"{plural(len(sales), 'sprzedaży', 'sprzedażach', 'sprzedażach')} w porównaniu z trzymaniem tych akcji do "
        "dziś, razem z dywidendami.",
        G["whatif_unsold"], tone=tone(effect), details=sales_table,
        details_label="Sprzedaże: ile te akcje byłyby dziś warte")

buys = data["buys"].copy()
if buys.empty:
    buys_card = Answer("Najlepszy i najgorszy zakup?", "–", "W tym okresie nic nie kupiłeś na XTB.",
                       G["whatif_purchases"])
else:
    if factor is not None:  # the cost in the złoty of its day, the value in today's (D-058)
        buys["cost"] = [on_day(c, d) for c, d in zip(buys["cost"], buys["date"], strict=True)]
        buys["result"] = buys["value"] - buys["cost"]
        buys["pct"] = buys["result"] / buys["cost"]
        buys = buys.sort_values("result", ascending=False, ignore_index=True)
    best, worst = buys.iloc[0], buys.iloc[-1]

    def buys_table() -> None:
        shown = pd.concat([buys.head(5), buys.tail(5)]) if len(buys) > 10 else buys
        table(shown.assign(date=shown["date"].map(fmt_date)), numbers={"cost": 0, "value": 0, "result": 0},
              percents=["pct"], signed=["result", "pct"],
              labels={"date": "Zakup", "account": "Rachunek", "symbol": "Symbol", "name": "Nazwa", "status": "Stan",
                      "cost": "Koszt (zł)", "value": "Wartość lub sprzedaż (zł)", "result": "Wynik (zł)",
                      "pct": "Wynik %"})

    buys_card = Answer(
        "Najlepszy i najgorszy zakup?", f"{best['symbol']} {signed(best['result'])}",
        f"Kupiony {fmt_date(best['date'])}, {fmt_pct(best['pct'])}. Najlepszy z "
        f"{plural(len(buys), 'zakupu', 'zakupów', 'zakupów')} w tym okresie, bez dywidend.",
        G["whatif_purchases"], tone=tone(float(best["result"])),
        sub=(f"najgorszy: {worst['symbol']} {signed(worst['result'])} ({fmt_pct(worst['pct'])})"
             if len(buys) > 1 else None),
        details=buys_table, details_label="Najlepsze i najgorsze zakupy")

timing = data["timing"]
if timing is None:
    timing_card = Answer("Czy dobrze wybierałeś terminy wpłat?", "–",
                         "W tym okresie nie było wpłat albo okres jest krótszy niż miesiąc.", G["whatif_timing"])
else:
    helped = -timing.difference
    timing_card = Answer(
        "Czy dobrze wybierałeś terminy wpłat?", ("Tak, " if helped >= 0 else "Nie, ") + signed(helped),
        f"Gdybyś wpłacił te same {fmt_money(timing.deposited, decimals=0)} w "
        f"{plural(timing.installments, 'racie', 'równych ratach', 'równych ratach')} na początku miesiąca, miałbyś "
        f"dziś {fmt_money(timing.even, decimals=0)} zamiast {fmt_money(timing.real, decimals=0)}.",
        G["whatif_timing"], tone=tone(helped))
answer_cards([unsold_card, buys_card, timing_card])

# ------------------------------------------------------------------------------------ C: costs and taxes
section("Koszty i podatki", "Ile zabrały podatki i opłaty, a ile zostało Ci w kieszeni dzięki IKE i IKZE.")
costs = data["costs"].copy()
if factor is not None and not costs.empty:
    costs["amount"] = [on_day(a, d) for a, d in zip(costs["amount"], costs["date"], strict=True)]
if costs.empty:
    costs_card = Answer("Ile oddałem w podatkach i opłatach?", "0 zł",
                        "W tym okresie nie pobrano podatków ani opłat, a ze sprzedaży nie było zysku do PIT-38.",
                        G["whatif_costs"])
else:
    by_kind = costs.assign(year=costs["date"].dt.year).groupby(["kind", "year"], as_index=False)["amount"].sum()
    estimate = float(by_kind.loc[by_kind["kind"] == "pit38", "amount"].sum())

    def costs_table() -> None:
        grid = by_kind.pivot_table(index="kind", columns="year", values="amount", aggfunc="sum").fillna(0.0)
        grid = grid.reindex([k for k in insights.COST_KINDS if k in grid.index])
        grid["total"] = grid.sum(axis=1)
        shown = grid.reset_index().rename(columns={"kind": "Rodzaj"})
        shown["Rodzaj"] = shown["Rodzaj"].map(insights.COST_KINDS)
        shown.columns = [str(c) for c in shown.columns]
        table(shown, numbers={c: 0 for c in shown.columns if c != "Rodzaj"}, labels={"total": "Razem (zł)"})

    costs_card = Answer(
        "Ile oddałem w podatkach i opłatach?", fmt_money(float(costs["amount"].sum()), decimals=0),
        "Pobrane podatki, opłaty i prowizje" + (f", w tym szacunek PIT-38 {fmt_money(estimate, decimals=0)}"
                                                if estimate else "")
        + ". Bez dopłaty podatku od dywidend i kosztu przewalutowania.",
        G["whatif_costs"], details=costs_table, details_label="Podatki i opłaty według rodzaju i roku")

if not any(tax_rules.wrapped(inputs.wrappers.get(a)) for a in vi.daily["account_id"].unique()):
    wrapper_card = Answer("Ile zaoszczędziłem dzięki IKE/IKZE?", "–", "Nie masz kont IKE ani IKZE.",
                          G["whatif_wrappers"])
else:
    saved = insights.wrapper_savings(inputs.gains, paid, start, end, after_tax=after_tax,
                                     ikze_value=data["ikze_value"])
    parts = [f"{fmt_money(saved.realised, decimals=0)} od zysków ze sprzedaży",
             f"{fmt_money(saved.dividends, decimals=0)} od dywidend"]
    if after_tax:
        parts += [f"{fmt_money(saved.unrealised, decimals=0)} od zysków, które wciąż masz",
                  f"minus {fmt_money(saved.ikze_tax, decimals=0)} podatku od wypłaty z IKZE (10%)"]
    wrapper_card = Answer("Ile zaoszczędziłem dzięki IKE/IKZE?", signed(saved.total),
                          "Podatek, którego nie zapłaciłeś: " + ", ".join(parts) + ".", G["whatif_wrappers"],
                          tone=tone(saved.total))
answer_cards([costs_card, wrapper_card], columns=3)

# ------------------------------------------------------------------------------------------- D: curiosities
section("Ciekawostki", f"Twoje inwestycje w liczbach, {UNIT}.")
days = max((end - start).days, 1)
average_card = Answer(
    "Ile średnio zarabiam?", f"{signed(result_now / days)} dziennie",
    f"Wynik {signed(result_now)} w ciągu {plural(days, 'dnia', 'dni', 'dni')}.", G["whatif_average"],
    tone=tone(result_now), sub=f"{signed(result_now / days * insights.DAYS_PER_MONTH)} miesięcznie")

first_card = Answer(
    "Ile jest dziś wart mój pierwszy tysiąc złotych?", fmt_money(1000 * (1 + twr), decimals=0),
    f"Tyle miałbyś, gdybyś {fmt_date(start)} wpłacił 1 000 zł i niczego nie wypłacał ({fmt_pct(twr)} TWR"
    + (" realnie)." if real_view else ")."), G["whatif_first_1000"], tone=tone(1000 * twr))

days_table = insights.daily_results(values_shown, flows_shown)
days_table = days_table[(days_table.index > start) & days_table.index.isin(trading_days)]
if days_table.empty:
    extremes_card = Answer("Najlepszy i najgorszy dzień?", "–", "Za mało dni handlowych w tym okresie.",
                           G["whatif_extremes"])
else:
    best_day, worst_day = days_table["result"].idxmax(), days_table["result"].idxmin()
    run, run_from, run_to = insights.longest_run(days_table["result"])
    stacked = monthly_returns(index[index.index >= start] / index.asof(start)).drop(columns="year").stack()

    def extremes_details() -> None:
        lines_md = [f"- Najgorszy dzień: {fmt_date(worst_day)}, {signed(days_table.loc[worst_day, 'result'])} "
                    f"({fmt_pct(days_table.loc[worst_day, 'twr'], 2)})"]
        if not stacked.empty:
            (by, bm), (wy, wm) = stacked.idxmax(), stacked.idxmin()
            lines_md += [f"- Najlepszy miesiąc: {MONTHS[bm - 1]} {by}, {fmt_pct(stacked.max())}",
                         f"- Najgorszy miesiąc: {MONTHS[wm - 1]} {wy}, {fmt_pct(stacked.min())}"]
        if run:
            lines_md.append(f"- Najdłuższa seria dni na plusie: {plural(run, 'dzień', 'dni', 'dni')}, "
                            f"{fmt_date(run_from)}–{fmt_date(run_to)}")
        st.markdown("\n".join(lines_md))

    extremes_card = Answer(
        "Najlepszy i najgorszy dzień?", signed(days_table.loc[best_day, "result"]),
        f"Najlepszy dzień: {fmt_date(best_day)} ({fmt_pct(days_table.loc[best_day, 'twr'], 2)}).",
        G["whatif_extremes"], tone="good",
        sub=f"najgorszy: {signed(days_table.loc[worst_day, 'result'])} ({fmt_date(worst_day)})",
        details=extremes_details, details_label="Najlepszy i najgorszy miesiąc, najdłuższa seria")

if daily_cpi is None:
    inflation_card = Answer("Ile zjadła inflacja?", "–", "Brak danych o inflacji (CPI z GUS).", G["whatif_inflation"])
else:
    nominal = float(total.iloc[-1]) - opening_capital(total, flows, start) - float(inside.sum())
    real = inflation.real_profit(total, flows, daily_cpi, None if FROM_FIRST else start, end)
    if real is None:
        inflation_card = Answer("Ile zjadła inflacja?", "–", "CPI z GUS zaczyna się później niż ten okres.",
                                G["whatif_inflation"])
    else:
        eaten = nominal - real.profit
        inflation_card = Answer(
            "Ile zjadła inflacja?", fmt_money(eaten, decimals=0),
            f"Wynik {signed(nominal)} nominalnie to {signed(real.profit)} w dzisiejszych złotych.",
            G["whatif_inflation"], tone="bad" if eaten > 0.5 else "neutral")

# "Kiedy dojdę do X zł?": the target and both assumptions saved in config/settings.yaml (D-101).
value_now = float(total.iloc[-1])
auto_rate = period_xirr(values_shown, flows_shown, first, end)
auto = {"goal_target": insights.next_round_target(value_now),
        "goal_monthly": round(insights.average_monthly_deposit(flows, end), -1),
        "goal_rate": round(auto_rate, 4) if auto_rate is not None else 0.0}
goal = {k: getattr(preferences, k) if getattr(preferences, k) is not None else auto[k] for k in auto}
goal["goal_target"] = max(goal["goal_target"], 1000.0)  # within the fields' limits, below
goal["goal_rate"] = min(max(goal["goal_rate"], -0.5), 1.0)
GOAL_WIDGETS = {"goal_target": ("whatif_goal_target", 1.0), "goal_monthly": ("whatif_goal_monthly", 1.0),
                "goal_rate": ("whatif_goal_rate", 100.0)}  # the rate is typed in per cent
for field, (widget, scale) in GOAL_WIDGETS.items():
    # The fields show what the card uses: a value worked out from the data follows it on every run (it changes with
    # "Po inflacji"); a saved one is set once and then left to the user. Set through the state, not `value=`, so
    # "Przywróć" can overwrite what the browser still holds.
    if getattr(preferences, field) is None or widget not in st.session_state:
        st.session_state[widget] = float(goal[field]) * scale


def save_goal(field: str) -> None:
    """Keep a changed assumption in the settings; a failed write (or a broken file) only loses the memory."""
    widget, scale = GOAL_WIDGETS[field]
    try:
        saved = load_preferences(settings)
        save_preferences(settings, saved.model_copy(update={field: float(st.session_state[widget]) / scale}))
    except (PreferencesError, OSError, ValueError):
        pass


def reset_goal() -> None:
    """Back to the values worked out from the data: the next run sets the fields from them."""
    try:
        saved = load_preferences(settings)
        save_preferences(settings, saved.model_copy(update=dict.fromkeys(GOAL_WIDGETS)))
    except (PreferencesError, OSError):
        pass


def goal_inputs() -> None:
    target_col, monthly_col, rate_col = st.columns(3)
    target_col.number_input("Cel (zł)", min_value=1000.0, step=10_000.0, format="%.0f", key="whatif_goal_target",
                            on_change=save_goal, args=("goal_target",))
    monthly_col.number_input("Wpłata co miesiąc (zł)", step=100.0, format="%.0f", key="whatif_goal_monthly",
                             on_change=save_goal, args=("goal_monthly",))
    rate_col.number_input("Zwrot roczny (%)", min_value=-50.0, max_value=100.0, step=0.5, format="%.1f",
                          key="whatif_goal_rate", on_change=save_goal, args=("goal_rate",))
    st.button("Przywróć wartości z danych", on_click=reset_goal, type="tertiary", icon=":material/restart_alt:",
              disabled=all(getattr(preferences, f) is None for f in GOAL_WIDGETS))


plan = insights.projection(value_now, goal["goal_target"], goal["goal_monthly"], goal["goal_rate"],
                           pd.Timestamp(date.today()))
target_text = fmt_money(goal["goal_target"], decimals=0)
assumptions = (f"Przy wpłacie {fmt_money(goal['goal_monthly'], decimals=0)} co miesiąc i "
               f"{'realnym ' if real_view else ''}zwrocie {fmt_pct(goal['goal_rate'], signed=False)} rocznie.")
if plan.reached:
    goal_answer, goal_sub = "cel osiągnięty", f"masz {fmt_money(value_now, decimals=0)}"
elif plan.month is None:
    goal_answer, goal_sub = "nie w tym stuleciu", None
else:
    goal_answer = f"{MONTHS[plan.month.month - 1]} {plan.month.year}"
    years, months_left = divmod(plan.months, 12)
    goal_sub = "za " + " i ".join(p for p in (plural(years, "rok", "lata", "lat") if years else "",
                                               plural(months_left, "miesiąc", "miesiące", "miesięcy")
                                               if months_left else "") if p)
goal_card = Answer(f"Kiedy dojdę do {target_text}?", goal_answer, assumptions + " To wyliczenie, nie prognoza.",
                   G["whatif_goal"], sub=goal_sub, details=goal_inputs,
                   details_label="Kiedy dojdę do celu: zmień cel i założenia")
answer_cards([average_card, first_card, extremes_card, inflation_card, goal_card])
