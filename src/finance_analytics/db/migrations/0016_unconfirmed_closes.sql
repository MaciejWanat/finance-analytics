-- Days whose price in `prices` is not Yahoo's final close (D-130). Yahoo sometimes leaves a past day out of the daily
-- prices, and a price fetched during a session then stayed as that day's close.
CREATE TABLE IF NOT EXISTS unconfirmed_closes (
    ticker   TEXT NOT NULL,                 -- Yahoo ticker, as in `prices`
    date     TEXT NOT NULL,                 -- YYYY-MM-DD, exchange-local trading day
    left_out INTEGER NOT NULL DEFAULT 0,    -- 1: asked after the session, Yahoo gave no price for the day
    close    REAL,                          -- the day's last saved quote, put into `prices` instead; NULL: none yet
    PRIMARY KEY (ticker, date)
);
-- Which of the saved prices came from the middle of a session is not known, so the next update asks for the last days
-- again and confirms them, or finds them left out.
INSERT OR IGNORE INTO unconfirmed_closes (ticker, date)
    SELECT ticker, date FROM prices WHERE date >= date('now', '-10 days') AND ticker <> 'XAU.NBP';
-- That update should not wait for its usual time (6 hours after the last one), as results are measured from those days.
UPDATE fetch_log SET fetched_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', '-7 hours')
    WHERE fetched_at > strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', '-7 hours');
