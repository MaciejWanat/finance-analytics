"""An amount field that shows thousands grouped, as a spreadsheet does: "1 234 567,89".

`st.number_input` cannot group thousands, so this is a text field with its own strict parser. The text is
rewritten in the standard form when the user leaves the field or presses Enter. All arithmetic is `Decimal`.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

import streamlit as st

from ui.fmt import NBSP, fmt_number

LIMIT = Decimal("1e12")  # amounts from here up are rejected as typing mistakes
CENT = Decimal("0.01")

_HINT = "wpisz kwotę, np. 1 234 567,89"
_TOO_LARGE = "za duża kwota: wpisz mniej niż bilion"
_CURRENCY = re.compile(r"\s*(?:zł|pln)$", re.IGNORECASE)

# Each accepted way of writing an amount, with the thousands separator to drop. A single "." or "," before
# exactly three digits could mean thousands or a fraction, so grouping by one of them alone needs two groups.
_FORMS = (
    (re.compile(r"[0-9]+(?:[.,][0-9]{1,2})?"), ""),
    (re.compile(r"[0-9]{1,3}(?: [0-9]{3})+(?:[.,][0-9]{1,2})?"), " "),
    (re.compile(r"[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{1,2}|[0-9]{1,3}(?:\.[0-9]{3}){2,}"), "."),
    (re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]{1,2}|[0-9]{1,3}(?:,[0-9]{3}){2,}"), ","),
)
_AMBIGUOUS = re.compile(r"([1-9][0-9]{0,2})[.,]([0-9]{3})")
_TOO_PRECISE = re.compile(r"[0-9 ]*[0-9][.,][0-9]{3,}")


def parse_money(text: str) -> Decimal | None:
    """The amount written in `text`; None when it is blank.

    Raises ValueError with a short Polish message (lower-case start) when it is not an amount: the parser
    never guesses.
    """
    text = text.replace(NBSP, " ").replace("\u202f", " ").strip()
    if not text:
        return None
    number = _CURRENCY.sub("", text)
    if number.startswith(("-", "−")):
        raise ValueError("kwota nie może być ujemna: wpisz ją bez minusa")
    for pattern, thousands in _FORMS:
        if pattern.fullmatch(number):
            plain = number.replace(thousands, "") if thousands else number
            amount = Decimal(plain.replace(",", "."))
            if amount >= LIMIT:
                raise ValueError(_TOO_LARGE)
            return amount
    if match := _AMBIGUOUS.fullmatch(number):
        whole, rest = match.groups()
        raise ValueError(f"niejednoznaczny zapis: wpisz {whole} {rest} (tysiące) albo {whole},{rest[:2]} (z groszami)")
    if _TOO_PRECISE.fullmatch(number):
        raise ValueError("najwyżej dwie cyfry po przecinku, np. 1 234 567,89")
    raise ValueError(_HINT)


def format_money(value: Decimal | float | int) -> str:
    """1234567.89 -> '1 234 567,89': always two decimals (halves round up), ordinary spaces.

    Raises ValueError for what the field cannot hold: negative, not finite, or a trillion and more.
    """
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError(_HINT)
    if amount >= LIMIT or (amount := amount.quantize(CENT, rounding=ROUND_HALF_UP)) >= LIMIT:
        raise ValueError(_TOO_LARGE)
    return fmt_number(amount, 2).replace(NBSP, " ")


def set_money(key: str, value: Decimal | float | int | None) -> None:
    """Put an amount in the field `key` (None empties it). Call it before the field is drawn in this run,
    or from a callback: Streamlit does not allow changing a widget that is already on the page."""
    st.session_state[key] = "" if value is None else format_money(value)


def money_error(key: str) -> str | None:
    """Why the text in the field `key` is not an amount; None when it is one, or the field is empty."""
    try:
        parse_money(st.session_state.get(key, ""))
    except ValueError as error:
        return str(error)
    return None


def _reformat(key: str) -> None:
    """Rewrite a readable amount in the standard form; anything else stays as typed."""
    try:
        amount = parse_money(st.session_state[key])
    except ValueError:
        return
    set_money(key, amount)


def money_input(
    label: str,
    *,
    key: str,
    value: Decimal | float | int | None = None,
    placeholder: str = "np. 650 000",
    help: str | None = None,
    container=st,
) -> Decimal | None:
    """A text field for an amount in `container`; returns the amount, or None when it is empty or wrong
    (`money_error(key)` tells which). The message about a wrong text shows under the field.

    `value` only fills a field that has no state yet; use `set_money` to change one that does. The field
    reformats itself with an `on_change` callback, which `st.form` does not allow: keep it outside forms
    (in a fragment or a dialog).
    """
    if key not in st.session_state:
        set_money(key, value)
    container.text_input(
        label,
        key=key,
        placeholder=placeholder,
        help=help,
        autocomplete="off",
        on_change=_reformat,
        args=(key,),
    )
    if error := money_error(key):
        container.caption(f":red[:material/error: {error[0].upper()}{error[1:]}]")
        return None
    return parse_money(st.session_state[key])
