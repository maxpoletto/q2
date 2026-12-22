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

CREATE TABLE import_batches (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, sha256 TEXT NOT NULL,
    importer_version INTEGER NOT NULL, imported_utc TEXT NOT NULL
) STRICT;
CREATE TABLE source_records (
    batch_id INTEGER NOT NULL REFERENCES import_batches, entity TEXT NOT NULL,
    source_id INTEGER NOT NULL, guid TEXT, quicken_id INTEGER,
    native_table TEXT NOT NULL, native_id INTEGER NOT NULL,
    PRIMARY KEY (batch_id,entity,source_id), UNIQUE (native_table,native_id)
) STRICT;
CREATE TABLE import_findings (
    id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES import_batches,
    code TEXT NOT NULL, source_keys TEXT NOT NULL
) STRICT;

CREATE TABLE currencies (code TEXT PRIMARY KEY CHECK(length(trim(code))>0)) STRICT;
CREATE TABLE accounts (
    id INTEGER PRIMARY KEY, name TEXT, kind TEXT NOT NULL, type TEXT,
    currency TEXT NOT NULL REFERENCES currencies, active INTEGER, closed INTEGER,
    hidden INTEGER NOT NULL DEFAULT 0, closed_date TEXT, taxable INTEGER,
    used_in_reports INTEGER, description TEXT, notes TEXT
) STRICT;
CREATE TABLE payees (id INTEGER PRIMARY KEY, name TEXT) STRICT;
CREATE TABLE actions (id INTEGER PRIMARY KEY, name TEXT) STRICT;
CREATE TABLE categories (
    id INTEGER PRIMARY KEY, name TEXT, internal_name TEXT,
    parent_id INTEGER REFERENCES categories, type_code INTEGER, hidden INTEGER
) STRICT;
CREATE TABLE tags (
    id INTEGER PRIMARY KEY, name TEXT, internal_name TEXT, entity TEXT,
    type_code INTEGER, hidden INTEGER
) STRICT;
CREATE TABLE transactions (
    id INTEGER PRIMARY KEY, account_id INTEGER REFERENCES accounts,
    kind TEXT NOT NULL CHECK(kind IN ('cash','investment','other')),
    entity TEXT, type_code INTEGER, entered_date TEXT, posted_date TEXT,
    order_id INTEGER, amount INTEGER, payee_id INTEGER REFERENCES payees,
    action_id INTEGER REFERENCES actions, check_number TEXT, reference TEXT,
    note TEXT, fi_note TEXT, reconcile_status INTEGER, exclude_from_reports INTEGER,
    source TEXT, placeholder_account_id INTEGER REFERENCES accounts,
    placeholder_target_date TEXT, placeholder_target_balance INTEGER,
    CHECK(account_id IS NOT NULL OR kind='other')
) STRICT;
CREATE INDEX account_date ON transactions(account_id,entered_date,order_id);
CREATE TABLE entries (
    id INTEGER PRIMARY KEY, transaction_id INTEGER NOT NULL REFERENCES transactions,
    sequence INTEGER, category_id INTEGER REFERENCES categories, amount INTEGER,
    note TEXT, transfer_ref TEXT
) STRICT;
CREATE INDEX entry_order ON entries(transaction_id,sequence);
CREATE TABLE entry_tags (
    entry_id INTEGER REFERENCES entries, tag_id INTEGER REFERENCES tags,
    PRIMARY KEY(entry_id,tag_id)
) STRICT;
CREATE TABLE transfers (
    entry_id INTEGER PRIMARY KEY REFERENCES entries,
    other_entry_id INTEGER UNIQUE NOT NULL REFERENCES entries,
    CHECK(entry_id < other_entry_id)
) STRICT;
CREATE TABLE transfer_references (
    entry_id INTEGER PRIMARY KEY REFERENCES entries,
    other_account_id INTEGER REFERENCES accounts,
    status TEXT NOT NULL CHECK(status IN ('account_only','unresolved'))
) STRICT;
CREATE TABLE downloads (
    id INTEGER PRIMARY KEY, account_id INTEGER REFERENCES accounts, fitid TEXT,
    posted_date TEXT, amount INTEGER, statement_payee TEXT, type_code INTEGER,
    source TEXT, identifier_type TEXT, identifier TEXT, units INTEGER, commission INTEGER,
    fees INTEGER, taxes INTEGER, income_type TEXT, withholding INTEGER, state_withholding INTEGER
) STRICT;
CREATE INDEX external_ids ON downloads(account_id,fitid);
CREATE TABLE download_matches (
    transaction_id INTEGER REFERENCES transactions, download_id INTEGER REFERENCES downloads,
    PRIMARY KEY(transaction_id, download_id)
) STRICT;
