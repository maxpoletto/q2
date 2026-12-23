"""Read a Quicken for Mac backup into a standalone, queryable SQLite register."""

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from itertools import groupby
import os
from pathlib import Path
import re
import sqlite3
import zipfile
import zlib


class BackupError(Exception):
    """The input is damaged or uses an unsupported Quicken format."""


def _date(seconds):
    """Core Data stores seconds since 2001-01-01 UTC, including negative dates."""
    if seconds is not None:
        return (datetime(2001, 1, 1) + timedelta(seconds=seconds)).date().isoformat()


def _read_database(archive):
    candidates = [
        item for item in archive.infolist()
        if item.filename.lower().endswith(".quicken/data")
        and not item.filename.startswith("__MACOSX/")
    ]
    if len(candidates) != 1:
        raise BackupError("Expected exactly one .quicken/data member in the backup.")
    data = candidates[0]
    if data.flag_bits & 1:
        raise BackupError("Encrypted backups are unsupported.")
    if any(item.filename in (data.filename + "-wal", data.filename + "-journal")
           and item.file_size for item in archive.infolist()):
        raise BackupError("Backup includes a database journal. A standalone snapshot is required.")
    if data.file_size > 512 * 1024 * 1024:
        raise BackupError("Database exceeds the 512 MiB in-memory reader limit.")
    contents = archive.read(data)
    if not contents.startswith(b"SQLite format 3\x00"):
        raise BackupError("The .quicken/data member is not a readable SQLite database.")
    return contents


def _copy_entry_tags(db):
    # Core Data embeds entity numbers in the join table and both column names.
    ids = dict(db.execute(
        "SELECT Z_NAME, Z_ENT FROM src.Z_PRIMARYKEY "
        "WHERE Z_NAME IN ('CashFlowTransactionEntry', 'UserTag')"
    ))
    try:
        entry, tag = int(ids["CashFlowTransactionEntry"]), int(ids["UserTag"])
    except (KeyError, TypeError, ValueError) as exc:
        raise BackupError("Missing Core Data entry or tag entity.") from exc
    db.execute(f"""
        INSERT INTO entry_tags
        SELECT link.Z_{entry}CASHFLOWTRANSACTIONENTRIES, link.Z_{tag}USERTAGS
        FROM src.Z_{entry}USERTAGS AS link
        JOIN entries AS e ON e.id = link.Z_{entry}CASHFLOWTRANSACTIONENTRIES
        JOIN tags AS t ON t.id = link.Z_{tag}USERTAGS
    """)


@contextmanager
def open_backup(path, *, observations=None):
    """Yield a read-only connection to the parsed tables. Nothing is extracted to disk."""
    if not hasattr(sqlite3.Connection, "deserialize"):
        raise BackupError("Use Python 3.11+ with SQLite serialization support.")
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("PRAGMA temp_store = MEMORY")
        # The source has circular references. Check them after all inserts.
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute("ATTACH ':memory:' AS src")
        try:
            with zipfile.ZipFile(path) as archive:
                db.deserialize(_read_database(archive), name="src")
        except (zipfile.BadZipFile, NotImplementedError, zlib.error, EOFError) as exc:
            raise BackupError("Expected a readable Quicken for Mac ZIP backup.") from exc
        try:
            if db.execute("PRAGMA src.quick_check").fetchone() != ("ok",):
                raise BackupError("Quicken database failed SQLite quick_check.")
            db.create_function("qdate", 1, _date, deterministic=True)
            db.executescript(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))
            _copy_entry_tags(db)
            db.commit()
            if observations is not None:
                from .evidence import institution
                observations.extend(institution(db))
            db.execute("DETACH src")
        except sqlite3.Error as exc:
            raise BackupError(f"Unsupported or damaged Quicken database ({exc}).") from exc
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA query_only = ON")
        db.row_factory = sqlite3.Row
        yield db


def decimal_value(value):
    """Use the shortest round-trip representation of Quicken's SQLite numbers."""
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value):
        return Decimal(value)  # Fixed-point native adapter
    if isinstance(value, (int, float)):
        amount = Decimal(str(value))
        if amount.is_finite():
            return amount
    raise BackupError("Expected a finite amount or quantity in the register.")


def _check_entries(db):
    rows = db.execute("""
        SELECT t.id, t.amount, e.amount
        FROM register t LEFT JOIN entries e ON e.transaction_id = t.id
        ORDER BY t.id
    """)
    splits, mismatches = 0, []
    for (transaction, amount), group in groupby(rows, key=lambda row: (row[0], row[1])):
        parts = [row[2] for row in group]
        splits += len(parts) > 1
        # Avoid binary floating point accumulation and rounding to a single currency.
        # Allow cancellation across the full SQLite binary64 exponent range
        # (1e-324 through 1e308), plus enough digits for a 64-bit row count.
        with localcontext(prec=660):
            if (amount is None or None in parts
                    or sum(decimal_value(p) for p in parts) != decimal_value(amount)):
                mismatches.append(str(transaction))
    return splits, mismatches


def migration_checks(db):
    """Return source IDs for review. All identifiers travel as strings."""
    checks, _ = migration_review(db)
    return checks


def unlinked_transfers(db, *, native=False):
    """Read the original references and identify excluded opening balances."""
    # Both source formats store exact zero numerically in their underlying
    # tables. The native register views instead expose formatted amounts.
    refs = "main.transfer_references" if native else "transfers"
    for status, entry, transaction, payee, single_zero in db.execute(f"""
        SELECT r.status, e.id, e.transaction_id, p.name,
               t.entity='CashFlowTransaction' AND t.amount=0 AND e.amount=0
               AND NOT EXISTS (SELECT 1 FROM main.entries other
                               WHERE other.transaction_id=e.transaction_id AND other.id<>e.id)
        FROM {refs} r JOIN main.entries e ON r.entry_id=e.id
        LEFT JOIN main.transactions t ON t.id=e.transaction_id
        LEFT JOIN main.payees p ON p.id=t.payee_id
        WHERE r.status IN ('unresolved', 'account_only') ORDER BY e.id
    """):
        opening = (single_zero and isinstance(payee, str) and
                   payee.strip().casefold() in ('opening balance', 'opening cash balance'))
        yield status,entry,transaction,opening


def migration_review(db):
    """Separate zero opening references from findings without editing the source."""
    def ids(query):
        return [str(row[0]) for row in db.execute(query)]

    splits, mismatches = _check_entries(db)
    checks = {
        "splits": splits, "entries": mismatches,
        "paired": 0, "unequal": [], "unresolved": [], "account_only": [], "same_account": [],
        "unknown": ids("""SELECT id FROM register WHERE entity = 'InvestmentTransaction'
                          AND investment_action IS NULL ORDER BY id"""),
        "no_position": ids("""SELECT id FROM register WHERE entity = 'InvestmentTransaction'
                              AND position_id IS NULL ORDER BY id"""),
        "unmatched_lots": ids("SELECT id FROM unmatched_lots ORDER BY id"),
        "broken": [[table, str(key), parent] for table, key, parent, _
                   in db.execute("PRAGMA foreign_key_check")],
        "other": ids("SELECT id FROM transactions EXCEPT SELECT id FROM register ORDER BY id"),
    }
    openings = []
    for status, entry, transaction, opening in unlinked_transfers(db):
        if opening:
            openings.append(str(entry))
        else:
            checks[status].append([str(entry), str(transaction)])

    for first, second, left, right, same_currency, same_account in db.execute("""
        SELECT t.id, o.transaction_id, e.amount, o.amount, a.currency = b.currency, a.id = b.id
        FROM transfers r
        JOIN entries e ON r.entry_id = e.id
        JOIN entries o ON r.other_entry_id = o.id
        JOIN transactions t ON e.transaction_id = t.id
        JOIN accounts a ON t.account_id = a.id
        JOIN accounts b ON r.other_account_id = b.id
        WHERE e.id < o.id ORDER BY e.id
    """):
        checks["paired"] += 1
        if same_account:
            checks["same_account"].append([str(first), str(second)])
        if same_currency and (left is None or right is None or
                              decimal_value(left) != decimal_value(right).copy_negate()):
            checks["unequal"].append([str(first), str(second)])
    return checks, openings


def summary(db):
    """Summarize coverage and integrity without printing personal records."""
    def count(table, where="1"):
        return db.execute(f"SELECT count(*) FROM {table} WHERE {where}").fetchone()[0]

    total, first, last = db.execute(
        "SELECT count(*), min(entered_date), max(entered_date) FROM register"
    ).fetchone()
    currencies = db.execute("SELECT count(DISTINCT currency) FROM accounts").fetchone()[0]
    cash = count("register", "entity = 'CashFlowTransaction'")
    investments = total - cash
    user_tags = count("tags", "entity = 'UserTag'")
    checks = migration_checks(db)
    totals = {k: len(v) if isinstance(v, list) else v for k, v in checks.items()}
    return "\n".join([
        f"{count('accounts'):,} accounts ({count('accounts', 'closed = 1'):,} closed), "
        f"{currencies} currencies",
        f"{total:,} register transactions ({cash:,} cash flow, {investments:,} investment), "
        f"{first} to {last}" if total else "No register transactions",
        f"{count('entries'):,} entries, {totals['splits']:,} multi-entry transactions, "
        f"{totals['entries']:,} entry total mismatches",
        f"{count('payees'):,} payees, {count('categories'):,} categories, "
        f"{user_tags:,} user tags",
        f"{totals['paired']:,} reciprocal transfer pairs, "
        f"{totals['account_only']:,} account-only references, {totals['unresolved']:,} unresolved",
        f"{totals['unequal']:,} same-currency transfer pairs with mismatched amounts",
        f"{totals['same_account']:,} transfer pairs within a single account",
        f"{count('securities'):,} securities, {count('positions'):,} positions, "
        f"{count('lots'):,} lots, {count('lot_changes'):,} lot changes",
        f"{totals['unmatched_lots']:,} lots missing matching initial or latest changes",
        f"{count('prices'):,} prices, {count('security_splits'):,} security splits, "
        f"{count('exchange_rates'):,} exchange rates",
        f"{totals['unknown']:,} investment transactions with unrecognized action, "
        f"{totals['no_position']:,} without a position",
        f"{totals['broken']:,} broken foreign keys, {totals['other']:,} non-register transactions",
    ])


def export(db, path):
    """Save only the projected database, never overwriting an existing file."""
    data = db.serialize()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as output:
        output.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("--export", type=Path, metavar="FILE", help="create a private SQLite file")
    args = parser.parse_args()
    try:
        with open_backup(args.backup) as db:
            print(summary(db))
            if args.export:
                export(db, args.export)
                print(f"Saved unencrypted financial data to {args.export}")
    except (BackupError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
