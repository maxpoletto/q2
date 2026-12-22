import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import quicken
from test_quicken import sample
from q2.snapshot import load, snapshot


def records(data, key):
    table = data[key]
    return {row[0]: dict(zip(table['columns'], row, strict=True)) for row in table['rows']}


class SnapshotTests(unittest.TestCase):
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
            source = Path(folder) / 'café #1 ?.quickenbackup'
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
            with sqlite3.connect(path) as db:
                db.execute('CREATE VIEW register AS SELECT 1')
            db.close()
            with self.assertRaises(quicken.BackupError):
                load(path)
            path.write_bytes(b'SQLite format 3\x00broken')
            with self.assertRaises(quicken.BackupError):
                load(path)

    def test_reject_non_numeric_amount(self):
        with quicken.open_backup(sample("UPDATE ZTRANSACTION SET ZAMOUNT = 'NaN'")) as db:
            with self.assertRaises(quicken.BackupError):
                snapshot(db)
