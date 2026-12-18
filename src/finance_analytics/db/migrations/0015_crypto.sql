-- Crypto as an asset class of its own (D-118): notes and funds on bitcoin and other coins were 'other'. As in 0014,
-- instruments is a projection, so the table is recreated with the wider check rather than altered; positions and
-- cash_ledger reference it, so they are emptied first, and forgetting the shipped files' fingerprint makes the next
-- sync rebuild everything from data/ with the new rules.
DELETE FROM cash_ledger;
DELETE FROM positions;
DROP TABLE instruments;
CREATE TABLE instruments (
    id           INTEGER PRIMARY KEY,
    xtb_symbol   TEXT NOT NULL UNIQUE,     -- e.g. 'NVDA.US', 'VUAA.UK'
    name         TEXT,
    category     TEXT,                     -- as exported: 'ETF', 'STOCK', 'ETC', 'ETN'
    asset_class  TEXT NOT NULL CHECK (asset_class IN (
                     'stock', 'etf', 'bond', 'cash', 'precious_metals', 'crypto', 'other')),
    yahoo_ticker TEXT,                     -- filled by suffix rules; NULL = unresolved
    currency     TEXT,                     -- price currency; known after market data (step 3)
    twin         TEXT,                     -- Yahoo ticker of the US twin (D-113); NULL = none
    model_class  TEXT                      -- class of the model portfolios (D-116); NULL = none
);
DELETE FROM source_files WHERE kind = 'resource';
