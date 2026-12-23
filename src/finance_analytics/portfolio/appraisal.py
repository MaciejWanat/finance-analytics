"""What a flat is worth by public sale prices, month by month, and how wrong that usually is (R-022, D-145, D-147).

Three questions, answered apart, because other kinds of property will answer each in their own way (D-146):
- **index**: how prices in the county moved (`county_index`): the median per m2 of all its flats over a few months;
- **level**: what one like this costs now (`flat_level`): the median of similar sales of the last 12 months;
- **error**: how far such an estimate was from the price of flats really sold (`_median_misses`, `resale_misses`).

The value on a day is an *anchor* moved by the index. The anchors are the values the owner knows (what they paid, a
valuation); the newest one on or before the day counts, and before the first one the first one is moved back. Without
any, the level is the only anchor. `prepare` and everything below it are pure functions; the loader reads SQLite.

Months are whole numbers since 1970, days too: the maths is done on numpy arrays.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pandas as pd

from finance_analytics.portfolio.net_worth import WealthInputs
from finance_analytics.sources.places import commune_of

RULES = 1  # bump when the results change, so UI caches are not reused

SIZE_RANGE = 0.25  # similar: the area within this fraction
LEVEL_MONTHS = 12
MIN_SIMILAR = 15  # sales behind a median
GUS_BRACKETS = ("0-40", "40-60", "60-80", "80+")  # m2, the upper edge belongs to the lower bracket
GUS_EDGES = (40, 60, 80)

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

NO_PRICES = "Nie ma pobranych cen dla tego powiatu."
NO_AREA = "Brak metrażu, więc nie ma z czym porównać tego mieszkania."
NO_LEVEL = ("Za mało sprzedaży podobnych mieszkań w tym powiecie, żeby policzyć medianę. "
            "Wpisz wartość, którą znasz, a będzie się zmieniać z cenami.")
NO_CHANGES = "Za mało danych, żeby policzyć, jak zmieniały się ceny, więc wartość stoi w miejscu."


# ------------------------------------------------------------------------------------------- types


@dataclass(frozen=True)
class CountyData:
    """What is stored about one kind of property in one county."""

    sales: pd.DataFrame  # SALES_COLUMNS: date (datetime64), price (PLN), area (m2 or NaN), place, object (0: no id)
    medians: pd.DataFrame  # GUS: bracket, date (last day of the quarter), value (PLN per m2)
    country: pd.Series  # Eurostat, existing dwellings in Poland, by the last day of the quarter


@dataclass(frozen=True)
class Appraisal:
    item_id: str
    steps: pd.DataFrame  # date, amount: the whole item in PLN from that day on, oldest first, none after today;
    #                      empty when it cannot be valued
    basis: str  # 'known' (the owner's value moved by the prices) | 'median' (similar sales)
    source: str  # where the median comes from, or for a known value its newest move: 'rcn' | 'gus' | 'eurostat' | ''
    prices_to: pd.Timestamp | None  # the last day of the last month of that source
    compared: int  # similar sales behind a median; 0 for a known value and for the published medians of GUS
    unit_price: float | None  # PLN per m2 of the median today; None for a known value
    place: str | None  # the place the median is really from; None: the whole county
    error: float | None  # half of the checked sales were further than this fraction from their estimate
    error_wide: float | None  # one in five was further than this
    checked: int  # sales (or pairs of sales) behind the error
    confidence: str  # 'high' | 'medium' | 'low'
    problem: str | None  # Polish: why there is no value, or what is missing in it
    known: float | None = None  # the owner's value behind the newest amount, and its day; None for a median
    known_on: pd.Timestamp | None = None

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


@dataclass(frozen=True)
class PriceIndex:
    """Prices by month; before the first month and after the last one they stand still."""

    first: int  # month
    values: np.ndarray  # one per month
    sources: np.ndarray  # where each month comes from

    @property
    def last(self) -> int:
        return self.first + len(self.values) - 1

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
    """The prices of one county, prepared once for all its items."""

    sales: pd.DataFrame  # up to the last complete month, oldest first, with `month` and `unit` (PLN per m2 or NaN)
    last: int  # the last complete month
    medians: pd.DataFrame  # with `month`
    index: PriceIndex

    @cached_property
    def recent(self) -> pd.DataFrame:
        """The sales of the last 12 complete months with `now`: the price per m2 at the prices of today."""
        sales = self.sales[(self.sales["month"] > self.last - LEVEL_MONTHS) & self.sales["unit"].notna()]
        return sales.assign(now=sales["unit"] * self.index.at(self.index.last) / self.index.at(sales["month"]))

    @cached_property
    def resales(self) -> pd.DataFrame:
        return resale_misses(self.sales, self.index)


@dataclass(frozen=True)
class Level:
    """The price per m2 of a flat like this one, at the prices of the last month of the index."""

    unit: float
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


def _published_index(dates, values, window: int, source: str) -> PriceIndex | None:
    """Quarterly values, each on the last month of its quarter and averaged over the window; a straight line between."""
    quarters = pd.Series(np.asarray(values, dtype=float), index=pd.DatetimeIndex(dates))
    quarters = quarters[quarters.index.notna() & (quarters > 0) & np.isfinite(quarters)].sort_index()
    if quarters.empty:
        return None
    month, value = _months(quarters.index), quarters.to_numpy()
    value = [value[(month > m - window) & (month <= m)].mean() for m in month]
    every = np.arange(month[0], month[-1] + 1)
    return PriceIndex(int(month[0]), np.interp(every, month, value), np.full(len(every), source, dtype=object))


# ------------------------------------------------------------------------------------------- level


def gus_bracket(area: float) -> str:
    """The bracket of GUS: "do 40 m²", "od 40,1 do 60 m²", so 40 is in the first one."""
    return GUS_BRACKETS[int(np.searchsorted(GUS_EDGES, area))]


def flat_level(market: Market, area: float, place: str | None) -> Level | None:
    """The median of similar sales in the smallest place that has enough of them: the chosen cadastral area, its
    commune or district, the county; without them the published median. None when there is nothing to compare with."""
    if not area > 0:  # NaN too
        return None
    recent = market.recent
    for where in dict.fromkeys([place, commune_of(place)] if place else []):
        found = _similar_level(market, recent[recent["place"].str.startswith(where, na=False)], area, where)
        if found:
            return found
    return _similar_level(market, recent, area, None) or _published_level(market, area)


def _similar_level(market: Market, sales: pd.DataFrame, area: float, place: str | None) -> Level | None:
    similar = sales["area"].between(area * (1 - SIZE_RANGE), area * (1 + SIZE_RANGE)).to_numpy()
    if similar.sum() < MIN_SIMILAR:
        return None
    return Level(float(np.median(sales["now"].to_numpy()[similar])), "rcn", market.last, int(similar.sum()), place,
                 _median_misses(sales, similar))


def _published_level(market: Market, area: float) -> Level | None:
    """The median of GUS for the size of the flat over the last four quarters, each at the prices of today: the one of
    a single quarter can stand on a few sales. A size with fewer than two quarters gives way to all flats."""
    medians, index = market.medians, market.index
    medians = medians[medians["month"] > medians["month"].max() - LEVEL_MONTHS]
    for bracket, enough in ((gus_bracket(area), 2), ("all", 1)):
        found = medians[medians["bracket"] == bracket]
        if len(found) >= enough:
            now = found["value"] * index.at(index.last) / index.at(found["month"])
            return Level(float(now.median()), "gus", int(found["month"].max()))
    return None


# ------------------------------------------------------------------------------------------- error


def _median_misses(sales: pd.DataFrame, chosen: np.ndarray) -> np.ndarray:
    """How far the prices of the chosen sales were from the median of their own similar sales in the same place, as a
    fraction of that median. A flat is never compared with itself, nor with another sale of the same flat."""
    area, now, flat = (sales[column].to_numpy() for column in ("area", "now", "object"))
    checked = np.flatnonzero(chosen)
    # Evenly spaced over the year: the same sales every time.
    checked = checked[np.linspace(0, len(checked) - 1, min(len(checked), MAX_CHECKED)).astype(int)]
    order = np.argsort(area, kind="stable")
    sizes, prices, flats = area[order], now[order], flat[order]
    low = np.searchsorted(sizes, area[checked] * (1 - SIZE_RANGE))
    high = np.searchsorted(sizes, area[checked] * (1 + SIZE_RANGE), side="right")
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
    """(error, error_wide, checked); (None, None, 0) when too few were checked to say."""
    if len(misses) < enough:
        return None, None, 0
    return float(np.median(misses)), float(np.quantile(misses, 0.8)), len(misses)


def confidence(error: float | None) -> str:
    return next((word for word, limit in CONFIDENCE if error is not None and error <= limit), "low")


# --------------------------------------------------------------------------------------- appraisal


def prepare(data: CountyData, today: date) -> Market:
    current = _month_of(_day(today))
    sales = data.sales[data.sales["date"].notna() & (data.sales["price"] > 0)]
    sales = sales.sort_values("date", kind="stable", ignore_index=True)
    area = sales["area"].astype(float)
    sales = sales.assign(month=_months(sales["date"]), unit=sales["price"] / area.where(area > 0))
    last = last_complete_month(sales["month"].to_numpy(), current)
    if last is None:
        last = current - 1
    sales = sales[sales["month"] <= last]
    medians = data.medians[data.medians["date"].notna() & (data.medians["value"] > 0)]
    medians = medians.assign(month=_months(medians["date"]))
    return Market(sales, last, medians, county_index(sales, last, medians, data.country))


def appraise(item, amounts: pd.DataFrame, market: Market, today: date) -> Appraisal:
    """One flat. `item`: its row of `WealthInputs.items`; `amounts`: its rows of `WealthInputs.amounts`, the values
    its owner knows.

    An amount on the day of the sale is its price and counts on the last day held, as in `value_net_worth`; when it is
    the only known value, it is also the best one for the time before, and is moved back.

    A known value from before all prices cannot be moved by them: carried unchanged to the first month of prices, the
    purchase price of 2003 would make half of today's value. It holds on its own day, a straight line leads from it to
    the first month of prices, and from there on the next anchor counts: a later known value or the median."""
    now, index = _day(today), market.index
    sold = _day(item.until) if pd.notna(item.until) else None
    held_to = now if sold is None else min(now, sold - 1)
    area = float(item.area) if pd.notna(item.area) else np.nan

    known = [k for k in _known_values(amounts) if k.day <= (now if sold is None else min(now, sold))]
    before, sale = [k for k in known if k.day != sold], [k for k in known if k.day == sold]
    reach = index.first - KNOWN_REACH
    old = [k for k in known if k.month < reach]
    anchors = [k for k in before if k.month >= reach] or [k for k in sale if k.month >= reach]
    if anchors and index is STILL:
        return _unvalued(item.id, NO_PRICES if market.sales.empty else NO_CHANGES)
    level = None if anchors else flat_level(market, area, item.place if isinstance(item.place, str) else None)
    if level:
        anchors = [_Anchor(int(_first_days(index.last)), index.last, level.unit * area)]
    elif not anchors:
        anchors = old[-1:]
    if not anchors:
        nothing = market.sales.empty and market.medians.empty
        return _unvalued(item.id, NO_PRICES if nothing else NO_LEVEL if area > 0 else NO_AREA)

    # A step on the first day of each month held, up to the last one with prices, and on the day of each known value.
    first = _month_of(_day(item.since)) if pd.notna(item.since) else known[0].month if known else index.first
    first = min(first, _month_of(now))  # bought in the future: still a value today
    days = _first_days(np.arange(first, max(first, min(index.last, _month_of(held_to))) + 1))
    days = np.union1d(days, [k.day for k in before if k.day > days[0]]).astype(np.int64)
    steps = dict(zip(days, _moved(days, anchors, old, index), strict=True))
    steps |= {k.day: k.value for k in sale}

    if level:
        basis = {"basis": "median", "source": level.source, "prices_to": _month_end(level.month),
                 "compared": level.compared, "unit_price": level.unit, "place": level.place}
        errors = _errors(level.misses, MIN_CHECKED)
    else:
        newest = anchors[-1]
        basis = {"basis": "known", "source": str(index.sources[-1]), "prices_to": _month_end(index.last),
                 "compared": 0, "unit_price": None, "place": None,
                 "known": newest.value, "known_on": _timestamps([newest.day])[0]}
        # A value that could not be moved all the way is worse than anything the checked pairs can tell.
        errors = (_errors(_known_misses(market.resales, (held_to - newest.day) / 365.25), MIN_RESALES)
                  if newest.month >= reach else (None, None, 0))
    error, error_wide, checked = errors
    return Appraisal(item_id=item.id, steps=_steps_frame(steps), error=error, error_wide=error_wide, checked=checked,
                     confidence=confidence(error), problem=_missing(first, old, anchors, level, index), **basis)


def _known_values(amounts: pd.DataFrame) -> list[_Anchor]:
    """Oldest first; 0 says that nothing is left, not what it is worth."""
    amounts = amounts[amounts["date"].notna() & (amounts["amount"] > 0)].sort_values("date", kind="stable")
    days = [_day(day) for day in amounts["date"]]
    return [_Anchor(day, _month_of(day), float(amount)) for day, amount in zip(days, amounts["amount"], strict=True)]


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


def _missing(first: int, old: list[_Anchor], anchors: list[_Anchor], level: Level | None, index: PriceIndex
             ) -> str | None:
    """What the reader of the value should know (Polish)."""
    if index is STILL:
        return NO_CHANGES
    start = f"{_month_end(index.first):%m.%Y}"
    if not old:
        return f"Ceny mamy dopiero od {start}, więc wcześniej wartość stoi w miejscu." if first < index.first else None
    known = f"{_timestamps([old[-1].day])[0]:%d.%m.%Y}"
    if anchors == old[-1:]:
        return (f"Ceny mamy dopiero od {start}, a znana wartość jest z {known}. Zmiany cen w tym czasie nie są "
                "doliczone, więc wycena może być daleka od prawdy.")
    if level:
        return (f"Ceny mamy dopiero od {start}, a znana wartość jest z {known}. Dzisiejsza wartość to mediana "
                "podobnych sprzedaży, a między tymi datami prosta linia.")
    return f"Ceny mamy dopiero od {start}, więc od {known} do tego miesiąca wartość idzie prostą linią."


def _unvalued(item_id: str, problem: str) -> Appraisal:
    return Appraisal(item_id=item_id, steps=_steps_frame({}), basis="median", source="", prices_to=None, compared=0,
                     unit_price=None, place=None, error=None, error_wide=None, checked=0, confidence="low",
                     problem=problem)


# ------------------------------------------------------------------------------------------ loader


def load_county(db_path: Path, county: str | None, kind: str) -> CountyData:
    """What is stored about one kind in a county; empty when nothing is, or the database predates the tables."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            sales = conn.execute(f"SELECT {', '.join(SALES_COLUMNS)} FROM property_sales WHERE county = ? AND kind = ? "
                                 "ORDER BY date", (county, kind)).fetchall()
            series = conn.execute("SELECT series, date, value FROM price_series WHERE series LIKE ? OR series = "
                                  "'eurostat:dwellings' ORDER BY series, date", (f"gus:{kind}:{county}:%",)).fetchall()
        except sqlite3.OperationalError:
            sales, series = [], []
    sales = pd.DataFrame(sales, columns=SALES_COLUMNS).astype({"price": float, "area": float, "object": np.int64})
    sales["date"] = pd.to_datetime(sales["date"], format="%Y-%m-%d", errors="coerce")
    series = pd.DataFrame(series, columns=["bracket", "date", "value"]).astype({"value": float})
    series["date"] = pd.to_datetime(series["date"], format="%Y-%m-%d", errors="coerce")
    country = series["bracket"] == "eurostat:dwellings"
    medians = series[~country].reset_index(drop=True)
    medians["bracket"] = medians["bracket"].str.removeprefix(f"gus:{kind}:{county}:")
    return CountyData(sales, medians, series[country].set_index("date")["value"])


def appraise_all(db_path: Path, inputs: WealthInputs, today: date) -> dict[str, Appraisal]:
    """Every item that is valued automatically, by its id."""
    markets: dict[str | None, Market] = {}
    found = {}
    for item in inputs.items[inputs.items["method"] == "auto"].itertuples(index=False):
        if item.county not in markets:
            markets[item.county] = prepare(load_county(db_path, item.county, "flat"), today)
        amounts = inputs.amounts[inputs.amounts["item_id"] == item.id]
        found[item.id] = appraise(item, amounts, markets[item.county], today)
    return found


def appraisal_version(db_path: Path) -> tuple:
    """Cheap fingerprint of the downloaded prices, for UI caching next to `net_worth.wealth_version`."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            return (RULES, *conn.execute("SELECT (SELECT COUNT(*) FROM property_sales), "
                                         "(SELECT COUNT(*) FROM price_series)").fetchone(),
                    *conn.execute("SELECT source, key, date_from, date_to, fetched_at FROM fetch_log WHERE source IN "
                                  "('rcn', 'gus_bdl', 'eurostat') ORDER BY source, key"))
        except sqlite3.OperationalError:
            return ()
