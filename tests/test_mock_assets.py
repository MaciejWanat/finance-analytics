"""The demo assets must load without errors, have an amount for every item and be dated in the past."""

from __future__ import annotations

from datetime import date

from finance_analytics.mock.assets import DEMO_AMOUNTS, write_mock_assets
from finance_analytics.sources.assets import load_items, read_amounts


def _read_bytes(*paths):
    return [p.read_bytes() for p in paths]


def test_mock_assets_load_without_errors(tmp_path):
    assets_path, values_path = write_mock_assets(tmp_path / "config" / "assets.yaml",
                                                 tmp_path / "manual" / "asset_values.csv")

    items = load_items(assets_path)
    assert items.errors == []
    assert len(items.assets) == 6
    assert len(items.debts) == 1

    amounts = read_amounts(values_path, items.ids)
    assert amounts.errors == []
    assert len(amounts.amounts) == len(DEMO_AMOUNTS)


def test_every_item_has_an_amount_and_is_dated_in_the_past(tmp_path):
    assets_path, values_path = write_mock_assets(tmp_path / "assets.yaml", tmp_path / "asset_values.csv")
    items = load_items(assets_path)
    amounts = read_amounts(values_path, items.ids).amounts

    with_amount = {a.item_id for a in amounts}
    assert with_amount == items.ids
    today = date(2026, 12, 23)
    assert all(a.day < today for a in amounts)
    assert all(a.day <= date(2026, 12, 1) for a in amounts)


def test_running_twice_gives_the_same_files(tmp_path):
    first = write_mock_assets(tmp_path / "a" / "assets.yaml", tmp_path / "a" / "asset_values.csv")
    second = write_mock_assets(tmp_path / "a" / "assets.yaml", tmp_path / "a" / "asset_values.csv")
    assert _read_bytes(*first) == _read_bytes(*second)
