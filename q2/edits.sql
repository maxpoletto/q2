-- Version 2 extends version 1 without changing imported tables or keys.
CREATE TABLE edit_state (
    id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL CHECK(revision>=0)
) STRICT;
INSERT INTO edit_state VALUES(1,0);

CREATE TABLE account_groups (
    name TEXT PRIMARY KEY CHECK(length(trim(name)) BETWEEN 1 AND 100)
) STRICT;
CREATE TABLE account_settings (
    account_id INTEGER PRIMARY KEY REFERENCES accounts,
    display_name TEXT CHECK(length(trim(display_name)) BETWEEN 1 AND 160),
    group_name TEXT REFERENCES account_groups
) STRICT;

CREATE TABLE manual_transfers (
    entry_id INTEGER PRIMARY KEY REFERENCES entries,
    other_entry_id INTEGER UNIQUE NOT NULL REFERENCES entries,
    CHECK(entry_id < other_entry_id)
) STRICT;

CREATE TABLE ecb_rates (
    quote_date TEXT NOT NULL, currency TEXT NOT NULL,
    rate INTEGER NOT NULL CHECK(rate>0), scale INTEGER NOT NULL CHECK(scale BETWEEN 0 AND 18),
    PRIMARY KEY(quote_date,currency)
) STRICT;
