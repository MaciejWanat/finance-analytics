"""What property, land, gold and cars are worth by public prices, and how wrong that usually is (R-022, D-145 to D-149).

Three questions, answered apart. `KINDS` says how each kind answers them:
- **index**: how prices moved. Flats of the county (`county_index`), also for garages, premises, houses and plots, which
  sell too rarely for one of their own; arable land of the voivodeship (`farmland_index`); used cars, and the value a
  car loses with age (`car_index`);
- **level**: what one like this costs now (`median_level`): the median of similar sales in the county. Houses, plots and
  cars have none: the register says too little about them;
- **error**: how far such an estimate was from the price of ones really sold (`_median_misses`, `resale_misses`).

The value on a day is an *anchor* moved by the index. The anchors are the values the owner knows (what they paid, a
valuation); the newest one on or before the day counts, and before the first one the first one is moved back. Without
any, the level is the only anchor. Gold needs none of this: grams times the price of the day (`appraise_gold`).
Everything above the loader is a pure function of its inputs.

The parking places of a flat are appraised next to it (`Appraisal.parking`, D-170), as a kind of their own: the median
of places in garage halls. Its storage room is not: the register has too few of them, at prices too far apart.

Months are whole numbers since 1970, days too: the maths is done on numpy arrays.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cache, cached_property
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pandas as pd

from finance_analytics.portfolio.net_worth import WealthInputs
from finance_analytics.portfolio.scenarios import GOLD_TICKER
from finance_analytics.sources.places import commune_of

RULES = 3  # bump when the results change, so UI caches are not reused

HECTARE = 10_000.0  # m2
MIN_SIMILAR = 15  # sales behind a median
GUS_BRACKETS = ("0-40", "40-60", "60-80", "80+")  # m2, the upper edge belongs to the lower bracket
GUS_EDGES = (40, 60, 80)
GUS_MONTHS = 12  # its last four quarters
YEARLY_LOSS = 0.12  # of the value of a car, by age alone; the owner can change it (D-146)

# Months in the window of the index -> the sales it needs; the shortest one that has them. A shorter window needs more,
# because more of it is new each month: this keeps the noise from month to month at 2 % or less in simulated counties
# (60 sales in 3 months gave 3.5 %).
WINDOWS = {3: 200, 6: 200, 12: 60}
MIN_WINDOW = 30  # a window with fewer sales, or with less than the fraction below of the usual number, is a gap
MIN_OF_USUAL = 0.3
KNOWN_REACH = 12  # months before the first price from which a known value can still be moved

MAX_CHECKED = 400  # sales behind the error of a median: more would not change it
MIN_CHECKED = 10
MIN_RESALES = 30
RESALE_YEARS = (0.5, 2.0, 4.0, np.inf)  # classes of the time between two sales of one flat
SAME_AREA = 0.02  # an id shared by a whole building would pair different flats
CONFIDENCE = (("high", 0.10), ("medium", 0.25))  # up to this error

SALES_COLUMNS = ["date", "price", "area", "place", "object"]
COUNTRY_SERIES, CARS_SERIES = "eurostat:dwellings", "eurostat:used_cars"

NO_CHANGES = "Za mało danych, żeby policzyć, jak zmieniały się ceny, więc wartość stoi w miejscu."
NO_AREA = "Brak powierzchni, więc nie ma z czym porównać."
NO_GRAMS = "Brak wagi złota w gramach."
NOT_AUTOMATIC = "Tego składnika nie da się wycenić automatycznie."
ASK = "Wpisz wartość, którą znasz (np. cenę zakupu) i jej datę."


@dataclass(frozen=True)
class Kind:
    """How one kind is valued, and how to say in Polish that it cannot be."""

    no_level: str  # why there is no median to start from; `ASK` follows
    no_prices: str = "Nie ma pobranych cen dla tego powiatu."
    median: bool = True  # False: starts only from a value the owner knows
    per: float | None = 1.0  # the area a price is given for, in m2; None: one price for the whole
    similar: float | None = None  # compared with areas within this fraction of its own; None: with every size
    smallest: float = 0.0  # m2, smaller ones are not compared
    months: int = 12  # of sales behind a median
    trusted: float = np.inf  # a median with a larger typical error is not used
    too_wrong: str = ""  # what to say then
    ask: str = ASK  # what the owner can do without a median

    def units(self, area):
        """How many times its price per unit something of this area (m2) costs."""
        return area / self.per if self.per else 1.0


KINDS = {
    "flat": Kind("Za mało sprzedaży podobnych mieszkań w tym powiecie, żeby policzyć medianę.", similar=0.25),
    "garage": Kind("Za mało sprzedanych garaży w tym powiecie, żeby policzyć medianę.", per=None),
    "parking": Kind("Za mało sprzedanych miejsc w halach garażowych w tym powiecie, żeby policzyć medianę.", per=None,
                    ask="Wpisz wartość miejsca parkingowego, jeśli ją znasz."),
    "premises": Kind("Za mało sprzedaży podobnych lokali w tym powiecie, żeby policzyć medianę.", similar=0.5),
    "house": Kind("Rejestr cen rzadko podaje metraż domów, więc nie ma z czym porównać tego domu.", median=False),
    "plot": Kind("Ceny działek różnią się za bardzo, żeby policzyć wartość tej jednej z innych sprzedaży.",
                 median=False),
    "farmland": Kind(
        "Za mało sprzedanej ziemi rolnej w tym powiecie, żeby policzyć medianę.",
        no_prices="Nie ma pobranych cen ziemi rolnej.", per=HECTARE, smallest=HECTARE, months=36, trusted=0.35,
        too_wrong="Ceny ziemi rolnej w tym powiecie różnią się za bardzo, żeby zaufać ich medianie."),
    "car": Kind("Nie ma publicznego rejestru cen, za jakie sprzedano podobne auta.",
                no_prices="Nie ma pobranych cen używanych samochodów.", median=False),
    "gold": Kind("", no_prices="Nie ma pobranych cen złota."),
}


# ------------------------------------------------------------------------------------------- types


@dataclass(frozen=True)
class CountyData:
    """What is stored about one kind of property in one county."""

    sales: pd.DataFrame  # SALES_COLUMNS: date (datetime64), price (PLN), area (m2 or NaN), place, object (0: no id)
    medians: pd.DataFrame  # GUS: bracket, date (last day of the quarter), value (PLN per m2)
    country: pd.Series  # Eurostat, existing dwellings in Poland, by the last day of the quarter
    fetched: bool = False  # the register was asked, so that no `sales` means that nothing was sold


NOTHING = CountyData(
    pd.DataFrame(columns=SALES_COLUMNS).astype({"date": "datetime64[ns]", "price": float, "area": float,
                                                "object": np.int64}),
    pd.DataFrame(columns=["bracket", "date", "value"]).astype({"date": "datetime64[ns]", "value": float}),
    pd.Series([], pd.DatetimeIndex([]), dtype=float))


@dataclass(frozen=True)
class Appraisal:
    item_id: str
    steps: pd.DataFrame  # date, amount: the whole item in PLN from that day on, oldest first, none after today;
    #                      empty when it cannot be valued
    basis: str  # 'known' (the owner's value moved by the prices) | 'median' (similar sales) | 'market' (gold)
    source: str  # where the median comes from, or for a known value its newest move:
    #              'rcn' | 'gus' | 'eurostat' | 'nbp' (gold) | ''
    prices_to: pd.Timestamp | None  # the last day of the last month of that source; for gold the day of its last price
    compared: int  # similar sales behind a median; 0 for a known value and for the published medians of GUS
    unit_price: float | None  # PLN of the median today, None for a known value: per m2; of farmland per hectare; of a
    #                           garage or a parking place the whole one; of gold the price of a gram
    place: str | None  # the place the median is really from; None: the whole county
    error: float | None  # half of the checked sales were further than this fraction from their estimate
    error_wide: float | None  # one in five was further than this
    checked: int  # sales (or pairs of sales) behind the error
    confidence: str  # 'high' | 'medium' | 'low'
    problem: str | None  # Polish: why there is no value, or what is missing in it
    known: float | None = None  # the owner's value behind the newest amount, and its day; None for a median
    known_on: pd.Timestamp | None = None
    parking: Appraisal | None = None  # of all the parking places of a flat; not in any figure above

    @property
    def amount(self) -> float | None:
        """The newest amount: now, or the last one of a sold item."""
        return None if self.steps.empty else float(self.steps["amount"].iloc[-1])

    @property
    def low(self) -> float | None:
        return None if self.amount is None or self.error is None else self.amount * max(1 - self.error, 0.0)

    @property
    def high(self) -> float | None:
        return None if self.amount is None or self.error is None else self.amount * (1 + self.error)


def whole_range(estimate: Appraisal, typed: float = 0.0) -> tuple[float, float] | None:
    """The usual range of a flat with what belongs to it. The estimates of the flat and of its parking places can miss
    the same way, so their ranges add up; a part without a measured error and the amounts `typed` in count as they are.
    None when the error of the flat itself is not known."""
    if estimate.low is None or estimate.high is None:
        return None
    parking = estimate.parking
    more = parking.amount if parking is not None and parking.amount is not None else 0.0
    low, high = (more, more) if parking is None or parking.low is None else (parking.low, parking.high)
    return estimate.low + low + typed, estimate.high + high + typed


@dataclass(frozen=True)
class PriceIndex:
    """Prices by month; before the first month and after the last one they stand still."""

    first: int  # month
    values: np.ndarray  # one per month
    sources: np.ndarray  # where each month comes from; '': no prices, only the age of a car

    @property
    def last(self) -> int:
        return self.first + len(self.values) - 1

    @property
    def priced(self) -> tuple[int, int]:
        """The first and the last month with prices."""
        months = self.first + np.flatnonzero(self.sources != "")
        return int(months[0]), int(months[-1])

    def at(self, months) -> np.ndarray:
        return self.values[np.clip(np.asarray(months) - self.first, 0, len(self.values) - 1)]

    def extended(self, other: PriceIndex) -> PriceIndex:
        """With the months only `other` has, before and after these, scaled to meet at the first and the last month
        here. An index with no month in common on that side adds nothing: nobody knows what happened in between."""
        before = after = 0
        if other.first < self.first <= other.last:
            before = self.first - other.first
        if other.first <= self.last < other.last:
            after = other.last - self.last
        head, tail = other.values[:before], other.values[len(other.values) - after:]
        return PriceIndex(self.first - before, np.concatenate([
            head * (self.values[0] / other.at(self.first)), self.values, tail * (self.values[-1] / other.at(self.last)),
        ]), np.concatenate([other.sources[:before], self.sources, other.sources[len(other.values) - after:]]))


STILL = PriceIndex(0, np.ones(1), np.array([""]))  # no prices at all: nothing moves


@dataclass(frozen=True)
class Market:
    """The prices of one kind in one county, prepared once for all its items."""

    sales: pd.DataFrame  # up to the last complete month, oldest first, with `month` and `unit` (PLN per m2, or per
    #                      `Kind.per`; NaN: not to be compared)
    last: int  # the last complete month
    medians: pd.DataFrame  # with `month`
    index: PriceIndex
    kind: str
    fetched: bool  # as `CountyData.fetched`

    @property
    def rules(self) -> Kind:
        return KINDS[self.kind]

    @cached_property
    def recent(self) -> pd.DataFrame:
        """The sales of the last months behind a median, with `now`: the unit price at the prices of today, and `size`:
        what makes them similar, the same for all where every size is compared."""
        sales = self.sales[(self.sales["month"] > self.last - self.rules.months) & self.sales["unit"].notna()]
        return sales.assign(now=sales["unit"] * self.index.at(self.index.last) / self.index.at(sales["month"]),
                            size=sales["area"] if self.rules.similar else 1.0)

    @cached_property
    def resales(self) -> pd.DataFrame:
        return resale_misses(self.sales, self.index)


@dataclass(frozen=True)
class Level:
    """The price of one like this, at the prices of the last month of the index."""

    unit: float  # as `Market.sales.unit`
    source: str
    month: int  # the last one of that source
    compared: int = 0
    place: str | None = None
    misses: np.ndarray = field(default_factory=lambda: np.array([]))  # of the checked sales


class _Anchor(NamedTuple):
    day: int
    month: int
    value: float


# ------------------------------------------------------------------------------------------- dates


def _months(dates) -> np.ndarray:
    return pd.DatetimeIndex(dates).to_numpy().astype("datetime64[M]").astype(np.int64)


def _day(day) -> int:
    return int(pd.Timestamp(day).to_datetime64().astype("datetime64[D]").astype(np.int64))


def _month_of(day: int) -> int:
    return int(np.datetime64(day, "D").astype("datetime64[M]").astype(np.int64))


def _first_days(months) -> np.ndarray:
    return np.asarray(months).astype("datetime64[M]").astype("datetime64[D]").astype(np.int64)


def _timestamps(days) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(np.asarray(days, dtype=np.int64).astype("datetime64[D]").astype("datetime64[ns]"))


def _month_end(month: int) -> pd.Timestamp:
    return _timestamps(_first_days([month + 1]) - 1)[0]


# ------------------------------------------------------------------------------------------- index


def last_complete_month(months: np.ndarray, current: int) -> int | None:
    """The newest month before `current` with at least half of the usual number of sales: deeds reach the register up
    to three months late. Usual: the median of the 12 months before it, without the ones missing in the register."""
    months = months[months < current]
    if not len(months):
        return None
    first = int(months.min())
    counts = np.bincount(months - first)
    for at in range(len(counts) - 1, 0, -1):
        before = counts[max(at - 12, 0):at]
        if counts[at] and counts[at] >= np.median(before[before > 0] if before.any() else [0]) / 2:
            return first + at
    return first


def county_index(sales: pd.DataFrame, last: int, medians: pd.DataFrame, country: pd.Series) -> PriceIndex:
    """How prices of flats moved in the county. The register first; GUS and then Eurostat add the months it lacks.

    All three are looked at through a window of the same length: the quarterly medians of a county with few sales jump
    as much as its monthly ones would, and an average over a year lags behind one over a quarter."""
    register, window = _register_index(sales, last)
    whole = medians[medians["bracket"] == "all"]
    index = register
    for other in (_published_index(whole["date"], whole["value"], window, "gus"),
                  _published_index(country.index, country, window, "eurostat")):
        if other is not None:
            index = other if index is None else index.extended(other)
    return STILL if index is None else index


def _register_index(sales: pd.DataFrame, last: int) -> tuple[PriceIndex | None, int]:
    """The median per m2 of a rolling window that ends with each month, and the length of the window. Only the last
    unbroken run of months: the register lacks whole years of some counties."""
    sales = sales[sales["unit"].notna()]
    longest = max(WINDOWS)
    if sales.empty:
        return None, longest
    month, unit = sales["month"].to_numpy(), sales["unit"].to_numpy()
    first = int(month[0])
    offsets = np.searchsorted(month, np.arange(first, last + 2))  # where each month starts; one more for the end
    for window, enough in WINDOWS.items():
        counts = offsets[window:] - offsets[:-window]
        recent = counts[-24:][counts[-24:] > 0]
        usual = np.median(recent) if len(recent) else 0
        if usual >= enough:
            break
    else:
        return None, longest
    gaps = counts < max(MIN_WINDOW, MIN_OF_USUAL * usual)
    stop = np.flatnonzero(~gaps)[-1] + 1
    start = np.append(-1, np.flatnonzero(gaps[:stop]))[-1] + 1
    values = np.array([np.median(unit[offsets[i]:offsets[i + window]]) for i in range(start, stop)])
    return PriceIndex(int(first + window - 1 + start), values, np.full(len(values), "rcn", dtype=object)), window


def farmland_index(series: pd.DataFrame, soil: str | None) -> PriceIndex:
    """Prices of arable land in the voivodeship, once a year: of the class of soil, and of all land for the years that
    class lacks. `series`: soil ('all' | 'good' | 'medium' | 'poor'), date (the last day of the year), value."""
    index = None
    for wanted in dict.fromkeys([soil or "all", "all"]):
        found = series[series["soil"] == wanted]
        other = _published_index(found["date"], found["value"], 1, "gus")
        if other is not None:
            index = other if index is None else index.extended(other)
    return STILL if index is None else index


def car_index(prices: pd.Series, yearly_loss: float, first: int, last: int) -> PriceIndex:
    """Prices of used cars times what a car loses with age, month by month. It gets older in the months without prices
    too, so the index covers all of them from `first` to `last`."""
    prices = _published_index(prices.index, prices, 1, "eurostat")
    if prices is None:
        return STILL
    loss = yearly_loss if 0 <= yearly_loss < 1 else YEARLY_LOSS  # NaN: not set
    months = np.arange(min(first, prices.first), max(last, prices.last) + 1)
    known = (months >= prices.first) & (months <= prices.last)
    return PriceIndex(int(months[0]), prices.at(months) * (1 - loss) ** ((months - months[0]) / 12),
                      np.where(known, "eurostat", "").astype(object))


def _published_index(dates, values, window: int, source: str) -> PriceIndex | None:
    """Published values, each on the last month of its quarter, year or month and averaged over the window; a straight
    line between them."""
    found = pd.Series(np.asarray(values, dtype=float), index=pd.DatetimeIndex(dates))
    found = found[found.index.notna() & (found > 0) & np.isfinite(found)].sort_index()
    if found.empty:
        return None
    month, value = _months(found.index), found.to_numpy()
    value = [value[(month > m - window) & (month <= m)].mean() for m in month]
    every = np.arange(month[0], month[-1] + 1)
    return PriceIndex(int(month[0]), np.interp(every, month, value), np.full(len(every), source, dtype=object))


# ------------------------------------------------------------------------------------------- level


def gus_bracket(area: float) -> str:
    """The bracket of GUS: "do 40 m²", "od 40,1 do 60 m²", so 40 is in the first one."""
    return GUS_BRACKETS[int(np.searchsorted(GUS_EDGES, area))]


def median_level(market: Market, area: float, place: str | None) -> Level | None:
    """The median of similar sales in the smallest place that has enough of them: the chosen cadastral area, its
    commune or district, the county; without them the published median. None when there is nothing to compare with."""
    if not market.rules.median or (market.rules.per and not area > 0):  # NaN too
        return None
    recent, size = market.recent, area if market.rules.similar else 1.0
    for where in dict.fromkeys([place, commune_of(place)] if place else []):
        found = _similar_level(market, recent[recent["place"].str.startswith(where, na=False)], size, where)
        if found:
            return found
    return _similar_level(market, recent, size, None) or _published_level(market, area)


def _similar_level(market: Market, sales: pd.DataFrame, size: float, place: str | None) -> Level | None:
    around = market.rules.similar or 0.0
    similar = sales["size"].between(size * (1 - around), size * (1 + around)).to_numpy()
    if similar.sum() < MIN_SIMILAR:
        return None
    return Level(float(np.median(sales["now"].to_numpy()[similar])), "rcn", market.last, int(similar.sum()), place,
                 _median_misses(sales, similar, around))


def _published_level(market: Market, area: float) -> Level | None:
    """The median of GUS for the size of the flat over the last four quarters, each at the prices of today: the one of
    a single quarter can stand on a few sales. A size with fewer than two quarters gives way to all flats."""
    medians, index = market.medians, market.index
    medians = medians[medians["month"] > medians["month"].max() - GUS_MONTHS]
    for bracket, enough in ((gus_bracket(area), 2), ("all", 1)):
        found = medians[medians["bracket"] == bracket]
        if len(found) >= enough:
            now = found["value"] * index.at(index.last) / index.at(found["month"])
            return Level(float(now.median()), "gus", int(found["month"].max()))
    return None


# ------------------------------------------------------------------------------------------- error


def _median_misses(sales: pd.DataFrame, chosen: np.ndarray, around: float) -> np.ndarray:
    """How far the prices of the chosen sales were from the median of their own similar sales in the same place, as a
    fraction of that median. A flat is never compared with itself, nor with another sale of the same flat.
    `around`: `Kind.similar`."""
    size, now, flat = (sales[column].to_numpy() for column in ("size", "now", "object"))
    checked = np.flatnonzero(chosen)
    # Evenly spaced over the year: the same sales every time.
    checked = checked[np.linspace(0, len(checked) - 1, min(len(checked), MAX_CHECKED)).astype(int)]
    order = np.argsort(size, kind="stable")
    sizes, prices, flats = size[order], now[order], flat[order]
    low = np.searchsorted(sizes, size[checked] * (1 - around))
    high = np.searchsorted(sizes, size[checked] * (1 + around), side="right")
    misses = []
    for sale, start, stop in zip(checked, low, high, strict=True):
        others = order[start:stop] != sale
        if flat[sale]:
            others &= flats[start:stop] != flat[sale]
        if others.sum() >= MIN_CHECKED:
            misses.append(abs(now[sale] / np.median(prices[start:stop][others]) - 1))
    return np.array(misses)


def resale_misses(sales: pd.DataFrame, index: PriceIndex) -> pd.DataFrame:
    """The flats sold twice, at least half a year apart: `years` between, and `miss`: how far the second price was from
    the first one moved by the index. Of a flat sold more often, every two sales in a row."""
    # Before the first month of the index nothing can be moved, so nothing can be checked.
    sales = sales[(sales["object"] != 0) & (sales["month"] >= index.first)].sort_values(
        ["object", "date"], kind="stable")
    flat, month, price, area = (sales[column].to_numpy() for column in ("object", "month", "price", "area"))
    years = np.diff(sales["date"].to_numpy()) / np.timedelta64(1, "D") / 365.25
    same = (flat[1:] == flat[:-1]) & (years >= RESALE_YEARS[0])
    same &= ~(np.abs(area[1:] / area[:-1] - 1) > SAME_AREA)  # an unknown area does not object
    moved = price[:-1] * index.at(month[1:]) / index.at(month[:-1])
    return pd.DataFrame({"years": years[same], "miss": np.abs(price[1:] / moved - 1)[same]})


def _known_misses(resales: pd.DataFrame, years: float) -> np.ndarray:
    """The misses of the pairs about as far apart as the known value is old; of all pairs when too few are."""
    at = max(int(np.searchsorted(RESALE_YEARS, years, side="right")) - 1, 0)
    fitting = resales["years"].between(RESALE_YEARS[at], RESALE_YEARS[at + 1], inclusive="left")
    return resales["miss"][fitting if fitting.sum() >= MIN_RESALES else slice(None)].to_numpy()


def _errors(misses: np.ndarray, enough: int) -> tuple[float | None, float | None, int]:
    """(error, error_wide, checked); `NOT_MEASURED` when too few were checked to say."""
    if len(misses) < enough:
        return NOT_MEASURED
    return float(np.median(misses)), float(np.quantile(misses, 0.8)), len(misses)


NOT_MEASURED = (None, None, 0)


def confidence(error: float | None) -> str:
    return next((word for word, limit in CONFIDENCE if error is not None and error <= limit), "low")


# --------------------------------------------------------------------------------------- appraisal


def prepare(data: CountyData, today: date, kind: str = "flat", index: PriceIndex | None = None,
            complete: int | None = None) -> Market:
    """`index`: what moves the prices of this kind; None: they do it themselves, for flats. `complete`: a month known
    to be complete from other sales in the county: with few sales of a kind, a month without any says nothing."""
    current, rules = _month_of(_day(today)), KINDS[kind]
    sales = data.sales[data.sales["date"].notna() & (data.sales["price"] > 0)]
    sales = sales.sort_values("date", kind="stable", ignore_index=True)
    # The size of a garage in the register can be the one of the whole hall, so it is not looked at.
    area = sales["area"].astype(float) if rules.per else pd.Series(np.nan, sales.index)
    area = area.where((area > 0) & (area >= rules.smallest))
    sales = sales.assign(month=_months(sales["date"]), area=area, unit=sales["price"] / rules.units(area))
    last = last_complete_month(sales["month"].to_numpy(), current)
    last = max((month for month in (last, complete) if month is not None), default=current - 1)
    sales = sales[sales["month"] <= last]
    medians = data.medians[data.medians["date"].notna() & (data.medians["value"] > 0)]
    medians = medians.assign(month=_months(medians["date"]))
    if index is None:
        index = county_index(sales, last, medians, data.country)
    return Market(sales, last, medians, index, kind, data.fetched or not data.sales.empty)


def appraise(item, amounts: pd.DataFrame, market: Market, today: date) -> Appraisal:
    """One item. `item`: its row of `WealthInputs.items`; `amounts`: its rows of `WealthInputs.amounts`, the values
    its owner knows.

    An amount on the day of the sale is its price and counts on the last day held, as in `value_net_worth`; when it is
    the only known value, it is also the best one for the time before, and is moved back.

    A known value from before all prices cannot be moved by them: carried unchanged to the first month of prices, the
    purchase price of 2003 would make half of today's value. It holds on its own day, a straight line leads from it to
    the first month of prices, and from there on the next anchor counts: a later known value or the median."""
    index, rules, held = market.index, market.rules, _held(item, today)
    area = float(item.area) if pd.notna(item.area) else np.nan
    before, sale = _known_values(amounts, held)
    reach = index.first - KNOWN_REACH
    old = [k for k in before + sale if k.month < reach]
    anchors = [k for k in before if k.month >= reach] or [k for k in sale if k.month >= reach]
    level = None if anchors else median_level(market, area, item.place if isinstance(item.place, str) else None)
    errors = _errors(level.misses, MIN_CHECKED) if level else NOT_MEASURED
    too_wrong = level is not None and (np.inf if errors[0] is None else errors[0]) > rules.trusted
    if too_wrong:
        level, errors = None, NOT_MEASURED
    if level:
        anchors = [_Anchor(int(_first_days(index.last)), index.last, level.unit * rules.units(area))]
    anchors = anchors or old[-1:]
    if not anchors:
        return _no_anchor(item.id, market, area, too_wrong)
    if level is None and index is STILL:  # a value the owner knows, and nothing to move it by
        return _unvalued(item.id, rules.no_prices if market.sales.empty else NO_CHANGES)

    # A step on the first day of each month held, up to the last one of the index, and on the day of each known value.
    known = before + sale
    first = _month_of(held.since) if held.since is not None else known[0].month if known else index.first
    first = min(first, _month_of(held.now))  # bought in the future: still a value today
    days = _first_days(np.arange(first, max(first, min(index.last, _month_of(held.last))) + 1))
    days = np.union1d(days, [k.day for k in before if k.day > days[0]]).astype(np.int64)
    steps = dict(zip(days, _moved(days, anchors, old, index), strict=True))
    steps |= {k.day: k.value for k in sale}

    if level:
        basis = {"basis": "median", "source": level.source, "prices_to": _month_end(level.month),
                 "compared": level.compared, "unit_price": level.unit, "place": level.place}
    else:
        newest = anchors[-1]
        basis = {"basis": "known", **_newest_prices(index), "compared": 0, "unit_price": None, "place": None,
                 "known": newest.value, "known_on": _timestamps([newest.day])[0]}
        # A value that could not be moved all the way is worse than anything the checked pairs can tell.
        if newest.month >= reach:
            errors = _errors(_known_misses(market.resales, (held.last - newest.day) / 365.25), MIN_RESALES)
    error, error_wide, checked = errors
    return Appraisal(item_id=item.id, steps=_steps_frame(steps), error=error, error_wide=error_wide, checked=checked,
                     confidence=confidence(error), problem=_missing(first, old, anchors, level, market), **basis)


def appraise_gold(item, amounts: pd.DataFrame, prices: pd.Series, today: date) -> Appraisal:
    """Grams of pure gold times the last NBP price published on or before each day; before the first one, the first.
    `prices`: PLN per gram by day. Values the owner typed in do not count, except the price it was sold for."""
    held, grams = _held(item, today), float(item.grams) if pd.notna(item.grams) else np.nan
    prices = prices[prices.index.notna() & (prices > 0) & (prices.index <= _timestamps([held.now])[0])].sort_index()
    if prices.empty:
        return _unvalued(item.id, KINDS["gold"].no_prices)
    if not grams > 0:
        return _unvalued(item.id, NO_GRAMS, "nbp", prices.index[-1])
    quoted = prices.index.to_numpy().astype("datetime64[D]").astype(np.int64)
    before, sale = _known_values(amounts, held)
    first = held.since if held.since is not None else (before + sale)[0].day if before + sale else int(quoted[0])
    first = min(first, held.now)
    days = np.append(first, quoted[(quoted > first) & (quoted <= held.last)])
    newest = np.maximum(np.searchsorted(quoted, days, side="right") - 1, 0)
    steps = dict(zip(days, grams * prices.to_numpy()[newest], strict=True)) | {k.day: k.value for k in sale}
    problem = None
    if _month_of(first) < _month_of(int(quoted[0])):
        problem = f"Ceny złota mamy dopiero od {prices.index[0]:%m.%Y}, więc wcześniej wartość stoi w miejscu."
    return Appraisal(item_id=item.id, steps=_steps_frame(steps), basis="market", source="nbp",
                     prices_to=prices.index[-1], compared=0, unit_price=float(prices.iloc[-1]), place=None, error=None,
                     error_wide=None, checked=0, confidence="high", problem=problem)


class _Held(NamedTuple):
    """The days that matter for an item."""

    now: int
    since: int | None
    sold: int | None
    last: int  # the last day held, up to today


def _held(item, today: date) -> _Held:
    now = _day(today)
    since, sold = (_day(day) if pd.notna(day) else None for day in (item.since, item.until))
    return _Held(now, since, sold, now if sold is None else min(now, sold - 1))


def _known_values(amounts: pd.DataFrame, held: _Held) -> tuple[list[_Anchor], list[_Anchor]]:
    """What the owner knows by today, oldest first: the values before the sale, and its price if there was one. 0 says
    that nothing is left, not what it is worth."""
    amounts = amounts[amounts["date"].notna() & (amounts["amount"] > 0)].sort_values("date", kind="stable")
    known = [_Anchor(day, _month_of(day), float(amount))
             for day, amount in zip(map(_day, amounts["date"]), amounts["amount"], strict=True) if day <= held.now]
    if held.sold is None:
        return known, []
    return [k for k in known if k.day < held.sold], [k for k in known if k.day == held.sold]


def _steps_frame(steps: dict[int, float]) -> pd.DataFrame:
    return pd.DataFrame({"date": _timestamps(list(steps)), "amount": np.array(list(steps.values()), dtype=float)})


def _moved(days: np.ndarray, anchors: list[_Anchor], old: list[_Anchor], index: PriceIndex) -> np.ndarray:
    """The amount on each day: the newest anchor on or before it, else the first one, moved by the index. The `old`
    known values are joined by straight lines with each other and with the first month of prices (or the first anchor,
    when it is a little older)."""
    anchor_days, anchor_months, values = (np.array(column) for column in zip(*anchors, strict=True))
    newest = np.maximum(np.searchsorted(anchor_days, days, side="right") - 1, 0)
    months = days.astype("datetime64[D]").astype("datetime64[M]").astype(np.int64)
    # The ratio first: on the month of the anchor it is exactly 1.
    amounts = values[newest] * (index.at(months) / index.at(anchor_months[newest]))
    if old:
        start = np.minimum(_first_days([index.first]), anchor_days[0])
        early = days < start[0]
        amounts[early] = np.interp(days[early], np.append([k.day for k in old], start),
                                   np.append([k.value for k in old], _moved(start, anchors, [], index)))
    return amounts


def _newest_prices(index: PriceIndex) -> dict:
    """Where the newest prices of the index come from, and up to when."""
    _, last = index.priced
    return {"source": str(index.sources[last - index.first]), "prices_to": _month_end(last)}


def _no_anchor(item_id: str, market: Market, area: float, too_wrong: bool) -> Appraisal:
    """Nothing to start from. `prices_to` stays empty when it is a download that is missing, not the data."""
    rules, index = market.rules, market.index
    if rules.median and not market.fetched and market.medians.empty:
        return _unvalued(item_id, rules.no_prices)
    if rules.median and rules.per and not area > 0:
        problem = NO_AREA
    else:
        problem = f"{rules.too_wrong if too_wrong else rules.no_level} {rules.ask}"
    return _unvalued(item_id, problem, **({} if index is STILL else _newest_prices(index)))


def _missing(first: int, old: list[_Anchor], anchors: list[_Anchor], level: Level | None, market: Market
             ) -> str | None:
    """What the reader of the value should know (Polish)."""
    if market.index is STILL:
        return NO_CHANGES
    priced, _ = market.index.priced
    start = f"{_month_end(priced):%m.%Y}"
    if market.kind == "car" and first < priced:
        return (f"Ceny używanych aut mamy dopiero od {start}. Zmiany cen przed tym miesiącem nie są doliczone, "
                "liczy się wtedy tylko wiek auta.")
    if not old:
        return f"Ceny mamy dopiero od {start}, więc wcześniej wartość stoi w miejscu." if first < priced else None
    known = f"{_timestamps([old[-1].day])[0]:%d.%m.%Y}"
    if anchors == old[-1:]:
        return (f"Ceny mamy dopiero od {start}, a znana wartość jest z {known}. Zmiany cen w tym czasie nie są "
                "doliczone, więc wycena może być daleka od prawdy.")
    if level:
        return (f"Ceny mamy dopiero od {start}, a znana wartość jest z {known}. Dzisiejsza wartość to mediana "
                "podobnych sprzedaży, a między tymi datami prosta linia.")
    return f"Ceny mamy dopiero od {start}, więc od {known} do tego miesiąca wartość idzie prostą linią."


def _unvalued(item_id: str, problem: str, source: str = "", prices_to: pd.Timestamp | None = None) -> Appraisal:
    return Appraisal(item_id=item_id, steps=_steps_frame({}), basis="median", source=source, prices_to=prices_to,
                     compared=0, unit_price=None, place=None, error=None, error_wide=None, checked=0, confidence="low",
                     problem=problem)


# ------------------------------------------------------------------------------------------ loader


def _read(db_path: Path, query: str, parameters: tuple, columns: list[str]) -> pd.DataFrame:
    """The rows, with `date` as dates; empty when the database predates the table."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            rows = conn.execute(query, parameters).fetchall()
        except sqlite3.OperationalError:
            rows = []
    frame = pd.DataFrame(rows, columns=columns)
    frame["date"] = pd.to_datetime(frame["date"], format="%Y-%m-%d", errors="coerce")
    return frame


def load_series(db_path: Path, prefix: str, column: str = "series") -> pd.DataFrame:
    """The published series whose name starts with `prefix`: the rest of the name in `column`, date, value."""
    found = _read(db_path, "SELECT substr(series, ?), date, value FROM price_series WHERE substr(series, 1, ?) = ? "
                           "ORDER BY series, date", (len(prefix) + 1, len(prefix), prefix), [column, "date", "value"])
    return found.astype({"value": float})


def load_county(db_path: Path, county: str | None, kind: str) -> CountyData:
    """What is stored about one kind in a county; empty when nothing is."""
    asked = _read(db_path, "SELECT date_to AS date FROM fetch_log WHERE source = 'rcn' AND key = ? AND date_from <= "
                           "date_to", (f"{county}:{kind}",), ["date"])
    sales = _read(db_path, f"SELECT {', '.join(SALES_COLUMNS)} FROM property_sales WHERE county = ? AND kind = ? "
                           "ORDER BY date", (county, kind), SALES_COLUMNS)
    return CountyData(sales.astype({"price": float, "area": float, "object": np.int64}),
                      load_series(db_path, f"gus:{kind}:{county}:", "bracket"),
                      load_series(db_path, COUNTRY_SERIES).set_index("date")["value"], not asked.empty)


def appraise_all(db_path: Path, inputs: WealthInputs, today: date) -> dict[str, Appraisal]:
    """Every item that is valued automatically, by its id."""
    @cache
    def market(kind: str, county: str | None, soil: str | None) -> Market:
        data = load_county(db_path, county, kind)
        if kind == "flat":
            return prepare(data, today)
        if kind == "farmland":
            prices = load_series(db_path, f"gus:farmland:{(county or '')[:2]}:", "soil")
            return prepare(data, today, kind, farmland_index(prices, soil))
        flats = market("flat", county, None)
        return prepare(data, today, kind, flats.index, None if flats.sales.empty else flats.last)

    @cache
    def series(name: str) -> pd.Series:
        return load_series(db_path, name).set_index("date")["value"]

    @cache
    def gold() -> pd.Series:
        return _read(db_path, "SELECT date, close FROM prices WHERE ticker = ? ORDER BY date", (GOLD_TICKER,),
                     ["date", "close"]).set_index("date")["close"].astype(float)

    found = {}
    for item in inputs.items[inputs.items["method"] == "auto"].itertuples(index=False):
        amounts = inputs.amounts[inputs.amounts["item_id"] == item.id]
        if item.kind not in KINDS:
            found[item.id] = _unvalued(item.id, NOT_AUTOMATIC)
        elif item.kind == "gold":
            found[item.id] = appraise_gold(item, amounts, gold(), today)
        elif item.kind == "car":
            found[item.id] = appraise(item, amounts, car_market(item, amounts, series(CARS_SERIES), today), today)
        else:
            soil = item.soil if item.kind == "farmland" else None
            found[item.id] = appraise(item, amounts, market(item.kind, item.county, soil), today)
            if item.kind == "flat" and pd.notna(item.parking_places):
                parking = appraise_parking(item, market("parking", item.county, None), today)
                found[item.id] = replace(found[item.id], parking=parking)
    return found


def appraise_parking(item, market: Market, today: date) -> Appraisal:
    """All the parking places of a flat, held as long as it is: the median of one, the amounts of the flat say nothing
    about them."""
    nothing_known = pd.DataFrame({"date": pd.DatetimeIndex([]), "amount": np.array([], dtype=float)})
    one = appraise(item, nothing_known, market, today)
    return replace(one, steps=one.steps.assign(amount=one.steps["amount"] * item.parking_places))


def car_market(item, amounts: pd.DataFrame, prices: pd.Series, today: date) -> Market:
    """No sales, and an index of its own for each car: it covers every month the car is held or its value known."""
    current = _month_of(_day(today))
    days = [day for day in (item.since, *amounts["date"]) if pd.notna(day)]
    first = min([current, *(_month_of(_day(day)) for day in days)])
    index = car_index(prices, item.yearly_loss, first, current)
    return prepare(NOTHING, today, "car", index)


def appraisal_version(db_path: Path) -> tuple:
    """Cheap fingerprint of the downloaded prices, for UI caching next to `net_worth.wealth_version`. The price of gold
    of today is stored without a trace in `fetch_log`, because it is not final yet."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            return (RULES, *conn.execute("SELECT (SELECT COUNT(*) FROM property_sales), "
                                         "(SELECT COUNT(*) FROM price_series)").fetchone(),
                    *conn.execute("SELECT COUNT(*), MAX(date), SUM(close) FROM prices WHERE ticker = ?",
                                  (GOLD_TICKER,)).fetchone(),
                    *conn.execute("SELECT source, key, date_from, date_to, fetched_at FROM fetch_log WHERE source IN "
                                  "('rcn', 'gus_bdl', 'eurostat') ORDER BY source, key"))
        except sqlite3.OperationalError:
            return ()
