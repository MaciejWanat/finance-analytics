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
    series TEXT NOT NULL,                     -- 'gus:flat:<county>:<bracket>' (PLN per m2), 'eurostat:dwellings',
                                              -- 'gus:farmland:<voivodeship>:<soil>' (PLN per ha), 'eurostat:used_cars'
    date   TEXT NOT NULL,                     -- last day of the period
    value  REAL NOT NULL,
    PRIMARY KEY (series, date)
);
