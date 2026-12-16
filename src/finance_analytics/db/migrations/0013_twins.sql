-- The US twin of an ETF listed in Europe (D-113): the Yahoo ticker of a US ETF on the same index, from the name
-- rules or `twin:` in config/instruments.yaml; NULL = none. instruments is a projection, so the table is recreated
-- with the new column rather than altered (an ALTER cannot run twice). positions and cash_ledger reference it, so
-- they are emptied first; forgetting the shipped files' fingerprint makes the next sync rebuild everything from
-- data/ (as 0009).
DELETE FROM cash_ledger;
DELETE FROM positions;
DROP TABLE instruments;
CREATE TABLE instruments (
    id           INTEGER PRIMARY KEY,
    xtb_symbol   TEXT NOT NULL UNIQUE,     -- e.g. 'NVDA.US', 'VUAA.UK'
    name         TEXT,
    category     TEXT,                     -- as exported: 'ETF', 'STOCK', 'ETC', 'ETN'
    asset_class  TEXT NOT NULL CHECK (asset_class IN (
                     'stock', 'etf', 'bond', 'cash', 'precious_metals', 'other')),
    yahoo_ticker TEXT,                     -- filled by suffix rules; NULL = unresolved
    currency     TEXT,                     -- price currency; known after market data (step 3)
    twin         TEXT                      -- Yahoo ticker of the US twin (D-113); NULL = none
);
DELETE FROM source_files WHERE kind = 'resource';
