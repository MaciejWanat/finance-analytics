from __future__ import annotations

import sqlite3
from pathlib import Path


def connect(db_path: Path) -> sqlite3.Connection:
    """Open the local database with the pragmas every connection needs."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Several threads write: an import, the daily update, the live feed. Each waits for the others' transaction; on a
    # slow disk a whole rebuild can take longer than SQLite's default 5 seconds.
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    # With WAL the file stays whole after a power cut; only the last moments' writes may be lost, and they are market
    # data that is fetched again or rows rebuilt from files (D-002). Without it every live quote waits for the disk,
    # an SD card on a Raspberry Pi (D-111).
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn
