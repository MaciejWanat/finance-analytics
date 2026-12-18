"""Model portfolios (D-116): the classes of the source calculator and crypto (D-118), their groups and nesting, the
class of a treasury bond; the shipped models and the user's own; today's allocation against a model."""

from __future__ import annotations

import math
from datetime import date

import pandas as pd
import pytest

from finance_analytics.portfolio.bonds import TYPES
from finance_analytics.portfolio.model_portfolios import (
    GROUP,
    GROUPS,
    HOW_GROUP,
    HOW_OUTSIDE,
    HOW_SPLIT,
    HOW_UNCLASSED,
    MODEL_CLASSES,
    PARENT,
    UNCLASSED,
    ancestors,
    bond_class,
    class_distance,
    class_values,
    classify_rows,
    expand_outside,
    gaps,
    group_distance,
    map_to_model,
    ranking,
)
from finance_analytics.sources.model_portfolios import (
    CHANGED,
    PROFILES,
    SHIPPED,
    USER,
    load_models,
    models_file,
)


def test_sixteen_classes_in_five_groups_and_a_class_nests_only_within_its_group():
    assert len(MODEL_CLASSES) == 16 and set(GROUP.values()) == set(GROUPS) and len(GROUPS) == 5
    assert GROUP["crypto"] == "crypto" and ancestors("crypto") == ["crypto"]  # a class and a group of its own
    assert all(GROUP[child] == GROUP[parent] for child, parent in PARENT.items())


def test_ancestors_run_from_the_class_to_the_widest_of_its_group():
    assert ancestors("equity_us") == ["equity_us", "equity_developed", "equity_global"]
    assert ancestors("equity_pl") == ["equity_pl", "equity_emerging", "equity_global"]
    assert ancestors("bonds_us_long") == ["bonds_us_long", "bonds_us", "bonds_global"]
    assert ancestors("edo") == ["edo", "bonds_global"]
    assert ancestors("gold") == ["gold"] and ancestors("us_bills") == ["us_bills"]


@pytest.mark.parametrize(
    ("series", "expected"),
    [("EDO0136", "edo"), ("COI0130", "edo"), ("ROS0132", "edo"), ("ROD0138", "edo"),
     ("OTS0327", "bonds_pl"), ("TOS0129", "bonds_pl"), ("DOR0128", "bonds_pl"), ("ROR1227", "bonds_pl"),
     ("XYZ0101", None)],
)
def test_a_treasury_bond_counts_by_its_type(series, expected):
    assert bond_class(series) == expected


def test_every_bond_type_has_a_class():
    assert all(bond_class(f"{code}0130") for code in TYPES)


# ------------------------------------------------------------------------------------- the shipped and own models


def test_the_nine_shipped_models_load_whole_three_per_profile(tmp_path):
    loaded = load_models(tmp_path)
    assert loaded.errors == []
    assert [m.key for m in loaded.models] == [
        "all_weather", "emerytura_marcina", "portfel_permanentny", "zrownowazony_globalny", "klasyk_60_40",
        "zrownowazony_polski", "portfel_80_20", "buffett_90_10", "akcje_globalne_100"]
    assert [sum(m.profile == p for m in loaded.models) for p in PROFILES] == [3, 3, 3]
    for model in loaded.models:
        assert model.origin == SHIPPED and model.as_of == date(2026, 12, 17)
        assert model.url == "https://kalkulatory.marciniwuc.com/kalkulator-portfela" and "Iwuć" in model.source
        assert sum(model.weights.values()) == pytest.approx(1.0) and set(model.weights) <= set(MODEL_CLASSES)
    assert loaded.get("emerytura_marcina").weights == {
        "equity_developed": 0.30, "equity_emerging": 0.05, "gold": 0.15, "edo": 0.50}
    assert loaded.get("all_weather").weights["commodities"] == pytest.approx(0.075)


def _user_file(tmp_path, text: str):
    models_file(tmp_path).write_text(text, encoding="utf-8")
    return load_models(tmp_path)


def test_the_users_own_model_comes_after_the_shipped_ones_and_may_change_one(tmp_path):
    loaded = _user_file(tmp_path, """\
models:
  moj_cel:
    name: Mój cel
    weights: {equity_global: 70, edo: 30, gold: 0}
  emerytura_marcina:
    weights: {equity_developed: 35, equity_emerging: 5, gold: 10, edo: 50}
    as_of: 2027-01-20
""")
    assert loaded.errors == []
    assert len(loaded.models) == 10 and loaded.models[-1].key == "moj_cel"
    own = loaded.get("moj_cel")
    assert own.origin == USER and own.profile is None and own.source is None
    assert own.weights == {"equity_global": 0.7, "edo": 0.3}  # a class at 0 % is left out
    changed = loaded.get("emerytura_marcina")
    assert loaded.models[1] is changed  # keeps its place
    assert changed.origin == CHANGED and changed.name == "Emerytura Marcina – część rynkowa"
    assert changed.profile == "cautious" and changed.as_of == date(2027, 1, 20)
    assert changed.weights["equity_developed"] == 0.35 and changed.source is None  # no longer the source's weights


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ("{name: X, weights: {real_estate: 100}}", "nieznane klasy"),
        ("{name: X, weights: {equity_us: 60, edo: 39.5}}", "sumują się do 99,5%"),
        ("{name: X, weights: {equity_us: -10, edo: 110}}", "od 0 do 100"),
        ("{name: X, weights: {equity_us: sto}}", "od 0 do 100"),
        ("{weights: {equity_us: 100}}", "name"),
        ("{name: X, profile: risky, weights: {equity_us: 100}}", "profile"),
        ("{name: X}", "weights"),
        ("{name: X, weights: {equity_us: 100}, colour: red}", "nieznane pola"),
        ("{name: X, weights: {equity_us: 100}, as_of: wczoraj}", "RRRR-MM-DD"),
        ("[equity_us]", "słownik"),
    ],
)
def test_a_broken_model_is_reported_and_skipped_and_the_others_load(tmp_path, entry, message):
    loaded = _user_file(tmp_path, f"models:\n  zly: {entry}\n  dobry: {{name: Dobry, weights: {{edo: 100}}}}\n")
    assert len(loaded.errors) == 1 and "zly" in loaded.errors[0] and message in loaded.errors[0]
    assert loaded.get("zly") is None and loaded.get("dobry") is not None


def test_a_key_must_be_a_plain_word(tmp_path):
    loaded = _user_file(tmp_path, "models:\n  Mój Cel: {name: X, weights: {edo: 100}}\n")
    assert loaded.get("Mój Cel") is None and "klucz" in loaded.errors[0]


@pytest.mark.parametrize("text", ["models: [oops\n", "portfele: {}\n", "models: lista\n"])
def test_a_broken_file_leaves_the_shipped_models(tmp_path, text):
    loaded = _user_file(tmp_path, text)
    assert len(loaded.errors) == 1 and "model_portfolios.yaml" in loaded.errors[0]
    assert len(loaded.models) == 9


# ------------------------------------------------------------------------------- today's allocation against a model

GLOBAL_50_50 = {"equity_global": 0.5, "edo": 0.5}
RETIREMENT = {"equity_developed": 0.30, "equity_emerging": 0.05, "gold": 0.15, "edo": 0.50}
CLASSIC = {"equity_us": 0.6, "bonds_us": 0.4}


def _values(**amounts) -> pd.Series:
    return pd.Series(amounts, dtype=float)


# The hand-computed case of D-116: 100 000 zł in 40 % an S&P 500 ETF, 10 % an MSCI EM ETF and 50 % EDO.
CASE = _values(equity_emerging=10_000, equity_us=40_000, edo=50_000)


def test_the_case_of_d116_against_the_balanced_global_model_is_a_match():
    mapped = map_to_model(CASE, GLOBAL_50_50)
    assert mapped.values.to_dict() == {"equity_global": 50_000, "edo": 50_000}
    assert group_distance(CASE, GLOBAL_50_50) == 0 and class_distance(mapped, GLOBAL_50_50) == 0


def test_the_case_of_d116_against_the_retirement_model():
    mapped = map_to_model(CASE, RETIREMENT)
    assert mapped.values.to_dict() == {"equity_developed": 40_000, "equity_emerging": 10_000, "gold": 0, "edo": 50_000}
    assert group_distance(CASE, RETIREMENT) == pytest.approx(0.15)  # akcje 50 against 35, złoto 0 against 15
    assert class_distance(mapped, RETIREMENT) == pytest.approx(0.15)
    result = gaps(mapped, RETIREMENT)
    table = result.table
    assert table["shift"].to_dict() == pytest.approx(
        {"equity_developed": -10_000, "equity_emerging": -5_000, "gold": 15_000, "edo": 0})
    assert table["shift"].sum() == pytest.approx(0)
    # Buying only: T = max(40 000 / 30 %, 10 000 / 5 %, 50 000 / 50 %) = 200 000.
    assert table["buy"].to_dict() == pytest.approx(
        {"equity_developed": 20_000, "equity_emerging": 0, "gold": 30_000, "edo": 50_000})
    assert result.buy_total == pytest.approx(100_000) and result.new_money == pytest.approx(100_000)
    assert result.from_cash == 0
    assert table.loc["equity_developed", "diff"] == pytest.approx(0.10)


def test_a_deposit_goes_to_what_is_missing_and_never_past_a_share():
    """10 000 zł more: at 110 000 złoto lacks 16 500 and EDO 5 000; developed and emerging are over."""
    result = gaps(map_to_model(CASE, RETIREMENT), RETIREMENT, deposit=10_000)
    split = result.table["deposit"]
    assert split.sum() == pytest.approx(10_000) and result.deposit == 10_000
    assert split["gold"] == pytest.approx(10_000 * 16_500 / 21_500)
    assert split["edo"] == pytest.approx(10_000 * 5_000 / 21_500)
    assert split["equity_developed"] == 0 and split["equity_emerging"] == 0
    assert (gaps(map_to_model(CASE, RETIREMENT), RETIREMENT).table["deposit"] == 0).all()


def test_a_global_fund_against_developed_and_emerging_splits_90_10():
    mapped = map_to_model(_values(equity_global=100_000), RETIREMENT)
    assert mapped.values["equity_developed"] == pytest.approx(90_000)
    assert mapped.values["equity_emerging"] == pytest.approx(10_000)
    assert set(mapped.counted["how"]) == {HOW_SPLIT}


def test_a_class_the_model_lacks_counts_approximately_in_its_group_or_outside():
    mapped = map_to_model(_values(equity_developed=60_000, edo=30_000, gold=5_000, unclassed=5_000), CLASSIC)
    # MSCI World against "akcje USA" only, EDO against "obligacje USA": the model's classes of the same group.
    assert mapped.values.to_dict() == {"equity_us": 60_000, "bonds_us": 30_000, "outside": 5_000, "unclassed": 5_000}
    how = dict(zip(mapped.counted["holding_class"], mapped.counted["how"], strict=True))
    assert how == {"equity_developed": HOW_GROUP, "edo": HOW_GROUP, "gold": HOW_OUTSIDE, "unclassed": HOW_UNCLASSED}
    assert class_distance(mapped, CLASSIC) == pytest.approx(0.10)  # 60 / 30 / 5 / 5 against 60 / 40
    shift = gaps(mapped, CLASSIC).table["shift"]
    assert shift["outside"] == -5_000 and shift["unclassed"] == -5_000 and shift["bonds_us"] == pytest.approx(10_000)


def test_what_the_model_lacks_is_named_by_the_class_held():
    """Cash and gold against 60/40: two rows instead of one "Poza modelem", each sold whole, summing to it."""
    mapped = map_to_model(_values(equity_us=60_000, bonds_us=20_000, gold=5_000, deposit=15_000), CLASSIC)
    table = gaps(mapped, CLASSIC).table
    split = expand_outside(table, mapped.counted)
    assert list(split.index) == ["equity_us", "bonds_us", "outside:gold", "outside:deposit"]
    assert split.loc["outside:deposit", ["value", "share", "target", "diff", "shift", "buy", "deposit"]].to_dict() == \
        pytest.approx({"value": 15_000, "share": 0.15, "target": 0, "diff": 0.15, "shift": -15_000, "buy": 0,
                       "deposit": 0})
    whole = table.loc["outside"].to_dict()
    assert split.loc[["outside:gold", "outside:deposit"]].sum().to_dict() == pytest.approx(whole)
    assert split.loc[["equity_us", "bonds_us"]].equals(table.loc[["equity_us", "bonds_us"]])
    values = expand_outside(mapped.values.to_frame("value"), mapped.counted)["value"]
    assert values.to_dict() == {"equity_us": 60_000, "bonds_us": 20_000, "outside:gold": 5_000,
                                "outside:deposit": 15_000}
    assert expand_outside(table.drop(index="outside"), mapped.counted).equals(table.drop(index="outside"))


def test_crypto_is_a_group_of_its_own_outside_every_shipped_model(tmp_path):
    """5 % in a bitcoin note: against 60/40 a difference of its own group, named "Krypto (poza modelem)" and sold whole;
    against the user's own model with crypto it counts there."""
    values = _values(equity_us=57_000, bonds_us=38_000, crypto=5_000)
    assert group_distance(values, CLASSIC) == pytest.approx(0.05)  # equities 57 + bonds 38 + crypto 5 against 60 / 40
    mapped = map_to_model(values, CLASSIC)
    split = expand_outside(gaps(mapped, CLASSIC).table, mapped.counted)
    assert list(split.index) == ["equity_us", "bonds_us", "outside:crypto"]
    assert split.loc["outside:crypto", "shift"] == -5_000
    assert all(GROUP[c] != "crypto" for model in load_models(tmp_path).models for c in model.weights)
    own = {"equity_us": 0.57, "bonds_us": 0.38, "crypto": 0.05}
    assert group_distance(values, own) == pytest.approx(0) and map_to_model(values, own).values["crypto"] == 5_000


def test_a_group_spread_follows_the_models_own_proportions():
    all_weather = {"equity_us": 0.30, "bonds_us_long": 0.40, "bonds_us_mid": 0.15, "gold": 0.075,
                   "commodities": 0.075}
    mapped = map_to_model(_values(edo=55_000), all_weather)
    assert mapped.values["bonds_us_long"] == pytest.approx(40_000)
    assert mapped.values["bonds_us_mid"] == pytest.approx(15_000)


def test_cash_outside_the_model_pays_for_the_purchases_first():
    values = _values(equity_global=50_000, edo=30_000, deposit=20_000)
    mapped = map_to_model(values, GLOBAL_50_50)
    assert mapped.values["outside"] == 20_000
    result = gaps(mapped, GLOBAL_50_50)
    # T = max(100 000, 60 000, 80 000 + 20 000 of cash) = 100 000: buy 20 000 of EDO, all paid by the cash.
    assert result.table["buy"].to_dict() == pytest.approx({"equity_global": 0, "edo": 20_000, "outside": 0})
    assert result.from_cash == pytest.approx(20_000) and result.new_money == pytest.approx(0)
    # More cash than the gap: it is all invested, in the model's proportions.
    rich = gaps(map_to_model(_values(equity_global=50_000, edo=50_000, deposit=40_000), GLOBAL_50_50), GLOBAL_50_50)
    assert rich.table["buy"]["edo"] == pytest.approx(20_000) and rich.new_money == pytest.approx(0)
    # A model with a cash class holds the cash itself: nothing is outside, nothing pays.
    permanent = {"equity_us": 0.25, "bonds_us_long": 0.25, "gold": 0.25, "us_bills": 0.25}
    held = gaps(map_to_model(_values(deposit=10_000), permanent), permanent)
    assert held.from_cash == 0 and held.table.loc["us_bills", "value"] == 10_000


def test_the_ranking_puts_the_closest_model_first(tmp_path):
    table = ranking(CASE, load_models(tmp_path).models)
    assert table.loc[0, "key"] == "zrownowazony_globalny" and table.loc[0, "distance"] == 0
    assert table.set_index("key").loc["emerytura_marcina", "distance"] == pytest.approx(0.15)
    assert table["distance"].is_monotonic_increasing and len(table) == 9


def test_a_portfolio_worth_nothing_has_no_distance():
    empty = pd.Series(dtype=float)
    assert math.isnan(group_distance(empty, GLOBAL_50_50))
    mapped = map_to_model(empty, GLOBAL_50_50)
    assert math.isnan(class_distance(mapped, GLOBAL_50_50)) and gaps(mapped, GLOBAL_50_50).buy_total == 0


def test_classify_rows_from_todays_valuation():
    rows = pd.DataFrame({
        "kind": ["position", "position", "position", "bond", "cash", "cash", "position"],
        "account_id": ["xtb", "xtb", "xtb", "bonds", "xtb", "bank", "xtb"],
        "symbol": ["VUAA.UK", "BTC.DE", "SOLD.US", "EDO0136", "Gotówka", "Gotówka", "IWDA.UK"],
        "value_pln": [40_000.0, 1_000.0, 0.0, 30_000.0, 2_000.0, 15_000.0, 7_000.0],
    })
    instruments = {"VUAA.UK": "equity_us", "BTC.DE": None, "SOLD.US": "equity_us", "IWDA.UK": "equity_developed"}
    classified = classify_rows(rows, instruments, frozenset({"bank"}))
    assert classified["symbol"].tolist() == ["VUAA.UK", "BTC.DE", "EDO0136", "Gotówka", "IWDA.UK"]
    assert classified["model_class"].tolist() == ["equity_us", UNCLASSED, "edo", "deposit", "equity_developed"]
    assert class_values(classified).to_dict() == {
        "equity_developed": 7_000, "equity_us": 40_000, "edo": 30_000, "deposit": 2_000, UNCLASSED: 1_000}
    with_bank = class_values(classify_rows(rows, instruments, frozenset({"bank"}), bank_cash=True))
    assert with_bank["deposit"] == 17_000
