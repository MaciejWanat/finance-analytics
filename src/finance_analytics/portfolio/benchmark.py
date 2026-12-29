"""The portfolio against the S&P 500 (D-080, D-166): "Czy pobiłeś giełdę?".

The comparison is a shadow portfolio: on the first day of the period it holds the S&P 500 worth exactly what the
portfolio was worth, and every later deposit buys the index (a withdrawal sells it) on the day it happened. The index
is the total-return one (dividends reinvested).

On Portfel (`against_index`, within one day `day_against_index`) the shadow is worth what the index was worth in PLN,
the dollar included: the gap is how much more or less money the investor would have. A second shadow, which takes on
the portfolio's own currency mix (D-090), splits that gap in two: against it currency moves count the same on both
sides, so what is left is the choice of investments; the rest of the gap comes from not holding everything in dollars.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import pandas as pd

from finance_analytics.market.hours import NEW_YORK, OPEN, closing_time, last_opened_session, session_of
from finance_analytics.portfolio.intraday import pinned

BENCHMARK_TICKER = "^SP500TR"  # S&P 500 Total Return (USD) on Yahoo
BENCHMARK_CURRENCY = "USD"
# Within one day (1D) the price index: Yahoo has no 5-minute bars of the total-return one, and a day's dividends
# are too small to matter (D-091).
INTRADAY_TICKER = "^GSPC"
DOLLAR_TICKER = "USDPLN=X"  # the dollar at market rates, within a day and every hour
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


def compare_day(curve: pd.Series, index_quotes: pd.Series, fx_part: pd.Series, *, dollar: pd.Series | None = None,
                first: float | None = None) -> DayComparison | None:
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

    `dollar` (PLN per dollar at the moments of `curve`): the shadow then carries the dollar instead of the portfolio's
    currencies. `first`: what it holds at the window start, when it is not the portfolio's value.
    """
    quotes = index_quotes.dropna()
    quotes = quotes[quotes > 0]
    if curve.empty or quotes.empty or fx_part.empty or float(curve.iloc[0]) <= 0:
        return None
    first = float(curve.iloc[0]) if first is None else first
    moments = curve.index
    level = quotes.reindex(quotes.index.union(moments.tz_convert("UTC"))).sort_index().ffill()
    level = pd.Series(level.reindex(moments.tz_convert("UTC")).to_numpy(), index=moments)
    if pd.isna(level.iloc[0]):
        return None
    level = level.ffill()
    if dollar is not None:
        currency = dollar.reindex(moments) / float(dollar.iloc[0])
    else:
        currency = 1 + fx_part.reindex(moments).fillna(0.0).astype(float) / first
    growth = (level / level.iloc[0]) * currency
    return DayComparison(shadow=first * growth, growth=growth, index_return=float(level.iloc[-1] / level.iloc[0] - 1))


# ------------------------------------------------------------------------------------ the tile's answer (D-166)


@dataclass(frozen=True)
class Verdict:
    """How the investments did against the same money in the S&P 500, in PLN with the dollar included."""

    gap: pd.Series  # the portfolio's value minus the shadow's in PLN, by day or moment
    choice: float  # the part of the last gap that comes from the choice of investments: currencies count the same
    growth: pd.Series  # the return of the shadow since the start, plus 1; deposits do not move it
    own_return: float  # the portfolio's return without currency moves
    index_return: float  # the index's own return, in dollars

    @property
    def last(self) -> float:
        return float(self.gap.iloc[-1])

    @property
    def currency(self) -> float:
        """The rest of the gap: what the portfolio's currencies gave more or less than the dollar."""
        return self.last - self.choice

    @property
    def beaten(self) -> bool:
        return self.last > 0.005  # more than rounding noise: half a grosz

    def restated(self, factor: pd.Series) -> Verdict:
        """In today's złoty ("Po inflacji"): the comparison itself is nominal, as the index is (D-080, D-127). `factor`:
        by the days or moments of `gap`."""
        factor = factor.reindex(self.gap.index).fillna(1.0)
        return Verdict(gap=self.gap * factor, choice=self.choice * float(factor.iloc[-1]),
                       growth=self.growth * factor / float(factor.iloc[0]), own_return=self.own_return,
                       index_return=self.index_return)


def rate_path(quotes: pd.Series, moments: pd.DatetimeIndex, at_end: float) -> pd.Series | None:
    """PLN per unit of a currency at `moments` (aware), the way the holdings in it are valued (`portfolio.intraday`):
    the market rate's moves, ending at `at_end`, the rate of the last day's valuation. `quotes`: UTC moments x rate.
    None without quotes or without that rate."""
    quotes = quotes.dropna()
    quotes = quotes[quotes > 0]
    if quotes.empty or not len(moments) or not at_end > 0:
        return None
    times = moments.tz_convert("UTC")
    path = quotes.reindex(quotes.index.union(times)).ffill().reindex(times).bfill().to_numpy(dtype=float)
    return pd.Series(path / path[-1] * at_end, index=moments)


def against_index(total: pd.Series, flows: pd.Series, index_usd: pd.Series, dollar: pd.Series, start: pd.Timestamp, *,
                  fx_daily: pd.Series, opening: float, close: float | None = None,
                  dollar_close: float | None = None) -> Verdict | None:
    """The portfolio against the index in PLN from `start` on, by day or by moment (D-166).

    `total`, `flows`, `fx_daily`: as in `compare`. `index_usd`: the index in dollars; `dollar`: PLN per dollar, both on
    the index of `total`. `opening`: the money both start with. None as in `compare`.

    Over moments the first one is not the close the period is measured from: the market rate has moved since the NBP
    rate of that close. `close` and `dollar_close` are the portfolio's value and the dollar at that close. The shadow
    is bought then, so it carries the dollar's move since, as the portfolio's value carries that of its own currencies;
    the gap is drawn from the close (`pinned`, like the portfolio's own curve, D-097) and ends where it ends.
    """
    first = float(total.asof(start)) if close is None else close
    bought_at = float(dollar.asof(start)) if dollar_close is None else dollar_close
    at_start = float(dollar.asof(start))
    if not (bought_at > 0 and at_start > 0):  # no rate of the dollar then (NaN included)
        return None
    mix = compare(total, flows, index_usd, start, fx_daily=fx_daily,
                  opening=float(total.asof(start)) - (first - opening))
    since_close = at_start / bought_at
    plain = compare(total, flows, index_usd * dollar, start, opening=opening * since_close)
    if mix is None or plain is None:
        return None
    return Verdict(gap=pinned(plain.gap, first - opening), choice=float(mix.gap.iloc[-1]),
                   growth=pinned(plain.growth * since_close, 1.0), own_return=mix.own_return,
                   index_return=mix.index_return)


def day_against_index(curve: pd.Series, index_quotes: pd.Series, dollar: pd.Series | None, fx_part: pd.Series, *,
                      opening: float, paid: float, dollar_close: float) -> Verdict | None:
    """`against_index` within one day, every 5 minutes (D-091, D-166).

    `curve`, `index_quotes`, `fx_part`: as in `compare_day`; `dollar`: `rate_path` at the moments of `curve`. `opening`:
    the portfolio's value at the close the day is measured from, and `dollar_close` the dollar then; `paid`: the day's
    deposits, held all day in the curve and so in the shadow. As in the portfolio's own curve, the move from that close
    to the first moment is in it. None without quotes of the index or the dollar at the window start."""
    if dollar is None or curve.empty or not dollar_close > 0:
        return None
    mix = compare_day(curve, index_quotes, fx_part)
    first = opening * float(dollar.iloc[0]) / dollar_close + paid
    plain = compare_day(curve, index_quotes, fx_part, dollar=dollar, first=first)
    if mix is None or plain is None:
        return None
    own = (float(curve.iloc[-1]) / float(curve.iloc[0])) / (1 + float(fx_part.iloc[-1]) / float(curve.iloc[0])) - 1
    growth = (plain.shadow - paid) / opening if opening > 0 else plain.growth
    return Verdict(gap=plain.gap(curve), choice=float(mix.gap(curve).iloc[-1]), growth=growth, own_return=own,
                   index_return=mix.index_return)
