"""ETFs listed in Europe priced by their US twins after Europe closes: "Estymacja z USA" (D-113).

An ETF on a US or global index bought in London or on Xetra stands still from its exchange's close until the next
open, while the US session goes on. Its estimated price then follows a US ETF on the same index, its twin:

    price(t) = last price x twin(t) / twin(close)
               x USD/PLN(t) / USD/PLN(close) / (currency/PLN(t) / currency/PLN(close))

with `close` the close of the session the last price comes from. The currency part turns the twin's dollars into the
ETF's currency; it is 1 for an ETF priced in dollars or hedged to its currency. During that session the real price
stands, so the estimate meets it again at every open.

The estimate is a layer over the valuation, like live quotes (D-071): past days get a factor per ETF
(`past_factors`, `apply_factors`), today gets a price (`prices_now`, handed over as a live price), and the quotes of
the 1D, 1T and 1M curves are corrected by the same rule (`estimated_quotes`). Where a quote is missing the factor is 1:
the real price stays. The exception is a European close before the US opens (London on 24 and 31 December): a twin that
does not trade in the pre-market is then followed from its first price of the US session (D-132). Pure functions of
their inputs.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, tzinfo

import numpy as np
import pandas as pd

from finance_analytics.market.hours import US, Exchange, last_close, us_day
from finance_analytics.market.settlement import market_of
from finance_analytics.portfolio.valuation import Valuation, symbol_tickers

Lookup = Callable[[str, datetime], tuple[datetime, float] | None]  # `market.intraday.quote_lookup`

FX_TICKER = "{currency}PLN=X"
TWIN_CURRENCY = "USD"
# The quote that stands for the price at a close may be this much older: past 10 days only full and half hours are
# kept (D-097). Anything older means the moment was not covered, and a guess from it would be a wrong move.
SLACK = timedelta(minutes=90)
KEPT_DAYS = 40  # how long quotes within a day are kept (`market.intraday.KEEP`)


@dataclass(frozen=True)
class Twin:
    """An ETF listed in Europe and the US ETF it follows after the close."""

    symbol: str  # XTB symbol
    ticker: str  # its Yahoo ticker
    currency: str  # of its price
    twin: str  # Yahoo ticker of the US ETF
    hedged: bool = False  # to its currency: the dollar does not move it

    @property
    def exchange(self) -> Exchange:
        return market_of(self.symbol).exchange

    @property
    def rates(self) -> list[tuple[str, int]]:
        """The FX quotes that turn the twin's move into the ETF's currency: (ticker, +1 multiplied or -1 divided)."""
        if self.hedged or self.currency == TWIN_CURRENCY:
            return []
        own = [] if self.currency == "PLN" else [(FX_TICKER.format(currency=self.currency), -1)]
        return [(FX_TICKER.format(currency=TWIN_CURRENCY), 1), *own]


def _day_end(day: pd.Timestamp, zone: tzinfo) -> datetime:
    return datetime.combine((day + pd.Timedelta(days=1)).date(), datetime.min.time(), tzinfo=zone)


def _move(lookup: Lookup, ticker: str, since: datetime, until: datetime) -> float | None:
    """price(until) / price(since); None when the price at `since` is not known."""
    start = lookup(ticker, since)
    if start is None or since - start[0] > SLACK or start[1] <= 0:
        return None
    end = lookup(ticker, until)
    return end[1] / start[1] if end else None


def _first_quote(lookup: Lookup, ticker: str, since: datetime, until: datetime) -> float | None:
    """The first price of the US session after `since`, for a `since` outside one; None when it is not known (D-132)."""
    status = US.status(since)
    if status.phase == "open":  # the twin was trading then: its quotes were not saved
        return None
    moment = status.next_open
    while moment <= min(until, status.next_open + SLACK):
        quote = lookup(ticker, moment)
        if quote is not None and quote[0] >= status.next_open:
            return quote[1]
        moment += timedelta(minutes=1)  # quotes are kept by the minute
    return None


def price_factor(twin: Twin, seen: datetime, until: datetime, lookup: Lookup) -> float:
    """Estimated over real price of the ETF. `seen`: when its last price was the market's; `until`: the last moment
    whose US price counts."""
    since = twin.exchange.session_close(seen)
    if until <= since:  # that session still runs, or the US has not traded since it ended
        return 1.0
    market = _move(lookup, twin.twin, since, until)
    if market is None:
        first = _first_quote(lookup, twin.twin, since, until)
        if first is None:
            return 1.0
        market = lookup(twin.twin, until)[1] / first
    currency = 1.0
    for ticker, power in twin.rates:
        rate = _move(lookup, ticker, since, until)
        if rate is None:  # half of a currency move would be worse than none
            return market
        currency *= rate**power
    return market * currency


def past_factors(twins: Iterable[Twin], days: pd.DatetimeIndex, priced: Mapping[str, pd.DatetimeIndex], zone: tzinfo,
                 lookup: Lookup) -> pd.DataFrame:
    """Day x ticker: estimated over real price at the end of each past day (`zone`: the user's), with the US prices of
    the last close before it, as a held US instrument is valued. `priced`: the days each ETF has a saved close for, in
    order; a day without one carries the price of the day before, so it is corrected from that day's close. Days without
    a single correction are left out."""
    table = {}
    for twin in twins:
        own = priced.get(twin.ticker, pd.DatetimeIndex([]))
        table[twin.ticker] = [
            price_factor(twin, _day_end(own[i - 1], zone), last_close(_day_end(day, zone)), lookup) if i else 1.0
            for day, i in zip(days, own.searchsorted(days, side="right"), strict=True)
        ]
    frame = pd.DataFrame(table, index=days, dtype=float)
    return frame[(frame != 1.0).any(axis=1)] if len(frame.columns) else frame


def prices_now(twins: Iterable[Twin], now: datetime, live: Mapping[str, float],
               last: Mapping[str, tuple[pd.Timestamp, float]], lookup: Lookup) -> dict[str, float]:
    """Today's estimated price of each ETF. `live`: today's live prices; `last`: the last saved close (day, price).

    The ETF's own price is the newest one saved today, which may be newer than the last live quote (the app was closed
    when Europe closed), else the last close. US prices of today count, and before the first one the last regular close.
    Today is New York's: the post-market from midnight to 2:00 in Warsaw is still the day before's, and on a Saturday it
    would make a session of a day without one (D-125)."""
    local = now.astimezone()
    midnight, prices = local.replace(hour=0, minute=0, second=0, microsecond=0), {}
    for twin in twins:
        saved = lookup(twin.ticker, now)
        if saved is not None and saved[0] >= midnight:
            seen, own = saved
        elif twin.ticker in live:
            seen, own = now, live[twin.ticker]
        elif twin.ticker in last:
            seen, own = min(_day_end(last[twin.ticker][0], local.tzinfo), now), last[twin.ticker][1]
        else:  # never priced: there is nothing to correct
            continue
        if now < twin.exchange.session_close(seen):  # in session: reality, to the last digit
            own = live.get(twin.ticker, own)
        us = lookup(twin.twin, now)
        until = now if us is not None and us_day(us[0]) >= local.date() else last_close(now)
        prices[twin.ticker] = float(own) * price_factor(twin, seen, until, lookup)
    return prices


def apply_factors(v: Valuation, factors: pd.DataFrame) -> Valuation:
    """`v` with the prices of past days corrected (`past_factors`). Nothing in `v` changes: it is shared."""
    if factors.empty or v.daily.empty:
        return v
    daily = v.daily
    rows = np.flatnonzero((daily["date"] >= factors.index[0]).to_numpy())  # a few weeks of the history (D-111)
    recent = daily.iloc[rows]
    tickers = recent["symbol"].map(symbol_tickers(v)).where(recent["kind"] == "position")
    row = factors.index.get_indexer(recent["date"])
    column = factors.columns.get_indexer(tickers)
    known = (row >= 0) & (column >= 0) & recent["priced"].to_numpy(dtype=bool)
    factor = np.where(known, factors.to_numpy()[row, column], 1.0)
    columns = {}
    for name in ("price", "value_local", "value_pln"):
        columns[name] = daily[name].to_numpy(dtype=float, copy=True)
        columns[name][rows] *= factor
    aligned = factors.reindex(index=v.prices.index, columns=v.prices.columns).fillna(1.0)
    return replace(v, daily=daily.assign(**columns), prices=v.prices * aligned)


def _session_closes(exchange: Exchange, seen: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """`Exchange.session_close` of every moment (UTC)."""
    days = pd.date_range(seen.min().normalize() - pd.Timedelta(days=12), seen.max().normalize(), freq="D")
    sessions = [day.date() for day in days if exchange.is_trading_day(day.date())]

    def moments(at: Callable[[date], time]) -> pd.DatetimeIndex:
        return pd.DatetimeIndex([pd.Timestamp(datetime.combine(day, at(day), tzinfo=exchange.tz)).tz_convert("UTC")
                                 for day in sessions])

    opened = moments(lambda _: exchange.opens).searchsorted(seen, side="right") - 1
    return moments(exchange.closes)[opened]


def _moves(quotes: pd.Series, since: pd.DatetimeIndex, times: pd.DatetimeIndex, *, twin: bool = False) -> np.ndarray:
    """`_move` of every moment; NaN where it is not known. `quotes` without gaps and not empty. `twin`: with the first
    quote of the US session where there is none at `since` (`_first_quote`)."""
    stamps, prices = quotes.index, quotes.to_numpy(dtype=float)
    start, end = stamps.searchsorted(since, side="right") - 1, stamps.searchsorted(times, side="right") - 1
    known = (start >= 0) & np.asarray(since - stamps[np.maximum(start, 0)] <= SLACK)
    if twin and not known.all():
        for moment in since[~known].unique():  # a handful: one per European session
            status = US.status(moment.to_pydatetime())
            first = stamps.searchsorted(pd.Timestamp(status.next_open), side="left")
            if status.phase == "open" or first == len(stamps) or stamps[first] - status.next_open > SLACK:
                continue
            late = np.asarray(since == moment) & ~known & np.asarray(times >= stamps[first])
            start[late], known[late] = first, True
    return np.where(known, prices[end] / prices[np.maximum(start, 0)], np.nan)


def estimated_quotes(quotes: pd.DataFrame, twins: Iterable[Twin]) -> pd.DataFrame:
    """The saved quotes (UTC moments x tickers, `market.intraday.read_intraday`) with the European ETFs' own ones
    replaced by the estimate at every moment. The same rule as `price_factor`; the frame given stays as it is."""
    estimated = {}
    for twin in twins:
        needed = [twin.ticker, twin.twin, *(ticker for ticker, _ in twin.rates)]
        series = {t: quotes[t].dropna() for t in needed if t in quotes.columns}
        if any(series.get(t) is None or series[t].empty for t in (twin.ticker, twin.twin)):
            continue
        own = series[twin.ticker]
        times = quotes.index[quotes.index >= own.index[0]]
        at = own.index.searchsorted(times, side="right") - 1
        since = _session_closes(twin.exchange, own.index[at])
        factor = _moves(series[twin.twin], since, times, twin=True)
        currency = np.ones(len(times))
        for ticker, power in twin.rates:
            rate = series.get(ticker)
            currency = currency * (_moves(rate, since, times)**power if rate is not None and len(rate) else np.nan)
        factor = np.where(np.isnan(currency), factor, factor * currency)
        factor = np.where(np.isnan(factor) | np.asarray(times <= since), 1.0, factor)
        estimated[twin.ticker] = pd.Series(own.to_numpy(dtype=float)[at] * factor, index=times)
    return quotes.assign(**estimated) if estimated else quotes
