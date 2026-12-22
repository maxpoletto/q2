"""Read a Quicken for Mac backup into a standalone, queryable SQLite register."""

import argparse
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import groupby
import os
from pathlib import Path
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
def open_backup(path):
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
            db.execute("DETACH src")
        except sqlite3.Error as exc:
            raise BackupError(f"Unsupported or damaged Quicken database ({exc}).") from exc
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA query_only = ON")
        db.row_factory = sqlite3.Row
        yield db


def _check_entries(db):
    rows = db.execute("""
        SELECT t.id, t.amount, e.amount
        FROM register t LEFT JOIN entries e ON e.transaction_id = t.id
        ORDER BY t.id
    """)
    splits = mismatches = 0
    for (_, amount), group in groupby(rows, key=lambda row: (row[0], row[1])):
        parts = [row[2] for row in group]
        splits += len(parts) > 1
        # Avoid binary floating point accumulation and rounding to a single currency.
        if (amount is None or None in parts
                or sum(Decimal(str(p)) for p in parts) != Decimal(str(amount))):
            mismatches += 1
    return splits, mismatches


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
    unknown = count("register", "entity = 'InvestmentTransaction' AND investment_action IS NULL")
    no_position = count("register", "entity = 'InvestmentTransaction' AND position_id IS NULL")
    splits, mismatches = _check_entries(db)
    links = Counter(row[0] for row in db.execute("SELECT status FROM transfers"))
    unequal = db.execute("""
        SELECT count(*) FROM transfers r
        JOIN entries e ON r.entry_id = e.id
        JOIN entries o ON r.other_entry_id = o.id
        JOIN transactions t ON e.transaction_id = t.id
        JOIN accounts a ON t.account_id = a.id
        JOIN accounts b ON r.other_account_id = b.id
        WHERE e.id < o.id AND a.currency = b.currency AND e.amount <> -o.amount
    """).fetchone()[0]
    broken = sum(1 for _ in db.execute("PRAGMA foreign_key_check"))
    return "\n".join([
        f"{count('accounts'):,} accounts ({count('accounts', 'closed = 1'):,} closed), "
        f"{currencies} currencies",
        f"{total:,} register transactions ({cash:,} cash flow, {investments:,} investment), "
        f"{first} to {last}" if total else "No register transactions",
        f"{count('entries'):,} entries, {splits:,} multi-entry transactions, "
        f"{mismatches:,} entry total mismatches",
        f"{count('payees'):,} payees, {count('categories'):,} categories, "
        f"{user_tags:,} user tags",
        f"{links['paired'] // 2:,} reciprocal transfer pairs, "
        f"{links['account_only']:,} account-only references, {links['unresolved']:,} unresolved",
        f"{unequal:,} same-currency transfer pairs with mismatched amounts",
        f"{count('securities'):,} securities, {count('positions'):,} positions, "
        f"{count('lots'):,} lots, {count('lot_changes'):,} lot changes",
        f"{count('unmatched_lots'):,} lots missing matching initial or latest changes",
        f"{count('prices'):,} prices, {count('security_splits'):,} security splits, "
        f"{count('exchange_rates'):,} exchange rates",
        f"{unknown:,} investment transactions with unrecognized action, "
        f"{no_position:,} without a position",
        f"{broken:,} broken foreign keys, {count('transactions') - total:,} non-register transactions",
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
