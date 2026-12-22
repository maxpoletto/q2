CREATE TABLE file_info (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    file_uuid TEXT NOT NULL, created_utc TEXT NOT NULL,
    money_scale INTEGER NOT NULL CHECK(money_scale BETWEEN 8 AND 18),
    unit_scale INTEGER NOT NULL CHECK(unit_scale BETWEEN 8 AND 18)
) STRICT;
CREATE TRIGGER immutable_metadata BEFORE UPDATE ON file_info
BEGIN SELECT RAISE(ABORT, 'Cannot change Q2 file identity or scales'); END;
CREATE TRIGGER keep_metadata BEFORE DELETE ON file_info
BEGIN SELECT RAISE(ABORT, 'Cannot remove Q2 file identity or scales'); END;
