"""The demo assets must load without errors, have an amount for every item and be dated in the past."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from finance_analytics.mock.assets import DEMO_AMOUNTS, write_mock_assets
from finance_analytics.sources.assets import load_items, read_amounts


def test_flats_are_valued_from_public_prices_in_the_demo(tmp_path):
    assets_path, _ = write_mock_assets(tmp_path / "assets.yaml", tmp_path / "asset_values.csv")
    by_id = {a.id: a for a in load_items(assets_path).assets}
    for flat in ("flat-main", "flat-small"):
        assert by_id[flat].method == "auto"
        assert by_id[flat].county == "1061"
        assert by_id[flat].place.startswith("1061")
    assert by_id["flat-main"].area == Decimal("72")


def _read_bytes(*paths):
    return [p.read_bytes() for p in paths]


def test_mock_assets_load_without_errors(tmp_path):
    assets_path, values_path = write_mock_assets(tmp_path / "config" / "assets.yaml",
                                                 tmp_path / "manual" / "asset_values.csv")

    items = load_items(assets_path)
    assert items.errors == []
    assert len(items.assets) == 7
    assert len(items.debts) == 1

    amounts = read_amounts(values_path, items.ids)
    assert amounts.errors == []
    assert len(amounts.amounts) == len(DEMO_AMOUNTS)


def test_every_item_has_an_amount_and_is_dated_in_the_past(tmp_path):
    assets_path, values_path = write_mock_assets(tmp_path / "assets.yaml", tmp_path / "asset_values.csv")
    items = load_items(assets_path)
    amounts = read_amounts(values_path, items.ids).amounts

    with_amount = {a.item_id for a in amounts}
    # The second flat is valued from public prices alone, so it has no amount of its own.
    assert with_amount == items.ids - {"flat-small"}
    today = date(2026, 12, 23)
    assert all(a.day < today for a in amounts)
    assert all(a.day <= date(2026, 12, 1) for a in amounts)


def test_running_twice_gives_the_same_files(tmp_path):
    first = write_mock_assets(tmp_path / "a" / "assets.yaml", tmp_path / "a" / "asset_values.csv")
    second = write_mock_assets(tmp_path / "a" / "assets.yaml", tmp_path / "a" / "asset_values.csv")
    assert _read_bytes(*first) == _read_bytes(*second)
