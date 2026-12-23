-- Private connection-local read adapter. All underlying amounts remain integers.
CREATE TEMP VIEW exchange_rates AS
SELECT id, from_currency, to_currency, quote_date, unpack(rate, rate_scale) rate,
       unpack(manual_rate, manual_rate_scale) manual_rate FROM main.fx_quotes;

CREATE TEMP VIEW register AS
SELECT t.id, t.account_id, t.entered_date, t.posted_date, t.order_id,
       t.entity, t.type_code, p.name payee, x.name action, t.note, t.fi_note,
       t.check_number, t.reference, money(t.amount) amount, a.currency,
       coalesce(i.investment_action, CASE WHEN t.kind='investment' AND t.type_code=7
           THEN 'Miscellaneous Expense' END) investment_action,
       s.name security, s.ticker, i.position_id,
       quantity(i.units) units, money(i.commission) commission,
       money(i.cost_basis) cost_basis, i.acquisition_date,
       t.placeholder_account_id, t.placeholder_target_date,
       unpack(i.numerator,i.numerator_scale) numerator,
       unpack(i.denominator,i.denominator_scale) denominator
FROM main.transactions t JOIN main.accounts a ON t.account_id=a.id
LEFT JOIN main.payees p ON p.id=t.payee_id
LEFT JOIN main.actions x ON x.id=t.action_id
LEFT JOIN main.investment_events i ON i.transaction_id=t.id
LEFT JOIN main.positions pos ON pos.id=i.position_id
LEFT JOIN main.securities s ON s.id=pos.security_id
WHERE t.kind IN ('cash','investment');

CREATE TEMP VIEW entries AS
SELECT id, transaction_id, category_id, sequence, money(amount) amount, note, transfer_ref
FROM main.entries;

CREATE TEMP VIEW transfers AS
WITH legs(entry_id, other_entry_id) AS (
    SELECT entry_id, other_entry_id FROM main.transfers
    UNION ALL SELECT other_entry_id, entry_id FROM main.transfers
)
SELECT l.entry_id,l.other_entry_id,t.account_id other_account_id,'paired' status
FROM legs l JOIN main.entries e ON e.id=l.other_entry_id
JOIN main.transactions t ON t.id=e.transaction_id
UNION ALL SELECT entry_id,NULL,other_account_id,status FROM main.transfer_references;

CREATE TEMP VIEW entry_details AS
WITH RECURSIVE paths(id,path) AS (
    SELECT id,name FROM main.categories WHERE parent_id IS NULL
    UNION ALL SELECT c.id,p.path || ':' || c.name
    FROM main.categories c JOIN paths p ON c.parent_id=p.id
)
SELECT e.*, p.path category, t.status transfer_status, t.other_account_id,
       other.transaction_id other_transaction_id
FROM entries e LEFT JOIN paths p ON p.id=e.category_id
LEFT JOIN transfers t ON t.entry_id=e.id
LEFT JOIN main.entries other ON other.id=t.other_entry_id;

CREATE TEMP VIEW lots AS
SELECT id, position_id, acquisition_date, initial_date, latest_date,
       quantity(initial_units) initial_units, quantity(latest_units) latest_units,
       money(initial_cost_basis) initial_cost_basis, money(latest_cost_basis) latest_cost_basis
FROM main.lots;

CREATE TEMP VIEW lot_changes AS
SELECT id, lot_id, transaction_id, transaction_date, quantity(before_units) before_units,
       quantity(after_units) after_units, quantity(after_position_units) after_position_units,
       money(before_cost_basis) before_cost_basis, money(after_cost_basis) after_cost_basis,
       money(after_position_cost_basis) after_position_cost_basis
FROM main.lot_changes;

CREATE TEMP VIEW unmatched_lots AS
SELECT l.id FROM main.lots l WHERE NOT EXISTS (
    SELECT 1 FROM main.lot_changes c WHERE c.lot_id=l.id
    AND c.transaction_date=l.initial_date AND c.after_units IS l.initial_units
    AND c.after_cost_basis IS l.initial_cost_basis
) OR NOT EXISTS (
    SELECT 1 FROM main.lot_changes c WHERE c.lot_id=l.id
    AND c.transaction_date=l.latest_date AND c.after_units IS l.latest_units
    AND c.after_cost_basis IS l.latest_cost_basis
);

CREATE TEMP VIEW security_splits AS
SELECT id,security_id,split_date,unpack(numerator,numerator_scale) numerator,
       unpack(denominator,denominator_scale) denominator FROM main.security_splits;
