"""Build resources/places.csv: the counties and communes of Poland, for the automatic values of "Majątek" (D-145).

    python scripts/build_places.py <folder>

Source: GUS Local Data Bank, the list of territorial units; public data, no key. Only `market/` may use the network
(R-015), so the pages are saved by hand first: levels 2 (1 page), 5 (4 pages) and 6 (42 pages), numbered from 0:

    curl -o units_5_0.json "https://bdl.stat.gov.pl/api/v1/units?level=5&format=json&page-size=100&lang=pl&page=0"

One row per place: `code,name,region,gus_unit`.
- county: the 4-digit TERYT code, its voivodeship and its id in GUS;
- commune or city district: the code the cadastre uses (`126104_9`: 6 digits, `_`, kind), region and gus_unit empty.
Left out: units abolished before today, the kind a commune had before, the whole of a town-and-country commune (its town
and its countryside are listed apart), and the commune of a city that is a county itself (the same area as the county).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "finance_analytics" / "resources" / "places.csv"
VOIVODESHIP, COUNTY, COMMUNE = "2", "5", "6"  # levels in GUS
# The cadastre splits these two cities into the old delegations, which GUS does not list. Checked against the names of
# their cadastral areas (uldk.gugik.gov.pl, 2026-12-23): K-, Nh-, P-, S- in Kraków and B-, G-, P-, S-, W- in Łódź.
DELEGATIONS = {
    "126102_9": "Krowodrza", "126103_9": "Nowa Huta", "126104_9": "Podgórze", "126105_9": "Śródmieście",
    "106102_9": "Bałuty", "106103_9": "Górna", "106104_9": "Polesie", "106105_9": "Śródmieście", "106106_9": "Widzew",
}


def read(folder: Path, level: str) -> list[dict]:
    """The units of one level, from the pages saved with curl."""
    pages = sorted(folder.glob(f"units_{level}_*.json"), key=lambda p: int(p.stem.rpartition("_")[2]))
    data = [json.loads(page.read_text(encoding="utf-8")) for page in pages]
    units = [unit for page in data for unit in page["results"]]
    if not data or len(units) != data[0]["totalRecords"]:
        raise SystemExit(f"{folder}: pages of level {level} are missing ({len(units)} units)")
    return units


def split(unit_id: str) -> tuple[str, str, str]:
    """(county, commune, kind) of a GUS id: region 2, voivodeship 2, subregions 3, county 2, commune 2, kind 1."""
    return unit_id[2:4] + unit_id[7:9], unit_id[9:11], unit_id[11]


def current(name: str) -> str | None:
    """The name without its years ("Wałbrzych od 2013"); None for a unit that no longer exists ("… do 2002")."""
    if re.search(r"\bdo \d{4}$", name) or "NIE USTALONO" in name.upper():
        return None
    return re.sub(r"\s+od \d{4}$", "", name).strip()


def rows(units: dict[str, list[dict]]) -> list[tuple[str, str, str, str]]:
    regions = {u["id"][2:4]: u["name"].lower() for u in units[VOIVODESHIP]}
    out, cities = [], set()
    for unit in units[COUNTY]:
        name = current(unit["name"])
        if name is None:
            continue
        code = split(unit["id"])[0]
        city = re.match(r"Powiat m\.\s*(?:st\.\s*)?(.+)", name)
        if city:
            cities.add(code)
        out.append((code, city[1] if city else "powiat " + name.removeprefix("Powiat "), regions[code[:2]], unit["id"]))
    # A commune that got a town keeps its number and changes its kind; GUS lists the old kind too.
    mixed = {unit["id"][:-1] for unit in units[COMMUNE] if unit["id"][-1] == "3"}
    communes = []
    for unit in units[COMMUNE]:
        name, (county, commune, kind) = current(unit["name"]), split(unit["id"])
        if (name is None or kind == "3" or (kind in "12" and unit["id"][:-1] in mixed)
                or (county in cities and kind == "1")):
            continue
        name = re.sub(r"\s+-\s+(dzielnica|miasto|obszar wiejski)$", "", name)
        communes.append((county, f"{county}{commune}_{kind}", name, kind))
    communes += [(code[:4], code, name, "9") for code, name in DELEGATIONS.items()]
    twice = Counter((county, name) for county, _, name, _ in communes)
    suffix = {"1": " (miasto)", "2": " (gmina wiejska)", "4": " (miasto)", "5": " (obszar wiejski)"}
    known = cities | {county for county, *_ in communes}  # GUS still lists the "powiat warszawski" of before 2002
    out = [row for row in out if row[0] in known]
    # Two towns have an old and a new number; the later row, with the higher one, stays.
    named = {(county, name + (suffix.get(kind, "") if twice[county, name] > 1 else "")): code
             for county, code, name, kind in sorted(communes)}
    out += [(code, name, "", "") for (_, name), code in named.items()]
    return sorted(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    units = {level: read(folder, level) for level in (VOIVODESHIP, COUNTY, COMMUNE)}
    places = rows(units)
    with OUT.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["code", "name", "region", "gus_unit"])
        writer.writerows(places)
    print(f"{OUT}: {sum(len(p[0]) == 4 for p in places)} counties, {sum(len(p[0]) > 4 for p in places)} communes")


if __name__ == "__main__":
    main()
