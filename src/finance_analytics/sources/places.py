"""Counties and communes of Poland, shipped with the app: `resources/places.csv`, built by `scripts/build_places.py`.

Codes as the cadastre writes them: a county is 4 digits (`1261`), a commune or a city district is `126104_9`, a
cadastral area is `126104_9.0030` (their names are not shipped: `market/property.py` asks for them, D-145).
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from functools import cache
from importlib import resources

COUNTY_CODE = re.compile(r"\d{4}")
PLACE_CODE = re.compile(r"\d{6}_\d(\.\d{4})?")


@dataclass(frozen=True)
class County:
    code: str
    name: str  # a city ("Kraków") or "powiat krakowski"
    region: str  # the voivodeship, "małopolskie"
    gus_unit: str  # its id in the GUS Local Data Bank

    @property
    def label(self) -> str:
        return f"{self.name} ({self.region})"

    @property
    def long_label(self) -> str:
        """With the towns of the county, so that a list can be searched for "Zakopane" too."""
        towns = [name.removesuffix(" (miasto)") for code, name in communes(self.code).items() if code[-1] in "14"]
        return f"{self.label}: {', '.join(towns)}" if towns else self.label


@cache
def _rows() -> list[dict[str, str]]:
    text = resources.files("finance_analytics").joinpath("resources/places.csv").read_text(encoding="utf-8")
    return list(csv.DictReader(text.splitlines()))


@cache
def counties() -> dict[str, County]:
    """Every county by its code: the cities first, both by name."""
    found = [County(r["code"], r["name"], r["region"], r["gus_unit"]) for r in _rows() if len(r["code"]) == 4]
    return {c.code: c for c in sorted(found, key=lambda c: (c.name.startswith("powiat "), sort_key(c.name), c.region))}


@cache
def communes(county: str) -> dict[str, str]:
    """Code -> name of the communes or city districts of a county, by name; empty for most cities that are counties."""
    found = {r["code"]: r["name"] for r in _rows() if len(r["code"]) > 4 and r["code"].startswith(county)}
    return dict(sorted(found.items(), key=lambda item: sort_key(item[1])))


def commune_of(place: str) -> str:
    """The commune or district a cadastral area is in (`126104_9.0030` -> `126104_9`)."""
    return place.partition(".")[0]


def place_label(place: str, names: dict[str, str]) -> str:
    """How to show a place: "Podgórze", or with the name of its cadastral area from `names` (code -> name)."""
    commune = commune_of(place)
    parts = [communes(place[:4]).get(commune), names.get(place) if place != commune else None]
    return ", ".join(part for part in parts if part) or place


_ALPHABET = {letter: i for i, letter in enumerate("aąbcćdeęfghijklłmnńoópqrsśtuvwxyzźż", start=1)}


def sort_key(name: str) -> list[int]:
    """Orders names the Polish way ("Łęg" after "Lubin"), without the system's locale."""
    return [_ALPHABET.get(letter, 0) for letter in name.lower()]
