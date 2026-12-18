"""Portfele modelowe: today's allocation against published model portfolios (R-017, D-116).

Live prices are read but the page is not in `main.LIVE_PAGES`: the allocation moves little within a day, and any
control reruns the page with the newest quotes.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st
from ui.charts import current_mode, paired_bars, show
from ui.components import Kpi, empty_state, kpi_row, page_header, section, table
from ui.data import load_valuation, require_valued_data
from ui.fmt import fmt_date, fmt_money_compact, fmt_pct
from ui.glossary import G
from ui.theme import MODEL_CLASS_LABELS, MODEL_PROFILE_LABELS

from finance_analytics import reports
from finance_analytics.config import get_settings
from finance_analytics.portfolio import model_portfolios as mp
from finance_analytics.sources.instruments import InstrumentsFileError, instruments_file, load_overrides
from finance_analytics.sources.model_portfolios import CHANGED, PROFILES, SHIPPED, ModelPortfolio, load_models

CHOICE = "model_choice"
PROFILE_ORDER = {p: i for i, p in enumerate(PROFILES)}  # cautious first; a model without a profile last
APPROX = " ≈"  # after a class that holds something counted only approximately

page_header("Portfele modelowe", "Twój dzisiejszy podział pieniędzy obok gotowych portfeli: do którego jest Ci "
            "najbliżej i ile brakuje do każdego.")
settings = get_settings()
require_valued_data(settings, "porównanie Twojego portfela z portfelami modelowymi")
loaded = load_models(settings.config_dir)
if loaded.errors:
    st.warning("Część modeli z pliku `config/model_portfolios.yaml` pominięto:\n\n"
               + "\n".join(f"- {error}" for error in loaded.errors))

v, _ = load_valuation(settings)
today = v.daily[v.daily["date"] == v.daily["date"].max()]
instruments = reports.model_classes(settings.db_path)
CLASS_OF = {s: (c if isinstance(c, str) else None) for s, c in zip(instruments["symbol"], instruments["model_class"],
                                                                     strict=True)}
BANKS = frozenset(reports.bank_accounts(settings.db_path)["id"])


def label(model_class: str) -> str:
    return MODEL_CLASS_LABELS.get(model_class, model_class)


def profile_order(profile: str | None) -> int:
    return PROFILE_ORDER.get(profile, len(PROFILE_ORDER)) if isinstance(profile, str) else len(PROFILE_ORDER)


def model_label(model: ModelPortfolio) -> str:
    return f"{model.name} · {MODEL_PROFILE_LABELS[model.profile]}"


# ------------------------------------------------------------------------------------------- page-wide controls
left, right = st.columns([3, 1], vertical_alignment="bottom")
with right:
    bank_cash = st.toggle("Z gotówką w banku", value=True, key="model_bank_cash", disabled=not BANKS,
                          help=G["model_bank_cash"] if BANKS else "Nie masz kont bankowych w aplikacji.")
classified = mp.classify_rows(today, CLASS_OF, BANKS, bank_cash=bank_cash)
values = mp.class_values(classified)
if values.sum() <= 0:
    empty_state("Nie ma czego porównać", "Dziś Twoje inwestycje nie mają wartości. Po zakupie akcji, ETF-ów albo "
                "obligacji zobaczysz tu, do którego portfela modelowego jest Ci najbliżej.",
                icon=":material/balance:")
    st.stop()
ranked = mp.ranking(values, loaded.models)
MODELS = {m.key: m for m in sorted(loaded.models, key=lambda m: profile_order(m.profile))}  # stable: file order
closest = MODELS[ranked.loc[0, "key"]]
if st.session_state.get(CHOICE) not in MODELS:  # the first visit, or a model that left the file: the closest one
    st.session_state[CHOICE] = closest.key
with left:
    key = st.selectbox("Model", list(MODELS), key=CHOICE, format_func=lambda k: model_label(MODELS[k]),
                       help=G["model_choice"])
model = MODELS[key]
if model.origin == SHIPPED:
    origin = f"Źródło: {model.source}, stan na {fmt_date(model.as_of)}. Gotowe portfele to przykłady, nie rekomendacja."
elif model.origin == CHANGED:
    origin = "Udziały wpisane przez Ciebie w config/model_portfolios.yaml zamiast wbudowanych."
else:
    origin = "Twój model z pliku config/model_portfolios.yaml."
st.caption(origin)

mapped = mp.map_to_model(values, model.weights)
plain = mp.gaps(mapped, model.weights)
chosen = ranked.set_index("key").loc[key]
sells = float(plain.table["shift"].clip(upper=0).sum())

# ------------------------------------------------------------------------------------------------------ tiles
kpi_row([
    Kpi("Najbliższy model", closest.name, delta=f"{MODEL_PROFILE_LABELS[closest.profile]} · "
        f"{fmt_pct(ranked.loc[0, 'distance'], 0, signed=False)} różnicy", delta_color="off", help=G["model_closest"]),
    Kpi("Różnica z wybranym", fmt_pct(chosen["class_distance"], 1, signed=False),
        delta=f"w grupach {fmt_pct(chosen['distance'], 1, signed=False)}", delta_color="off",
        help=G["model_distance"]),
    Kpi("Do przesunięcia", fmt_money_compact(-sells), delta="sprzedać i kupić", delta_color="off",
        help=G["model_shift"]),
    Kpi("Do dokupienia", fmt_money_compact(plain.buy_total), delta=f"wpłata {fmt_money_compact(plain.new_money)}",
        delta_color="off", help=G["model_buy"]),
])

# ------------------------------------------------------------------------------------ the portfolio and the model
counted = mapped.counted
approximate = set(counted.loc[counted["how"] == mp.HOW_GROUP, "model_class"])


def row_name(key: str, *, short: bool = False) -> str:
    """A class of the model ("≈" when something counts there approximately), or a class held that the model lacks:
    "(poza modelem)" after it, unless `short` (the chart, which groups those under a line of that name)."""
    if key.startswith(mp.OUTSIDE_PREFIX):
        return label(key.removeprefix(mp.OUTSIDE_PREFIX)) + ("" if short else " (poza modelem)")
    return label(key) + (APPROX if key in approximate else "")


held = mp.expand_outside(mapped.values.to_frame("value"), counted)["value"]  # "Poza modelem" by the class held
names = {key: row_name(key) for key in held.index}
short = {key: row_name(key, short=True) for key in held.index}
section("Twój portfel a model", "Udział każdej klasy modelu dziś i w modelu.", help=G["model_counted"])
show(paired_bars((held / mapped.total).rename(short), pd.Series(dict(model.weights), dtype=float).rename(short),
                 names=("Twój portfel", model.name), mode=current_mode(), amounts=held.rename(short),
                 apart="Poza modelem", apart_note="klasy, których model nie ma: chce ich 0%"), key="model_bars")

# ----------------------------------------------------------------------------------------------- what is missing
section("Ile brakuje do modelu", "Trzy sposoby: przesunąć pieniądze między klasami, tylko dokupić albo podzielić "
        "nową wpłatę.", help=G["model_shift"])
field, _ = st.columns([1, 3])
with field:
    deposit = st.number_input("Wpłata do podziału (zł)", min_value=0.0, step=1000.0, format="%.0f",
                              key="model_deposit", help=G["model_deposit"])
result = mp.gaps(mapped, model.weights, deposit=deposit)


def sources(key: str) -> str:
    """Your classes counted in a class of the model, an approximate one with "≈"."""
    if key.startswith(mp.OUTSIDE_PREFIX):
        return label(key.removeprefix(mp.OUTSIDE_PREFIX))
    rows = counted[counted["model_class"] == key]
    return ", ".join(dict.fromkeys(label(h) + (APPROX if how == mp.HOW_GROUP else "")
                                   for h, how in zip(rows["holding_class"], rows["how"], strict=True))) or "–"


split = mp.expand_outside(result.table, counted)
rows = split.assign(name=[names[c] for c in split.index], counted=[sources(c) for c in split.index])
table(rows[["name", "share", "target", "diff", "value", "shift", "buy", "deposit", "counted"]],
      numbers={"value": 0, "shift": 0, "buy": 0, "deposit": 0}, percents=["share", "target", "diff"],
      plus=["diff", "shift"],
      labels={"name": "Klasa modelu", "counted": "Z Twoich klas", "share": "Masz", "target": "Model",
              "diff": "Różnica", "value": "Wartość (zł)", "shift": "Przesunięcie (zł)", "buy": "Dokupienie (zł)",
              "deposit": "Wpłata (zł)"},
      helps={"counted": G["model_counted"], "diff": G["model_distance"], "shift": G["model_shift"],
             "buy": G["model_buy"], "deposit": G["model_deposit"]},
      height="content")
st.caption("Kwoty bez prowizji i podatku. Sprzedaż na zwykłym rachunku (poza IKE i IKZE) to podatek od zysku: "
           "zobacz stronę **Optymalizacja podatkowa**.")

# ------------------------------------------------------------------------------------------------- every model
section("Wszystkie modele", "Według profilu, od ostrożnych; w każdym profilu od najbliższego Twojemu portfelowi.",
        help=G["model_ranking"])
ranking = ranked.assign(order=ranked["profile"].map(profile_order)).sort_values(["order", "distance"], kind="stable")
ranking = ranking.assign(
    name=[MODELS[k].name for k in ranking["key"]],
    profile=[MODEL_PROFILE_LABELS[p if isinstance(p, str) else None] for p in ranking["profile"]],
    origin=[f"stan na {fmt_date(MODELS[k].as_of)}" if MODELS[k].origin == SHIPPED
            else "zmieniony przez Ciebie" if MODELS[k].origin == CHANGED else "Twój" for k in ranking["key"]],
)
table(ranking[["name", "profile", "distance", "class_distance", "origin"]],
      percents=["distance", "class_distance"],
      labels={"name": "Model", "profile": "Profil", "distance": "Różnica w grupach",
              "class_distance": "Różnica w klasach", "origin": "Udziały"},
      helps={"distance": G["model_ranking"], "class_distance": G["model_distance"]}, height="content")

# ------------------------------------------------------------------------------- what counts in which class
try:
    OVERRIDDEN = {s for s, o in load_overrides(instruments_file(settings.config_dir)).items() if o.model_class}
except InstrumentsFileError:  # the import reports a broken file
    OVERRIDDEN = set()
ACCOUNTS = today.drop_duplicates("account_id").set_index("account_id")["account"].to_dict()


def holding(row) -> tuple[str, str]:
    """The name of a row in the list and where its class came from."""
    if row.kind == "cash":
        return f"Gotówka · {ACCOUNTS.get(row.account_id, row.account_id)}", "gotówka"
    if row.kind == "bond":
        return f"Obligacje {row.symbol}", "typ obligacji"
    name = row.symbol if row.name == row.symbol or not isinstance(row.name, str) else f"{row.symbol} · {row.name}"
    if row.symbol in OVERRIDDEN:
        return name, "Twoja zmiana"
    return name, "reguła" if row.model_class != mp.UNCLASSED else "żadna reguła nie pasuje"


with st.expander(":material/category: Co liczy się w której klasie"):
    pairs = [holding(row) for row in classified.itertuples()]
    listed = classified.assign(holding=[name for name, _ in pairs], origin=[origin for _, origin in pairs])
    listed = (listed.groupby(["holding", "model_class", "origin"], as_index=False)["value_pln"].sum()
              .assign(order=lambda f: f["model_class"].map({c: i for i, c in enumerate(mp.MODEL_CLASSES)}))
              .sort_values(["order", "value_pln"], ascending=[True, False], na_position="last"))
    listed["model_class"] = listed["model_class"].map(label)
    table(listed[["holding", "model_class", "value_pln", "origin"]], numbers={"value_pln": 0},
          labels={"holding": "Pozycja", "model_class": "Klasa", "value_pln": "Wartość (zł)",
                  "origin": "Skąd klasa"},
          helps={"model_class": G["model_classes"]}, search="model_holdings")
