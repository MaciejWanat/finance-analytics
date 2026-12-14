-- The commission of an XTB position (D-101): "Commission" of Closed Positions, "Open Commission" of Open
-- Positions, in the account currency, stored as a positive amount (the export's sign is unconfirmed, D-105).
-- NULL when the export leaves it empty. positions is a projection, so the table is recreated with the new
-- column rather than altered (an ALTER cannot run twice); PARSER_VERSION 19 makes the next sync refill it.
DROP INDEX IF EXISTS positions_account;
DROP TABLE positions;
CREATE TABLE positions (
    id             INTEGER PRIMARY KEY,
    account_id     TEXT NOT NULL REFERENCES accounts (id),
    position_id    TEXT NOT NULL,          -- broker position ID
    instrument_id  INTEGER NOT NULL REFERENCES instruments (id),
    side           TEXT NOT NULL CHECK (side IN ('BUY')),
    volume         REAL NOT NULL CHECK (volume > 0),
    open_time      TEXT NOT NULL,          -- ISO 8601, UTC
    open_price     REAL NOT NULL,          -- instrument currency
    close_time     TEXT,                   -- NULL while open
    close_price    REAL,
    purchase_value REAL,                   -- account currency, from cash operations / closed positions
    sale_value     REAL,                   -- account currency
    commission     REAL,                   -- account currency, positive; NULL when the export leaves it empty
    source_file_id INTEGER REFERENCES source_files (id),
    UNIQUE (account_id, position_id)
);
CREATE INDEX positions_account ON positions (account_id, instrument_id);
