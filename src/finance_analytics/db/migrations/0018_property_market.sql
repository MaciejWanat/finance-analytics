-- Automatic values of "Majątek" (D-145): public prices of property, a market cache like `prices`. Nothing here comes
-- from the user's files, `fa sync` leaves it alone, and `fa reset --market` clears it.

-- Sales from the public register of prices (RCN): whole properties sold on the free secondary market.
CREATE TABLE IF NOT EXISTS property_sales (
    county TEXT NOT NULL,                     -- TERYT, 4 digits
    kind   TEXT NOT NULL,                     -- flat, garage, premises, house, plot, farmland
    date   TEXT NOT NULL,                     -- day of the deed, YYYY-MM-DD
    price  REAL NOT NULL,                     -- PLN, the whole property
    area   REAL,                              -- m2; NULL when the register does not say
    place  TEXT NOT NULL,                     -- cadastral area '126104_9.0030', or the commune '126104_9', or ''
    object INTEGER NOT NULL                   -- a hash of its id in the register, to find one sold twice; 0: no id
);
CREATE INDEX IF NOT EXISTS property_sales_by_county ON property_sales (county, kind, date);

CREATE TABLE IF NOT EXISTS property_places (  -- names of cadastral areas (GUGiK)
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS price_series (     -- published medians and indexes
    series TEXT NOT NULL,                     -- 'gus:flat:<county>:<bracket>' (PLN per m2), 'eurostat:dwellings'
    date   TEXT NOT NULL,                     -- last day of the period
    value  REAL NOT NULL,
    PRIMARY KEY (series, date)
);

-- How an item is valued (D-145, D-146). Both tables are a projection of assets.yaml and asset_values.csv: made anew
-- here and filled by the sync that follows (its fingerprint has the version of their parser).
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
    yearly_loss REAL                          -- car: the fraction of its value lost each year by age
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
