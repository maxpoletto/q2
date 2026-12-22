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

CREATE TABLE securities (
    id INTEGER PRIMARY KEY, name TEXT, ticker TEXT, currency TEXT,
    type_code INTEGER, asset_class TEXT, cost_basis_algorithm INTEGER,
    shares_per_contract INTEGER, strike_price INTEGER, strike_price_scale INTEGER,
    expiration_date TEXT, maturity_date TEXT,
    CHECK((strike_price IS NULL)=(strike_price_scale IS NULL) AND strike_price_scale BETWEEN 0 AND 18)
) STRICT;
CREATE TABLE security_ids (
    id INTEGER PRIMARY KEY, security_id INTEGER NOT NULL REFERENCES securities,
    type TEXT, identifier TEXT
) STRICT;
CREATE TABLE positions (
    id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES accounts,
    security_id INTEGER REFERENCES securities, type_code INTEGER, cost_basis_algorithm INTEGER,
    identifier_type TEXT, identifier TEXT
) STRICT;
CREATE INDEX position_account ON positions(account_id,security_id);
CREATE TABLE investment_events (
    transaction_id INTEGER PRIMARY KEY REFERENCES transactions,
    position_id INTEGER REFERENCES positions, investment_action TEXT,
    units INTEGER, commission INTEGER, cost_basis INTEGER, cost_basis_algorithm INTEGER,
    acquisition_date TEXT, numerator INTEGER, numerator_scale INTEGER, denominator INTEGER,
    denominator_scale INTEGER, tax_exempt INTEGER, placeholder_target_units INTEGER,
    placeholder_units_on_target_date INTEGER, placeholder_cost_basis INTEGER,
    placeholder_cost_basis_units INTEGER,
    CHECK((numerator IS NULL)=(numerator_scale IS NULL) AND numerator_scale BETWEEN 0 AND 18),
    CHECK((denominator IS NULL)=(denominator_scale IS NULL) AND denominator_scale BETWEEN 0 AND 18)
) STRICT;
CREATE INDEX event_position ON investment_events(position_id);
CREATE TABLE lots (
    id INTEGER PRIMARY KEY, position_id INTEGER NOT NULL REFERENCES positions,
    acquisition_date TEXT, initial_date TEXT, initial_units INTEGER,
    initial_cost_basis INTEGER, latest_date TEXT, latest_units INTEGER, latest_cost_basis INTEGER
) STRICT;
CREATE INDEX lot_position ON lots(position_id);
CREATE TABLE lot_changes (
    id INTEGER PRIMARY KEY, lot_id INTEGER NOT NULL REFERENCES lots,
    transaction_id INTEGER NOT NULL REFERENCES transactions, transaction_date TEXT,
    assignment_id INTEGER REFERENCES lot_assignments, term_type INTEGER,
    before_units INTEGER, after_units INTEGER, before_cost_basis INTEGER, after_cost_basis INTEGER,
    after_position_units INTEGER, after_position_cost_basis INTEGER
) STRICT;
CREATE INDEX lot_timeline ON lot_changes(lot_id,transaction_date);
CREATE INDEX lot_event ON lot_changes(transaction_id);
CREATE TABLE lot_assignments (
    id INTEGER PRIMARY KEY, source_transaction_id INTEGER REFERENCES transactions,
    destination_transaction_id INTEGER REFERENCES transactions,
    lot_change_id INTEGER REFERENCES lot_changes, units INTEGER
) STRICT;
CREATE TABLE prices (
    id INTEGER PRIMARY KEY,
    security_id INTEGER NOT NULL REFERENCES securities, quote_date TEXT, source TEXT,
    open INTEGER, open_scale INTEGER,
    close INTEGER, close_scale INTEGER,
    high INTEGER, high_scale INTEGER,
    low INTEGER, low_scale INTEGER,
    volume INTEGER, volume_scale INTEGER,
    CHECK((open IS NULL)=(open_scale IS NULL) AND open_scale BETWEEN 0 AND 18),
    CHECK((close IS NULL)=(close_scale IS NULL) AND close_scale BETWEEN 0 AND 18),
    CHECK((high IS NULL)=(high_scale IS NULL) AND high_scale BETWEEN 0 AND 18),
    CHECK((low IS NULL)=(low_scale IS NULL) AND low_scale BETWEEN 0 AND 18),
    CHECK((volume IS NULL)=(volume_scale IS NULL) AND volume_scale BETWEEN 0 AND 18)
) STRICT;
CREATE TABLE price_details (
    id INTEGER PRIMARY KEY,
    price_id INTEGER NOT NULL REFERENCES prices, source TEXT,
    open INTEGER, open_scale INTEGER,
    close INTEGER, close_scale INTEGER,
    high INTEGER, high_scale INTEGER,
    low INTEGER, low_scale INTEGER,
    volume INTEGER, volume_scale INTEGER,
    CHECK((open IS NULL)=(open_scale IS NULL) AND open_scale BETWEEN 0 AND 18),
    CHECK((close IS NULL)=(close_scale IS NULL) AND close_scale BETWEEN 0 AND 18),
    CHECK((high IS NULL)=(high_scale IS NULL) AND high_scale BETWEEN 0 AND 18),
    CHECK((low IS NULL)=(low_scale IS NULL) AND low_scale BETWEEN 0 AND 18),
    CHECK((volume IS NULL)=(volume_scale IS NULL) AND volume_scale BETWEEN 0 AND 18)
) STRICT;
CREATE TABLE security_splits (
    id INTEGER PRIMARY KEY,
    security_id INTEGER NOT NULL REFERENCES securities, split_date TEXT,
    numerator INTEGER, numerator_scale INTEGER,
    denominator INTEGER, denominator_scale INTEGER,
    CHECK((numerator IS NULL)=(numerator_scale IS NULL) AND numerator_scale BETWEEN 0 AND 18),
    CHECK((denominator IS NULL)=(denominator_scale IS NULL) AND denominator_scale BETWEEN 0 AND 18)
) STRICT;
CREATE TABLE fx_quotes (
    id INTEGER PRIMARY KEY,
    from_currency TEXT, to_currency TEXT, quote_date TEXT,
    rate INTEGER, rate_scale INTEGER,
    manual_rate INTEGER, manual_rate_scale INTEGER,
    CHECK((rate IS NULL)=(rate_scale IS NULL) AND rate_scale BETWEEN 0 AND 18),
    CHECK((manual_rate IS NULL)=(manual_rate_scale IS NULL) AND manual_rate_scale BETWEEN 0 AND 18)
) STRICT;
CREATE TABLE observations (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES import_batches,
    source TEXT NOT NULL, source_key TEXT NOT NULL, date TEXT NOT NULL, measure TEXT NOT NULL,
    account_id INTEGER REFERENCES accounts, position_id INTEGER REFERENCES positions,
    currency TEXT, places INTEGER CHECK(places BETWEEN 0 AND 18),
    original_account_id TEXT, original_position_id TEXT,
    value INTEGER, value_scale INTEGER,
    CHECK((value IS NULL)=(value_scale IS NULL) AND value_scale BETWEEN 0 AND 18)
) STRICT;
CREATE INDEX prices_by_day ON prices(security_id,quote_date);
CREATE INDEX quote_variants ON price_details(price_id);
CREATE INDEX fx_by_day ON fx_quotes(from_currency,to_currency,quote_date);
CREATE INDEX evidence_by_day ON observations(account_id,date);
