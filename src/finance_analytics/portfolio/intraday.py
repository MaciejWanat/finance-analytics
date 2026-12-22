"""The portfolio during one day, every 5 minutes, for the "1D" range (D-070), and over several days every hour, for
"1T" and "1M" (D-097). Pure functions of their inputs.

The day's holdings are the rows of the daily valuation (`Valuation.daily`) on that day. Each row moves with its
instrument's price and its currency's rate *relative to the end of the window*:

    value(t) = value at the end of the day x price(t) / price(end) x rate(t) / rate(end)

so the last point is exactly the daily valuation, and so the "Dzisiaj" tile. Before an exchange opens, its
instruments stay at the last price before (the previous close); bonds and cash in PLN stay flat; cash in a
foreign currency moves with the rate only. An instrument without intraday quotes stays flat and is reported.
Simplification: the holdings at the end of the day apply all day, so a trade during the day makes no jump.

Over several days (`span_values`) each moment holds the rows of its own day, and a row moves relative to the end of
its *anchor*, its last day in the span, at the price and rate of that day's valuation:

    value(t) = qty of the moment's day x price(anchor) x rate(anchor)
               x price(t) / price(anchor end) x rate(t) / rate(anchor end)

That is the market value (prices and rates of the moment) in the units of the anchor's valuation: continuous over
midnights while nothing is traded, and the last point is the daily valuation again. Anchoring every day on its own
close (closes and NBP rates) would make the line jump at every midnight by the gap between them and the market. The
first point is the market value too; `pinned` moves it onto the period's base close (D-097). A row without quotes
falls back to its daily values (a step at midnight).

The quotes must count on the same day as in the daily valuation, or its last price and the last quote are not the same
one: `by_us_day` prepares them (D-133).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from finance_analytics.market.hours import NEW_YORK, closing_time, has_post_market, last_close, previous_trading_day
from finance_analytics.portfolio.returns import at_risk, twr_index
from finance_analytics.portfolio.valuation import Valuation

STEP = "5min"
HOURLY = "1h"  # 1T and 1M (D-097)
FX_TICKER = "{currency}PLN=X"
ROW_COLUMNS = ["ts", "account", "kind", "symbol", "asset_class", "currency", "value_pln", "fx_pln", "px_pln",
               "rate_pln", "fx_move", "px_move"]


@dataclass(frozen=True)
class DayWindow:
    """The span of one "1D" chart: from `start` to `end` (aware), measured from the close of `base`."""

    day: pd.Timestamp  # the day in the daily valuation (the "Dzisiaj" tile's day or session)
    base: pd.Timestamp  # the daily close it is compared with
    start: datetime
    end: datetime  # the end of the day, or now while it lasts
    until: datetime  # the end of the day even while it lasts: the chart's x-axis runs to here
    # The last daily close in the day's result (`today.Today.until`): the period "1D" ends there (D-124). None: now.
    last: pd.Timestamp | None = None


def day_window(day: pd.Timestamp, *, by_us_session: bool, now: datetime) -> DayWindow:
    """Calendar day: midnight to midnight (local). US session (D-067): from the previous session's close to the end
    of the session's calendar day, so moves between sessions count towards it, as on the tile. Before the next open
    that day is over, and the morning after it is not in its result (`last`)."""
    local = now.astimezone().tzinfo
    midnight = datetime.combine(day.date(), datetime.min.time(), tzinfo=local)
    until = midnight + timedelta(days=1)
    if by_us_session:
        base = previous_trading_day(day.date())
        start = datetime.combine(base, closing_time(base), tzinfo=NEW_YORK).astimezone(local)
    else:
        base, start = (day - pd.Timedelta(days=1)).date(), midnight
    return DayWindow(day, pd.Timestamp(base), start, min(now.astimezone(local), until), until,
                     last=day if by_us_session else None)


def by_us_day(quotes: pd.DataFrame, end: datetime) -> pd.DataFrame:
    """The saved quotes (UTC moments x tickers, `market.intraday.read_intraday`) up to `end`, with US prices on their
    New York day, as the daily valuation has them (D-133). At each midnight in the zone of `end` a finished day is
    valued at its close, so a US instrument goes back to its price at the last close, and the rest of the post-market
    (until 2:00 in Warsaw) is left out: the next day starts from that close. The frame given stays as it is."""
    us = [ticker for ticker in quotes.columns if has_post_market(ticker)]
    if not us or quotes.empty:
        return quotes
    stamps, zone = quotes.index, end.tzinfo
    days = stamps.tz_convert(zone).tz_localize(None).normalize()
    night = stamps.tz_convert(NEW_YORK).tz_localize(None).normalize() < days  # `hours.us_day` before the local day
    midnights = pd.date_range(days[0] + pd.Timedelta(days=1), pd.Timestamp(end).tz_localize(None).normalize(),
                              freq="D").tz_localize(zone)
    closes = pd.DatetimeIndex([pd.Timestamp(last_close(m.to_pydatetime())).tz_convert("UTC") for m in midnights],
                              tz="UTC")
    at = stamps.searchsorted(closes, side="right") - 1
    at_close = np.where(at[:, None] >= 0, quotes[us].ffill().to_numpy(dtype=float)[at], np.nan)
    midnights = midnights.tz_convert("UTC")
    counted = quotes.reindex(stamps.union(midnights))
    counted.loc[stamps[night], us] = np.nan
    counted.loc[midnights, us] = at_close
    return counted


@dataclass
class Intraday:
    # long: ts (aware, local), account, kind, symbol, asset_class, currency, value_pln; fx_pln: the foreign rows'
    # value moved by the rate only; px_pln / rate_pln: every row moved by its price only / its rate only;
    # fx_move / px_move: what the rate alone / the price alone changed since the moment before, with the row's holdings
    rows: pd.DataFrame
    missing: list[str] = field(default_factory=list)  # instruments without intraday quotes (kept flat)

    @property
    def total(self) -> pd.Series:
        return self.rows.groupby("ts")["value_pln"].sum()

    @property
    def fx_part(self) -> pd.Series:
        """What the foreign holdings gained or lost on exchange rates alone since the window start (PLN): each
        moment's rate change times what was held then, added up."""
        return self.rows.groupby("ts")["fx_move"].sum().cumsum()

    def fx_by_currency(self) -> pd.Series:
        """`fx_part` at the last moment, per currency."""
        foreign = self.rows[self.rows["currency"] != "PLN"]
        return foreign.groupby("currency")["fx_move"].sum()

    def split(self, flows: pd.Series | None = None) -> pd.DataFrame:
        """Return since the window start, split like the daily attribution (D-023): total, price (instrument prices
        alone), fx (exchange rates alone) and other (what is left: the two moving together).

        Within one day (no `flows`): each part's growth since the first moment. Over several days (`flows`, by date,
        D-097) the parts are chained moment by moment, as TWR: each step's price and rate changes over the value
        before it plus the flows that enter with the step."""
        if flows is None:
            sums = self.rows.groupby("ts")[["value_pln", "px_pln", "rate_pln"]].sum()
            if sums.empty:
                return pd.DataFrame(columns=["total", "price", "fx", "other"])
            growth = sums / sums.iloc[0]
            other = growth["value_pln"] / (growth["px_pln"] * growth["rate_pln"])
            return pd.DataFrame({"total": growth["value_pln"], "price": growth["px_pln"], "fx": growth["rate_pln"],
                                 "other": other}) - 1
        sums = self.rows.groupby("ts")[["value_pln", "px_move", "fx_move"]].sum()
        if sums.empty:
            return pd.DataFrame(columns=["total", "price", "fx", "other"])
        base, _ = at_risk(sums["value_pln"].shift(1), moment_flows(sums.index, flows))  # as TWR (D-122)
        valid = base > 0
        price = (1 + (sums["px_move"] / base).where(valid, 0.0).fillna(0.0)).cumprod()
        fx = (1 + (sums["fx_move"] / base).where(valid, 0.0).fillna(0.0)).cumprod()
        total = twr_index(sums["value_pln"], moment_flows(sums.index, flows))
        return pd.DataFrame({"total": total, "price": price, "fx": fx, "other": total / (price * fx)}) - 1

    def by(self, column: str) -> pd.DataFrame:
        """Value per part (account, asset class, symbol, currency): moments x parts."""
        return self.rows.pivot_table(index="ts", columns=column, values="value_pln", aggfunc="sum").fillna(0.0)


def _ratios(quotes: pd.DataFrame, columns: list[str], times: pd.DatetimeIndex) -> pd.DataFrame:
    """price(t) / price(end) per column at `times` (UTC), from the last quote at or before each moment; 1.0 where
    nothing is known."""
    if quotes.empty or not columns:
        return pd.DataFrame(1.0, index=times, columns=columns)
    known = quotes.reindex(columns=columns)
    asof = known.reindex(known.index.union(times)).sort_index().ffill().reindex(times)
    asof = asof.bfill()  # before the first quote: the earliest one known (rare: bars cover 5 days)
    return (asof / asof.iloc[-1]).fillna(1.0)


@dataclass(frozen=True)
class _DayFactors:
    """The day's rows and what moves each of them: price(t) / price(end) and rate(t) / rate(end), rows x moments."""

    rows: pd.DataFrame  # the day's rows of the daily valuation, with their tickers
    times: pd.DatetimeIndex  # UTC
    held: list[str]  # the tickers of the positions
    p: np.ndarray
    r: np.ndarray
    in_rate: np.ndarray  # per row: a foreign currency that moves with its rate


def _day_factors(v: Valuation, window: DayWindow, quotes: pd.DataFrame) -> _DayFactors | None:
    rows = v.daily[v.daily["date"] == window.day].copy()
    if rows.empty:
        return None
    start, end = pd.Timestamp(window.start).tz_convert("UTC"), pd.Timestamp(window.end).tz_convert("UTC")
    times = pd.date_range(start.ceil(STEP), end, freq=STEP)
    times = times.union(pd.DatetimeIndex([start, end])).unique()

    tickers = v.lots.drop_duplicates("symbol").set_index("symbol")["ticker"]
    rows["ticker"] = rows["symbol"].map(tickers).where(rows["kind"] == "position")
    held = sorted(t for t in rows["ticker"].dropna().unique())
    currencies = sorted(c for c in rows["currency"].dropna().unique() if c != "PLN")
    fx_columns = [FX_TICKER.format(currency=c) for c in currencies]
    price = _ratios(quotes, held, times)
    rate = _ratios(quotes, fx_columns, times)
    rate.columns = currencies
    # Every row times every moment at once (rows x moments), laid out row by row: a frame per row cost a
    # millisecond each, on every live redraw of 1D (D-071).
    ones = np.ones(len(times))
    p = np.vstack([price[t].to_numpy() if isinstance(t, str) else ones for t in rows["ticker"]])
    in_rate = rows["currency"].isin(rate.columns).to_numpy()
    r = np.vstack([rate[c].to_numpy() if ok else ones for c, ok in zip(rows["currency"], in_rate, strict=True)])
    return _DayFactors(rows, times, held, p, r, in_rate)


def day_total(v: Valuation, window: DayWindow, quotes: pd.DataFrame, *,
              leave_out: frozenset[str] = frozenset()) -> pd.Series:
    """`intraday_values(...).total` without the rows of the accounts (aliases) in `leave_out`, and without laying out
    the rows: the sparkline of "Dzisiaj" in every period, on every new price (D-117). Empty without rows that day."""
    factors = _day_factors(v, window, quotes if not quotes.empty else pd.DataFrame())
    if factors is None:
        return pd.Series(dtype=float)
    keep = ~factors.rows["account"].isin(leave_out).to_numpy()
    value = factors.rows["value_pln"].to_numpy(dtype=float)[keep, None]
    moments = factors.times.tz_convert(window.start.tzinfo)
    return pd.Series((value * factors.p[keep] * factors.r[keep]).sum(axis=0), index=moments, name="value_pln")


def intraday_values(v: Valuation, window: DayWindow, quotes: pd.DataFrame) -> Intraday:
    """`quotes`: UTC moments x tickers (prices in the main unit, FX as 'USDPLN=X'), e.g. `intraday.read_intraday`."""
    quotes = quotes if not quotes.empty else pd.DataFrame()
    factors = _day_factors(v, window, quotes)
    if factors is None:
        return Intraday(pd.DataFrame(columns=ROW_COLUMNS))
    rows, times, held, p, r, in_rate = (factors.rows, factors.times, factors.held, factors.p, factors.r,
                                        factors.in_rate)
    missing = sorted(set(rows.loc[rows["ticker"].isin([t for t in held if quotes.empty or t not in quotes.columns
                                                       or quotes[t].dropna().empty]), "symbol"]))
    value = rows["value_pln"].to_numpy(dtype=float)[:, None]
    n = len(times)

    def each(column: str) -> np.ndarray:
        return np.repeat(rows[column].to_numpy(), n)

    def steps(matrix: np.ndarray) -> np.ndarray:
        return np.diff(matrix, axis=1, prepend=matrix[:, :1])

    frame = pd.DataFrame({
        "ts": times.tz_convert(window.start.tzinfo)[np.tile(np.arange(n), len(rows))],
        "account": each("account"), "kind": each("kind"), "symbol": each("symbol"),
        "asset_class": each("asset_class"), "currency": each("currency"),
        "value_pln": (value * p * r).ravel(),
        "fx_pln": np.where(in_rate[:, None], value * r, 0.0).ravel(),
        "px_pln": (value * p).ravel(), "rate_pln": (value * r).ravel(),
        "fx_move": np.where(in_rate[:, None], value * steps(r), 0.0).ravel(),
        "px_move": (value * steps(p)).ravel(),
    })
    return Intraday(frame, missing)


# ------------------------------------------------------------------------------------- several days (D-097)

def moment_days(moments: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """The day each (aware, local) moment belongs to, as naive dates: midnight closes the day before it."""
    return (moments - pd.Timedelta(microseconds=1)).normalize().tz_localize(None)


def moment_flows(moments: pd.DatetimeIndex, flows: pd.Series) -> pd.Series:
    """Deposits (+) and withdrawals (−) by date, put at the first moment of their day: the holdings at the end of a
    day apply all day, so its flows are in the value from that moment on. The first moment's own day is the base:
    its flows are in the starting value already."""
    days = moment_days(moments)
    per_day = flows.groupby(level=0).sum() if len(flows) else pd.Series(dtype=float)
    amounts = per_day.reindex(days).fillna(0.0).to_numpy(dtype=float)
    amounts = np.where(~days.duplicated(), amounts, 0.0)
    if len(amounts):
        amounts[0] = 0.0
    return pd.Series(amounts, index=moments)


def moment_index(values: pd.Series, flows: pd.Series) -> pd.Series:
    """TWR growth over moments, 1.0 at the first (D-097), with the flows of `moment_flows`."""
    return twr_index(values, moment_flows(values.index, flows))


def pinned(series: pd.Series, first: float, last: float | None = None) -> pd.Series:
    """`series` plus a correction that fades out linearly in time, so it starts at `first` (and ends at `last`, else
    where it ends). The hourly curves are market values; the period starts at its base close, valued at the
    session's close and the NBP rate, a few tenths of a percent apart (D-097). Spread over the period, the gap
    is invisible, and the curve starts where the period's figures start."""
    if len(series) < 2:
        return series.astype(float)
    elapsed = (series.index - series.index[0]) / (series.index[-1] - series.index[0])
    weight = np.asarray(elapsed, dtype=float)
    end_gap = 0.0 if last is None else last - float(series.iloc[-1])
    return series.astype(float) + (first - float(series.iloc[0])) * (1 - weight) + end_gap * weight


@dataclass(frozen=True)
class Span:
    """Several days every hour (1T, 1M): from the end of `first` (the period's base close) to `end`."""

    first: pd.Timestamp  # the period's base day
    start: datetime  # local midnight after it
    end: datetime  # now, or the end of the last day of the valuation


def span_window(first: pd.Timestamp, last: pd.Timestamp, now: datetime) -> Span:
    local = now.astimezone().tzinfo
    start = datetime.combine((first + pd.Timedelta(days=1)).date(), datetime.min.time(), tzinfo=local)
    until = datetime.combine((last + pd.Timedelta(days=1)).date(), datetime.min.time(), tzinfo=local)
    return Span(first, start, min(now.astimezone(local), until))


@dataclass(frozen=True)
class _SpanFactors:
    """The rows of the span's days, each at every moment of its day, and what moves it there: plain arrays, row by row
    and moment by moment within a row."""

    rows: pd.DataFrame  # the span's rows of the daily valuation
    times: pd.DatetimeIndex  # UTC
    row: np.ndarray  # which of `rows`
    moment: np.ndarray  # which of `times`
    value: np.ndarray  # the row's daily value
    # What the price and the rate multiply that value by: at the moment, the moment before and the anchor's end.
    p: np.ndarray
    p_before: np.ndarray
    p_anchor: np.ndarray
    r: np.ndarray
    r_before: np.ndarray
    r_anchor: np.ndarray
    foreign: np.ndarray
    missing: list[str]  # instruments without quotes

    @property
    def fx_move(self) -> np.ndarray:
        """The rate's move since the moment before, with the price held at the anchor and the holdings of the moment's
        day (within one day: `intraday_values`' moves)."""
        return np.where(self.foreign & (self.moment > 0), self.value * self.p_anchor * (self.r - self.r_before), 0.0)

    @property
    def px_move(self) -> np.ndarray:
        """The price's move since the moment before, with the rate held at the anchor."""
        return np.where(self.moment > 0, self.value * self.r_anchor * (self.p - self.p_before), 0.0)


def _span_factors(v: Valuation, span: Span, quotes: pd.DataFrame, step: str) -> _SpanFactors | None:
    local = span.start.tzinfo
    start, end = pd.Timestamp(span.start).tz_convert("UTC"), pd.Timestamp(span.end).tz_convert("UTC")
    if end <= start:
        return None
    times = pd.date_range(start, end, freq=step).union(pd.DatetimeIndex([start, end])).unique()
    days = moment_days(times.tz_convert(local))
    rows = v.daily[((v.daily["date"] >= span.first) & (v.daily["date"] <= days.max())).to_numpy()]
    if rows.empty:
        return None

    # Each holding's anchor: its last day in the span, and the price and rate its valuation used that day.
    holding = rows.groupby(["account_id", "kind", "symbol", "currency"], dropna=False, sort=False).ngroup().to_numpy()
    dates = pd.DatetimeIndex(rows["date"])
    stamps = dates.asi8
    last = np.full(holding.max() + 1, stamps.min())
    np.maximum.at(last, holding, stamps)
    on_last = np.flatnonzero(stamps == last[holding])
    anchor = on_last[np.unique(holding[on_last], return_index=True)[1]]  # holding -> its row on that day
    anchors = rows.iloc[anchor]
    ends = (dates[anchor] + pd.Timedelta(days=1)).tz_localize(local).tz_convert("UTC")
    anchor_end = times.get_indexer(ends.where(ends < end, end))

    # The quotes of each holding, as columns of `matrix` (times x tickers).
    tickers = v.lots.drop_duplicates("symbol").set_index("symbol")["ticker"]
    price_of = anchors["symbol"].map(tickers).where(anchors["kind"] == "position").tolist()
    rate_of = [FX_TICKER.format(currency=c) if pd.notna(c) and c != "PLN" else None for c in anchors["currency"]]
    known = quotes if not quotes.empty else pd.DataFrame()
    wanted = sorted({name for name in (*price_of, *rate_of) if pd.notna(name)})
    have = known[[c for c in wanted if c in known.columns]].dropna(axis="columns", how="all")
    matrix = np.ones((len(times), 1))
    if len(have.columns):
        matrix = (have.reindex(have.index.union(times)).sort_index().ffill().reindex(times).bfill()
                  .to_numpy(dtype=float))
    where = {c: i for i, c in enumerate(have.columns)}

    # Every row at each moment of its day.
    first = days.searchsorted(dates, side="left")
    count = days.searchsorted(dates, side="right") - first
    row = np.repeat(np.arange(len(rows)), count)
    moment = np.arange(len(row)) + np.repeat(first - (np.cumsum(count) - count), count)
    previous = np.maximum(moment - 1, 0)

    def factor(names: list, column: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(at the moment, at the moment before, at the anchor's end): the quote over its anchor-end quote times the
        anchor's valuation over the day's; 1.0 throughout without quotes (the daily value)."""
        quoted = np.array([where.get(name, -1) for name in names])
        ref = np.where(quoted >= 0, matrix[anchor_end, quoted], np.nan)[holding]
        own = rows[column].to_numpy(dtype=float)
        with np.errstate(divide="ignore", invalid="ignore"):
            scale = own[anchor][holding] / own
            ok = np.isfinite(scale) & (scale > 0) & np.isfinite(ref) & (ref > 0)
            unit = np.where(ok, scale / ref, 0.0)[row]
        ok, scale, i = ok[row], scale[row], quoted[holding][row]
        return (np.where(ok, unit * matrix[moment, i], 1.0), np.where(ok, unit * matrix[previous, i], 1.0),
                np.where(ok, scale, 1.0))

    p, p_before, p_anchor = factor(price_of, "price")
    r, r_before, r_anchor = factor(rate_of, "fx")
    missing = sorted({symbol for symbol, ticker in zip(anchors["symbol"], price_of, strict=True)
                      if pd.notna(ticker) and ticker not in where})
    return _SpanFactors(rows, times, row, moment, rows["value_pln"].to_numpy(dtype=float)[row], p, p_before, p_anchor,
                        r, r_before, r_anchor, (rows["currency"] != "PLN").to_numpy()[row], missing)


def span_values(v: Valuation, span: Span, quotes: pd.DataFrame, step: str = HOURLY) -> Intraday:
    """The portfolio every `step` over `span` (D-097); see the module docstring. `quotes` as in `intraday_values`."""
    f = _span_factors(v, span, quotes, step)
    if f is None:
        return Intraday(pd.DataFrame(columns=ROW_COLUMNS))
    names = {column: f.rows[column].array.take(f.row)
             for column in ("account", "kind", "symbol", "asset_class", "currency")}
    frame = pd.DataFrame({
        "ts": f.times.tz_convert(span.start.tzinfo)[f.moment], **names,
        "value_pln": f.value * f.p * f.r, "fx_pln": np.where(f.foreign, f.value * f.r, 0.0), "px_pln": f.value * f.p,
        "rate_pln": f.value * f.r, "fx_move": f.fx_move, "px_move": f.px_move,
    })
    return Intraday(frame, f.missing)


@dataclass(frozen=True)
class SpanTotals:
    """What Portfel draws of `span_values`, summed at every moment that has rows."""

    total: pd.Series  # the value of everything
    invested: pd.Series  # without the accounts left out
    fx_move: pd.Series  # of those: what the rates alone changed since the moment before

    @property
    def fx_part(self) -> pd.Series:
        """As `Intraday.fx_part`, of `invested`."""
        return self.fx_move.cumsum()

    def restated(self, factor: pd.Series) -> SpanTotals:
        """In today's złoty ("Po inflacji", D-058): each moment by the factor of its day."""
        def real(series: pd.Series) -> pd.Series:
            return series * factor.reindex(moment_days(series.index)).fillna(1.0).to_numpy()

        return SpanTotals(real(self.total), real(self.invested), real(self.fx_move))


def span_totals(v: Valuation, span: Span, quotes: pd.DataFrame, step: str = HOURLY, *,
                leave_out: frozenset[str] = frozenset()) -> SpanTotals:
    """The sums of `span_values`, also without the accounts (aliases) in `leave_out`, and without laying out the rows:
    1T and 1M on every new price (D-111). A new price rescales the hours of every day an instrument was held, so there
    are no older hours to keep."""
    f = _span_factors(v, span, quotes, step)
    if f is None:
        empty = pd.Series(dtype=float, index=pd.DatetimeIndex([], tz=span.start.tzinfo, name="ts"))
        return SpanTotals(empty, empty, empty)
    moments = f.times.tz_convert(span.start.tzinfo).rename("ts")

    def summed(amounts: np.ndarray, keep: np.ndarray | None = None) -> pd.Series:
        # Summed as `Intraday` sums its rows, so to the last bit: a return of zero must not turn into "+0,00%".
        moment, amounts = (f.moment, amounts) if keep is None else (f.moment[keep], amounts[keep])
        sums = pd.Series(amounts).groupby(moment).sum()
        return pd.Series(sums.to_numpy(), index=moments[sums.index])

    value = f.value * f.p * f.r
    left = ~f.rows["account"].isin(leave_out).to_numpy()
    keep = None if left.all() else left[f.row]
    total = summed(value)
    return SpanTotals(total, total if keep is None else summed(value, keep), summed(f.fx_move, keep))
