"""Optymalizacja podatkowa: what to sell before the year ends to pay less PIT-38, and until when (R-019, D-109).

Live prices are read but the page is not in `main.LIVE_PAGES`: it redraws on a click, so the proposal does not change
while it is being read.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pandas as pd
import streamlit as st
from ui.components import Kpi, empty_state, kpi_row, page_header, section, table
from ui.data import load_valuation, require_valued_data
from ui.fmt import fmt_date, fmt_money, fmt_number, plural
from ui.glossary import G

from finance_analytics import reports
from finance_analytics.config import get_settings
from finance_analytics.market.settlement import market_of
from finance_analytics.portfolio import tax as tax_rules
from finance_analytics.portfolio import tax_plan as plan
from finance_analytics.preferences import Preferences, PreferencesError, load_preferences, save_preferences

METHODS = {"Wskazane pozycje": plan.CHOSEN, "Od najstarszej (FIFO)": plan.FIFO}
REASONS = {
    plan.LATE: "po terminie: rozliczy się już w przyszłym roku",
    plan.NO_PRICE: "brak ceny",
    plan.TOO_COSTLY: "odkupienie kosztuje więcej, niż wynosi oszczędność",
    plan.TOO_BIG: "zysk większy niż przepadająca strata, a w części nie da się jej sprzedać",
    plan.NOT_NEEDED: "niepotrzebna w tym roku",
}
WRONG_SIGN = {plan.LOSSES: "zysk: sprzedaż zwiększyłaby podatek",
              plan.GAINS: "strata: nie pomoże wykorzystać starej straty"}

page_header("Optymalizacja podatkowa", "Co i do kiedy warto sprzedać przed końcem roku, żeby zapłacić mniejszy podatek "
            "w PIT-38.")
settings = get_settings()
require_valued_data(settings, "podatek od sprzedaży za ten rok i to, co go zmniejszy")
try:
    preferences = load_preferences(settings)
except PreferencesError:  # the sidebar reports a broken settings file
    preferences = Preferences()
v, _ = load_valuation(settings)
end = v.total.index[-1]
YEAR = end.year
gains = tax_rules.lot_gains(v.lots, v.daily, v.fx, reports.tax_wrappers(settings.db_path), end)
if gains.empty or gains["wrapper"].map(tax_rules.wrapped).all():
    empty_state("Nie ma czego optymalizować", "PIT-38 dotyczy akcji i ETF-ów na zwykłych rachunkach XTB, a w danych "
                "ich nie ma. Na IKE i IKZE nie płacisz podatku od zysków ze sprzedaży.", icon=":material/percent:")
    st.stop()
ACCOUNTS = v.daily.drop_duplicates("account_id").set_index("account_id")["account"].to_dict()


def money(amount: float, *, signed: bool = False) -> str:
    return fmt_money(amount, decimals=0, signed=signed)


# ------------------------------------------------------------------------- what the data does not know (D-109)
by_year = plan.net_by_year(gains)
from_data = plan.carried_losses(by_year, YEAR)
typed = preferences.tax_losses.get(YEAR, {})
losses = {y: typed.get(y, amount) for y, amount in from_data.items()}
other = preferences.tax_other.get(YEAR, 0.0)
OTHER = "tax_other_input"


def loss_key(year: int) -> str:
    return f"tax_loss_{year}"


# The fields show what the page counts with: a loss worked out from the data follows it on every run, a typed one is
# set once and then left to the user (as the goal on "Co by było, gdyby…").
for loss_year, amount in losses.items():
    if loss_year not in typed or loss_key(loss_year) not in st.session_state:
        st.session_state[loss_key(loss_year)] = float(amount)
if YEAR not in preferences.tax_other or OTHER not in st.session_state:
    st.session_state[OTHER] = float(other)


def save_inputs(**changes: dict) -> None:
    """Write this year's values; a failed write (or a broken file) only loses the memory."""
    try:
        saved = load_preferences(settings)
        save_preferences(settings, saved.model_copy(update=changes))
    except (PreferencesError, OSError, ValueError):
        pass


def save_loss(loss_year: int) -> None:
    mine = {**typed, loss_year: float(st.session_state[loss_key(loss_year)])}
    save_inputs(tax_losses={**preferences.tax_losses, YEAR: mine})


def save_other() -> None:
    save_inputs(tax_other={**preferences.tax_other, YEAR: float(st.session_state[OTHER])})


def reset_inputs() -> None:
    save_inputs(tax_losses={y: x for y, x in preferences.tax_losses.items() if y != YEAR},
                tax_other={y: x for y, x in preferences.tax_other.items() if y != YEAR})


method_col, inputs_col = st.columns([3, 1], vertical_alignment="bottom")
with method_col:
    method = METHODS[st.segmented_control("Sposób sprzedaży", list(METHODS), default="Wskazane pozycje",
                                          key="tax_method", required=True, help=G["tax_method"])]
changed = bool(typed) or YEAR in preferences.tax_other
with inputs_col, st.popover("Dane do PIT-38", icon=":material/edit_note:", type="primary" if changed else "secondary",
                            width="stretch", help=G["tax_inputs"]):
    st.markdown("**Straty z lat ubiegłych do odliczenia (zł)**", help=G["tax_losses"])
    for loss_year in losses:
        last_time = " · ostatni raz w tym roku" if loss_year == YEAR - plan.LOSS_YEARS else ""
        st.number_input(f"Z roku {loss_year}{last_time}", min_value=0.0, step=100.0, format="%.2f",
                        key=loss_key(loss_year), on_change=save_loss, args=(loss_year,))
    st.number_input(f"Wynik u innych brokerów w {YEAR} r. (zł)", step=100.0, format="%.2f", key=OTHER,
                    on_change=save_other, help=G["tax_other"])
    st.button("Przywróć z danych", icon=":material/restart_alt:", type="tertiary", on_click=reset_inputs,
              disabled=not changed)

# ----------------------------------------------------------------------------------- the proposal and the choice
year = plan.TaxYear(YEAR, realised=by_year.get(YEAR, 0.0), other=other, losses=losses)
now = plan.outcome(year)
direction, amount = plan.need(year)
units = plan.units(gains, method, YEAR, datetime.now(UTC))
by_id = {u.id: u for u in units}
proposal = plan.propose(units, direction, amount)
PICK, CUSTOM = f"tax_pick_{method}", f"tax_custom_{method}"
possible = {u.id: plan.sell(u, direction) or plan.sell_all(u) for u in units if u.possible and u.priced}
options = sorted(possible, key=lambda i: possible[i].gain, reverse=direction == plan.GAINS)


def bought(unit: plan.Unit, count: int | None = None) -> str:
    """The purchase day of a position, or the span of the positions a FIFO sale goes through."""
    lots = unit.lots[:count]
    if len(lots) == 1:
        return fmt_date(lots[0].opened)
    return f"{fmt_date(lots[0].opened)} – {fmt_date(lots[-1].opened)}"


def option_label(unit_id: str) -> str:
    unit = by_id[unit_id]
    return (f"{unit.symbol} · {ACCOUNTS.get(unit.account_id, unit.account_id)} · "
            + (f"{bought(unit)} · " if method == plan.CHOSEN else "") + money(possible[unit_id].gain, signed=True))


def shares(volume: float) -> str:
    return fmt_number(volume, 4).rstrip("0").rstrip(",")


def portion(sale: plan.Sale) -> str:
    """How many shares to sell; "4 z 5" when some of the position stay (with FIFO: of the instrument's)."""
    return shares(sale.volume) + (f" z {shares(sale.unit.volume)}" if sale.partial else "")


def keep_choice() -> None:
    st.session_state[CUSTOM] = list(st.session_state[PICK])


def drop_choice() -> None:
    st.session_state[CUSTOM] = None


own = st.session_state.get(CUSTOM)  # None: the proposal, which follows the prices and the inputs
picked = [i for i in (proposal if own is None else own) if i in possible]
st.session_state[PICK] = picked
sold = plan.sales(units, picked, direction, amount)
after = plan.outcome(year, sum(s.gain for s in sold))

# ------------------------------------------------------------------------------------------- KPIs
deadlines = sorted({(u.last_day, market_of(u.symbol).exchange.name) for u in units if u.possible})
if deadlines:
    day, market = deadlines[0]
    left = (day - date.today()).days
    last_day = Kpi("Sprzedaj do", fmt_date(day), delta_color="off", help=G["tax_last_day"],
                   delta=f"{market} · " + ("dziś" if left <= 0 else "jutro" if left == 1
                                           else f"za {plural(left, 'dzień', 'dni', 'dni')}"))
else:
    last_day = Kpi("Sprzedaj do", "po terminie" if units else "–", delta_color="off", help=G["tax_last_day"],
                   delta=f"sprzedaż rozliczy się w {YEAR + 1} r." if units else "brak pozycji")
tax_change = after.tax - now.tax
kpi_row([
    Kpi(f"Wynik roku {YEAR}", money(year.net, signed=True), delta_color="off", help=G["tax_net"],
        delta=f"w tym inni brokerzy {money(other, signed=True)}" if other else "zwykłe rachunki"),
    Kpi("Podatek teraz", money(now.tax), delta_color="off", help=G["tax_now"],
        delta=f"po odliczeniu {money(now.deducted)} strat" if now.deducted else "bez strat z lat ubiegłych"),
    Kpi("Podatek po sprzedaży", money(after.tax), help=G["tax_after"],
        delta=money(tax_change, signed=True) if abs(tax_change) >= 0.5 else "bez zmian",
        delta_color="inverse" if abs(tax_change) >= 0.5 else "off"),
    last_day,
])

# ------------------------------------------------------------------------------------------- what to sell
expiring_year = YEAR - plan.LOSS_YEARS
count = plural(len(sold), "pozycji", "pozycji", "pozycji") if method == plan.CHOSEN else \
    plural(len(sold), "instrumentu", "instrumentów", "instrumentów")
parts = sum(s.partial for s in sold)
if parts:
    count = f"części {count}" if parts == len(sold) else f"{count} (w tym {parts} w części)"
total = money(sum(s.value for s in sold))
if not sold:
    if direction == plan.LOSSES:
        verdict = (f"Podatek za {YEAR} r.: {money(now.tax)}. " + (
            "Nie wybrano nic do sprzedaży." if proposal else
            "Nie masz pozycji, której sprzedaż zmniejszyłaby go o więcej, niż kosztuje odkupienie."))
    elif direction == plan.GAINS:
        verdict = (f"Z końcem {YEAR} r. przepada {money(now.lost)} straty z {expiring_year} r. " + (
            "Nie wybrano nic do sprzedaży." if proposal else
            "Nie masz pozycji z zyskiem, której sprzedaż by ją wykorzystała i pokryła koszt odkupienia."))
    else:
        verdict = f"W {YEAR} r. nic nie musisz sprzedawać: podatek od sprzedaży wynosi 0 zł." + (
            f" {money(now.carried)} straty możesz odliczyć w kolejnych latach." if now.carried >= 0.5 else "")
elif direction == plan.GAINS and after.lost < now.lost and after.tax < 0.5:
    verdict = (f"Sprzedaż {count} za {total} wykorzysta {money(now.lost - after.lost)} straty z {expiring_year} r., "
               "która inaczej by przepadła. Zysk będzie bez podatku.")
else:
    verb = "obniży" if tax_change < 0 else "podniesie"
    effect = (f"nie zmieni podatku za {YEAR} r. ({money(now.tax)})" if abs(tax_change) < 0.5 else
              f"{verb} podatek za {YEAR} r. z {money(now.tax)} do {money(after.tax)}")
    verdict = (f"Sprzedaż {count} za {total} {effect}."
               + (f" {money(after.carried)} straty przejdzie na kolejne lata." if after.carried >= 0.5 else ""))
section("Co sprzedać", verdict, help=G["tax_sell"])

pick_col, reset_col = st.columns([3, 1], vertical_alignment="bottom")
with pick_col:
    st.multiselect("Pozycje do sprzedaży" if method == plan.CHOSEN else "Instrumenty do sprzedaży", options, key=PICK,
                   format_func=option_label, on_change=keep_choice, help=G["tax_pick"],
                   placeholder="Wybierz, żeby policzyć własny wariant")
with reset_col:
    st.button("Przywróć", icon=":material/restart_alt:", on_click=drop_choice, disabled=own is None,
              width="stretch", help=G["tax_reset"])

if sold:
    rows = pd.DataFrame([{
        "symbol": s.unit.symbol, "account": ACCOUNTS.get(s.unit.account_id, s.unit.account_id),
        "bought": bought(s.unit, s.lots),
        "last_day": fmt_date(s.unit.last_day),
        "portion": portion(s),
        "value": s.value, "gain": s.gain, "saving": saving, "cost": s.cost,
    } for s, saving in zip(sold, plan.savings(year, sold), strict=True)])
    table(
        rows,
        numbers={"value": 0, "gain": 0, "saving": 0, "cost": 0},
        signed=["gain", "saving"],
        labels={"symbol": "Ticker", "account": "Rachunek", "bought": "Kupiono", "portion": "Sztuk",
                "value": "Wartość (zł)", "gain": "Wynik (zł)", "saving": "Oszczędność (zł)",
                "cost": "Odkupienie (zł)", "last_day": "Sprzedaj do"},
        helps={"symbol": G["ticker"], "bought": G["tax_bought"], "portion": G["tax_portion"], "gain": G["tax_gain"],
               "saving": G["tax_saving"], "cost": G["tax_fx_cost"], "last_day": G["tax_sell_by"]},
        height="content" if len(rows) <= 15 else "auto",  # "Select all" may pick hundreds: scroll then
    )
    st.caption(":material/smartphone: **W XTB:** całe pozycje zamknij w aplikacji mobilnej, wskazując tę z podaną "
               "datą zakupu. Potem części (np. „4 z 5”) sprzedaj zwykłym zleceniem na podaną liczbę sztuk: XTB weźmie "
               "je z najstarszej pozycji."
               if method == plan.CHOSEN else
               ":material/sell: **W XTB:** złóż zwykłe zlecenie na podaną liczbę sztuk: XTB sprzeda je od najstarszej "
               "pozycji.")
st.caption("Jeśli po sprzedaży z zyskiem odkupisz to samo, nowy koszt zakupu będzie wyższy, więc przyszły podatek "
           "będzie niższy."
           if direction == plan.GAINS else
           "Jeśli po sprzedaży ze stratą odkupisz to samo, podatek głównie odkładasz na później: nowy koszt zakupu "
           "będzie niższy, więc przyszły zysk wzrośnie o tę samą kwotę.")

taken = {s.unit.id for s in sold}
rest = [u for u in units if u.id not in taken]
with st.expander(f":material/list: Pozostałe na zwykłych rachunkach ({len(rest)})"):
    if rest:
        others = []
        for unit in rest:
            why = plan.reason(unit, direction, amount)
            whole = plan.sell_all(unit)
            others.append({"symbol": unit.symbol, "account": ACCOUNTS.get(unit.account_id, unit.account_id),
                           "bought": bought(unit), "value": whole.value, "gain": whole.gain,
                           "why": WRONG_SIGN[direction] if why == plan.WRONG_SIGN else REASONS[why]})
        table(pd.DataFrame(others).sort_values("gain", kind="stable", ignore_index=True),
              numbers={"value": 0, "gain": 0}, signed=["gain"], search="tax_rest_search",
              labels={"symbol": "Ticker", "account": "Rachunek", "bought": "Kupiono", "value": "Wartość (zł)",
                      "gain": "Wynik (zł)", "why": "Dlaczego nie"},
              helps={"symbol": G["ticker"], "bought": G["tax_bought"], "gain": G["tax_gain"]})
    else:
        st.caption("Wszystko jest na liście do sprzedaży.")

# ------------------------------------------------------------------------------------------- the year's bill
section(f"Rachunek za {YEAR}", "Od wyniku sprzedaży do podatku: teraz i po sprzedaży pozycji z listy.",
        help=G["tax_bill"])
moved = after.net - now.net
bill = [
    ("Wynik sprzedaży w XTB", year.realised, year.realised + moved),
    ("Wynik u innych brokerów", year.other, year.other),
    ("Odliczone straty z lat ubiegłych", -now.deducted, -after.deducted),
    ("Dochód do opodatkowania", now.taxable, after.taxable),
    ("Podatek 19%", now.tax, after.tax),
    ("Strata na kolejne lata", now.carried, after.carried),
    (f"Strata z {expiring_year} r., która przepada", now.lost, after.lost),
]
table(pd.DataFrame(bill, columns=["step", "now", "after"]), numbers={"now": 2, "after": 2}, height="content",
      labels={"step": "Pozycja", "now": "Teraz (zł)", "after": "Po sprzedaży (zł)"})
st.caption(":material/info: Szacunek pomocniczy, nie porada podatkowa. Przed złożeniem zeznania porównaj kwoty z "
           "PIT-8C od brokera.")

with st.expander(":material/rule: Założenia i zastrzeżenia"):
    st.markdown(
        "- **Termin:** sprzedaż należy do roku, w którym się rozliczy. Daty wynikają ze stałych kalendarzy giełd, "
        "więc zostaw sobie dzień lub dwa zapasu.\n"
        "- **Sprzedaż w części:** zlecenie na liczbę sztuk może objąć część pozycji, ale XTB bierze wtedy najstarsze "
        "sztuki tego instrumentu na rachunku. Wskazaną, nowszą pozycję zamkniesz tylko w całości i po cenie "
        "rynkowej (tak opisuje to Stowarzyszenie Inwestorów Indywidualnych; XTB tego nie precyzuje). Dlatego strona "
        "proponuje część tylko tam, gdzie nie zostaje nic starszego.\n"
        "- **Ułamki sztuk:** propozycja schodzi poniżej całej sztuki tylko dla instrumentów, które masz kupione w "
        "ułamkach.\n"
        "- **Wskazana pozycja zamiast FIFO:** XTB pozwala na to od 29.05.2026 w aplikacji mobilnej i zapowiada, że "
        "PIT-8C to uwzględni. Opiera się na własnych konsultacjach podatkowych, nie na interpretacji urzędu "
        "skarbowego. Zachowaj potwierdzenia transakcji.\n"
        "- **Odkupienie:** w Polsce żaden przepis nie zakazuje odliczenia straty po odkupieniu tych samych akcji, "
        "ale istnieje ogólna klauzula przeciw unikaniu opodatkowania.\n"
        "- **Kursy:** koszt i przychód po kursie NBP z dnia przed transakcją; broker może liczyć kurs od dnia "
        "rozliczenia, stąd drobne różnice.\n"
        "- **Poza rachunkiem:** IKE i IKZE, dywidendy, obligacje skarbowe, kryptowaluty i danina solidarnościowa."
    )
