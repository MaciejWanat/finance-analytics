"""The portfolio against the S&P 500 (D-080, D-090, D-169): "Czy pobiłeś giełdę?".

The comparison is a shadow portfolio: on the first day of the period it holds the S&P 500 worth exactly what the
portfolio was worth, and every later deposit buys the index (a withdrawal sells it) on the day it happened. The index
is the total-return one (dividends reinvested).

On Portfel (`against_index`, within one day `day_against_index`) the shadow takes on the portfolio's own currency mix
(D-090): currency moves count the same on both sides, so the gap is about the investments alone.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

import pandas as pd

from finance_analytics.market.hours import NEW_YORK, OPEN, closing_time, last_opened_session, session_of
from finance_analytics.portfolio.intraday import pinned

BENCHMARK_TICKER = "^SP500TR"  # S&P 500 Total Return (USD) on Yahoo
BENCHMARK_CURRENCY = "USD"
# Within one day (1D) the price index: Yahoo has no 5-minute bars of the total-return one, and a day's dividends
# are too small to matter (D-091).
INTRADAY_TICKER = "^GSPC"
AT_CLOSE = timedelta(minutes=10)  # a quote this close to the end of a session, or later, is its close
Lookup = Callable[[str, datetime], tuple[datetime, float] | None]  # `market.intraday.quote_lookup`


def index_in_pln(close: pd.Series, fx: pd.Series, calendar: pd.DatetimeIndex) -> pd.Series:
    """The index level in PLN on every day of `calendar`: the last close times the last NBP rate, carried over
    weekends and holidays. NaN before the first close or rate, and after the last close: a day the index has not
    closed yet is not compared, or the portfolio's live move would count against a level that stood still."""
    def daily(series: pd.Series) -> pd.Series:
        series = series[~series.index.duplicated(keep="last")].sort_index()
        return series.reindex(series.index.union(calendar)).ffill().reindex(calendar)
    level = daily(close) * daily(fx)
    return level[calendar <= close.index.max()].reindex(calendar) if len(close) else level


def index_in_own_currency(close: pd.Series, calendar: pd.DatetimeIndex) -> pd.Series:
    """The index level in its own currency (USD) on every day of `calendar`, carried like `index_in_pln`."""
    return index_in_pln(close, pd.Series(1.0, index=close.index), calendar)


@dataclass(frozen=True)
class IndexToNow:
    level: pd.Series  # the total-return index in dollars, by day; NaN after the last day it is known for
    quoted: bool  # the last level comes from quotes of the price index, not from a close


def index_to_now(close: pd.Series, unconfirmed: Collection[pd.Timestamp], lookup: Lookup | None,
                 calendar: pd.DatetimeIndex, now: datetime) -> IndexToNow:
    """The total-return index on every day of `calendar`, up to `now` where the saved quotes allow it (D-167).

    Yahoo gives that index once a day, after the close, while the portfolio moves with live prices. So the sessions
    since its last final close move by the price index (`INTRADAY_TICKER`, D-091), whose quotes are saved with those of
    the holdings: level = last close × price / price at that close. The dividends of those few days are left out.

    `lookup`: the saved quotes; None when the holdings are not valued at live prices (offline), so the index does not
    move either: only its saved closes count. `close`: those closes; `unconfirmed`: the days whose close is not final
    (D-130), e.g. fetched during the session: the quotes come first there, and without them the saved price stands, as
    for the holdings.

    A finished session counts with a quote from its end; today's with any quote received today, like the live prices of
    the holdings (`live.read_live`). The first session without either ends the comparison: against a level that stood
    still the portfolio's moves would count alone (D-080). After the last session opened so far the index does stand
    still, so its level holds until the next one opens: over the night, a weekend or a holiday."""
    final = close[~close.index.isin(list(unconfirmed))]
    if final.empty:
        return IndexToNow(index_in_own_currency(close, calendar), quoted=False)
    base, latest, today = final.index[-1], last_opened_session(now), now.astimezone().date()

    def at_close(day: date) -> float | None:
        following = datetime.combine(session_of(day + timedelta(days=1)), OPEN, tzinfo=NEW_YORK)
        quote = lookup(INTRADAY_TICKER, min(now, following - timedelta(minutes=1)))
        ended = datetime.combine(day, closing_time(day), tzinfo=NEW_YORK)
        return quote[1] if quote is not None and quote[0] >= ended - AT_CLOSE else None

    def so_far(day: date) -> float | None:
        if day != today:
            return at_close(day)
        quote = lookup(INTRADAY_TICKER, now)
        return quote[1] if quote is not None and quote[0].astimezone().date() == today else None

    levels, quoted = close[close.index <= base].to_dict(), False
    day, bought_at = session_of(base.date() + timedelta(days=1)), None
    if day <= latest and lookup is not None:
        bought_at = at_close(base.date())
    while day <= latest:
        price, stamp = so_far(day) if bought_at else None, pd.Timestamp(day)
        if price:
            levels[stamp], quoted = float(close[base]) * price / bought_at, True
        elif stamp in close.index:
            levels[stamp], quoted = float(close[stamp]), False
        else:
            break
        day = session_of(day + timedelta(days=1))
    known = pd.Series(levels, dtype=float).sort_index()
    if day > latest and calendar[-1] > known.index[-1]:
        known.loc[calendar[-1]] = known.iloc[-1]
    return IndexToNow(index_in_own_currency(known, calendar), quoted)


@dataclass(frozen=True)
class Comparison:
    gap: pd.Series  # portfolio value − shadow value, by day from `start` (0 there without `opening`)
    shadow: pd.Series  # the shadow portfolio's value, by day
    growth: pd.Series  # what one złoty put into the shadow on the first day is worth, by day: its TWR is growth − 1
    own_return: float  # the portfolio's chained return over the period, without currency moves when they are taken out
    index_return: float  # the index's own change over the period, in the currency of `index_level`

    @property
    def beaten(self) -> bool:
        return float(self.gap.iloc[-1]) > 0.005  # more than rounding noise: half a grosz


def compare(total: pd.Series, flows: pd.Series, index_level: pd.Series, start: pd.Timestamp,
            fx_daily: pd.Series | None = None, opening: float | None = None) -> Comparison | None:
    """The portfolio against a shadow portfolio in the index, from `start` to the last day of `total` that the index
    has a close for.

    `flows`: deposits (+) and withdrawals (−) in PLN, indexed by date; a flow on day d is in the value of day d, so
    the shadow buys at that day's close. Flows on `start` itself are part of the starting value, as in the period
    result. None when the index has no level on `start` (not downloaded that far back).

    `fx_daily`: the portfolio's currency effect in PLN by day (`attribution.daily_sources()["fx"]`). When given,
    `index_level` is the index in its own currency and the shadow takes on the portfolio's currency mix (D-090): each
    day it grows by the index's own return and by the portfolio's currency return, `fx / value the day before`. The
    same currency moves then hit both sides, so the gap shows the choice of investments alone, not the luck of the
    exchange rates. Without it, `index_level` is the index in PLN and the shadow carries the dollar (D-080).

    `opening`: the money both start with, when it is not the value on `start`: on the first day of the history the
    first deposit, so that day's result is in the gap like any later deposit's (`returns.opening_capital`, D-126).
    """
    level = index_level.reindex(total.index)
    last = level.last_valid_index()
    total = total[(total.index >= start) & (total.index <= last)] if last is not None else total.iloc[:0]
    if total.empty:
        return None
    total = total.astype(float)
    level = level.reindex(total.index)
    if pd.isna(level.iloc[0]) or level.iloc[0] <= 0:
        return None
    level = level.ffill()
    flows = pd.Series(flows.to_numpy(dtype=float), index=pd.DatetimeIndex(flows.index))  # also when empty
    in_window = flows[(flows.index > start) & (flows.index <= total.index[-1])]
    flow = in_window.groupby(level=0).sum().reindex(total.index, fill_value=0.0)
    flow.iloc[0] = 0.0
    before = total.shift(1)
    if fx_daily is not None:
        fx = fx_daily.reindex(total.index).fillna(0.0)
        fx_return = (fx / before).where(before > 0, 0.0).fillna(0.0)
        fx_return.iloc[0] = 0.0
    else:
        fx_return = pd.Series(0.0, index=total.index)
    # Growth of one złoty in the shadow, from the first day: the index's own move times the currency move. A
    # deposit on day d buys at that day's close, so the shadow is growth × (start value + Σ flow_k / growth_k).
    growth = (level / level.iloc[0]) * (1 + fx_return).cumprod()
    first = float(total.iloc[0]) if opening is None else opening
    shadow = growth * (first + (flow / growth).cumsum())
    # The portfolio's own return on the same terms: each day's change without the flow, less the currency move.
    daily = ((total - flow) / before).where(before > 0, 1.0).fillna(1.0)
    if first > 0:
        daily.iloc[0] = float(total.iloc[0]) / first  # 1 unless `opening` is given
    own = float((daily / (1 + fx_return)).prod() - 1)
    return Comparison(gap=total - shadow, shadow=shadow, growth=growth, own_return=own,
                      index_return=float(level.iloc[-1] / level.iloc[0] - 1))


@dataclass(frozen=True)
class DayComparison:
    """The 1D counterpart of `Comparison` (D-091): every 5 minutes within the day."""

    shadow: pd.Series  # the shadow's value at the moments of the day, starting with the portfolio's first point
    growth: pd.Series  # the shadow's value over its first one at the same moments (deposits within a day stay put)
    index_return: float  # the index's own move since the window start, in dollars

    def gap(self, curve: pd.Series) -> pd.Series:
        """The portfolio's value minus the shadow's, at the same moments (0 at the window start)."""
        return curve - self.shadow.reindex(curve.index)


def compare_day(curve: pd.Series, index_quotes: pd.Series, fx_part: pd.Series) -> DayComparison | None:
    """The shadow within one day, with the portfolio's currency mix as in `compare(..., fx_daily=)`.

    It starts with the portfolio's value at the window start, the first point of `curve` (`Intraday.total`), not
    with the daily close: that first point already holds the rates and prices of the window start, and the move
    from yesterday's NBP rate to it is currency luck the comparison leaves out. Then it moves by the index's own
    return since the window start times the portfolio's currency return, `fx_part / curve[0]`. The day's deposits
    are in the curve all day (the holdings at the end of the day), so they are in the shadow too.

    `index_quotes`: UTC moments x price of `INTRADAY_TICKER`, including the days before (its last price before the
    window, so a day before the US open starts from the previous close). `fx_part`: the portfolio's currency gain
    since the window start (`Intraday.fx_part`), at the moments of `curve`. None without a quote at or before the
    window start, or without a positive first value.
    """
    quotes = index_quotes.dropna()
    quotes = quotes[quotes > 0]
    if curve.empty or quotes.empty or fx_part.empty or float(curve.iloc[0]) <= 0:
        return None
    first = float(curve.iloc[0])
    moments = curve.index
    level = quotes.reindex(quotes.index.union(moments.tz_convert("UTC"))).sort_index().ffill()
    level = pd.Series(level.reindex(moments.tz_convert("UTC")).to_numpy(), index=moments)
    if pd.isna(level.iloc[0]):
        return None
    level = level.ffill()
    growth = (level / level.iloc[0]) * (1 + fx_part.reindex(moments).fillna(0.0).astype(float) / first)
    return DayComparison(shadow=first * growth, growth=growth, index_return=float(level.iloc[-1] / level.iloc[0] - 1))


# ------------------------------------------------------------------------------------ the tile's answer (D-169)


@dataclass(frozen=True)
class Verdict:
    """How the investments did against the same money in the S&P 500, held in the portfolio's own currencies."""

    gap: pd.Series  # the portfolio's value minus the shadow's in PLN, by day or moment
    growth: pd.Series  # the return of the shadow since the start, plus 1; deposits do not move it
    own_return: float  # the portfolio's return without currency moves
    index_return: float  # the index's own return, in dollars

    @property
    def last(self) -> float:
        return float(self.gap.iloc[-1])

    @property
    def beaten(self) -> bool:
        return self.last > 0.005  # more than rounding noise: half a grosz

    def restated(self, factor: pd.Series) -> Verdict:
        """In today's złoty ("Po inflacji"): the comparison itself is nominal, as the index is (D-080, D-127). `factor`:
        by the days or moments of `gap`."""
        factor = factor.reindex(self.gap.index).fillna(1.0)
        return replace(self, gap=self.gap * factor, growth=self.growth * factor / float(factor.iloc[0]))


def against_index(total: pd.Series, flows: pd.Series, index_usd: pd.Series, start: pd.Timestamp, *,
                  fx_daily: pd.Series, opening: float, close: float | None = None) -> Verdict | None:
    """The portfolio in PLN against the index in the portfolio's currency mix from `start` on, by day or by moment.

    `total`, `flows`, `fx_daily`: as in `compare`. `index_usd`: the index in dollars, on the index of `total`.
    `opening`: the money both start with. None as in `compare`.

    Over moments the first one is not the close the period is measured from: the market rates have moved since the NBP
    rates of that close. `close` is the portfolio's value at that close. That move is currency luck, so the shadow has
    it too: the gap starts at zero, and `growth` includes it, starting from the close (`pinned`, like the portfolio's
    own curve, D-097).
    """
    at_start = float(total.asof(start))
    close = at_start if close is None else close
    vs = compare(total, flows, index_usd, start, fx_daily=fx_daily, opening=at_start - (close - opening))
    if vs is None:
        return None
    since_close = at_start / close if close > 0 else 1.0
    return Verdict(gap=vs.gap, growth=pinned(vs.growth * since_close, 1.0), own_return=vs.own_return,
                   index_return=vs.index_return)


def day_against_index(curve: pd.Series, index_quotes: pd.Series, fx_part: pd.Series, *, opening: float,
                      paid: float) -> Verdict | None:
    """`against_index` within one day, every 5 minutes (D-091).

    `curve`, `index_quotes`, `fx_part`: as in `compare_day`. `opening`: the portfolio's value at the close the day is
    measured from; `paid`: the day's deposits, held all day in the curve and so in the shadow. As in the portfolio's own
    curve, the move from that close to the first moment is in the shadow's growth. None without quotes of the index at
    the window start."""
    vs = compare_day(curve, index_quotes, fx_part)
    if vs is None:
        return None
    own = (float(curve.iloc[-1]) / float(curve.iloc[0])) / (1 + float(fx_part.iloc[-1]) / float(curve.iloc[0])) - 1
    growth = (vs.shadow - paid) / opening if opening > 0 else vs.growth
    return Verdict(gap=vs.gap(curve), growth=growth, own_return=own, index_return=vs.index_return)
