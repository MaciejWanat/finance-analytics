-- The register of prices is read from whole files (D-160). What came from its map service lacks the sales without a place
-- on the map, so it counts as never read: the prices stay in use until the files replace them.
DELETE FROM fetch_log WHERE source = 'rcn';
