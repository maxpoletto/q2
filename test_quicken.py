from contextlib import closing, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import os
from pathlib import Path
import sqlite3
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import quicken
from q2 import quicken as reader


def archive(members):
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as backup:
        for name, contents in members.items():
            backup.writestr(name, contents)
    stream.seek(0)
    return stream


def sample(changes=""):
    with closing(sqlite3.connect(":memory:")) as source:
        source.executescript(Path(__file__).with_name("test_backup.sql").read_text("utf-8"))
        source.executescript(changes)
        return archive({
            "Sample.quicken/data": source.serialize(),
            "Sample.quicken/._data": b"ignored",
            "__MACOSX/Sample.quicken/data": b"ignored",
        })


class ReaderTests(unittest.TestCase):
    def test_archive_limits_before_read(self):
        with zipfile.ZipFile(sample()) as source:
            info = source.getinfo("Sample.quicken/data")
            info.flag_bits |= 1
            with self.assertRaisesRegex(quicken.BackupError, "Encrypted"):
                reader._read_database(source)
            info.flag_bits = 0
            info.file_size = 512 * 1024 * 1024 + 1
            with self.assertRaisesRegex(quicken.BackupError, "limit"):
                reader._read_database(source)

    def test_sqlite_capability_and_integrity(self):
        with patch.object(sqlite3, "Connection", object):
            with self.assertRaisesRegex(quicken.BackupError, "serialization"):
                with quicken.open_backup(BytesIO()):
                    self.fail("expected capability check")
        with zipfile.ZipFile(sample()) as source:
            bad = bytearray(source.read("Sample.quicken/data"))
        bad[36:40] = (5).to_bytes(4, "big")
        with self.assertRaisesRegex(quicken.BackupError, "quick_check"):
            with quicken.open_backup(archive({"A.quicken/data": bad})):
                self.fail("expected consistency check")

    def test_affected_records(self):
        changes = """
            INSERT INTO ZACCOUNT (Z_PK, ZNAME) VALUES (4, 'Savings');
            UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT = -15.001 WHERE Z_PK = 3;
            UPDATE ZTRANSACTION SET ZUSERPAYEE = 999 WHERE Z_PK = 100;
            DELETE FROM ZLOTMOD;
        """
        with quicken.open_backup(sample(changes)) as db:
            checks = quicken.migration_checks(db)
            self.assertEqual(checks['entries'], ['101'])
            self.assertEqual(checks['unequal'], [['101', '102']])
            self.assertEqual(checks['unresolved'], [['5', '103'], ['6', '103']])
            self.assertEqual(checks['account_only'], [])
            self.assertEqual(checks['unknown'], ['105'])
            self.assertEqual(checks['no_position'], ['105'])
            self.assertEqual(checks['unmatched_lots'], ['14'])
            self.assertEqual(checks['broken'], [['transactions', '100', 'payees']])
            self.assertEqual(checks['other'], ['107'])
            self.assertEqual(checks['paired'], 1)
            self.assertEqual(checks['splits'], 2)
            self.assertIn("2 unresolved", quicken.summary(db))

    def test_mixed_currency_transfer_and_missing_entry(self):
        changes = """
            UPDATE ZACCOUNT SET ZCURRENCY = 'USD' WHERE Z_PK = 2;
            UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT = 13 WHERE Z_PK = 4;
            DELETE FROM ZCASHFLOWTRANSACTIONENTRY WHERE Z_PK = 8;
        """
        with quicken.open_backup(sample(changes)) as db:
            checks = quicken.migration_checks(db)
            self.assertEqual(checks['unequal'], [])
            self.assertEqual(checks['entries'], ['102', '105'])

    def test_pair_within_one_account_is_reviewable(self):
        with quicken.open_backup(sample("UPDATE ZTRANSACTION SET ZACCOUNT=1 WHERE Z_PK=102")) as db:
            checks = quicken.migration_checks(db)
            self.assertEqual(checks['paired'], 1)
            self.assertEqual(checks['same_account'], [['101','102']])
            self.assertEqual(checks['unequal'], [])

    def test_reader_cli(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / "sample.quickenbackup"
            target = Path(folder) / "out.sqlite"
            source.write_bytes(sample().getvalue())
            for script in [quicken.__file__, reader.__file__]:
                with patch('sys.argv', [script, str(source)]), redirect_stdout(StringIO()) as out:
                    runpy.run_path(script, run_name='__main__')
                    self.assertIn("6 register transactions", out.getvalue())
                    self.assertFalse(target.exists())
            with patch('sys.argv', ['quicken', str(source), '--export', str(target)]):
                with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()):
                    quicken.main()
                    self.assertIn("6 register transactions", out.getvalue())
                    with self.assertRaises(SystemExit) as error:
                        quicken.main()
                    self.assertEqual(error.exception.code, 1)

    def test_register(self):
        with quicken.open_backup(sample()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM register").fetchone()[0], 6)
            self.assertEqual(db.execute("SELECT count(*) FROM downloads").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM transactions").fetchone()[0], 7)
            row = db.execute("SELECT * FROM register WHERE id = 100").fetchone()
            self.assertEqual(row["account"], "Compte été")
            self.assertEqual(row["currency"], "EUR")
            self.assertEqual(row["payee"], "Railway")
            self.assertEqual(row["fitid"], "0001")
            self.assertEqual(row["entered_date"], "2000-12-31")
            self.assertEqual(row["posted_date"], "2001-01-01")
            parts = db.execute("""
                SELECT category, amount FROM entry_details
                WHERE transaction_id = 100 ORDER BY sequence
            """)
            self.assertEqual(list(map(tuple, parts)), [("Travel:Train", -0.1), ("Travel", -0.2)])
            links = db.execute("SELECT * FROM entry_tags")
            self.assertEqual(list(map(tuple, links)), [(1, 7)])
            report = quicken.summary(db)
            self.assertIn("0 entry total mismatches", report)
            self.assertIn("0 broken foreign keys", report)
            self.assertNotIn("Railway", report)
            self.assertNotIn("Compte été", report)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM entries")

    def test_transfer_identity(self):
        with quicken.open_backup(sample()) as db:
            rows = db.execute("""
                SELECT id, transfer_status, other_account_id, other_entry_id, other_transaction_id
                FROM entry_details WHERE transfer_ref IS NOT NULL ORDER BY id
            """)
            self.assertEqual(list(map(tuple, rows)), [
                (3, "paired", 2, 4, 102), (4, "paired", 1, 3, 101),
                (5, "account_only", 2, None, None), (6, "unresolved", None, None, None),
            ])

    def test_investments(self):
        with quicken.open_backup(sample()) as db:
            row = db.execute("""
                SELECT r.ticker, r.investment_action, r.units, r.commission, r.cost_basis,
                       l.latest_units, p.close FROM register r
                JOIN lot_changes c ON c.transaction_id = r.id
                JOIN lots l ON l.id = c.lot_id
                JOIN prices p ON p.security_id = r.security_id
            """).fetchone()
            self.assertEqual(tuple(row), ("TEST", "Buy", 0.12345678, 0.25, 35.25, 0.12345678, 283.5))
            unknown = db.execute("SELECT * FROM register WHERE id = 105").fetchone()
            self.assertEqual(unknown["type_code"], 999)
            self.assertIsNone(unknown["investment_action"])
            self.assertIsNone(unknown["position_id"])
            self.assertIsNone(db.execute("SELECT * FROM unmatched_lots").fetchone())

    def test_discrepancies(self):
        changes = """
            UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT = -15.001 WHERE Z_PK = 3;
            UPDATE ZLOT SET ZLATESTUNITS = 0;
            UPDATE ZTRANSACTION SET ZUSERPAYEE = 999 WHERE Z_PK = 100;
        """
        with quicken.open_backup(sample(changes)) as db:
            report = quicken.summary(db)
            self.assertIn("1 entry total mismatches", report)
            self.assertIn("1 same-currency transfer pairs with mismatched amounts", report)
            self.assertIn("1 lots missing matching", report)
            self.assertIn("1 broken foreign keys", report)

    def test_export_is_private_standalone_and_exclusive(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "money.sqlite"
            with quicken.open_backup(sample()) as db:
                quicken.export(db, path)
                with self.assertRaises(FileExistsError):
                    quicken.export(db, path)
            if os.name == 'posix':
                self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertNotIn(b"omit-this-number", path.read_bytes())
            with closing(sqlite3.connect(path)) as saved:
                self.assertEqual(saved.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertEqual(saved.execute("SELECT count(*) FROM register").fetchone(), (6,))
                self.assertEqual(saved.execute("SELECT count(*) FROM entry_details").fetchone(), (8,))

    def test_unsupported_backups(self):
        for bad in [
            BytesIO(b"not a backup"), archive({}), archive({"A.quicken/data": b"unknown"}),
            archive({"A.quicken/data": b"", "B.quicken/data": b""}),
            archive({"A.quicken/data": b"", "A.quicken/data-wal": b"pending"}),
            sample("DROP TABLE ZTAG;"),
            sample("DELETE FROM Z_PRIMARYKEY WHERE Z_NAME = 'UserTag';"),
            archive({"A.quicken/data": b"SQLite format 3\x00" + bytes(256)}),
        ]:
            with self.subTest(), self.assertRaises(quicken.BackupError):
                with quicken.open_backup(bad):
                    self.fail("Expected unsupported backup to be rejected")


if __name__ == "__main__":
    unittest.main()
