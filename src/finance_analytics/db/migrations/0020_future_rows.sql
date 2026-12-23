-- Files kept by hand with a row dated in the future (D-154): the row is skipped when the file is read, so from its day on
-- the file has to be read again, although it did not change. A projection table: filled by every sync.
CREATE TABLE IF NOT EXISTS future_rows (
    source_file_id INTEGER PRIMARY KEY REFERENCES source_files (id),
    day            TEXT NOT NULL             -- YYYY-MM-DD, the earliest such date in the file
);
