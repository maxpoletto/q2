-- Project the Quicken for Mac Core Data store ("src") into a new database.
-- Preserve Z_PK for relationships. ZQUICKENID is a different namespace.
-- Every table with ZDELETIONCOUNT can contain tombstones.

CREATE TABLE accounts (
    id INTEGER PRIMARY KEY, quicken_id INTEGER, guid TEXT, name TEXT,
    type TEXT, currency TEXT, active INTEGER, closed INTEGER, closed_date TEXT,
    taxable INTEGER, used_in_reports INTEGER, description TEXT, notes TEXT
);
INSERT INTO accounts
SELECT Z_PK, ZQUICKENID, ZGUID, ZNAME, ZTYPENAME, ZCURRENCY, ZACTIVE, ZCLOSED,
       qdate(ZCLOSEDDATE), ZTAXABLE, ZUSEDINREPORTS, ZUSERDESCRIPTION, ZNOTES
FROM src.ZACCOUNT WHERE ZDELETIONCOUNT = 0;

CREATE TABLE payees (
    id INTEGER PRIMARY KEY, quicken_id INTEGER, guid TEXT, name TEXT
);
INSERT INTO payees
SELECT Z_PK, ZQUICKENID, ZGUID, ZNAME
FROM src.ZUSERPAYEE WHERE ZDELETIONCOUNT = 0;

CREATE TABLE actions (id INTEGER PRIMARY KEY, name TEXT);
INSERT INTO actions
SELECT Z_PK, ZNAME FROM src.ZCASHFLOWACTION WHERE ZDELETIONCOUNT = 0;

CREATE TABLE tags (
    id INTEGER PRIMARY KEY, quicken_id INTEGER, guid TEXT, entity TEXT,
    name TEXT, internal_name TEXT, parent_id INTEGER REFERENCES tags,
    type_code INTEGER, hidden INTEGER
);
INSERT INTO tags
SELECT t.Z_PK, t.ZQUICKENID, t.ZGUID, k.Z_NAME, t.ZNAME, t.ZINTERNALNAME,
       t.ZPARENTCATEGORY, t.ZTYPE, t.ZHIDDEN
FROM src.ZTAG AS t LEFT JOIN src.Z_PRIMARYKEY AS k ON t.Z_ENT = k.Z_ENT
WHERE t.ZDELETIONCOUNT = 0;

CREATE VIEW categories AS
WITH RECURSIVE paths(id, path) AS (
    SELECT id, name FROM tags WHERE entity = 'CategoryTag' AND parent_id IS NULL
    UNION ALL
    SELECT t.id, p.path || ':' || t.name
    FROM tags t JOIN paths p ON p.id = t.parent_id WHERE t.entity = 'CategoryTag'
)
SELECT t.*, p.path FROM tags t LEFT JOIN paths p ON p.id = t.id
WHERE t.entity = 'CategoryTag';

CREATE TABLE entry_tags (
    entry_id INTEGER REFERENCES entries, tag_id INTEGER REFERENCES tags,
    PRIMARY KEY (entry_id, tag_id)
);
-- The source join table has model-specific numeric prefixes. See quicken.py.

CREATE TABLE securities (
    id INTEGER PRIMARY KEY, quicken_id INTEGER, guid TEXT, name TEXT,
    ticker TEXT, currency TEXT, type_code INTEGER, asset_class TEXT,
    cost_basis_algorithm INTEGER, shares_per_contract NUMERIC,
    strike_price NUMERIC, expiration_date TEXT, maturity_date TEXT
);
INSERT INTO securities
SELECT Z_PK, ZQUICKENID, ZGUID, ZNAME, ZTICKER, ZCURRENCY, ZTYPE, ZASSETCLASS,
       ZCOSTBASISALGORITHM, ZSHARESPERCONTRACT, ZSTRIKEPRICE,
       qdate(ZEXPIREDATE), qdate(ZDEBTMATURITYDATE)
FROM src.ZSECURITY WHERE ZDELETIONCOUNT = 0;

CREATE TABLE security_ids (
    id INTEGER PRIMARY KEY, security_id INTEGER REFERENCES securities,
    type TEXT, identifier TEXT
);
INSERT INTO security_ids
SELECT Z_PK, ZSECURITY, ZUNIQUEIDTYPE, ZUNIQUEID
FROM src.ZSECURITYID WHERE ZDELETIONCOUNT = 0;

CREATE TABLE positions (
    id INTEGER PRIMARY KEY, quicken_id INTEGER, guid TEXT,
    account_id INTEGER REFERENCES accounts, security_id INTEGER REFERENCES securities,
    type_code INTEGER, cost_basis_algorithm INTEGER,
    identifier_type TEXT, identifier TEXT
);
INSERT INTO positions
SELECT Z_PK, ZQUICKENID, ZGUID, ZACCOUNT, ZSECURITY, ZTYPE,
       ZCOSTBASISALGORITHM, ZUNIQUEIDTYPE, ZUNIQUEID
FROM src.ZPOSITION WHERE ZDELETIONCOUNT = 0;

-- Downloaded statement records can be unmatched or shared by register rows.
CREATE TABLE downloads (
    id INTEGER PRIMARY KEY, account_id INTEGER REFERENCES accounts,
    fitid TEXT, posted_date TEXT, amount NUMERIC, statement_payee TEXT,
    type_code INTEGER, source TEXT, identifier_type TEXT, identifier TEXT,
    units NUMERIC, commission NUMERIC, fees NUMERIC, taxes NUMERIC,
    income_type TEXT, withholding NUMERIC, state_withholding NUMERIC
);
INSERT INTO downloads
SELECT Z_PK, ZACCOUNT, ZFITRANSACTIONID, qdate(ZPOSTEDDATE), ZAMOUNT,
       ZSTATEMENTPAYEENAME, ZTYPE, ZDATASOURCE, ZUNIQUEIDTYPE, ZUNIQUEID,
       ZUNITS, ZCOMMISSION, ZFEES, ZTAXES, ZINCOMETYPE, ZWITHHOLDING, ZSTATEWITHHOLDING
FROM src.ZFITRANSACTION WHERE ZDELETIONCOUNT = 0;

CREATE TABLE transactions (
    id INTEGER PRIMARY KEY, quicken_id INTEGER, guid TEXT, entity TEXT,
    account_id INTEGER REFERENCES accounts, entered_date TEXT, posted_date TEXT,
    order_id INTEGER, amount NUMERIC, type_code INTEGER,
    payee_id INTEGER REFERENCES payees, action_id INTEGER REFERENCES actions,
    check_number TEXT, reference TEXT, note TEXT, fi_note TEXT,
    reconcile_status INTEGER, exclude_from_reports INTEGER, source TEXT,
    download_id INTEGER REFERENCES downloads, position_id INTEGER REFERENCES positions,
    units NUMERIC, commission NUMERIC, cost_basis NUMERIC, cost_basis_algorithm INTEGER,
    acquisition_date TEXT, numerator NUMERIC, denominator NUMERIC, tax_exempt INTEGER,
    placeholder_account_id INTEGER REFERENCES accounts, placeholder_target_date TEXT,
    placeholder_target_balance NUMERIC, placeholder_target_units NUMERIC,
    placeholder_units_on_target_date NUMERIC, placeholder_cost_basis NUMERIC,
    placeholder_cost_basis_units NUMERIC
);
INSERT INTO transactions
SELECT t.Z_PK, t.ZQUICKENID, t.ZGUID, k.Z_NAME, t.ZACCOUNT,
       qdate(t.ZENTEREDDATE), qdate(t.ZPOSTEDDATE), t.ZORDERID, t.ZAMOUNT,
       t.ZTYPE, t.ZUSERPAYEE, t.ZACTION, t.ZCHECKNUMBER, t.ZREFERENCE,
       t.ZNOTE, t.ZFINOTE, t.ZRECONCILESTATUS, t.ZEXCLUDEFROMREPORTS, t.ZDATASOURCE,
       t.ZFITRANSACTION, t.ZPOSITION, t.ZUNITS, t.ZCOMMISSION, t.ZCOSTBASIS,
       t.ZCOSTBASISALGORITHM, qdate(t.ZACQUISITIONDATE), t.ZNUMERATOR, t.ZDENOMINATOR,
       t.ZTAXEXEMPT, t.ZPLACEHOLDERACCOUNT, qdate(t.ZPLACEHOLDERTARGETDATE),
       t.ZPLACEHOLDERTARGETBALANCE, t.ZPLACEHOLDERTARGETUNITS,
       t.ZPLACEHOLDERUNITSONTARGETDATE, t.ZPLACEHOLDERCOSTBASIS, t.ZPLACEHOLDERCOSTBASISUNITS
FROM src.ZTRANSACTION AS t LEFT JOIN src.Z_PRIMARYKEY AS k ON t.Z_ENT = k.Z_ENT
WHERE t.ZDELETIONCOUNT = 0;
CREATE INDEX transactions_account_date ON transactions(account_id, entered_date, order_id);
CREATE INDEX transactions_position ON transactions(position_id);

CREATE TABLE entries (
    id INTEGER PRIMARY KEY, quicken_id INTEGER UNIQUE, guid TEXT,
    transaction_id INTEGER REFERENCES transactions, sequence INTEGER,
    category_id INTEGER REFERENCES tags, amount NUMERIC, note TEXT, transfer_ref TEXT
);
INSERT INTO entries
SELECT Z_PK, ZQUICKENID, ZGUID, ZPARENT, ZSEQUENCENUMBER, ZCATEGORYTAG,
       ZAMOUNT, ZNOTE, ZTRANSFER
FROM src.ZCASHFLOWTRANSACTIONENTRY WHERE ZDELETIONCOUNT = 0;
CREATE INDEX entries_transaction ON entries(transaction_id, sequence);

-- Only reciprocal Quicken entry IDs establish a pair. A name alone can
-- identify an account, never its corresponding transaction.
CREATE TABLE transfers (
    entry_id INTEGER PRIMARY KEY REFERENCES entries,
    other_entry_id INTEGER REFERENCES entries, other_account_id INTEGER REFERENCES accounts,
    status TEXT
);
INSERT INTO transfers
WITH unique_names AS (
    SELECT name, min(id) AS id FROM accounts GROUP BY name HAVING count(*) = 1
)
SELECT e.id, other.id, coalesce(t.account_id, a.id),
       CASE WHEN other.id IS NOT NULL THEN 'paired'
            WHEN a.id IS NOT NULL THEN 'account_only' ELSE 'unresolved' END
FROM entries e
LEFT JOIN entries other ON other.quicken_id = e.transfer_ref
    AND other.transfer_ref = CAST(e.quicken_id AS TEXT)
    AND e.transfer_ref = CAST(other.quicken_id AS TEXT)
    AND other.id <> e.id
LEFT JOIN transactions t ON t.id = other.transaction_id
LEFT JOIN unique_names a ON a.name = e.transfer_ref AND other.id IS NULL
WHERE e.transfer_ref IS NOT NULL;

CREATE TABLE lots (
    id INTEGER PRIMARY KEY, quicken_id INTEGER, guid TEXT,
    position_id INTEGER REFERENCES positions, acquisition_date TEXT,
    initial_date TEXT, initial_units NUMERIC, initial_cost_basis NUMERIC,
    latest_date TEXT, latest_units NUMERIC, latest_cost_basis NUMERIC
);
INSERT INTO lots
SELECT Z_PK, ZQUICKENID, ZGUID, ZPOSITION, qdate(ZACQUISITIONDATE),
       qdate(ZINITIALTRANSACTIONDATE), ZINITIALUNITS, ZINITIALCOSTBASIS,
       qdate(ZLATESTTRANSACTIONDATE), ZLATESTUNITS, ZLATESTCOSTBASIS
FROM src.ZLOT WHERE ZDELETIONCOUNT = 0;
CREATE INDEX lots_position ON lots(position_id);

CREATE TABLE lot_changes (
    id INTEGER PRIMARY KEY, lot_id INTEGER REFERENCES lots,
    transaction_id INTEGER REFERENCES transactions, transaction_date TEXT,
    assignment_id INTEGER REFERENCES lot_assignments, term_type INTEGER,
    before_units NUMERIC, after_units NUMERIC, before_cost_basis NUMERIC,
    after_cost_basis NUMERIC, after_position_units NUMERIC, after_position_cost_basis NUMERIC
);
INSERT INTO lot_changes
SELECT Z_PK, ZLOT, ZTRANSACTION, qdate(ZTRANSACTIONDATE), ZLOTASSIGNMENT, ZTERMTYPE,
       ZBEFOREUNITS, ZAFTERUNITS, ZBEFORECOSTBASIS, ZAFTERCOSTBASIS,
       ZAFTERPOSITIONUNITS, ZAFTERPOSITIONCOSTBASIS
FROM src.ZLOTMOD WHERE ZDELETIONCOUNT = 0;
CREATE INDEX changes_lot ON lot_changes(lot_id, transaction_date);
CREATE INDEX changes_transaction ON lot_changes(transaction_id);

-- Several changes may happen on the same date. Check for a matching
-- snapshot on that date without assuming an ordering of same-day trades.
CREATE VIEW unmatched_lots AS
SELECT l.* FROM lots l
WHERE NOT EXISTS (
    SELECT 1 FROM lot_changes c WHERE c.lot_id = l.id
    AND c.transaction_date = l.initial_date AND c.after_units IS l.initial_units
    AND c.after_cost_basis IS l.initial_cost_basis
) OR NOT EXISTS (
    SELECT 1 FROM lot_changes c WHERE c.lot_id = l.id
    AND c.transaction_date = l.latest_date AND c.after_units IS l.latest_units
    AND c.after_cost_basis IS l.latest_cost_basis
);

CREATE TABLE lot_assignments (
    id INTEGER PRIMARY KEY, source_transaction_id INTEGER REFERENCES transactions,
    destination_transaction_id INTEGER REFERENCES transactions,
    lot_change_id INTEGER REFERENCES lot_changes, units NUMERIC
);
INSERT INTO lot_assignments
SELECT Z_PK, ZSOURCETRANSACTION, ZDESTINATIONTRANSACTION, ZLOTMOD, ZUNITS
FROM src.ZLOTASSIGNMENT WHERE ZDELETIONCOUNT = 0;

CREATE TABLE prices (
    id INTEGER PRIMARY KEY, security_id INTEGER REFERENCES securities,
    quote_date TEXT, close NUMERIC, open NUMERIC, high NUMERIC, low NUMERIC,
    volume NUMERIC, source TEXT
);
INSERT INTO prices
SELECT Z_PK, ZSECURITY, qdate(ZQUOTEDATE), ZCLOSINGPRICE, ZOPENINGPRICE,
       ZHIGHESTPRICE, ZLOWESTPRICE, ZVOLUME, ZCHOSENDETAILDATASOURCE
FROM src.ZSECURITYQUOTE WHERE ZDELETIONCOUNT = 0;
CREATE INDEX prices_security_date ON prices(security_id, quote_date);

CREATE TABLE price_details (
    id INTEGER PRIMARY KEY, price_id INTEGER REFERENCES prices, source TEXT,
    close NUMERIC, open NUMERIC, high NUMERIC, low NUMERIC, volume NUMERIC
);
INSERT INTO price_details
SELECT Z_PK, ZSECURITYQUOTE, ZDATASOURCE, ZCLOSINGPRICE, ZOPENINGPRICE,
       ZHIGHESTPRICE, ZLOWESTPRICE, ZVOLUME
FROM src.ZSECURITYQUOTEDETAIL WHERE ZDELETIONCOUNT = 0;
CREATE INDEX details_price ON price_details(price_id);

CREATE TABLE security_splits (
    id INTEGER PRIMARY KEY, security_id INTEGER REFERENCES securities,
    split_date TEXT, numerator NUMERIC, denominator NUMERIC
);
INSERT INTO security_splits
SELECT Z_PK, ZSECURITY, qdate(ZSPLITDATE), ZNUMERATOR, ZDENOMINATOR
FROM src.ZSECURITYSPLIT WHERE ZDELETIONCOUNT = 0;

CREATE TABLE exchange_rates (
    id INTEGER PRIMARY KEY, from_currency TEXT, to_currency TEXT,
    quote_date TEXT, rate NUMERIC, manual_rate NUMERIC
);
INSERT INTO exchange_rates
SELECT Z_PK, ZFROMCURRENCY, ZTOCURRENCY, qdate(ZQUOTEDATE), ZEXCHANGERATE,
       ZMANUALEXCHANGERATE
FROM src.ZFOREXQUOTE WHERE ZDELETIONCOUNT = 0;

-- One row per register transaction. Labels inferred from categories and unit
-- movements in the sample. Keep the original type_code even for unknown types.
CREATE VIEW register AS
SELECT t.*, a.name AS account, a.currency, p.name AS payee, x.name AS action,
       s.id AS security_id, s.name AS security, s.ticker, d.fitid,
       CASE WHEN t.entity = 'InvestmentTransaction' THEN CASE t.type_code
           WHEN 2 THEN 'Add Shares' WHEN 3 THEN 'Buy' WHEN 7 THEN 'Miscellaneous Expense'
           WHEN 8 THEN 'Long-term Capital Gain' WHEN 9 THEN 'Short-term Capital Gain'
           WHEN 10 THEN 'Dividend' WHEN 11 THEN 'Interest'
           WHEN 13 THEN 'Reinvest Long-term Capital Gain'
           WHEN 14 THEN 'Reinvest Short-term Capital Gain'
           WHEN 15 THEN 'Reinvest Dividend' WHEN 17 THEN 'Remove Shares'
           WHEN 19 THEN 'Sell' WHEN 23 THEN 'Stock Split'
       END END AS investment_action
FROM transactions t
LEFT JOIN accounts a ON a.id = t.account_id
LEFT JOIN payees p ON p.id = t.payee_id
LEFT JOIN actions x ON x.id = t.action_id
LEFT JOIN positions pos ON pos.id = t.position_id
LEFT JOIN securities s ON s.id = pos.security_id
LEFT JOIN downloads d ON d.id = t.download_id
WHERE t.entity IN ('CashFlowTransaction', 'InvestmentTransaction');

CREATE VIEW entry_details AS
SELECT e.*, c.path AS category, r.status AS transfer_status,
       r.other_account_id, r.other_entry_id, other.transaction_id AS other_transaction_id
FROM entries e
LEFT JOIN categories c ON c.id = e.category_id
LEFT JOIN transfers r ON r.entry_id = e.id
LEFT JOIN entries other ON other.id = r.other_entry_id;
