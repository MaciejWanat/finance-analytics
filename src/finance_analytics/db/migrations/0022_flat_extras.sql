-- What belongs to a flat and has a value of its own: parking places and a storage room (D-170). As in 0019, both tables
-- are a projection of assets.yaml and asset_values.csv: made anew, whatever columns they had, and filled by the sync that
-- follows (its fingerprint has the version of their parser).
DROP TABLE IF EXISTS wealth_amounts;
DROP TABLE IF EXISTS wealth_items;
CREATE TABLE wealth_items (
    id          TEXT PRIMARY KEY,             -- the slug in assets.yaml, unique among assets and debts together
    side        TEXT NOT NULL CHECK (side IN ('asset', 'debt')),
    name        TEXT NOT NULL,
    kind        TEXT,                         -- flat, house, car, ...; NULL for debts
    currency    TEXT NOT NULL,
    share       REAL NOT NULL,                -- the user's part as a fraction, 0-1
    since       TEXT,                         -- YYYY-MM-DD; NULL: from the first amount (and for debts)
    until       TEXT,                         -- the day it was sold; NULL: still held
    linked_id   TEXT REFERENCES wealth_items (id),  -- debts: the asset it paid for
    note        TEXT,                         -- the user's own note; stays local
    method      TEXT NOT NULL DEFAULT 'manual',  -- manual | auto; the columns below only matter for auto
    county      TEXT,                         -- TERYT, 4 digits
    place       TEXT,                         -- commune or cadastral area; NULL: the whole county
    area        REAL,                         -- m2
    soil        TEXT,                         -- farmland: good | medium | poor; NULL: not known
    grams       REAL,                         -- gold: grams of pure gold
    make        TEXT,                         -- car
    model       TEXT,
    year        INTEGER,
    yearly_loss REAL,                         -- car: the fraction of its value lost each year by age
    parking_places INTEGER,                   -- flat: how many parking places to value from sales
    parking     REAL,                         -- flat, any method: the value of its parking places typed in, in its currency
    storage     REAL                          -- flat, any method: the value of its storage room
);

CREATE TABLE wealth_amounts (
    id             INTEGER PRIMARY KEY,
    item_id        TEXT NOT NULL REFERENCES wealth_items (id),
    date           TEXT NOT NULL,             -- YYYY-MM-DD
    amount         REAL NOT NULL,             -- in the item's currency, >= 0
    note           TEXT,
    row_no         INTEGER NOT NULL,          -- data row in asset_values.csv
    source_file_id INTEGER REFERENCES source_files (id),
    UNIQUE (item_id, date)
);
