"""Assets and debts of "Majątek", entered by the user (R-022, D-144).

Two private files are the source of truth (D-002):
- `data/config/assets.yaml`: the items: what the user owns (`assets`) and owes (`debts`);
- `data/manual/asset_values.csv`: dated amounts, `item_id,date,amount,note`: the known value of an asset or the
  balance of a debt on a day, for the whole item (not the user's share), in the item's currency.

An amount holds until the next one. Most kinds can instead be valued from public prices (`method: auto`, D-145,
D-146): the amounts are then known values that move with the prices (gold ignores them: its price is a market price).

A flat can have parking places and a storage room (D-170). They are not in its amounts: they are added to them.

Validation problems become messages; nothing here raises on bad user data.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from finance_analytics.sources.accounts import slug
from finance_analytics.sources.bonds import parse_date
from finance_analytics.sources.cash import CURRENCIES as CURRENCIES  # the same list as for bank accounts
from finance_analytics.sources.cash import parse_balance
from finance_analytics.sources.manual_csv import NOT_UTF8, append_row, dialect, file_problem
from finance_analytics.sources.places import PLACE_CODE, counties

ASSETS_PARSER_VERSION = 6
# How the notes of a flat's two amounts begin when it was bought from a developer (D-159): what finishing it cost is
# the difference between them (D-164).
SHELL_NOTE, FINISHED_NOTE = "stan deweloperski", "z wykończeniem"
UNDATED_NOTE = f"{FINISHED_NOTE}, bez daty"  # saved on the day after the price: an amount needs a day (D-174)
AMOUNT_COLUMNS = ["item_id", "date", "amount", "note"]
ZERO_HINT = ("kwota 0 zł nie liczy się przy wycenie automatycznej; jeśli już tego nie masz, wpisz dzień w polu "
             "„Sprzedane”")

HEADER = """\
# Assets and debts shown on the "Majątek" page. This file is private: data/ is git-ignored.
# Their values and balances over time are in data/manual/asset_values.csv, keyed by `id`; keep `id` stable.
#
# assets: id, name, kind (flat | house | garage | premises | plot | farmland | car | gold | pension | other),
#         currency, share (your part in percent), since, until (the day it was sold), note
# debts:  id, name, currency, share, asset_id (the asset it paid for, or null), note
#
# An item in PLN can be valued from public prices instead: method: auto, since (required) and, by kind:
#   flat:     county (4-digit TERYT code, in quotes), area (m2), place (optional: commune, district or cadastral area)
#   garage, house, plot: county
#   premises: county, area (m2)
#   farmland: county, area (m2, also here), soil (optional: good | medium | poor)
#   gold:     grams (of pure gold)
#   car:      make, model, year (of production), yearly_loss (percent a year by age, 12 when left out)
# A house, a plot and a car also need a known value in asset_values.csv.
#
# A flat can also have, added to its amounts in asset_values.csv (so leave them out there):
#   parking, storage: the value of its parking places and of its storage room, in its currency; they never change
#   parking_places:   with method: auto and instead of parking: how many places to value from sales in garage halls
#   storage_area:     the size of the storage room in m2, only shown next to its value
"""

AssetKind = Literal["flat", "house", "garage", "premises", "plot", "farmland", "car", "gold", "pension", "other"]
ASSET_KINDS: tuple[str, ...] = (
    "flat", "house", "garage", "premises", "plot", "farmland", "car", "gold", "pension", "other",
)
# The kinds that can be valued from public prices, with the fields each of them uses then.
AUTO_FIELDS: dict[str, tuple[str, ...]] = {
    "flat": ("county", "area", "place", "parking_places"), "garage": ("county",), "premises": ("county", "area"),
    "house": ("county",), "plot": ("county",), "farmland": ("county", "area", "soil"),
    "gold": ("grams",), "car": ("make", "model", "year", "yearly_loss"),
}
AUTO_KINDS: tuple[str, ...] = tuple(AUTO_FIELDS)
VALUATION_FIELDS = ("county", "place", "area", "soil", "grams", "make", "model", "year", "yearly_loss",
                    "parking_places")
EXTRA_FIELDS = ("parking", "storage")  # amounts typed in for what belongs to a flat (D-170), whatever its method
MAX_PARKING_PLACES = 10
MAX_STORAGE_AREA = 100  # m2
AREA_ALONE = "wpisz też wartość komórki albo wyczyść jej metraż: z samego metrażu aplikacja jej nie wyceni"
MAX_EXTRA = Decimal(10) ** 12
AUTO_AREA = {"flat": (10, 400), "premises": (5, 5000), "farmland": (100, 10_000_000)}  # m2
KNOWN_REQUIRED = ("house", "plot", "car")  # no public median: the value the owner knows is the only start
SOILS = ("good", "medium", "poor")
MAX_GRAMS = 1_000_000
FIRST_CAR_YEAR = 1900
DEFAULT_YEARLY_LOSS = Decimal(12)  # percent of a car's value lost each year by age


class AssetConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str  # unique among assets and debts together
    name: str
    kind: AssetKind
    currency: str = "PLN"
    share: Decimal = Decimal(100)  # the user's part, in percent: 0 < share <= 100
    since: date | None = None  # owned from this day; None: from its first amount
    until: date | None = None  # sold on this day: not held at the end of it (as a closed lot, D-019)
    note: str = ""
    method: Literal["manual", "auto"] = "manual"
    county: str | None = None  # TERYT, 4 digits; this and the two below serve `auto` only
    place: str | None = None  # a commune, district or cadastral area of the county; None: the whole county
    area: Decimal | None = None  # m2
    soil: Literal["good", "medium", "poor"] | None = None
    grams: Decimal | None = None  # pure gold
    make: str | None = None
    model: str | None = None
    year: int | None = None  # of production
    yearly_loss: Decimal | None = None  # percent; None: DEFAULT_YEARLY_LOSS
    parking_places: int | None = None  # of a flat, valued from sales
    parking: Decimal | None = None  # of a flat: the value of its places typed in, for any method
    storage: Decimal | None = None  # of a flat: the value of its storage room
    storage_area: Decimal | None = None  # m2, only shown: it is in no computation, so not in the database (D-172)

    @property
    def has_extras(self) -> bool:
        return any(value is not None for value in (self.parking, self.storage, self.parking_places))


class DebtConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    currency: str = "PLN"
    share: Decimal = Decimal(100)
    asset_id: str | None = None  # the asset it paid for, e.g. the flat of a mortgage
    note: str = ""


@dataclass
class ItemsResult:
    assets: list[AssetConfig] = field(default_factory=list)
    debts: list[DebtConfig] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # Polish, one per rejected entry (or one for a broken file)

    @property
    def ids(self) -> set[str]:
        return {item.id for item in (*self.assets, *self.debts)}


@dataclass(frozen=True)
class Amount:
    row: int  # 1-based data row in asset_values.csv, as in manual_csv
    item_id: str
    day: date
    amount: Decimal  # >= 0; a debt's balance is positive, 0 = repaid
    note: str


@dataclass
class AmountsResult:
    amounts: list[Amount] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    next_day: date | None = None  # the earliest day a row skipped as dated in the future will count (D-154)


class AssetsFileError(ValueError):
    """assets.yaml cannot be read, so it is not changed either (the user's entries would be lost)."""


def assets_file(config_dir: Path) -> Path:
    return config_dir / "assets.yaml"


def values_file(manual_dir: Path) -> Path:
    return manual_dir / "asset_values.csv"


# ------------------------------------------------------------------------------------------ items


def load_items(path: Path) -> ItemsResult:
    """The items of assets.yaml; a bad entry is reported and skipped, a broken file gives one error and no items."""
    result = ItemsResult()
    if not path.exists():
        return result
    try:
        data = yaml.load(path.read_text(encoding="utf-8-sig"), Loader=_UniqueKeyLoader)  # noqa: S506 (a SafeLoader)
        if data is None:
            return result
        if not isinstance(data, dict):
            raise ValueError("oczekiwane są listy `assets` i `debts`")
    except (yaml.YAMLError, ValueError, TypeError) as exc:  # UnicodeDecodeError and impossible dates are ValueErrors
        result.errors.append(f"{path.name}: nie można odczytać pliku: {exc}")
        return result
    if unknown := [str(key) for key in data if key not in ("assets", "debts")]:
        result.errors.append(f"{path.name}: nieznane klucze {unknown}; oczekiwane: assets, debts.")
    seen: set[str] = set()
    for section, model, found in (("assets", AssetConfig, result.assets), ("debts", DebtConfig, result.debts)):
        entries = data.get(section) or []
        if not isinstance(entries, list):
            result.errors.append(f"{path.name}: `{section}` nie jest listą.")
            continue
        for number, entry in enumerate(entries, start=1):
            where = f"{path.name}, {section}, pozycja {number}"
            try:
                if not isinstance(entry, dict):
                    raise ValueError("wpis nie ma pól")
                if entry.get("name"):
                    where += f" ({entry['name']})"
                # A field left empty by hand (`note:`) takes its default.
                defaulted = ("currency", "share", "note", "method")
                values = {k: v for k, v in entry.items() if v is not None or k not in defaulted}
                item = _build(model, values)
                if item.id in seen:
                    raise ValueError(f"id {item.id!r} jest już użyte")
            except ValueError as exc:
                result.errors.append(f"{where}: {exc}. Wpis pominięto.")
                continue
            seen.add(item.id)
            found.append(item)
    assets = {asset.id for asset in result.assets}
    for index, debt in enumerate(result.debts):
        if debt.asset_id is not None and debt.asset_id not in assets:
            # The debt stays (leaving it out would overstate the net worth), only without the link.
            result.errors.append(f"{path.name}, debts ({debt.name}): nie ma składnika majątku {debt.asset_id!r}; "
                                 "dług policzono bez powiązania.")
            result.debts[index] = debt.model_copy(update={"asset_id": None})
    return result


class _UniqueKeyLoader(yaml.SafeLoader):
    """A key written twice (e.g. a second `assets:` block) is an error: the plain loader keeps only the last, and the
    next save would drop the rest."""

    def construct_mapping(self, node, deep=False):
        keys = [key.value for key, _ in node.value if isinstance(key, yaml.ScalarNode)]
        if repeated := sorted({key for key in keys if keys.count(key) > 1 and key != "<<"}):
            raise yaml.constructor.ConstructorError(None, None, f"powtórzone klucze {repeated}", node.start_mark)
        return super().construct_mapping(node, deep)


def _build(model: type[AssetConfig] | type[DebtConfig], values: dict) -> AssetConfig | DebtConfig:
    """One valid item from its fields; ValueError (Polish) otherwise. Dates in the future are checked on writes only."""
    if model is AssetConfig and "kind" in values and values["kind"] not in ASSET_KINDS:
        raise ValueError(f"rodzaj {values['kind']!r} jest nieznany ({', '.join(ASSET_KINDS)})")
    # An unquoted county is a number to YAML. One below 1000 may have been read as octal ("0201"), so it stays wrong.
    if isinstance(values.get("county"), int) and values["county"] >= 1000:
        values = {**values, "county": str(values["county"])}
    for key in ("place", "soil", "make", "model"):
        if values.get(key) == "":
            values = {**values, key: None}
    for key in ("make", "model"):  # a model such as 206 is a number to YAML
        if isinstance(values.get(key), int):
            values = {**values, key: str(values[key])}
        elif isinstance(values.get(key), str):
            values = {**values, key: values[key].strip() or None}
    for key in (*EXTRA_FIELDS, "parking_places", "storage_area"):  # 0 says that there is none
        if isinstance(values.get(key), (int, float, Decimal)) and values[key] == 0:
            values = {**values, key: None}
    if isinstance(values.get("currency"), str):
        values = {**values, "currency": values["currency"].strip().upper()}
    if isinstance(values.get("name"), str):
        values = {**values, "name": values["name"].strip()}
    try:
        item = model.model_validate(values)
    except ValidationError as exc:
        fields = ", ".join(dict.fromkeys(str(error["loc"][0]) for error in exc.errors() if error["loc"]))
        raise ValueError(f"niepoprawna lub brakująca wartość pól: {fields}") from None
    if not item.id.strip():
        raise ValueError("id nie może być puste")
    if not item.name:
        raise ValueError("nazwa nie może być pusta")
    if item.currency not in CURRENCIES:
        raise ValueError(f"waluta {item.currency!r} nie jest obsługiwana ({', '.join(CURRENCIES)})")
    if not 0 < item.share <= 100:
        raise ValueError(f"udział {item.share}% musi być większy od 0 i nie większy niż 100")
    if isinstance(item, AssetConfig) and item.since and item.until and item.until < item.since:
        raise ValueError(f"data sprzedaży {item.until:%d.%m.%Y} jest przed datą nabycia {item.since:%d.%m.%Y}")
    if isinstance(item, AssetConfig):
        _check_extras(item)
        if item.method == "auto":
            _check_auto(item)
    return item


def _check_extras(asset: AssetConfig) -> None:
    if not asset.has_extras and asset.storage_area is None:
        return
    if asset.kind != "flat":
        raise ValueError("miejsce parkingowe i komórkę można dopisać tylko do mieszkania")
    if asset.storage_area is not None:
        if not 0 < asset.storage_area <= MAX_STORAGE_AREA:
            raise ValueError(f"metraż komórki musi być większy od zera i nie większy niż {MAX_STORAGE_AREA} m²")
        if asset.storage is None:
            raise ValueError(AREA_ALONE)
    if any(value is not None and not 0 < value < MAX_EXTRA for value in (asset.parking, asset.storage)):
        raise ValueError("wartość miejsca parkingowego i komórki musi być większa od zera i mniejsza niż bilion")
    if asset.parking_places is None:
        return
    if asset.method != "auto":
        raise ValueError("przy wartości wpisywanej samemu wpisz też wartość miejsca parkingowego, a nie liczbę miejsc")
    if asset.parking is not None:
        raise ValueError("podaj liczbę miejsc parkingowych albo ich wartość, nie obie naraz")
    if not 0 < asset.parking_places <= MAX_PARKING_PLACES:
        raise ValueError(f"liczba miejsc parkingowych musi być od 1 do {MAX_PARKING_PLACES}")


def _check_auto(asset: AssetConfig) -> None:
    """What an estimate from public prices needs, by kind."""
    if asset.kind not in AUTO_KINDS:
        raise ValueError("tego rodzaju nie da się wycenić automatycznie")
    if asset.currency != "PLN":
        raise ValueError("automatyczna wycena jest tylko w PLN")
    used = AUTO_FIELDS[asset.kind]
    if "county" in used:
        if asset.county is None:
            raise ValueError("wybierz miasto lub powiat")
        if asset.county not in counties():
            raise ValueError(f"nie ma powiatu o kodzie {asset.county!r}")
    if "area" in used:
        low, high = AUTO_AREA[asset.kind]
        if asset.area is None:
            raise ValueError("wpisz powierzchnię" if asset.kind == "farmland" else "wpisz metraż w m²")
        if not low <= asset.area <= high:
            if asset.kind == "farmland":
                raise ValueError(f"powierzchnia musi być od {low / 10_000:g} do {high // 10_000} ha")
            raise ValueError(f"metraż musi być od {low} do {high} m²")
    if "place" in used and asset.place and not (PLACE_CODE.fullmatch(asset.place)
                                                and asset.place.startswith(asset.county)):
        raise ValueError("dzielnica lub okolica nie należy do wybranego powiatu")
    if "grams" in used:
        if asset.grams is None:
            raise ValueError("wpisz wagę czystego złota w gramach")
        if not 0 < asset.grams <= MAX_GRAMS:
            raise ValueError("waga złota musi być większa od 0 (w gramach)")
    if "make" in used:
        if not (asset.make and asset.model):
            raise ValueError("wpisz markę i model auta")
        if asset.year is None or not FIRST_CAR_YEAR <= asset.year <= date.today().year + 1:
            raise ValueError("wpisz rok produkcji auta")
        if asset.yearly_loss is not None and not 0 <= asset.yearly_loss < 100:
            raise ValueError("roczna utrata wartości musi być od 0 do 99%")
    if asset.since is None:
        raise ValueError("automatyczna wycena potrzebuje daty „mam od”")


def _editable(path: Path) -> ItemsResult:
    """The items, for a change. A file with any problem is left alone: saving would drop what was not read."""
    result = load_items(path)
    if result.errors:
        problems = " ".join(result.errors)
        raise AssetsFileError(f"Plik {path.name} ma błędy, więc go nie zmieniono. Popraw go: {problems}")
    return result


def _plain(item: AssetConfig | DebtConfig) -> dict:
    """The fields as YAML writes them: dates stay dates (ISO), the share and the area plain numbers (100, 50, 33.33).
    The fields of automatic valuation only when set, so that other entries look as before."""
    values = item.model_dump()
    values["share"] = _number(item.share)
    if isinstance(item, AssetConfig):
        if item.method == "manual":
            del values["method"]
        for key in (*VALUATION_FIELDS, *EXTRA_FIELDS, "storage_area"):
            if values[key] is None:
                del values[key]
            elif isinstance(values[key], Decimal):
                values[key] = _number(values[key])
    return values


def _number(value: Decimal) -> int | float | str:
    """A number as YAML writes it; text when a float would change it."""
    if value == value.to_integral_value():
        return int(value)
    number = float(value)
    return number if Decimal(repr(number)) == value else str(value)


def _save(path: Path, items: ItemsResult) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump(
        {"assets": [_plain(a) for a in items.assets], "debts": [_plain(d) for d in items.debts]},
        sort_keys=False, allow_unicode=True,
    )
    path.write_text(HEADER + "\n" + body, encoding="utf-8")


def _check_change(items: ItemsResult, item: AssetConfig | DebtConfig, changed: set[str]) -> None:
    """The checks of a write, for the fields being set."""
    if "name" in changed and any(other.name.casefold() == item.name.casefold() and other.id != item.id
                                 for other in (*items.assets, *items.debts)):
        raise ValueError(f"pozycja o nazwie {item.name!r} już istnieje")
    for key, what in (("since", "nabycia"), ("until", "sprzedaży")):
        day = getattr(item, key, None)
        if key in changed and day is not None and day > date.today():
            raise ValueError(f"data {what} {day:%d.%m.%Y} jest w przyszłości")
    linked = item.asset_id if isinstance(item, DebtConfig) and "asset_id" in changed else None
    if linked is not None and linked not in {a.id for a in items.assets}:
        raise ValueError(f"nie ma składnika majątku {linked!r}")


def _new_id(name: str, ids: set[str], fallback: str) -> str:
    base = slug(name) or fallback
    item_id, number = base, 2
    while item_id in ids:
        item_id, number = f"{base}-{number}", number + 1
    return item_id


def add_asset(path: Path, name: str, kind: str, *, currency: str = "PLN", share: Decimal = Decimal(100),
              since: date | None = None, note: str = "", method: str = "manual", county: str | None = None,
              place: str | None = None, area: Decimal | None = None, soil: str | None = None,
              grams: Decimal | None = None, make: str | None = None, model: str | None = None,
              year: int | None = None, yearly_loss: Decimal | None = None, parking_places: int | None = None,
              parking: Decimal | None = None, storage: Decimal | None = None,
              storage_area: Decimal | None = None) -> AssetConfig:
    """Append an asset; its id is the slug of the name, made unique with a number. ValueError (Polish) when invalid:
    an empty name or one already taken (case-insensitive, assets and debts together), an unknown kind or currency, a
    share outside (0, 100], a future `since`, or what `method="auto"` still needs. AssetsFileError when the existing
    file has errors."""
    items = _editable(path)
    asset = _build(AssetConfig, {"id": _new_id(name, items.ids, "majatek"), "name": name, "kind": kind,
                                 "currency": currency, "share": share, "since": since, "note": note.strip(),
                                 "method": method, "county": county, "place": place, "area": area, "soil": soil,
                                 "grams": grams, "make": make, "model": model, "year": year,
                                 "yearly_loss": yearly_loss, "parking_places": parking_places, "parking": parking,
                                 "storage": storage, "storage_area": storage_area})
    _check_change(items, asset, {"name", "since"})
    items.assets.append(asset)
    _save(path, items)
    return asset


def add_debt(path: Path, name: str, *, currency: str = "PLN", share: Decimal = Decimal(100),
             asset_id: str | None = None, note: str = "") -> DebtConfig:
    """Append a debt, with the same checks; `asset_id` must be a known asset."""
    items = _editable(path)
    debt = _build(DebtConfig, {"id": _new_id(name, items.ids, "dlug"), "name": name, "currency": currency,
                               "share": share, "asset_id": asset_id, "note": note.strip()})
    _check_change(items, debt, {"name", "asset_id"})
    items.debts.append(debt)
    _save(path, items)
    return debt


def _find(items: ItemsResult, item_id: str) -> tuple[list, int]:
    for found in (items.assets, items.debts):
        for index, item in enumerate(found):
            if item.id == item_id:
                return found, index
    raise ValueError(f"nie ma pozycji {item_id!r}")


def update_item(path: Path, item_id: str, **changes: object) -> AssetConfig | DebtConfig:
    """Change fields of one item (never its id), with the same checks as when adding; `until` must not be before
    `since` nor in the future. ValueError when the item is unknown or a change is invalid; the file is then as it
    was."""
    items = _editable(path)
    found, index = _find(items, item_id)
    old = found[index]
    if unknown := sorted(set(changes) - (set(type(old).model_fields) - {"id"})):
        raise ValueError(f"tych pól nie można zmienić: {', '.join(unknown)}")
    item = _build(type(old), {**old.model_dump(), **changes})
    _check_change(items, item, {key for key in changes if getattr(item, key) != getattr(old, key)})
    found[index] = item
    _save(path, items)
    return item


def remove_item(path: Path, values_path: Path, item_id: str) -> int:
    """Delete an item and all its amounts; debts linked to it lose the link. Returns how many amounts went."""
    items = _editable(path)
    found, index = _find(items, item_id)
    removed = _remove_amounts(values_path, item_id)
    del found[index]
    items.debts = [d.model_copy(update={"asset_id": None}) if d.asset_id == item_id else d for d in items.debts]
    _save(path, items)
    return removed


def _remove_amounts(path: Path, item_id: str) -> int:
    """Drop the rows of one item and nothing else: rows with mistakes of other items stay as they are."""
    if not path.exists():
        return 0
    text = path.read_text(encoding="utf-8-sig")
    delimiter = dialect(text)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if not rows or "item_id" not in rows[0]:
        return 0
    column = rows[0].index("item_id")
    kept = [r for i, r in enumerate(rows) if i == 0 or len(r) <= column or r[column].strip() != item_id]
    if removed := len(rows) - len(kept):
        buffer = io.StringIO()
        csv.writer(buffer, delimiter=delimiter, lineterminator="\n").writerows(kept)
        path.write_text(buffer.getvalue(), encoding="utf-8")
    return removed


# ---------------------------------------------------------------------------------------- amounts


def check_amount(item_id: str, day: date, amount: Decimal, ids: set[str], today: date | None = None) -> str | None:
    """Why an amount is invalid, or None: a known item, not in the future, not negative."""
    if item_id not in ids:
        return f"pozycja {item_id} jest nieznana; dodaj ją na stronie Majątek albo w data/config/assets.yaml"
    if today is not None and day > today:
        return f"data {day:%d.%m.%Y} jest w przyszłości"
    if amount < 0:
        return "kwota nie może być ujemna (saldo długu wpisz jako liczbę dodatnią)"
    return None


def _parse_amount(text: str) -> Decimal:
    try:
        return parse_balance(text)
    except ValueError:
        raise ValueError(f"kwota {text!r} nie jest liczbą") from None


def parse_amounts(text: str, name: str, ids: set[str], today: date | None = None) -> AmountsResult:
    """Parse the text of an amounts CSV. A second row for the same item and day is an error (the later is skipped)."""
    result = AmountsResult()
    reader = csv.DictReader(io.StringIO(text), delimiter=dialect(text))
    if missing := [c for c in AMOUNT_COLUMNS[:3] if c not in (reader.fieldnames or [])]:
        result.errors.append(f"{name}: brak kolumn {missing}; oczekiwane: {','.join(AMOUNT_COLUMNS)}")
        return result
    seen: dict[tuple[str, date], int] = {}
    for number, raw in enumerate(reader, start=1):
        row = {k: (v or "").strip() for k, v in raw.items() if k}
        if not any(row.values()):
            continue
        try:
            item_id = row["item_id"]
            if not item_id:
                raise ValueError("brak item_id")
            day = parse_date(row["date"], "data")
            if today is not None and day > today:
                result.next_day = min(result.next_day or day, day)
            amount = _parse_amount(row["amount"])
            if problem := check_amount(item_id, day, amount, ids, today):
                raise ValueError(problem)
            if (item_id, day) in seen:
                raise ValueError(f"kwota pozycji {item_id} na dzień {day:%d.%m.%Y} jest już w wierszu "
                                 f"{seen[(item_id, day)]}")
        except ValueError as exc:
            result.errors.append(f"{name}, wiersz {number}: {exc}. Wiersz pominięto.")
            continue
        seen[(item_id, day)] = number
        result.amounts.append(Amount(number, item_id, day, amount, row.get("note", "")))
    return result


def read_amounts(path: Path, ids: set[str], today: date | None = None) -> AmountsResult:
    if not path.exists():
        return AmountsResult()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return AmountsResult(errors=[NOT_UTF8.format(name=path.name)])
    return parse_amounts(text, path.name, ids, today)


def values_problem(path: Path) -> str | None:
    """Why nothing can be added to asset_values.csv, or None. Asked before an item is saved, so that it is never left
    without the amount entered with it."""
    return file_problem(path, AMOUNT_COLUMNS)


def ignored_zero(asset: AssetConfig | DebtConfig | None, amount: Decimal) -> bool:
    """0 for a thing still owned and valued automatically: it is no price to start from, so it does not count
    (D-151)."""
    return isinstance(asset, AssetConfig) and asset.method == "auto" and asset.until is None and amount == 0


def late_problem(asset: AssetConfig | DebtConfig | None, day: date) -> str | None:
    """Why an amount dated after the day a thing was sold does not count, or None (D-165)."""
    if not isinstance(asset, AssetConfig) or asset.until is None or day <= asset.until:
        return None
    return f"kwota po dniu sprzedaży ({asset.until:%d.%m.%Y}) nie liczy się; cenę sprzedaży wpisz z datą sprzedaży"


def append_amount(path: Path, item_id: str, day: date, amount: Decimal, note: str = "") -> None:
    append_row(path, AMOUNT_COLUMNS, [item_id, day.isoformat(), f"{amount:f}", note])


def check_table(rows: list[tuple[str | None, date | None, object, str]], ids: set[str], today: date | None = None
                ) -> tuple[list[tuple[str, date, Decimal, str]], list[str]]:
    """Validate a whole edited table (item id, day, amount, note), as `cash.check_table`. Nothing is written."""
    clean, errors, seen = [], [], {}
    for number, (item_id, day, amount, note) in enumerate(rows, start=1):
        try:
            if not item_id:
                raise ValueError("wybierz pozycję")
            if day is None:
                raise ValueError("wpisz datę")
            if amount is None or (isinstance(amount, float) and math.isnan(amount)):
                raise ValueError("wpisz kwotę")
            value = _parse_amount(str(amount))
            if problem := check_amount(item_id, day, value, ids, today):
                raise ValueError(problem)
            if (item_id, day) in seen:
                raise ValueError(f"ta sama pozycja i dzień co w wierszu {seen[(item_id, day)]}")
        except ValueError as exc:
            errors.append(f"Wiersz {number}: {exc}.")
            continue
        seen[(item_id, day)] = number
        clean.append((item_id, day, value, (note or "").strip()))
    return clean, errors


def write_amounts(path: Path, rows: list[tuple[str, date, Decimal, str]]) -> None:
    """Replace asset_values.csv with these rows, oldest first, keeping the file's separator."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=dialect(text) if text.strip() else ",", lineterminator="\n")
    writer.writerow(AMOUNT_COLUMNS)
    for item_id, day, amount, note in sorted(rows, key=lambda r: (r[1], r[0])):
        writer.writerow([item_id, day.isoformat(), f"{amount:f}", note])
    path.write_text(buffer.getvalue(), encoding="utf-8")


def merge_upload(path: Path, text: str, name: str, ids: set[str], today: date | None = None
                 ) -> tuple[AmountsResult, list[Amount]]:
    """Validate an uploaded CSV against the saved file, as `cash.merge_upload`: (parse result, rows to append)."""
    result = parse_amounts(text, name, ids, today)
    existing = {(a.item_id, a.day) for a in read_amounts(path, ids).amounts}
    fresh = []
    for amount in result.amounts:
        if (amount.item_id, amount.day) in existing:
            result.errors.append(f"{name}, wiersz {amount.row}: kwota pozycji {amount.item_id} na dzień "
                                 f"{amount.day:%d.%m.%Y} już jest w pliku. Wiersz pominięto.")
        else:
            fresh.append(amount)
    return result, fresh
