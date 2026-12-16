"""When a trade settles, from each market's rules alone: no network, no data (D-110).

A sale belongs to the tax year in which it settles, not the one in which it was ordered (art. 17 ust. 1ab of the
Polish PIT act: the income arises when the ownership of the shares passes to the buyer). So the last day to sell
"this year" comes before 31 December and differs between markets.

- USA: one business day after the trade (T+1) since 28 May 2024, two before; the days of the US exchanges.
- Warsaw: T+2; KDPW settles nothing on the days without a session, 31 December included.
- London: T+2 on the business days of England; 24 and 31 December are ordinary settlement days.
- Germany and every other market: T+2 on the days of the euro payment system (TARGET), which works on 24 and
  31 December although Xetra does not trade then.

Europe moves to T+1 on 11 October 2027. Older cycles (T+3) end before the history this app deals with.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cache

from finance_analytics.market.hours import EXCHANGES, Exchange, gpw_holidays, london_holidays, us_holidays
from finance_analytics.portfolio.bonds import easter_sunday

US_T1 = date(2024, 5, 28)
EUROPE_T1 = date(2027, 10, 11)


@cache
def target_holidays(year: int) -> frozenset[date]:
    """Weekdays and weekends alike: the closing days of the euro payment system."""
    easter = easter_sunday(year)
    return frozenset({date(year, 1, 1), easter - timedelta(days=2), easter + timedelta(days=1), date(year, 5, 1),
                      date(year, 12, 25), date(year, 12, 26)})


@dataclass(frozen=True)
class Market:
    exchange: Exchange  # where it trades: its sessions and closing time
    holidays: Callable[[int], frozenset[date]]  # weekdays without settlement
    t1_from: date  # trades from this day on settle after one business day, earlier ones after two

    def settles(self, day: date) -> bool:
        return day.weekday() < 5 and day not in self.holidays(day.year)


_US, _LONDON, _GERMANY, _WARSAW = EXCHANGES
MARKETS = {
    "US": Market(_US, us_holidays, US_T1),
    "UK": Market(_LONDON, london_holidays, EUROPE_T1),
    "DE": Market(_GERMANY, target_holidays, EUROPE_T1),
    "PL": Market(_WARSAW, gpw_holidays, EUROPE_T1),
}


def market_of(symbol: str) -> Market:
    """The market of an XTB symbol by its suffix; an unknown one counts as a euro market."""
    return MARKETS.get(str(symbol).rsplit(".", 1)[-1], MARKETS["DE"])


def settlement_day(symbol: str, trade_day: date) -> date:
    """The day a trade made on `trade_day` settles."""
    market = market_of(symbol)
    left = 1 if trade_day >= market.t1_from else 2
    day = trade_day
    while left:
        day += timedelta(days=1)
        if market.settles(day):
            left -= 1
    return day


def tax_year_of(symbol: str, trade_day: date) -> int:
    """The tax year a sale made on `trade_day` belongs to."""
    if (trade_day.month, trade_day.day) < (12, 20):  # nothing settles that long: the common case, kept cheap
        return trade_day.year
    return settlement_day(symbol, trade_day).year


@cache
def _last_sale(suffix: str, year: int) -> date:
    symbol = f"X.{suffix}"
    exchange = market_of(symbol).exchange
    day = date(year, 12, 31)
    while not exchange.is_trading_day(day) or settlement_day(symbol, day).year > year:
        day -= timedelta(days=1)
    return day


def last_sale(symbol: str, year: int) -> date:
    """The last session of `year` whose sales still settle in that year."""
    return _last_sale(str(symbol).rsplit(".", 1)[-1], year)


def sale_possible(symbol: str, year: int, now: datetime) -> bool:
    """Whether a sale ordered at `now` (timezone-aware) can still settle in `year`: the last session has not closed."""
    exchange = market_of(symbol).exchange
    day = last_sale(symbol, year)
    return now < datetime.combine(day, exchange.closes(day), tzinfo=exchange.tz)
