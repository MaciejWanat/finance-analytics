"""What runs when nobody clicks anything (D-111): settings read once, migrations checked for next to nothing, the daily
update in its own thread, once for every tab, without pages seeing it half done. Fake clients, no network."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from datetime import UTC, date, datetime, timedelta

import pytest
from click.testing import CliRunner

from finance_analytics import cli, preferences
from finance_analytics.config import DATA_DIR_ENV, Settings
from finance_analytics.db import connect, migrate
from finance_analytics.db.migrate import available_migrations, current_version, latest_version
from finance_analytics.market import auto, intraday
from finance_analytics.market.auto import DailyUpdate
from finance_analytics.market.live import store_quotes
from finance_analytics.market.update import update_market
from finance_analytics.portfolio.valuation import data_version, market_update
from finance_analytics.preferences import Preferences, load_preferences, save_preferences


@pytest.fixture
def settings(tmp_path):
    made = Settings(data_dir=tmp_path / "data")
    with closing(connect(made.db_path)) as conn:
        migrate(conn)
    return made


# --------------------------------------------------------------------------------------------------- settings


def test_settings_are_parsed_once_until_the_file_changes(settings, monkeypatch):
    save_preferences(settings, Preferences(network="online", stream_seconds=5))
    old = time.time() - 60
    os.utime(settings.preferences_file, (old, old))
    reads = []
    parse = preferences.yaml.safe_load
    monkeypatch.setattr(preferences.yaml, "safe_load", lambda text: reads.append(1) or parse(text))
    for _ in range(5):
        assert load_preferences(settings).stream_seconds == 5
    assert len(reads) == 1
    # A caller that changes what it got changes nothing for the others.
    load_preferences(settings).tax_other[2026] = 1.0
    assert load_preferences(settings).tax_other == {}
    # Saved in the app, or edited by hand with the same length: the next read has it.
    save_preferences(settings, Preferences(network="online", stream_seconds=1))
    assert load_preferences(settings).stream_seconds == 1
    text = settings.preferences_file.read_text(encoding="utf-8")
    for seconds in (2, 3, 4):  # at once, within one tick of the file system's clock
        settings.preferences_file.write_text(text.replace("stream_seconds: 1", f"stream_seconds: {seconds}"),
                                             encoding="utf-8")
        assert load_preferences(settings).stream_seconds == seconds
    settings.preferences_file.unlink()
    assert load_preferences(settings) == Preferences()


# --------------------------------------------------------------------------------------------------- database


def test_an_up_to_date_database_reads_no_migration(settings, monkeypatch):
    assert latest_version() == len(available_migrations())
    module = sys.modules[migrate.__module__]  # the package exports the function under the module's name
    monkeypatch.setattr(module, "available_migrations", lambda: pytest.fail("read the SQL files"))
    with closing(connect(settings.db_path)) as conn:
        assert migrate(conn) == [] and current_version(conn) == latest_version()
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_a_read_by_time_uses_the_index(settings):
    with closing(connect(settings.db_path)) as conn:
        for sql in ("SELECT ticker, ts, price FROM intraday_quotes WHERE ts >= '2026' AND ts <= '2027'",
                    "SELECT MAX(ts) FROM intraday_quotes WHERE ts < '2026'"):
            plan = " ".join(row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql))
            assert "intraday_quotes_by_time" in plan


def test_old_quotes_go_with_a_fetch_not_with_every_live_price(settings):
    now = datetime(2026, 11, 18, 15, 10, tzinfo=UTC)
    with closing(connect(settings.db_path)) as conn:
        conn.execute("INSERT INTO intraday_quotes (ticker, ts, price) VALUES ('NVDA', ?, 1.0)",
                     ((now - timedelta(days=50)).isoformat(),))
        conn.commit()
    count = "SELECT COUNT(*) FROM intraday_quotes"
    store_quotes(settings, {"NVDA": (100.0, "USD")}, now)
    with closing(sqlite3.connect(settings.db_path)) as conn:
        assert conn.execute(count).fetchone()[0] == 2

    class Bars:
        def bars(self, ticker, interval="5m"):
            return [(now, 101.0)]

    intraday.update_intraday(settings, ["NVDA"], manual=True, client=Bars(), now=now)
    with closing(sqlite3.connect(settings.db_path)) as conn:
        assert conn.execute(count).fetchone()[0] == 1


# ---------------------------------------------------------------------------------------------- the daily update


def test_many_tabs_start_one_update_and_see_when_it_is_done(settings, monkeypatch):
    save_preferences(settings, Preferences(network="online"))
    started, release, runs = threading.Event(), threading.Event(), []

    def slow(_settings):
        runs.append(threading.current_thread().name)
        started.set()
        assert release.wait(10)
        return object()

    monkeypatch.setattr(auto, "update_market", slow)
    update = DailyUpdate(settings)
    before = time.perf_counter()
    for _ in range(10):  # ten runs of the sidebar, from any tab
        update.check()
    assert time.perf_counter() - before < 2  # nobody waited for it
    assert started.wait(10)
    assert update.state().running and update.state().finished == 0
    release.set()
    update.wait(10)
    assert len(runs) == 1 and runs[0] == "daily-update"
    assert not update.state().running and update.state().finished == 1


def test_a_failed_update_waits_before_it_tries_again(settings, monkeypatch):
    save_preferences(settings, Preferences(network="online"))
    runs, moment = [], [1000.0]

    def broken(_settings):
        runs.append(1)
        raise OSError("no network")

    monkeypatch.setattr(auto, "update_market", broken)
    monkeypatch.setattr(auto.clock, "monotonic", lambda: moment[0])
    update = DailyUpdate(settings)
    for _ in range(3):
        update.check()
        update.wait(10)
    assert len(runs) == 1 and update.state().error == "no network" and update.state().finished == 0
    moment[0] += auto.RETRY_SECONDS + 1
    monkeypatch.setattr(auto, "update_market", lambda _settings: runs.append(1))
    update.check()
    update.wait(10)
    assert len(runs) == 2 and update.state().error is None


def test_an_update_with_nothing_to_ask_for_is_not_repeated(settings, monkeypatch):
    """Only "Majątek", no portfolio: the CPI is read once a day, so fetch_log keeps an old time after every update."""
    save_preferences(settings, Preferences(network="online"))
    runs = []
    monkeypatch.setattr(auto, "last_update", lambda _: datetime(2026, 1, 1, tzinfo=UTC))
    monkeypatch.setattr(auto, "update_market", lambda _settings: runs.append(1) or object())
    update = DailyUpdate(settings)
    for _ in range(5):  # the sidebar asks every few seconds
        update.check()
        update.wait(10)
    assert len(runs) == 1 and update.state().finished == 1


def test_offline_starts_no_thread(settings, monkeypatch):
    monkeypatch.setattr(auto, "update_market", lambda _: pytest.fail("a network call offline"))
    update = DailyUpdate(settings)
    update.check()
    assert update._thread is None and not update.state().running


def test_pages_see_an_update_once_it_is_whole(settings):
    """The daily update saves ticker by ticker: the history must not be valued again after every one of them."""
    from finance_analytics.mock.xtb_export import write_mock_export
    from finance_analytics.sources.sync import import_xtb, sync
    from test_market import TODAY, FakePriceClient, fake_nbp_get  # isort: skip

    from finance_analytics.market import nbp

    write_mock_export(settings.data_dir / "export")
    import_xtb(settings.data_dir / "export", settings)
    sync(settings)
    before, during = data_version(settings.db_path), []
    update_market(settings, today=TODAY, manual=True, price_client=FakePriceClient(),
                  fx_fetch=lambda c, s, e: nbp.fetch_rates(c, s, e, get=fake_nbp_get([])),
                  cpi_fetch=lambda: [(2026, 1, 100.0, 103.0)], gold_fetch=lambda s, e: [],
                  progress=lambda *_: during.append(data_version(settings.db_path)))
    after = data_version(settings.db_path)
    assert len(during) > 3 and set(during) == {before} and after != before
    with pytest.raises(RuntimeError), market_update(settings.db_path):
        with closing(connect(settings.db_path)) as conn:  # an import meanwhile counts at once
            conn.execute("DELETE FROM cash_ledger")
            conn.execute("DELETE FROM prices")
            conn.commit()
        half = data_version(settings.db_path)
        assert half != after and half[6] == after[6]
        raise RuntimeError  # a failed update lets go too
    assert data_version(settings.db_path)[6] != after[6]


def test_updates_and_live_prices_can_write_together(settings):
    """The feed saves prices every second while an update writes: nobody gets "database is locked"."""
    stop, errors = threading.Event(), []

    def feed():
        i = 0
        while not stop.is_set():
            i += 1
            try:
                store_quotes(settings, {"NVDA": (100.0 + i, "USD")}, datetime.now(UTC))
            except Exception as exc:
                errors.append(exc)

    thread = threading.Thread(target=feed)
    thread.start()
    try:
        for day in range(30):
            with closing(connect(settings.db_path)) as conn:
                rows = [(f"T{n}", str(date(2026, 1, 1) + timedelta(days=day))) for n in range(200)]
                conn.executemany("INSERT INTO prices (ticker, date, close, currency) VALUES (?, ?, 1, 'USD')", rows)
                conn.commit()
    finally:
        stop.set()
        thread.join(10)
    assert not errors


# ------------------------------------------------------------------------------------------------------ starting


@pytest.mark.parametrize("dev, watcher", [(False, "none"), (True, "auto")])
def test_source_files_are_watched_only_in_dev_mode(monkeypatch, tmp_path, dev, watcher):
    monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path / "data"))
    monkeypatch.setattr(cli, "_CAN_BECOME_STREAMLIT", False)
    calls = []
    monkeypatch.setattr(cli.subprocess, "call", lambda cmd, cwd, env: calls.append(cmd) or 0)
    result = CliRunner().invoke(cli.main, ["ui", "--no-open", *(["--dev"] if dev else [])])
    assert result.exit_code == 0, result.output
    assert calls[0][calls[0].index("--server.fileWatcherType") + 1] == watcher


def test_the_sidebar_loads_no_download_or_excel_library():
    """They are slow to import and the first page does not need them."""
    code = ("import sys; import finance_analytics.market.auto, finance_analytics.market.feed, "
            "finance_analytics.sources.inbox; "
            "print([m for m in ('openpyxl', 'requests', 'yfinance') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"
