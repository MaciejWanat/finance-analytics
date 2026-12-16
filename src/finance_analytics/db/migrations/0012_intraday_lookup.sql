-- Cheaper live redraws (D-111). The primary key of `intraday_quotes` starts with the ticker, so every read and
-- clean-up by time scanned the whole table, once a second with the price stream.
CREATE INDEX IF NOT EXISTS intraday_quotes_by_time ON intraday_quotes (ts);

-- Goes up with every fetch of bars (`market.intraday.update_intraday`). A fetch can change the price of a saved moment
-- and leave the number of rows as it was; pages that keep older quotes in memory see the change here.
CREATE TABLE IF NOT EXISTS intraday_revision (
    id       INTEGER PRIMARY KEY CHECK (id = 1),
    revision INTEGER NOT NULL
);
INSERT OR IGNORE INTO intraday_revision (id, revision) VALUES (1, 0);
