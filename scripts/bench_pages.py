"""Time the pages of the UI and the live redraws of Portfel on the demo data (D-111).

    fa demo --no-ui                     # once: the synthetic data in data-demo/
    python scripts/bench_pages.py       # every page, then Portfel's redraws with and without a new price

Works on a temporary copy of the demo database, never on the user's data, and with the network blocked. Pages run
headless (Streamlit's AppTest), so the browser's own work is not included. New prices are written the way the live
feed writes them (`market.live.store_quotes`). Unlike the other scripts here it needs the installed app.
"""

from __future__ import annotations

import argparse
import functools
import logging
import os
import random
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

PAGES = ("portfolio", "net_worth", "returns", "compare", "what_if", "tax_plan", "dividends", "bonds", "cash", "imports",
         "market", "settings")
PERIODS = ("1D", "1T", "1M", "1R", "Maks.")


def block_network() -> None:
    """Nothing leaves this machine: no connection but a loopback one (asyncio on Windows needs it), and a dead proxy
    for a client that does not connect through Python."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        os.environ[name] = os.environ[name.lower()] = "http://127.0.0.1:9"

    def local_only(event: str, args: tuple) -> None:
        if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1"):
            raise OSError("network blocked by bench_pages")

    sys.addaudithook(local_only)


def copy_demo(source: Path, target: Path) -> None:
    for name in ("config", "manual"):
        if (source / name).is_dir():
            shutil.copytree(source / name, target / name)
    with closing(sqlite3.connect(source / "finance.db")) as old, closing(sqlite3.connect(target / "finance.db")) as new:
        old.backup(new)


def base_quotes(db_path: Path) -> dict[str, tuple[float, str | None]]:
    """The last close of every ticker and the last NBP rate, as live quotes."""
    with closing(sqlite3.connect(db_path)) as conn:
        prices = conn.execute("SELECT ticker, close, MAX(date) FROM prices GROUP BY ticker").fetchall()
        rates = conn.execute("SELECT currency, mid, MAX(date) FROM fx_rates GROUP BY currency").fetchall()
    return {t: (p, None) for t, p, _ in prices} | {f"{c}PLN=X": (m, "PLN") for c, m, _ in rates}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--demo", type=Path, default=None, help="demo data directory (default: the one of `fa demo`)")
    parser.add_argument("--runs", type=int, default=9, help="runs per figure; the median is shown")
    parser.add_argument("--only-live", action="store_true", help="only the redraws of Portfel")
    args = parser.parse_args()

    from finance_analytics.config import APP_DIR, Settings, demo_data_dir

    source = args.demo or demo_data_dir()
    if not (source / "finance.db").exists():
        print(f"No demo data in {source}. Create it with: fa demo --no-ui")
        return 1
    block_network()
    logging.disable(logging.WARNING)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        target = Path(folder)
        copy_demo(source, target)
        os.environ["FA_DATA_DIR"] = str(target)
        bench(Settings(data_dir=target), APP_DIR, args.runs, args.only_live)
    return 0


def bench(settings, app_dir: Path, runs: int, only_live: bool) -> None:
    sys.path.insert(0, str(app_dir))
    import streamlit as st
    from streamlit import config
    from streamlit.testing.v1 import AppTest

    from finance_analytics.market.live import store_quotes
    from finance_analytics.preferences import Preferences, save_preferences

    config.set_option("server.enableStaticServing", True)  # the app's own live charts, as in `fa ui`
    save_preferences(settings, Preferences(network="online", live_source="stream", stream_seconds=1))
    quotes, rnd = base_quotes(settings.db_path), random.Random(1)

    def new_prices() -> None:
        store_quotes(settings, {t: (p * (1 + rnd.uniform(-0.004, 0.004)), c) for t, (p, c) in quotes.items()},
                     datetime.now(UTC))

    spent: dict[str, list[float]] = defaultdict(list)
    fragment = st.fragment

    def timed_fragment(func=None, *, run_every=None):
        def wrap(f):
            @functools.wraps(f)
            def run(*a, **k):
                started = time.perf_counter()
                try:
                    return f(*a, **k)
                finally:
                    spent[f.__name__].append((time.perf_counter() - started) * 1000)
            return fragment(run, run_every=run_every)
        return wrap(func) if func else wrap

    st.fragment = timed_fragment
    new_prices()

    def run(at) -> float:
        started = time.perf_counter()
        at.run()
        if at.exception:
            raise RuntimeError(at.exception[0].value)
        return (time.perf_counter() - started) * 1000

    if not only_live:
        print(f"{'page':12s} {'first':>8s} {'again':>8s}   ms")
        for page in PAGES:
            at = AppTest.from_file(str(app_dir / "views" / f"{page}.py"), default_timeout=600)
            first = run(at)
            print(f"{page:12s} {first:8.0f} {statistics.median(run(at) for _ in range(runs)):8.0f}", flush=True)

    print(f"\n{'Portfel':12s} {'prices':10s} {'headline':>9s} {'positions':>9s} {'whole run':>9s}   ms per redraw")
    at = AppTest.from_file(str(app_dir / "views" / "portfolio.py"), default_timeout=600)
    for period in PERIODS:
        at.session_state["period"] = period
        run(at)
        for moving in (True, False):
            spent.clear()
            whole = []
            for _ in range(runs):
                if moving:
                    new_prices()
                whole.append(run(at))
            print(f"{period:12s} {'new' if moving else 'the same':10s} {statistics.median(spent['headline']):9.0f} "
                  f"{statistics.median(spent['positions']):9.0f} {statistics.median(whole):9.0f}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
