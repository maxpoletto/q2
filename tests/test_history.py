from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from q2 import edits, native
from q2.snapshot import load
from tests.test_market import BASIC, FX
from tests.test_quicken import sample


class NativeHistoryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root/'register.q2'
        self.source = self.root/'sample.quickenbackup'
        self.source.write_bytes(sample(BASIC+FX).getvalue())
        native.import_file(self.source,self.path)
        self.data = load(self.path)
        self.book = self.data.market
        self.state = self.data['settings']

    def save(self,action,**fields):
        self.state = edits.save(self.path,self.state['uuid'],self.state['revision'],action,fields)

    def test_v2_upgrade_retains_settings_and_quotes(self):
        old = self.root/'old.q2'
        self.source.write_bytes(sample(BASIC+FX+
            "INSERT INTO ZSECURITYID (Z_PK,ZSECURITY,ZUNIQUEIDTYPE,ZUNIQUEID) VALUES(7,11,'ISIN','US0000000001');"
        ).getvalue())
        with patch('q2.native.VERSION',2):
            native.import_file(self.source,old)
        state = load(old)['settings']
        edits.save(old,state['uuid'],0,'account',dict(account='1',name='New',group=None))
        edits.save(old,state['uuid'],1,'rates',[('2001-01-02','CHF',23,1)])
        before = old.read_bytes()
        new = self.root/'new.q2'
        native.upgrade(old,new)
        upgraded = load(new)
        self.assertEqual(upgraded['settings']['version'],3)
        self.assertEqual(upgraded['settings']['accounts']['1']['name'],'New')
        self.assertEqual(upgraded['settings']['rates'][0][3],'2.3')
        self.assertEqual(old.read_bytes(),before)
        self.assertEqual(load(old).market.query('catalog'),upgraded.market.query('catalog'))

    def test_manual_priority_undo_revision_and_backup(self):
        fields = dict(security='1',day='2001-01-01',price='0.000000000000000001')
        self.save('price',**fields)
        result = self.book.query('prices',security='1')
        self.assertEqual(result['points'],[[fields['day'],fields['price'],'Manual']])
        self.assertIn('283.5',str(result['alternatives']))
        self.save('price',**dict(fields,price='50.1'))
        backup = self.root/'backup.q2'
        native.backup(self.path,backup)
        self.save('price',**dict(fields,price=None))
        self.assertEqual(self.book.query('catalog')['securities']['1']['oldest'],'2001-01-01')
        self.assertEqual(self.book.query('prices',security='1')['points'][0][1],'283.5')
        self.assertEqual(load(backup).market.query('balances',day=fields['day'])
                         ['accounts']['3']['positions'][0]['price'],'50.1')
        with native.open_file(self.path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM market_revisions').fetchone()[0],2)
            self.assertEqual(db.execute('SELECT count(*) FROM prices').fetchone()[0],4)

    def test_manual_boundaries_and_new_unheld_symbol(self):
        for extra in [dict(day='2002-02-29'),dict(day='2999-01-01'),dict(price='1e3'),dict(price='0'),
                      dict(price='-1'),dict(price=2),dict(price=None),dict(security='42'),dict(sql='x')]:
            with self.assertRaises(ValueError):
                self.save('price',**dict(dict(day='2002-01-01',price='1',security='1'),**extra))
        self.save('watch',name='Example',ticker='GOOG',currency='USD')
        self.assertEqual(self.book.query('catalog')['securities']['4']['ticker'],'GOOG')
        self.save('price',security='4',day='2001-01-03',price='945.58')
        self.assertEqual(self.book.query('prices',security='4')['points'][0][1],'945.58')
        with self.assertRaises(ValueError):
            self.save('watch',name='Test',ticker='N',currency='usd')
        self.assertEqual(len(self.book.query('balances',day='2001-01-03')['accounts']['3']['positions']),1)

    def test_invalid_scale_and_modified_identity(self):
        self.save('price',security='1',day='2001-01-01',price='12')
        with closing(sqlite3.connect(self.path)) as db, self.assertRaises(sqlite3.IntegrityError):
            db.execute('UPDATE market_points SET scale=-1')
        self.path.rename(self.root/'before.q2')
        native.create(self.path)
        from q2.quicken import BackupError
        with self.assertRaises(BackupError):
            self.book.query('catalog')

    def test_incorrect_uuid_and_bad_requests(self):
        from q2 import history
        from q2.quicken import BackupError
        with self.assertRaises(BackupError),history.connect(self.path,self.path.stat(),'changed'):
            self.fail('Unrelated copy accepted')
        with self.assertRaises(ValueError):
            self.save('price',security='1',day=True,price='5')
        with self.assertRaises(ValueError):
            self.book.query('rates',day=1)

    def test_invalid_imported_close_and_broker_identifier(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE prices SET quote_date='bad'")
            db.execute("INSERT INTO security_ids(security_id,type,identifier) VALUES(1,'isin','EXAMPLE')")
        security = load(self.path).market.query('catalog')['securities']['1']
        self.assertEqual(security['isin'],'EXAMPLE')
        self.assertIsNone(security['newest'])
