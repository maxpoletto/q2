"""Build the self-contained, read-only register used by the browser."""

from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
import sqlite3

from . import quicken, reconcile, evidence, native, market


class Snapshot(dict):
    """Keep the local query service out of the browser JSON."""
    market: market.Market


def _records(db, query, decimals=()):
    """Carry source keys and decimal values through JSON without binary rounding."""
    cursor = db.execute(query)
    columns = [description[0] for description in cursor.description]
    keys = [i for i, key in enumerate(columns) if key == 'id' or key.endswith('_id')]
    amounts = [columns.index(key) for key in decimals]
    dates = [i for i, key in enumerate(columns) if key.endswith('_date')]
    rows = []
    for record in cursor:
        row = list(record)
        if any(isinstance(value, bytes) for value in row):
            raise quicken.BackupError("Unexpected binary data in the register.")
        for i in dates:
            if row[i] is not None:
                try:
                    parsed = date.fromisoformat(row[i])
                except (ValueError, TypeError) as exc:
                    raise quicken.BackupError("Invalid calendar date in the register.") from exc
                if row[i] != parsed.isoformat():
                    raise quicken.BackupError("Expected calendar dates in YYYY-MM-DD format.")
        for i in keys:
            if row[i] is not None:
                row[i] = str(row[i])
        for i in amounts:
            if row[i] is not None:
                row[i] = format(quicken.decimal_value(row[i]), 'f')
        rows.append(row)
    return {"columns": columns, "rows": rows}


def quotes(db):
    table = _records(db, """
        SELECT quote_date,from_currency,to_currency,rate,manual_rate
        FROM exchange_rates WHERE quote_date IS NOT NULL ORDER BY quote_date,id
    """, ('rate','manual_rate'))
    rows = []
    for day, base, target, rate, manual in table['rows']:
        if manual and quicken.decimal_value(manual) > 0:
            rows.append([day,base,target,manual,'Manual'])
        elif rate and quicken.decimal_value(rate) > 0:
            rows.append([day,base,target,rate,'Quicken'])
    return {'columns': table['columns'][:4] + ['source'], 'rows': rows}


def snapshot(db, observations=()):
    checks, openings = quicken.migration_review(db)
    postings = {}
    data = reconcile.build_history({
        "quotes": quotes(db),
        "accounts": _records(db, """
            SELECT id, name, type, currency, active, closed FROM accounts ORDER BY id
        """),
        "register": _records(db, """
            SELECT id, account_id, entered_date, posted_date, payee, action, note, fi_note,
                   check_number, reference, amount, currency, investment_action, security,
                   ticker, position_id, units, commission, cost_basis, acquisition_date,
                   placeholder_account_id, placeholder_target_date, order_id,
                   numerator, denominator, entity = 'InvestmentTransaction' AS investment,
                   CASE WHEN entity = 'InvestmentTransaction' THEN type_code END AS investment_code
            FROM register ORDER BY entered_date DESC, order_id DESC, id DESC
        """, ("amount", "units", "commission", "cost_basis", "numerator", "denominator")),
        "entries": _records(db, """
            WITH RECURSIVE transfer_categories(id) AS (
                SELECT id FROM categories WHERE internal_name='Transfer'
                UNION SELECT c.id FROM categories c JOIN transfer_categories p ON c.parent_id=p.id
            )
            SELECT id, transaction_id, category, amount, note, transfer_ref, transfer_status,
                   other_account_id, other_transaction_id,
                   coalesce(category_id IN transfer_categories, 0) transfer_category
            FROM entry_details ORDER BY transaction_id, sequence, id
        """, ("amount",)),
        "lots": _records(db, """
            SELECT id, position_id, acquisition_date, initial_date, latest_date, initial_units, initial_cost_basis,
                   latest_units, latest_cost_basis FROM lots ORDER BY id
        """, ("initial_units", "initial_cost_basis", "latest_units", "latest_cost_basis")),
        "changes": _records(db, """
            SELECT id, lot_id, transaction_id, transaction_date, before_units, after_units,
                   after_position_units, after_position_cost_basis,
                   before_cost_basis, after_cost_basis FROM lot_changes
            ORDER BY transaction_date, id
        """, ("before_units", "after_units", "before_cost_basis", "after_cost_basis",
             "after_position_units", "after_position_cost_basis")),
        "positions": _records(db, """
            SELECT p.id, p.account_id, p.security_id, s.name, s.ticker
            FROM positions p LEFT JOIN securities s ON p.security_id = s.id ORDER BY p.id
        """),
        "security_splits": _records(db, """
            SELECT id, security_id, split_date, numerator, denominator
            FROM security_splits ORDER BY split_date, id
        """, ("numerator", "denominator")),
        "checks": checks,
        "opening_balances": reconcile.table("entry_id", ([key] for key in openings)),
    },postings)
    result = Snapshot(evidence.compare(data, observations))
    result.market = market.Market(db, result, postings)
    return result


def _validate_export(db):
    # Only run views from the reader's own schema. Match definitions as written
    # by SQLite, so a database with similar table names cannot supply our SQL.
    schema = Path(quicken.__file__).with_suffix(".sql").read_text("utf-8")
    expected = {}
    statement = ""
    for line in schema.splitlines(keepends=True):
        if line.startswith("CREATE TABLE ") or line.startswith("CREATE VIEW "):
            statement = line
        elif not statement:
            continue
        else:
            statement += line
        if sqlite3.complete_statement(statement):
            expected[statement.split()[2]] = statement.strip().removesuffix(";")
            statement = ""
    actual = dict(db.execute("""
        SELECT name, sql FROM sqlite_schema
        WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'
    """))
    if actual != expected:
        # Accept the exact previous register definition. Shadow it with our
        # current view in memory so even imports from old exports get code 7.
        previous = expected["register"].replace(" WHEN 7 THEN 'Miscellaneous Expense'", "")
        if actual != dict(expected, register=previous):
            raise quicken.BackupError("Expected an SQLite export from this Quicken reader.")
        db.execute(expected["register"].replace("CREATE VIEW", "CREATE TEMP VIEW", 1))
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise quicken.BackupError("SQLite integrity check failed.")


@contextmanager
def open_source(path):
    """Open a native file, backup or standalone reader export without creating files."""
    path = Path(path)
    with path.open("rb") as source:
        header = source.read(72)
    try:
        if not header.startswith(b"SQLite format 3\x00"):
            observations = []
            with quicken.open_backup(path, observations=observations) as db:
                yield db, observations, "quicken"
            return
        # The SQLite header's first free-list page and total free page
        # count must either both be zero or both be nonzero.
        if any(header[32:36]) != any(header[36:40]):
            raise quicken.BackupError("SQLite free-list integrity check failed.")
        if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal")):
            raise quicken.BackupError("Use a standalone export without a journal.")
        if int.from_bytes(header[68:72], 'big') == native.APPLICATION_ID:
            with native.open_file(path) as db:
                yield db, native.register_views(db), 'native'
            return
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("PRAGMA temp_store = MEMORY")
            db.execute("PRAGMA mmap_size=268435456")
            _validate_export(db)
            db.execute("PRAGMA query_only = ON")
            yield db, [], "export"
    except sqlite3.Error as exc:
        raise quicken.BackupError("Unreadable register database.") from exc


def load(path, references=None):
    with open_source(path) as (db, observations, kind):
        extra = list(evidence.report(references)) if references else []
        if kind == 'native':
            return native_snapshot(db,observations,extra,Path(path).resolve())
        return snapshot(db,observations+extra)


def native_snapshot(db, observations, extra, file):
    data = snapshot(db,observations+extra)
    data.references = extra
    data['settings'] = native.settings(db)
    data.market.rates = data['settings']['rates']
    if data['settings']['version'] >= 3:
        data.market.store = file,file.stat(),data['settings']['uuid']
    return data
