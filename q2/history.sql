-- One row per pricing source and listing interval. EUR is the ECB base.
CREATE TABLE market_series (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL CHECK(provider IN ('Manual','ECB','EODHD')),
    security_id INTEGER REFERENCES securities,
    currency TEXT NOT NULL CHECK(currency GLOB '[A-Z][A-Z][A-Z]'),
    symbol TEXT, first_day INTEGER, last_day INTEGER,
    divisor INTEGER NOT NULL DEFAULT 1 CHECK(divisor IN (1,100)),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
    checked_from INTEGER, checked_to INTEGER, last_success TEXT, gap INTEGER,
    failures INTEGER NOT NULL DEFAULT 0 CHECK(failures>=0),
    retry_at INTEGER, lease TEXT, lease_until INTEGER,
    CHECK((provider='ECB')=(security_id IS NULL)),
    CHECK((provider='EODHD')=(symbol IS NOT NULL)),
    CHECK(first_day<=last_day)
) STRICT;
CREATE UNIQUE INDEX currency_series ON market_series(currency) WHERE provider='ECB';
CREATE UNIQUE INDEX manual_series ON market_series(security_id) WHERE provider='Manual';
CREATE INDEX listing_series ON market_series(security_id,provider);

CREATE TABLE market_points (
    series_id INTEGER NOT NULL REFERENCES market_series,
    day INTEGER NOT NULL CHECK(day BETWEEN 1 AND 3652059),
    value INTEGER NOT NULL CHECK(value>0),
    scale INTEGER NOT NULL CHECK(scale BETWEEN 0 AND 18),
    PRIMARY KEY(series_id,day)
) STRICT, WITHOUT ROWID;

CREATE TABLE market_revisions (
    id INTEGER PRIMARY KEY, series_id INTEGER NOT NULL REFERENCES market_series,
    day INTEGER NOT NULL, value INTEGER NOT NULL, scale INTEGER NOT NULL,
    replaced_utc TEXT NOT NULL
) STRICT;
CREATE TRIGGER record_price_change BEFORE UPDATE ON market_points
BEGIN
    INSERT INTO market_revisions(series_id,day,value,scale,replaced_utc)
    VALUES(old.series_id,old.day,old.value,old.scale,datetime('now'));
END;
CREATE TRIGGER record_price_removal BEFORE DELETE ON market_points
BEGIN
    INSERT INTO market_revisions(series_id,day,value,scale,replaced_utc)
    VALUES(old.series_id,old.day,old.value,old.scale,datetime('now'));
END;
