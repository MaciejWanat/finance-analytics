"""Synthetic assets, debts and their values for the demo (mock values only, never real data)."""

from __future__ import annotations

import csv
import io
from datetime import date
from pathlib import Path

import yaml

# Made-up items with round values: a flat and its mortgage, a car, physical gold, a PPK, a plot (half owned),
# a car sold in 2024 and a second flat valued from public prices alone. Every date is in the past; the newest
# amount is in 2026, the one reminder is the plot. The flat is valued from public prices (method auto) and keeps
# only its purchase price as a known value; the second flat has no known value at all.
DEMO_ASSETS = [
    {"id": "flat-main", "name": "Mieszkanie", "kind": "flat", "currency": "PLN", "share": 100,
     "since": date(2021, 3, 1), "note": "demo", "method": "auto", "county": "1061", "place": "106105_9",
     "area": 72},
    {"id": "flat-small", "name": "Drugie mieszkanie", "kind": "flat", "currency": "PLN", "share": 100,
     "since": date(2024, 6, 1), "note": "demo: wycena tylko z cen", "method": "auto", "county": "1061",
     "place": "106104_9", "area": 38},
    {"id": "car-main", "name": "Samochód", "kind": "car", "currency": "PLN", "share": 100,
     "since": date(2022, 6, 1), "note": "demo"},
    {"id": "gold-physical", "name": "Złoto fizyczne", "kind": "gold", "currency": "PLN", "share": 100,
     "since": date(2023, 1, 10), "note": "demo"},
    {"id": "ppk", "name": "PPK", "kind": "pension", "currency": "PLN", "share": 100,
     "since": date(2021, 7, 1), "note": "demo"},
    {"id": "plot-main", "name": "Działka budowlana", "kind": "plot", "currency": "PLN", "share": 50,
     "since": date(2022, 4, 1), "note": "demo: połowa działki"},
    {"id": "car-sold", "name": "Samochód (sprzedany)", "kind": "car", "currency": "PLN", "share": 100,
     "since": date(2019, 9, 1), "until": date(2024, 5, 15), "note": "demo"},
]

DEMO_DEBTS = [
    {"id": "mortgage-main", "name": "Kredyt hipoteczny", "currency": "PLN", "share": 100,
     "asset_id": "flat-main", "note": "demo: saldo"},
]

# (item id, date, amount, note): values of the whole item, in its currency. A debt's amount is its balance.
DEMO_AMOUNTS = [
    ("flat-main", date(2021, 3, 1), "480000.00", "demo: cena zakupu"),
    ("car-main", date(2022, 6, 1), "96000.00", "demo: zakup"),
    ("car-main", date(2023, 6, 1), "84000.00", "demo"),
    ("car-main", date(2024, 6, 1), "74000.00", "demo"),
    ("car-main", date(2025, 6, 1), "65000.00", "demo"),
    ("car-main", date(2026, 4, 1), "58000.00", "demo"),
    ("gold-physical", date(2023, 1, 10), "12000.00", "demo"),
    ("gold-physical", date(2025, 1, 10), "15500.00", "demo"),
    ("gold-physical", date(2026, 6, 30), "19800.00", "demo"),
    ("ppk", date(2021, 12, 31), "4200.00", "demo: saldo na koniec roku"),
    ("ppk", date(2022, 12, 31), "7100.00", "demo"),
    ("ppk", date(2023, 12, 31), "10300.00", "demo"),
    ("ppk", date(2024, 12, 31), "13900.00", "demo"),
    ("ppk", date(2025, 12, 31), "17800.00", "demo"),
    ("ppk", date(2026, 11, 30), "21500.00", "demo"),
    ("plot-main", date(2022, 4, 1), "150000.00", "demo: cena zakupu"),
    ("plot-main", date(2024, 9, 1), "175000.00", "demo: stara wycena, przypomnienie"),
    ("car-sold", date(2019, 9, 1), "52000.00", "demo: zakup"),
    ("car-sold", date(2023, 3, 1), "31000.00", "demo"),
    ("car-sold", date(2024, 4, 1), "27000.00", "demo: sprzedaż w maju"),
    ("mortgage-main", date(2021, 3, 1), "400000.00", "demo: saldo po uruchomieniu"),
    ("mortgage-main", date(2021, 9, 1), "392000.00", "demo"),
    ("mortgage-main", date(2022, 3, 1), "379000.00", "demo"),
    ("mortgage-main", date(2022, 9, 1), "365000.00", "demo"),
    ("mortgage-main", date(2023, 3, 1), "350000.00", "demo"),
    ("mortgage-main", date(2023, 9, 1), "334000.00", "demo"),
    ("mortgage-main", date(2024, 3, 1), "317000.00", "demo"),
    ("mortgage-main", date(2024, 9, 1), "300000.00", "demo"),
    ("mortgage-main", date(2025, 3, 1), "282000.00", "demo"),
    ("mortgage-main", date(2025, 9, 1), "263000.00", "demo"),
    ("mortgage-main", date(2026, 3, 1), "243000.00", "demo"),
    ("mortgage-main", date(2026, 10, 1), "222000.00", "demo"),
]


def write_mock_assets(assets_path: Path, values_path: Path) -> tuple[Path, Path]:
    """Write the demo assets.yaml and asset_values.csv from scratch (no state is kept between runs)."""
    assets_path.unlink(missing_ok=True)
    values_path.unlink(missing_ok=True)
    assets_path.parent.mkdir(parents=True, exist_ok=True)
    values_path.parent.mkdir(parents=True, exist_ok=True)

    body = {"assets": DEMO_ASSETS, "debts": DEMO_DEBTS}
    assets_path.write_text(yaml.safe_dump(body, sort_keys=False, allow_unicode=True), encoding="utf-8")

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["item_id", "date", "amount", "note"])
    for item_id, day, amount, note in DEMO_AMOUNTS:
        writer.writerow([item_id, day.isoformat(), amount, note])
    values_path.write_text(buffer.getvalue(), encoding="utf-8")
    return assets_path, values_path
