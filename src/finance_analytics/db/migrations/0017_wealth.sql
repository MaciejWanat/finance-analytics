-- Net worth, "Majątek" (R-022, D-143, D-144). Projection tables: rebuilt by `fa sync` from
-- data/config/assets.yaml (the items) and data/manual/asset_values.csv (their values and balances).
CREATE TABLE IF NOT EXISTS wealth_items (
    id        TEXT PRIMARY KEY,               -- the slug in assets.yaml, unique among assets and debts together
    side      TEXT NOT NULL CHECK (side IN ('asset', 'debt')),
    name      TEXT NOT NULL,
    kind      TEXT,                           -- flat, house, car, ...; NULL for debts
    currency  TEXT NOT NULL,
    share     REAL NOT NULL,                  -- the user's part as a fraction, 0-1
    since     TEXT,                           -- YYYY-MM-DD; NULL: from the first amount (and for debts)
    until     TEXT,                           -- the day it was sold; NULL: still held
    linked_id TEXT REFERENCES wealth_items (id),  -- debts: the asset it paid for
    note      TEXT                            -- the user's own note; stays local
);

-- One row per dated value of an asset or balance of a debt, for the whole item; it holds until the next one.
CREATE TABLE IF NOT EXISTS wealth_amounts (
    id             INTEGER PRIMARY KEY,
    item_id        TEXT NOT NULL REFERENCES wealth_items (id),
    date           TEXT NOT NULL,             -- YYYY-MM-DD
    amount         REAL NOT NULL,             -- in the item's currency, >= 0
    note           TEXT,
    row_no         INTEGER NOT NULL,          -- data row in asset_values.csv
    source_file_id INTEGER REFERENCES source_files (id),
    UNIQUE (item_id, date)
);
