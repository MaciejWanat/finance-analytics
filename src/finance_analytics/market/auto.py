"""Online mode: decide when the daily market update (D-017) should run by itself (D-021).

It runs when the last update is older than 6 hours, once more after NBP publishes
the day's table (business days, 11:45-12:15 Polish time), and once more shortly after each
US session closes, so the day's closing prices are final for the "Dzisiaj" tile (D-067).

The app runs it in its own thread (`daily_update`, D-111): it can take a minute, and pages go on meanwhile.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time as clock
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time, timedelta

from finance_analytics.config import Settings
from finance_analytics.market.hours import last_close
from finance_analytics.market.nbp import GOLD_SOURCE
from finance_analytics.market.network import is_online
from finance_analytics.market.property import SOURCES as PROPERTY_SOURCES
from finance_analytics.market.update import MarketReport, update_market

MAX_AGE = timedelta(hours=6)
NBP_READY = time(12, 20)  # local time, after the publication window
US_CLOSE_DELAY = timedelta(minutes=15)  # Yahoo's daily bar is final a few minutes after the close
RETRY_SECONDS = 120.0  # after a failed update (no network)


def last_update(db_path) -> datetime | None:
    """When prices, rates or the CPI were last asked for. The prices of "Majątek" do not count (D-145), nor the gold
    price: their download from its button must not postpone the day's share prices."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        try:
            ignored = (*PROPERTY_SOURCES, GOLD_SOURCE)
            marks = ",".join("?" * len(ignored))
            value = conn.execute(
                f"SELECT MAX(fetched_at) FROM fetch_log WHERE source NOT IN ({marks})", ignored
            ).fetchone()[0]
        except sqlite3.OperationalError:
            return None
    return datetime.fromisoformat(value) if value else None


def daily_update_due(db_path, now_local: datetime, ran_at: datetime | None = None) -> bool:
    """`now_local` must be timezone-aware (local time); fetch_log stores UTC. `ran_at`: when this process last started
    an update that worked. One with nothing to ask for (only "Majątek", and the CPI read once a day) leaves no newer
    trace in fetch_log."""
    previous = max(filter(None, (last_update(db_path), ran_at)), default=None)
    if previous is None:
        return True
    if now_local - previous >= MAX_AGE:
        return True
    if previous < last_close(now_local - US_CLOSE_DELAY) + US_CLOSE_DELAY:
        return True
    nbp_time = datetime.combine(now_local.date(), NBP_READY, tzinfo=now_local.tzinfo)
    return now_local.weekday() < 5 and now_local >= nbp_time > previous


def maybe_update_market(settings: Settings, *, now_local: datetime | None = None) -> MarketReport | None:
    """Run the incremental market update if online and due; otherwise do nothing."""
    if not is_online(settings) or not settings.db_path.exists():
        return None
    now_local = now_local or datetime.now(UTC).astimezone()
    if not daily_update_due(settings.db_path, now_local):
        return None
    return update_market(settings)


@dataclass(frozen=True)
class UpdateState:
    running: bool = False
    finished: int = 0  # updates done since the app started; a page that saw fewer has old data on it
    error: str | None = None  # why the last one failed


class DailyUpdate:
    """The daily market update of one data directory, in its own thread and never twice at the same time, however many
    browser tabs ask for it. The network gate is `maybe_update_market`'s: nothing runs offline (D-031)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._state = UpdateState()
        self._retry_at = 0.0
        self._ran_at: datetime | None = None
        self._thread: threading.Thread | None = None

    def state(self) -> UpdateState:
        with self._lock:
            return self._state

    def check(self) -> None:
        """Start the update if it is due; returns at once."""
        with self._lock:
            if self._state.running or clock.monotonic() < self._retry_at:
                return
            if (not is_online(self.settings) or not self.settings.db_path.exists()
                    or not daily_update_due(self.settings.db_path, datetime.now(UTC).astimezone(), self._ran_at)):
                return
            self._state = replace(self._state, running=True)
            self._thread = threading.Thread(target=self._run, name="daily-update", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        done, error, started = False, None, datetime.now(UTC)
        try:
            done = maybe_update_market(self.settings) is not None
        except Exception as exc:  # network trouble must never break the app; the sidebar says why
            error = str(exc) or type(exc).__name__
            logging.getLogger(__name__).warning("Daily market update failed: %s", error)
        with self._lock:
            self._retry_at = clock.monotonic() + RETRY_SECONDS if error else 0.0
            if done:
                self._ran_at = started
            self._state = UpdateState(False, self._state.finished + done, error)

    def wait(self, timeout: float | None = None) -> None:
        """Until the running update ends (tests)."""
        if self._thread is not None:
            self._thread.join(timeout)


_updates: dict[str, DailyUpdate] = {}
_updates_lock = threading.Lock()


def daily_update(settings: Settings) -> DailyUpdate:
    """The one `DailyUpdate` of a data directory in this process."""
    with _updates_lock:
        return _updates.setdefault(str(settings.data_dir), DailyUpdate(settings))
