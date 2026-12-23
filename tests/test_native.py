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
from tests.test_quicken import sample


class NumberTests(unittest.TestCase):
    def test_exact_bounds_and_canonical_output(self):
        for value, scale in [('0', 8), ('-0.01234567', 8), ('9007199254740993', 0),
                             ('-9223372036854775808', 0), ('9223372036854775807', 0),
                             ('0.000000000000000001', 18)]:
            self.assertEqual(display(encode(value, scale), scale), value)
        self.assertEqual(coefficient('1.2345678901234567'), (12345678901234567, 16))
        self.assertEqual(coefficient('123000000000.000'), (123000000000, 0))
        self.assertEqual(coefficient(None), (None, None))
        self.assertIsNone(encode(None, 8))
        self.assertIsNone(display(None, 8))

    def test_no_implicit_rounding_or_overflow(self):
        for value, scale in [('0.000000001', 8), ('1e-19', 18),
                             ('9223372036854775808', 0), ('-9223372036854775809', 0),
                             ('NaN', 8), ('Infinity', 8), ('oops', 8), (1.1, 8), (False, 8)]:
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
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],3)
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
        for version in [0,4,3,2,1]:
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

    def test_explicit_upgrade_preserves_v1_and_every_mapping(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from q2.server import main
        with patch('q2.native.VERSION', 1):
            native.import_file(self.source, self.path)
        before = self.path.read_bytes()
        legacy = load(self.path)
        self.assertEqual(legacy['settings']['version'], 1)
        backup = self.root / 'backup.q2'
        native.backup(self.path, backup)
        self.assertEqual(load(backup), legacy)
        upgraded = self.root / 'v3.q2'
        with redirect_stdout(StringIO()):
            self.assertEqual(main(['upgrade',str(self.path),str(upgraded)]),0)
        current = load(upgraded)
        self.assertEqual(current['settings']['version'], 3)
        legacy['settings']['version'] = 3
        self.assertEqual(legacy,current)
        self.assertEqual(before,self.path.read_bytes())
        with self.assertRaises(FileExistsError):
            native.upgrade(self.path,upgraded)
        with self.assertRaises(BackupError):
            native.upgrade(upgraded,self.root / 'again.q2')

    def test_ledger_identity_transfers_and_shared_downloads(self):
        self.source.write_bytes(sample("""
            UPDATE ZACCOUNT SET ZNAME='Savings' WHERE Z_PK=1;
            UPDATE ZTRANSACTION SET ZFITRANSACTION=9 WHERE Z_PK=101;
            UPDATE ZFITRANSACTION SET ZFITRANSACTIONID='0001' WHERE Z_PK=10;
            UPDATE ZTRANSACTION SET ZAMOUNT=-0.000000013 WHERE Z_PK=100;
            UPDATE ZACCOUNT SET ZCURRENCY='GBP' WHERE Z_PK=2;
        """).getvalue())
        native.import_file(self.source, self.path)
        with native.open_file(self.path) as db:
            self.assertEqual(tuple(db.execute('SELECT money_scale,unit_scale FROM file_info').fetchone()), (9,8))
            self.assertEqual(db.execute('SELECT count(*) FROM transactions').fetchone()[0], 7)
            self.assertEqual(db.execute('SELECT count(*) FROM downloads').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT count(*) FROM download_matches').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT count(*) FROM transfers').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM transfer_references').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT count(*) FROM categories').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT count(*) FROM tags').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM entry_tags').fetchone()[0], 1)
            row = db.execute("""SELECT t.id,t.amount FROM transactions t JOIN source_records s
                ON s.native_id=t.id WHERE s.entity='transactions' AND s.source_id=100""").fetchone()
            self.assertNotEqual(row[0], 100)
            self.assertEqual(row[1], -13)
            self.assertEqual(db.execute("SELECT count(*) FROM import_findings WHERE code='entries'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM transactions WHERE kind='other'").fetchone()[0],1)

    def test_bad_ledger_never_published(self):
        for changes in [
            'UPDATE ZTAG SET ZPARENTCATEGORY=6 WHERE Z_PK=5;',
            'UPDATE ZACCOUNT SET ZCURRENCY=NULL WHERE Z_PK=1;',
            'UPDATE ZTRANSACTION SET ZUSERPAYEE=555;',
            'UPDATE ZTRANSACTION SET ZAMOUNT=9223372036854775807;',
            'UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZAMOUNT=1e-19;',
        ]:
            with self.subTest(changes=changes):
                self.source.write_bytes(sample(changes).getvalue())
                with self.assertRaises(BackupError):
                    native.import_file(self.source, self.path)
                self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_refuse_nonreciprocal_materialized_pair(self):
        from q2.quicken import open_backup, export
        reader = self.root / 'reader.sqlite'
        with open_backup(self.source) as db:
            export(db, reader)
        with closing(sqlite3.connect(reader)) as db, db:
            db.execute("UPDATE transfers SET other_entry_id=1 WHERE entry_id=4")
        with self.assertRaises(BackupError):
            native.import_file(reader, self.path)
        self.assertFalse(self.path.exists())

    def test_dropped_quote_or_link_blocks_publication(self):
        from q2.migrate import Migration
        original = Migration.run
        for table in ('prices', 'download_matches', 'entry_tags', 'investment_events',
                      'transfer_references', 'transfers', 'source_records'):
            def drop_rows(migration, *args):
                original(migration, *args)
                migration.db.execute('DELETE FROM ' + table)
            with self.subTest(table=table), patch.object(Migration, 'run', drop_rows):
                destination = self.root / (table + '.q2')
                with self.assertRaises(BackupError):
                    native.import_file(self.source, destination)
                self.assertFalse(destination.exists())

    def test_broken_mapping_cycle_or_reused_leg_cannot_be_opened(self):
        for i, statement in enumerate([
            "UPDATE source_records SET native_id=999 WHERE native_table='prices'",
            "UPDATE categories SET parent_id=id",
            """INSERT INTO transfer_references(entry_id,status)
               SELECT other_entry_id,'unresolved' FROM transfers""",
        ]):
            destination = self.root / f'{i}.q2'
            native.import_file(self.source, destination)
            with closing(sqlite3.connect(destination)) as db, db:
                db.execute(statement)
            with self.subTest(statement=statement), self.assertRaises(BackupError):
                load(destination)

    def test_investment_quotes_and_evidence(self):
        from tests.test_evidence import EVIDENCE, HEADER
        from tests.test_reconcile import HISTORY
        self.source.write_bytes(sample(HISTORY+EVIDENCE+"""
            UPDATE ZSECURITYQUOTE SET ZCLOSINGPRICE=1.2345678901234567, ZVOLUME=500000000000;
            INSERT INTO ZSECURITYQUOTEDETAIL (Z_PK,ZSECURITYQUOTE,ZDATASOURCE,ZCLOSINGPRICE)
                VALUES(1,16,'A',3.12),(2,16,'B',4.28);
            INSERT INTO ZFOREXQUOTE (Z_PK,ZFROMCURRENCY,ZTOCURRENCY,ZQUOTEDATE,ZEXCHANGERATE)
                VALUES(8,'USD','EUR',0,1.000000123456);
            INSERT INTO ZLOTASSIGNMENT (Z_PK,ZSOURCETRANSACTION,ZDESTINATIONTRANSACTION,
                ZLOTMOD,ZUNITS) VALUES(1,110,111,17,0.05);
        """).getvalue())
        refs = self.root / 'checks.csv'
        refs.write_text(HEADER+'2001-01-01,3,12,basis,USD,35.25,2\n')
        native.import_file(self.source, self.path, refs)
        with native.open_file(self.path) as db:
            for table, expected in [('securities',1), ('positions',1), ('investment_events',5),
                                    ('lots',2), ('lot_changes',5), ('lot_assignments',1),
                                    ('prices',1), ('security_splits',1), ('price_details',2),
                                    ('fx_quotes',1), ('observations',5)]:
                self.assertEqual(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0],expected)
            price = db.execute("SELECT close,close_scale,volume,volume_scale FROM prices").fetchone()
            self.assertEqual(tuple(price), (12345678901234567,16,500000000000,0))
            self.assertEqual(tuple(db.execute("SELECT rate,rate_scale FROM fx_quotes").fetchone()),
                             (1000000123456,12))
            self.assertEqual(tuple(db.execute("""SELECT value,value_scale,places FROM observations
                WHERE source='report'""").fetchone()), (3525,2,2))
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
            self.assertFalse(db.execute("""SELECT name FROM sqlite_schema
                WHERE type='table' AND (sql LIKE '% REAL%' OR sql LIKE '% NUMERIC%')""").fetchall())

    def test_investment_overflow_and_excess_precision(self):
        for update in ['UPDATE ZLOTMOD SET ZAFTERUNITS=1e-19',
                       'UPDATE ZTRANSACTION SET ZUNITS=1e999 WHERE Z_PK=104',
                       'UPDATE ZSECURITYQUOTE SET ZCLOSINGPRICE=1e999',
                       'UPDATE ZSECURITYQUOTE SET ZCLOSINGPRICE=1e-19']:
            self.source.write_bytes(sample(update).getvalue())
            with self.assertRaisesRegex(BackupError, 'source ID'):
                native.import_file(self.source, self.path)
            self.assertFalse(self.path.exists())

    def test_import_uses_distinct_unit_and_money_scales_and_keeps_partial_events(self):
        self.source.write_bytes(sample("""
            UPDATE ZTRANSACTION SET ZPLACEHOLDERTARGETUNITS=0.000000001 WHERE Z_PK=107;
            UPDATE ZTRANSACTION SET ZAMOUNT=60000000000 WHERE ZACCOUNT=1;
            UPDATE ZACCOUNT SET ZTYPENAME=CASE Z_PK WHEN 1 THEN 'CHECKING'
                WHEN 2 THEN 'RETIREMENT401K' ELSE 'BROKERAGENORMAL' END;
        """).getvalue())
        native.import_file(self.source, self.path)
        with native.open_file(self.path) as db:
            self.assertEqual(tuple(db.execute('SELECT money_scale,unit_scale FROM file_info').fetchone()), (8,9))
            self.assertEqual([r[0] for r in db.execute('SELECT kind FROM accounts ORDER BY id')],
                             ['checking', 'retirement', 'brokerage'])
            self.assertEqual(db.execute("SELECT count(*) FROM investment_events WHERE placeholder_target_units=1")
                             .fetchone()[0],1)
        from q2.reconcile import as_of
        self.assertEqual(as_of(load(self.path))['cash'][0]['amount'], '180000000000')

    def test_reference_overflow_is_located_and_blocks_publication(self):
        from tests.test_evidence import HEADER
        refs = self.root / 'refs.csv'
        refs.write_text(HEADER+'2001-01-01,1,,cash,EUR,18446744073709551616,\n')
        with self.assertRaisesRegex(BackupError, 'row:2'):
            native.import_file(self.source, self.path, refs)
        self.assertFalse(self.path.exists())

    def test_failed_checks_and_late_journal_collision(self):
        for i, statement in enumerate([
            'UPDATE entries SET transaction_id=-1',
            'PRAGMA ignore_check_constraints=ON; UPDATE prices SET close_scale=25',
        ]):
            path = self.root / f'invalid-{i}.q2'
            native.import_file(self.source, path)
            with closing(sqlite3.connect(path)) as db:
                db.execute('PRAGMA foreign_keys=OFF')
                db.executescript(statement)
            with self.subTest(sql=statement), self.assertRaises(BackupError):
                load(path)
        native.create(self.path)
        copy = self.root / 'backup.q2'
        with self.assertRaises(FileExistsError), native.publication(copy) as temp:
            temp.write_bytes(self.path.read_bytes())
            Path(str(copy)+'-shm').touch()
        self.assertFalse(copy.exists())
        self.assertFalse(temp.exists())

    def test_empty_and_reader_parity(self):
        from q2.reconcile import as_of, records
        from tests.test_reconcile import HISTORY
        from tests.test_evidence import EVIDENCE
        empty = self.root / 'empty.q2'
        native.create(empty)
        self.assertFalse(as_of(load(empty))['cash'])
        self.source.write_bytes(sample(HISTORY+EVIDENCE).getvalue())
        native.import_file(self.source, self.path)
        original, migrated = load(self.source), load(self.path)
        with native.open_file(self.path) as db:
            mapping = {(entity, str(k)): str(v) for entity,k,v in
                       db.execute('SELECT entity,source_id,native_id FROM source_records')}
        self.assertEqual(len(migrated['observations']['rows']), 4)
        self.assertEqual([r['status'] for r in records(original,'observations')],
                         [r['status'] for r in records(migrated,'observations')])
        for table in ['register','lots','changes','entries','accounts','positions','security_splits']:
            before, after = list(records(original, table)), list(records(migrated, table))
            self.assertEqual(len(before), len(after))
            for old, new in zip(before,after):
                for key, value in old.items():
                    parent = {'id':{'register':'transactions','changes':'lot_changes'}.get(table,table),
                              'transaction_id':'transactions', 'position_id':'positions',
                              'lot_id':'lots','account_id':'accounts','other_account_id':'accounts',
                              'other_transaction_id':'transactions','security_id':'securities'}.get(key)
                    if parent and value is not None:
                        value = mapping[parent, value]
                    self.assertEqual(value, new[key], (table, key))
        for day in ['2000-12-31','2001-01-01','2001-01-02','2001-01-03']:
            for key in ['cash','holdings','lots','findings','observations']:
                def values(data):
                    return [{k:v for k,v in r.items() if not k.endswith('_id')}
                            for r in as_of(data,day)[key]]
                self.assertEqual(values(original),values(migrated))
        with self.assertRaises(BackupError):
            native.import_file(self.path, self.root / 'again.q2')

    def test_create_import_commands_and_provenance(self):
        from q2.server import main
        from q2.quicken import open_backup, export
        from contextlib import redirect_stdout
        from io import StringIO
        reader = self.root / 'old.sqlite'
        with open_backup(self.source) as db:
            export(db, reader)
        with redirect_stdout(StringIO()):
            self.assertEqual(main(['create',str(self.root/'blank.q2')]),0)
            self.assertEqual(main(['import',str(reader),str(self.path)]),0)
        with native.open_file(self.path) as db:
            self.assertEqual(db.execute('SELECT kind FROM import_batches').fetchone()[0], 'export')
        self.assertEqual(len(load(self.path)['register']['rows']),6)

    def test_standalone_backup_and_restored_register(self):
        from q2.server import main
        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO
        from tests.test_reconcile import HISTORY
        from tests.test_evidence import EVIDENCE
        self.source.write_bytes(sample(HISTORY + EVIDENCE).getvalue())
        native.import_file(self.source, self.path)
        snapshot = load(self.path)
        before = self.path.read_bytes()

        def contents(path):
            with native.open_file(path) as db:
                return {name: [tuple(row) for row in db.execute(
                            f'SELECT * FROM {name} ORDER BY ' + ('1,2' if name=='market_points' else 'rowid'))]
                        for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}

        tables = contents(self.path)
        copy = self.root / 'backup.q2'
        restored = self.root / 'restored.q2'
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors:
            self.assertEqual(main(['backup', str(self.path), str(copy)]), 0)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(main(['restore', str(copy), str(self.path)]), 1)
            self.assertIn('exists', errors.getvalue())
            self.assertEqual(self.path.read_bytes(), before)
            self.source.unlink()
            self.path.unlink()
            self.assertEqual(contents(copy), tables)
            self.assertEqual(load(copy), snapshot)
            self.assertEqual(main(['restore', str(copy), str(restored)]), 0)
            copy.unlink()
            self.assertEqual(contents(restored), tables)
            self.assertEqual(load(restored), snapshot)

    def test_interrupted_or_unequal_copy_never_published(self):
        native.import_file(self.source, self.path)
        copy = self.root / 'backup.q2'
        before = self.path.read_bytes()

        def interrupted(source, target):
            raise KeyboardInterrupt

        def different(source, target):
            source.backup(target)
            target.execute('UPDATE prices SET close=close+1')
            target.commit()

        for replacement, error in [(interrupted, KeyboardInterrupt), (different, BackupError)]:
            with patch('q2.native._copy_pages', replacement), self.assertRaises(error):
                native.backup(self.path, copy)
            self.assertEqual(set(self.root.iterdir()), {self.source, self.path})
            self.assertEqual(self.path.read_bytes(), before)

    def test_missing_damaged_or_active_files_refused(self):
        copy = self.root / 'backup.q2'
        with self.assertRaises(FileNotFoundError):
            native.backup(self.path, copy)
        native.create(self.path)
        journal = Path(str(self.path) + '-wal')
        journal.write_bytes(b'busy')
        with self.assertRaises(BackupError):
            native.backup(self.path, copy)
        journal.unlink()
        journal = Path(str(copy) + '-journal')
        journal.write_bytes(b'orphaned')
        with self.assertRaises(FileExistsError):
            native.backup(self.path, copy)
        journal.unlink()
        self.path.write_bytes(self.path.read_bytes()[:8192])
        with self.assertRaises(BackupError):
            native.backup(self.path, copy)
        self.assertFalse(copy.exists())
