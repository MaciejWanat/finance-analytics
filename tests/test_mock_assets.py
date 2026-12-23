"""The demo assets must load without errors, have an amount for every item and be dated in the past."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from finance_analytics.mock.assets import DEMO_AMOUNTS, write_mock_assets
from finance_analytics.sources.assets import load_items, read_amounts

# Automatic items valued from public prices alone: no amount of their own.
VALUED_WITHOUT_AMOUNT = {"flat-small", "garage-main", "gold-physical"}


def _read_bytes(*paths):
    return [p.read_bytes() for p in paths]


def test_mock_assets_load_without_errors(tmp_path):
    assets_path, values_path = write_mock_assets(tmp_path / "config" / "assets.yaml",
                                                 tmp_path / "manual" / "asset_values.csv")

    items = load_items(assets_path)
    assert items.errors == []
    assert len(items.assets) == 8
    assert len(items.debts) == 1

    amounts = read_amounts(values_path, items.ids)
    assert amounts.errors == []
    assert len(amounts.amounts) == len(DEMO_AMOUNTS)


def test_every_item_has_an_amount_and_is_dated_in_the_past(tmp_path):
    assets_path, values_path = write_mock_assets(tmp_path / "assets.yaml", tmp_path / "asset_values.csv")
    items = load_items(assets_path)
    amounts = read_amounts(values_path, items.ids).amounts

    with_amount = {a.item_id for a in amounts}
    assert with_amount == items.ids - VALUED_WITHOUT_AMOUNT
    today = date(2026, 12, 23)
    assert all(a.day < today for a in amounts)
    assert all(a.day <= date(2026, 12, 1) for a in amounts)


def test_automatic_items_keep_only_the_known_value_the_user_typed(tmp_path):
    """Automatic values come from public prices: at most one typed amount (the purchase price) is kept."""
    assets_path, values_path = write_mock_assets(tmp_path / "assets.yaml", tmp_path / "asset_values.csv")
    items = load_items(assets_path)
    amounts = read_amounts(values_path, items.ids).amounts
    for item in items.assets:
        if item.method == "auto":
            assert len([a for a in amounts if a.item_id == item.id]) <= 1
    assert "gold-physical" not in {a.item_id for a in amounts}


def test_automatic_items_of_the_demo_have_their_fields(tmp_path):
    assets_path, _ = write_mock_assets(tmp_path / "assets.yaml", tmp_path / "asset_values.csv")
    by_id = {a.id: a for a in load_items(assets_path).assets}
    for item in ("flat-main", "flat-small", "garage-main", "plot-main"):
        assert by_id[item].method == "auto"
        assert by_id[item].county == "1061"
    assert by_id["flat-main"].area == Decimal("72")
    assert by_id["gold-physical"].method == "auto"
    assert by_id["gold-physical"].grams == Decimal("40")
    car = by_id["car-main"]
    assert (car.method, car.make, car.model, car.year) == ("auto", "Kompakt", "Hatchback", 2021)
    assert car.yearly_loss == Decimal("12")
    assert by_id["ppk"].method == "manual"


def test_running_twice_gives_the_same_files(tmp_path):
    first = write_mock_assets(tmp_path / "a" / "assets.yaml", tmp_path / "a" / "asset_values.csv")
    second = write_mock_assets(tmp_path / "a" / "assets.yaml", tmp_path / "a" / "asset_values.csv")
    assert _read_bytes(*first) == _read_bytes(*second)
