import json
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import quicken
from q2 import native
from q2.reconcile import as_of
from q2.snapshot import load, snapshot
from tests.fixtures import OPENINGS, read, sample


EXPENSE = """
    INSERT INTO ZTAG (Z_PK,Z_ENT,ZNAME) VALUES (20,20,'Fees & Charges');
    UPDATE ZTRANSACTION SET ZTYPE=7 WHERE Z_PK=100;
    UPDATE ZTRANSACTION SET ZTYPE=7,ZPOSITION=12,ZENTEREDDATE=86400,ZUNITS=0,
        ZAMOUNT=-1.25 WHERE Z_PK=105;
    UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT=-1.25,ZCATEGORYTAG=20 WHERE Z_PK=8;
"""


def records(data, key):
    table = data[key]
    return {row[0]: dict(zip(table['columns'], row, strict=True)) for row in table['rows']}


class SnapshotTests(unittest.TestCase):
    def check_expense(self, path):
        before = path.read_bytes()
        data = load(path)
        self.assertEqual(path.read_bytes(),before)
        rows = records(data,'register').values()
        expense, = [r for r in rows if r['investment_code']==7]
        self.assertEqual(expense['investment_action'],'Miscellaneous Expense')
        self.assertFalse(any(r['investment_action'] for r in rows if not r['investment']))
        entry, = [e for e in records(data,'entries').values() if e['transaction_id']==expense['id']]
        self.assertEqual(entry['category'],'Fees & Charges')
        self.assertEqual(data['checks']['unknown'],[])
        result = as_of(data)
        self.assertEqual(result['findings'],[])
        holding, = result['holdings']
        self.assertFalse(holding['uncertain'])
        self.assertEqual(holding['register_units'],holding['units'])
        self.assertEqual(holding['units'],'0.12345678')
        self.assertEqual(holding['cost_basis'],'35.25')
        self.assertEqual(next(c['amount'] for c in result['cash']
                              if c['account_id']==expense['account_id']),'-36.5')

    def test_miscellaneous_expense_and_existing_native_files(self):
        with TemporaryDirectory() as folder:
            source = Path(folder)/'sample.quickenbackup'
            source.write_bytes(sample(EXPENSE).getvalue())
            self.check_expense(source)
            book = source.with_suffix('.q2')
            native.import_file(source,book)
            self.check_expense(book)
            with closing(sqlite3.connect(book)) as db, db:
                # Simulate a Q2 import made before the code was recognized.
                self.assertEqual(db.execute("""UPDATE investment_events SET investment_action=NULL
                    WHERE investment_action='Miscellaneous Expense'""").rowcount,1)
            self.check_expense(book)

    def test_reader_exports_with_and_without_the_expense_label(self):
        with TemporaryDirectory() as folder:
            export = Path(folder)/'reader.sqlite'
            with quicken.open_backup(sample(EXPENSE)) as db:
                quicken.export(db,export)
            self.check_expense(export)
            with closing(sqlite3.connect(export)) as db:
                sql, = db.execute("SELECT sql FROM sqlite_schema WHERE name='register'").fetchone()
                old = sql.replace(" WHEN 7 THEN 'Miscellaneous Expense'",'')
                self.assertNotEqual(old,sql)
                db.executescript('DROP VIEW register; '+old)
                self.check_expense(export)
                native.import_file(export,export.with_suffix('.q2'))
                self.check_expense(export.with_suffix('.q2'))
                db.executescript("DROP VIEW register; "+old.replace("'Buy'","'Untrusted'"))
                with self.assertRaises(quicken.BackupError):
                    load(export)

    def test_zero_openings_keep_source_references_and_leave_review(self):
        with TemporaryDirectory() as folder:
            source = Path(folder)/'book.quickenbackup'
            source.write_bytes(sample(OPENINGS).getvalue())
            export, book = source.with_suffix('.sqlite'), source.with_suffix('.q2')
            with quicken.open_backup(source) as db:
                self.assertIn('1 account-only references, 1 unresolved',quicken.summary(db))
                quicken.export(db,export)
            native.import_file(source,book)
            for path in (source,export,book):
                data = load(path)
                entries = records(data,'entries')
                self.assertEqual(len(data['checks']['account_only']),1)
                self.assertEqual(len(data['checks']['unresolved']),1)
                self.assertEqual([entries[key]['transfer_ref'] for key in records(data,'opening_balances')],
                                 ['Savings','Unknown account'])
                self.assertEqual(len(records(data,'register')),8)
            with native.open_file(book) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM transfer_references").fetchone()[0],4)
                self.assertEqual(db.execute("""SELECT count(*) FROM import_findings
                    WHERE code IN ('account_only','unresolved')""").fetchone()[0],2)

    def test_opening_payee_is_decisive_even_for_nonzero_or_split_amounts(self):
        for change in [
            "UPDATE ZTRANSACTION SET ZAMOUNT=NULL WHERE Z_PK=110",
            "UPDATE ZTRANSACTION SET ZAMOUNT=0.000001 WHERE Z_PK=110",
            "UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT=NULL WHERE Z_PK=11",
            "UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT=-0.000001 WHERE Z_PK=11",
            "UPDATE ZTRANSACTION SET Z_ENT=50 WHERE Z_PK=110",
            "UPDATE ZTRANSACTION SET ZUSERPAYEE=NULL,ZNOTE='Opening Balance' WHERE Z_PK=110",
            """INSERT INTO ZCASHFLOWACTION (Z_PK,ZNAME) VALUES (91,'Opening Cash Balance');
               UPDATE ZTRANSACTION SET ZUSERPAYEE=NULL,ZACTION=91 WHERE Z_PK=110""",
            "INSERT INTO ZCASHFLOWTRANSACTIONENTRY (Z_PK,ZPARENT,ZAMOUNT,ZTRANSFER) VALUES (13,110,0,'Savings')",
        ]:
            with self.subTest(change=change):
                data = read(OPENINGS+change)
                self.assertEqual(data['checks']['account_only'],[['5','103']])
                self.assertIn('11',records(data,'opening_balances'))

    def test_openings_keep_cash_and_are_independent_of_the_reference(self):
        changes = OPENINGS+"""
            UPDATE ZTRANSACTION SET ZAMOUNT=-123456.78 WHERE Z_PK=110;
            UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT=-123456.78 WHERE Z_PK=11;
            UPDATE ZTRANSACTION SET ZAMOUNT=25 WHERE Z_PK=111;
            UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT=25 WHERE Z_PK=12;
            UPDATE ZTRANSACTION SET ZUSERPAYEE=11 WHERE Z_PK=100;
        """
        with TemporaryDirectory() as folder:
            source = Path(folder)/'openings.quickenbackup'
            source.write_bytes(sample(changes).getvalue())
            export, book = source.with_suffix('.sqlite'),source.with_suffix('.q2')
            with quicken.open_backup(source) as db:
                quicken.export(db,export)
            native.import_file(source,book)
            for path in (source,export,book):
                data = load(path)
                self.assertEqual(len(data['checks']['account_only']),1)
                self.assertEqual(len(data['checks']['unresolved']),1)
                self.assertEqual(len(records(data,'opening_balances')),4)
                running = data.market.query('register',day='2001-01-03')['running']
                self.assertIn('-123454.08',{r['cash'] for r in running.values()})

    def test_similar_labels_and_real_pairs_are_preserved(self):
        for change in [
            "UPDATE ZUSERPAYEE SET ZNAME='Opening Balance adjustment' WHERE Z_PK=11",
            "UPDATE ZTRANSACTION SET ZUSERPAYEE=NULL WHERE Z_PK=110",
            "UPDATE ZTRANSACTION SET ZUSERPAYEE=NULL,ZNOTE='Reopening balance' WHERE Z_PK=110",
            "UPDATE ZTRANSACTION SET ZUSERPAYEE=8,ZNOTE='Opening Balance' WHERE Z_PK=110",
        ]:
            with self.subTest(change=change):
                data = read(OPENINGS+change)
                self.assertIn(['11','110'],data['checks']['account_only'])
                self.assertEqual(list(records(data,'opening_balances')),['12'])
        data = read(OPENINGS+"""
            UPDATE ZTRANSACTION SET ZUSERPAYEE=11,ZAMOUNT=0 WHERE Z_PK IN (101,102);
            UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT=0 WHERE Z_PK IN (3,4);
        """)
        self.assertEqual(data['checks']['paired'],1)
        self.assertEqual(list(records(data,'opening_balances')),['11','12'])

    def test_dated_fx_quotes(self):
        changes = """
            INSERT INTO ZFOREXQUOTE VALUES (1,'EUR','USD',0,1.25,0,0),
               (2,'NZD','USD',0,0.55,0.6,0),(3,'GBP','USD',0,0,NULL,0);
        """
        with quicken.open_backup(sample(changes)) as db:
            self.assertEqual(snapshot(db)['quotes']['rows'], [
                ['2001-01-01','EUR','USD','1.25','Quicken'],
                ['2001-01-01','NZD','USD','0.6','Manual']])

    def test_transfer_category_uses_quicken_identity_and_ancestry(self):
        with quicken.open_backup(sample("""
            UPDATE ZTAG SET ZNAME='Virement', ZINTERNALNAME='Transfer' WHERE Z_PK=5;
            INSERT INTO ZTAG (Z_PK,Z_ENT,ZNAME) VALUES (21,20,'Transfer');
            UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZCATEGORYTAG=21 WHERE Z_PK=7;
        """)) as db:
            entries = records(snapshot(db), 'entries')
        self.assertTrue(entries['1']['transfer_category'])
        self.assertTrue(entries['2']['transfer_category'])
        self.assertFalse(entries['7']['transfer_category'])

    def test_decimal_cancellation(self):
        changes = """
            UPDATE ZTRANSACTION SET ZAMOUNT=0.0000000000000013 WHERE Z_PK=100;
            UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT=9007199254740993 WHERE Z_PK=1;
            UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT=0.0000000000000013 WHERE Z_PK=2;
            INSERT INTO ZCASHFLOWTRANSACTIONENTRY
                (Z_PK, ZPARENT, ZAMOUNT, ZSEQUENCENUMBER) VALUES (10, 100, -9007199254740993, 3);
        """
        with quicken.open_backup(sample(changes)) as db:
            self.assertEqual(snapshot(db)['checks']['entries'], [])

    def test_json_and_identity(self):
        changes = """
            UPDATE ZTRANSACTION SET ZFITRANSACTION=9, ZAMOUNT=-0.000000013 WHERE Z_PK=101;
            UPDATE ZTRANSACTION SET Z_PK=9007199254740993, ZAMOUNT=9007199254740993 WHERE Z_PK=105;
            UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZPARENT=9007199254740993 WHERE ZPARENT=105;
            UPDATE ZACCOUNT SET ZNAME='Savings' WHERE Z_PK=1;
        """
        with quicken.open_backup(sample(changes)) as db:
            data = json.loads(json.dumps(snapshot(db)))
        self.assertEqual(len(records(data, 'accounts')), 3)
        rows = records(data, 'register')
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows['101']['amount'], '-0.000000013')
        self.assertEqual(rows['101']['currency'], 'EUR')
        self.assertEqual(rows['104']['currency'], 'USD')
        self.assertEqual(rows['104']['units'], '0.12345678')
        self.assertEqual(rows['104']['commission'], '0.25')
        self.assertEqual(rows['104']['cost_basis'], '35.25')
        self.assertEqual(rows['9007199254740993']['amount'], '9007199254740993')
        self.assertEqual(records(data, 'entries')['1']['category'], 'Travel:Train')
        self.assertEqual(records(data, 'entries')['3']['other_transaction_id'], '102')
        self.assertEqual(records(data, 'changes')['15']['transaction_id'], '104')
        self.assertEqual(records(data, 'lots')['14']['latest_units'], '0.12345678')
        self.assertEqual(data['checks']['unknown'], ['9007199254740993'])
        self.assertNotIn('omit-this-number', json.dumps(data))
        self.assertNotIn('fitid', data['register']['columns'])
        for key, table in data.items():
            if key != 'checks':
                for row in table['rows']:
                    self.assertFalse(any(isinstance(v, float) for v in row))

    def test_identical_data_from_both_sources(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'café #1.quickenbackup'
            target = Path(folder) / 'export #1.sqlite'
            source.write_bytes(sample().getvalue())
            with quicken.open_backup(source) as db:
                quicken.export(db, target)
            before = [p.read_bytes() for p in [source, target]]
            data = load(source)
            self.assertEqual(load(target), data)
            self.assertEqual(records(data, 'register')['105']['amount'], '0')
            self.assertEqual(before, [p.read_bytes() for p in [source, target]])

    def test_reject_unrelated_or_damaged_files(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'fake.sqlite'
            with self.assertRaises(OSError):
                load(path)
            self.assertFalse(path.exists())
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE VIEW register AS SELECT 1')
            with self.assertRaises(quicken.BackupError):
                load(path)
            path.write_bytes(b'SQLite format 3\x00broken')
            with self.assertRaises(quicken.BackupError):
                load(path)

    def test_reject_non_numeric_amount(self):
        for invalid in ("'NaN'", "1e999"):
            with quicken.open_backup(sample("UPDATE ZTRANSACTION SET ZAMOUNT = " + invalid)) as db:
                with self.assertRaises(quicken.BackupError):
                    snapshot(db)

    def test_export_must_be_a_consistent_standalone_snapshot(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'test.sqlite'
            with quicken.open_backup(sample()) as db:
                quicken.export(db, path)
            journal = Path(str(path) + '-wal')
            journal.write_bytes(b'pending')
            with self.assertRaisesRegex(quicken.BackupError, "journal"):
                load(path)
            self.assertEqual(journal.read_bytes(), b'pending')
            journal.unlink()
            # SQLite quick_check can miss a nonzero free page count when
            # the header says there is no first free-list page.
            with path.open('r+b') as output:
                output.seek(32)
                output.write(bytes(4) + (5).to_bytes(4, 'big'))
            with self.assertRaisesRegex(quicken.BackupError, "integrity"):
                load(path)

    def test_failed_integrity_check(self):
        from q2.snapshot import _validate_export
        with quicken.open_backup(sample()) as db:
            test_db = Mock(wraps=db)
            def fail_check(sql):
                if sql == 'PRAGMA quick_check':
                    return db.execute("SELECT 'damaged database'")
                return db.execute(sql)
            test_db.execute.side_effect = fail_check
            with self.assertRaisesRegex(quicken.BackupError, 'integrity'):
                _validate_export(test_db)

    def test_malformed_export_values(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'test.sqlite'
            with quicken.open_backup(sample()) as db:
                quicken.export(db, path)
            for column, bad in [('entered_date', '2025-02-30'), ('posted_date', '20250201'),
                                ('note', b'binary')]:
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute(f'UPDATE transactions SET {column}=?', (bad,))
                with self.assertRaises(quicken.BackupError):
                    load(path)
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute(f'UPDATE transactions SET {column}=NULL')
