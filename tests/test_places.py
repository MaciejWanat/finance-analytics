"""The shipped list of counties and communes (D-145)."""

from __future__ import annotations

import re

from finance_analytics.sources.places import COUNTY_CODE, PLACE_CODE, communes, counties, place_label


def test_every_county_of_poland_once():
    found = counties()
    assert len(found) == 380  # 66 cities and 314 other counties
    assert sum(not c.name.startswith("powiat ") for c in found.values()) == 66
    assert len({c.label for c in found.values()}) == len({c.gus_unit for c in found.values()}) == 380
    assert all(COUNTY_CODE.fullmatch(code) and re.fullmatch(r"\d{12}", c.gus_unit) for code, c in found.items())
    names = [c.name for c in found.values()]
    assert names[0] == "Biała Podlaska" and names[66].startswith("powiat ")  # the cities first
    assert not any(re.search(r"\d", c.label) for c in found.values())  # no abolished unit, "… do 2002"


def test_communes_and_districts():
    assert len(communes("1465")) == 18 and communes("1465")["146505_8"] == "Mokotów"
    assert list(communes("1261").values()) == ["Krowodrza", "Nowa Huta", "Podgórze", "Śródmieście"]
    assert communes("0264") == {}  # one commune, the same area as the county
    assert communes("1201")["120101_1"] == "Bochnia (miasto)"  # a town and a commune of one name
    assert communes("1201")["120102_2"] == "Bochnia (gmina wiejska)"
    for county in counties():
        places = communes(county)
        assert len(set(places.values())) == len(places), county
        assert all(PLACE_CODE.fullmatch(code) for code in places)


def test_labels():
    assert counties()["1217"].long_label == "powiat tatrzański (małopolskie): Zakopane"
    assert counties()["1465"].long_label == "Warszawa (mazowieckie)"
    names = {"126104_9.0030": "P-30", "026401_1.0022": "Południe"}
    assert place_label("126104_9", names) == "Podgórze"
    assert place_label("126104_9.0030", names) == "Podgórze, P-30"
    assert place_label("026401_1.0022", names) == "Południe"
    assert place_label("026401_1.9999", names) == "026401_1.9999"
