"""User preferences in data/config/settings.yaml (D-021).

The network mode lives here: "offline" (default, no network calls at all) or "online"
(public market data is fetched and kept live).
"""

from __future__ import annotations

import os
import time
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from finance_analytics.config import Settings

HEADER = """\
# finance-analytics preferences. Private: data/ is git-ignored.
# network: offline (default) - the app makes no network calls and uses cached data only.
#          online - prices and FX rates are fetched from Yahoo and NBP and kept up to date, and the
#          public CPI file from GUS once a day. Only tickers, currency codes and dates are sent;
#          nothing about your accounts.
# live_source: how live prices arrive in online mode (D-069). poll (default) - the app asks Yahoo every
#              poll_seconds; stream - one open connection, Yahoo pushes every new price.
# poll_seconds: how often prices are polled, 120-3600 (not more often than every 2 minutes, so Yahoo
#               does not refuse). Older files with refresh_minutes are read and converted.
# stream_seconds: with the stream, how often Portfel redraws with the new prices, 1-60.
# inbox_dir: folder where xStation exports are saved; new ones are imported automatically
#            (read only, D-028). Empty = off.
# today_tile: how the "Dzisiaj" tile on Portfel counts a day (D-067). calendar_day (default) - from
#             midnight; us_session - from one US session to the next: it starts at the open and keeps
#             the result after the close. us_session applies only to a portfolio with US instruments.
# period: the period Portfel opens on, the last one chosen there (D-093), e.g. 1D, 1M or Maks.
# us_estimate: whether Portfel opens with "Estymacja z USA" on, the last state chosen there (D-113, D-115).
# goal_target, goal_monthly, goal_rate: the card "Kiedy dojdę do X zł?" on "Co by było, gdyby…" (D-101):
#             the target value of the investments (zł), the monthly deposit (zł) and the annual return
#             (0.07 = 7 %). Empty = worked out from the data (the next 100 000 zł, the average deposit of
#             the last 12 months, the annual rate since the first deposit).
# tax_losses, tax_other: "Optymalizacja podatkowa" (D-109), per tax year, so nothing typed for one year
#             carries over to the next: what you can still deduct from the losses of earlier years
#             ({2026: {2023: 1500.0}}) and your result at other brokers ({2026: -200.0}), in zł. A missing
#             loss year is worked out from the imported history.
"""


POLL_SECONDS = (120, 3600)  # polling more often than every 2 minutes risks Yahoo refusing (D-069)
STREAM_SECONDS = (1, 60)  # with the stream: how often Portfel redraws (1 s: D-077)
POLL_REDRAW_SECONDS = 30


class Preferences(BaseModel):
    model_config = ConfigDict(extra="ignore")

    network: Literal["offline", "online"] = "offline"
    live_source: Literal["poll", "stream"] = "poll"
    poll_seconds: int = Field(default=300, ge=POLL_SECONDS[0], le=POLL_SECONDS[1])
    stream_seconds: int = Field(default=5, ge=STREAM_SECONDS[0], le=STREAM_SECONDS[1])
    inbox_dir: str | None = None
    today_tile: Literal["calendar_day", "us_session"] = "calendar_day"
    period: str | None = None  # Portfel's last period (D-093); the page checks it against its ranges
    us_estimate: bool = False  # Portfel's last state of "Estymacja z USA" (D-115)
    # "Kiedy dojdę do X zł?" (D-101): None = worked out from the data.
    goal_target: float | None = Field(default=None, gt=0)
    goal_monthly: float | None = None
    goal_rate: float | None = Field(default=None, gt=-1, lt=10)
    # "Optymalizacja podatkowa" (D-109), by tax year: losses left to deduct by the year they come from, and the result
    # at other brokers.
    tax_losses: dict[int, dict[int, Annotated[float, Field(ge=0)]]] = Field(default_factory=dict)
    tax_other: dict[int, float] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _older_interval(cls, data: object) -> object:
        """Settings saved before D-069 hold `refresh_minutes` (or, briefly, `refresh_seconds`): keep the user's
        polling interval, raised to the 2-minute minimum."""
        if isinstance(data, dict) and "poll_seconds" not in data:
            seconds = data.get("refresh_seconds")
            minutes = data.get("refresh_minutes")
            if seconds is None and isinstance(minutes, int | float) and not isinstance(minutes, bool):
                seconds = minutes * 60
            if isinstance(seconds, int | float) and not isinstance(seconds, bool) and seconds > 0:
                data = {**data, "poll_seconds": min(max(int(seconds), POLL_SECONDS[0]), POLL_SECONDS[1])}
        return data

    @property
    def online(self) -> bool:
        return self.network == "online"

    @property
    def streaming(self) -> bool:
        return self.online and self.live_source == "stream"

    @property
    def redraw_seconds(self) -> int:
        """How often live pages redraw: the stream's setting, or every 30 s while polling, so a new poll shows
        within half a minute whenever it lands."""
        return self.stream_seconds if self.live_source == "stream" else POLL_REDRAW_SECONDS


class PreferencesError(ValueError):
    pass


# The parsed file, by path, with what the file looked like then: the live feed and every redraw ask once a second
# (D-111), and parsing YAML is slow on a small computer.
_parsed: dict[str, tuple[tuple[int, int, int], Preferences]] = {}
# A file changed this recently could change again without a new time stamp, so it is read every time.
_SETTLED_SECONDS = 2.0


def load_preferences(settings: Settings) -> Preferences:
    path = settings.preferences_file
    try:
        stat = path.stat()
    except OSError:
        return Preferences()
    seen = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
    known = _parsed.get(str(path))
    if known is not None and known[0] == seen:
        return known[1].model_copy(deep=True)
    try:
        preferences = Preferences(**(yaml.safe_load(path.read_text(encoding="utf-8")) or {}))
    except (yaml.YAMLError, ValidationError, TypeError) as exc:
        raise PreferencesError(f"{path}: {exc}") from exc
    if time.time() - stat.st_mtime > _SETTLED_SECONDS:
        _parsed[str(path)] = (seen, preferences.model_copy(deep=True))
    return preferences


def save_preferences(settings: Settings, preferences: Preferences) -> None:
    path = settings.preferences_file
    path.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump(preferences.model_dump(), sort_keys=False)
    # Written next to it and then swapped in, so a page reading the file meanwhile never sees half of it: Portfel
    # saves its period on every change (D-093).
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(HEADER + "\n" + body, encoding="utf-8")
    os.replace(partial, path)
    _parsed.pop(str(path), None)
