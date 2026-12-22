from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from q2 import native
from q2.fixed import coefficient, encode, display
from q2.quicken import BackupError
from q2.snapshot import load
from test_quicken import sample


class NumberTests(unittest.TestCase):
    def test_exact_bounds_and_canonical_output(self):
        for value, scale in [('0', 8), ('-0.01234567', 8), ('9007199254740993', 0),
                             ('-9223372036854775808', 0), ('9223372036854775807', 0),
                             ('0.000000000000000001', 18)]:
            self.assertEqual(display(encode(value, scale), scale), value)
        self.assertEqual(coefficient('1.2345678901234567'), (12345678901234567, 16))
        self.assertEqual(coefficient('123000000000.000'), (123000000000, 0))
        self.assertEqual(coefficient(None), (None, None))
        self.assertIsNone(display(None, 8))

    def test_no_implicit_rounding_or_overflow(self):
        for value, scale in [('0.000000001', 8), ('1e-19', 18),
                             ('9223372036854775808', 0), ('-9223372036854775809', 0),
                             ('NaN', 8), ('Infinity', 8), (1.1, 8), (False, 8)]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                encode(value, scale)


class NativeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / 'test.q2'
        self.source = self.root / 'test.quickenbackup'
        self.source.write_bytes(sample().getvalue())

    def test_new_file_identity_and_immutable_scales(self):
        native.create(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA application_id').fetchone()[0],native.APPLICATION_ID)
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],1)
            info = db.execute('SELECT file_uuid,money_scale,unit_scale FROM file_info').fetchone()
            self.assertEqual(info[1:], (8, 8))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('UPDATE file_info SET money_scale=2')
        with native.open_file(self.path) as db:
            with self.assertRaises(sqlite3.OperationalError):
                db.execute('DELETE FROM file_info')
        before = self.path.read_bytes()
        with self.assertRaises(FileExistsError):
            native.create(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_foreign_database_or_version_is_refused(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('CREATE TABLE foreign_data(v)')
        for version in [0,2,1]:
            with closing(sqlite3.connect(self.path)) as db:
                if version:
                    db.execute(f'PRAGMA application_id={native.APPLICATION_ID}')
                    db.execute(f'PRAGMA user_version={version}')
            with self.assertRaises(BackupError), native.open_file(self.path):
                self.fail('unexpected file accepted')

    def test_interrupted_creation_and_racing_destination(self):
        with patch('q2.native.os.link',side_effect=OSError):
            with self.assertRaises(OSError):
                native.create(self.path)
        self.assertEqual(list(self.root.iterdir()), [self.source])
        def race(temp, target):
            target.write_bytes(b'concurrent file')
            raise FileExistsError
        with patch('q2.native.os.link',side_effect=race):
            with self.assertRaises(FileExistsError):
                native.create(self.path)
        self.assertEqual(self.path.read_bytes(), b'concurrent file')
