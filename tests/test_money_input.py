"""The amount field of `ui.money`: parsing, formatting and the widget (Streamlit AppTest)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from streamlit.testing.v1 import AppTest
from ui.money import format_money, parse_money

NBSP, NARROW_NBSP = "\u00a0", "\u202f"


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("1234567,89", "1234567.89"),
        ("1 234 567,89", "1234567.89"),
        (f"1{NBSP}234{NBSP}567,89", "1234567.89"),
        (f"1{NARROW_NBSP}234{NARROW_NBSP}567,89{NBSP}zł", "1234567.89"),
        ("1234567.89", "1234567.89"),
        ("1.234.567,89", "1234567.89"),
        ("1,234,567.89", "1234567.89"),
        ("1.234.567", "1234567"),
        ("1,234,567", "1234567"),
        ("1.234,5", "1234.5"),
        ("  650 000 zł  ", "650000"),
        ("650000PLN", "650000"),
        ("12,5", "12.5"),
        ("1234", "1234"),
        ("0", "0"),
        ("999 999 999 999,99", "999999999999.99"),
    ],
)
def test_accepted_amounts(text, amount):
    assert parse_money(text) == Decimal(amount)


@pytest.mark.parametrize("text", ["", "   ", NBSP])
def test_blank_is_no_amount(text):
    assert parse_money(text) is None


@pytest.mark.parametrize("text", ["1.234", "1,234", "700.000", "12,500 zł"])
def test_ambiguous_amounts_are_not_guessed(text):
    with pytest.raises(ValueError, match="^niejednoznaczny zapis: wpisz "):
        parse_money(text)


@pytest.mark.parametrize(
    "text",
    [
        "12,345,6", "1234,567", "0,125", "1 234,567",  # too many decimals or not an amount
        "-5", "−5,00",
        "12 34", "1  234", "1 23 456", "1234 567", "1.23.456", "1 234.567,00", "1,234,56",
        "12,", ",5", "1..5",
        "abc", "12 zł zł", "zł", "nan", "inf", "1e6", "+5", "10 USD", "１２",
        "1 000 000 000 000", "1000000000000,00",
    ],
)  # fmt: skip
def test_rejected_texts(text):
    with pytest.raises(ValueError) as error:
        parse_money(text)
    message = str(error.value)
    assert message[0].islower()


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (Decimal("1234567.89"), "1 234 567,89"),
        (1234567.89, "1 234 567,89"),
        (700000, "700 000,00"),
        (0, "0,00"),
        (Decimal("0.005"), "0,01"),
        (999999999999.99, "999 999 999 999,99"),
    ],
)
def test_format_and_back(value, text):
    assert format_money(value) == text
    assert parse_money(text) == Decimal(str(value)).quantize(Decimal("0.01"), rounding="ROUND_HALF_UP")


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf"), Decimal("1e12"), Decimal("999999999999.999")])
def test_what_the_field_cannot_hold(value):
    with pytest.raises(ValueError):
        format_money(value)


SCRIPT = """
from decimal import Decimal

import streamlit as st
from ui.money import money_error, money_input, set_money

if st.button("Z oferty"):
    set_money("price", Decimal("45900"))
amount = money_input("Cena", key="price", value=st.session_state.get("start"))
st.text(f"amount={amount} error={money_error('price')}")
"""


def run(**state) -> AppTest:
    at = AppTest.from_string(SCRIPT, default_timeout=30)
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    return at


def typed(at: AppTest, text: str) -> AppTest:
    at.text_input[0].input(text).run()
    assert not at.exception, at.exception
    return at


def test_typed_amount_is_grouped():
    at = run()
    assert at.text_input[0].value == ""
    assert at.text[0].value == "amount=None error=None"
    typed(at, "1234567,89")
    assert at.text_input[0].value == "1 234 567,89"
    assert at.text[0].value == "amount=1234567.89 error=None"
    assert not at.caption
    typed(at, "")
    assert at.text[0].value == "amount=None error=None"


def test_wrong_text_stays_with_a_message():
    at = typed(run(), "dwa miliony")
    assert at.text_input[0].value == "dwa miliony"
    assert at.text[0].value == "amount=None error=wpisz kwotę, np. 1 234 567,89"
    assert "Wpisz kwotę" in at.caption[0].value
    typed(at, "2000000")
    assert at.text_input[0].value == "2 000 000,00"
    assert not at.caption


def test_starts_from_a_value_and_takes_one_from_code():
    at = run(start=Decimal("650000"))
    assert at.text_input[0].value == "650 000,00"
    assert at.text[0].value == "amount=650000.00 error=None"
    typed(at, "700 000")
    assert at.text_input[0].value == "700 000,00"  # the starting value does not come back
    at.button[0].click().run()
    assert not at.exception, at.exception
    assert at.text_input[0].value == "45 900,00"
    assert at.text[0].value == "amount=45900.00 error=None"
    assert not at.warning
