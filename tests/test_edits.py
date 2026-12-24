from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from q2 import native, edits
from q2.quicken import BackupError
from q2.snapshot import load
from tests.fixtures import DESTINATION, OPENINGS, sample


class EditTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test.q2'
        src = self.path.with_suffix('.quickenbackup')
        src.write_bytes(sample(DESTINATION).getvalue())
        native.import_file(src, self.path)
        self.data = load(self.path)
        self.uuid = self.data['settings']['uuid']

    def save(self, action, revision=0, **values):
        return edits.save(self.path, self.uuid, revision, action, values)

    def test_names_groups_revisions_and_restore(self):
        state = self.save('account', account='1', name=' New ', group='Family')
        self.assertEqual(state['revision'],1)
        self.assertEqual(state['accounts']['1'], {'name':'New','group':'Family'})
        self.assertEqual(state['groups'],['Family'])
        with self.assertRaises(edits.Conflict):
            self.save('account',account='1',name='Outdated',group=None)
        with self.assertRaises(BackupError):
            edits.save(self.path,'other',1,'account',dict(account='1',name='X',group=None))
        copy = self.path.with_name('backup.q2')
        native.backup(self.path, copy)
        self.assertEqual(load(copy), dict(self.data,settings=state))
        state = self.save('account',1,account='1',name=None,group=None)
        self.assertEqual(state['accounts'],{})
        self.assertEqual(state['groups'],['Family'])
        self.assertEqual(self.save('account',2,account='2',name='Savings',group='family')['groups'],['Family'])

    def test_invalid_or_interrupted_edits_leave_no_group(self):
        for bad in [dict(name='  '),dict(group=''),dict(name=True),dict(account=1),
                    dict(currency='XYZ'),dict(account='0'),dict(account='999'),dict(name='x'*161),
                    dict(group='a\nB')]:
            values = dict(account='1',name='A',group='New')
            values.update(bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.save('account',**values)
        with patch('q2.native.settings',side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.save('account',account='1',name='Test',group='Uncommitted')
        self.assertEqual(load(self.path),self.data)
        with self.assertRaises(ValueError):
            self.save('sql')
        with self.assertRaises(ValueError):
            self.save('link',entry='1')
        with self.assertRaises(ValueError):
            self.save('account',True,account='1',name='A',group=None)
        Path(str(self.path)+'-journal').touch()
        with self.assertRaises(BackupError):
            self.save('account',account='1',name='New',group=None)

    def test_link_split_entries_once_and_undo_without_losing_source(self):
        state = self.save('link',entry='5',other='9')
        self.assertEqual(state['links'],[['5','9']])
        self.assertEqual(load(self.path),dict(self.data,settings=state))
        for a,b in [('5','10'),('6','9'),('3','10'),('4','5'),('9','9'),('6','10'),
                    ('1','2'),('2','999'),('2','8'),('7','5')]:
            with self.subTest(a=a,b=b), self.assertRaises(ValueError):
                self.save('link',1,entry=a,other=b)
        with self.assertRaises(ValueError):
            self.save('unlink',1,entry='3',other='4')
        cross = self.save('link',1,entry='6',other='11')
        self.assertEqual(len(cross['links']),2)
        self.save('unlink',2,entry='9',other='5')
        self.save('unlink',3,entry='6',other='11')
        self.data['settings']['revision'] = 4
        self.assertEqual(load(self.path),self.data)

    def test_review_is_per_entry_reversible_and_backed_up(self):
        self.assertEqual(self.data['checks']['account_only'],[['5','4']])
        self.assertEqual(self.data['checks']['unresolved'],[['6','4']])
        state = self.save('review',entry='6')
        self.assertEqual(state['reviewed'],['6'])
        self.assertEqual(load(self.path),dict(self.data,settings=state))
        with self.assertRaises(edits.Conflict):
            self.save('reopen',entry='6')
        with self.assertRaises(ValueError):
            self.save('review',1,entry='6')
        state = self.save('review',1,entry='5')
        self.assertEqual(state['reviewed'],['5','6'])
        backup = self.path.with_name('backup.q2')
        restored = self.path.with_name('restore.q2')
        native.backup(self.path,backup)
        native.backup(backup,restored)
        self.assertEqual(load(restored),dict(self.data,settings=state))
        self.assertEqual(self.save('reopen',2,entry='5')['reviewed'],['6'])
        self.save('reopen',3,entry='6')
        self.data['settings']['revision'] = 4
        self.assertEqual(load(self.path),self.data)

    def test_review_rejects_bad_requests_and_both_sides_of_links(self):
        for fields in ({},{'entry':5},{'entry':'5','other':'9'},{'entry':'1'},
                       {'entry':'3'},{'entry':'4'},{'entry':'999'}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.save('review',**fields)
        with self.assertRaises(ValueError):
            self.save('reopen',entry='6')
        self.save('review',entry='5')
        for a,b in [('5','9'),('9','5')]:
            with self.assertRaises(ValueError):
                self.save('link',1,entry=a,other=b)
        self.save('reopen',1,entry='5')
        self.save('link',2,entry='5',other='9')
        with self.assertRaises(ValueError):
            self.save('review',3,entry='5')
        self.save('unlink',3,entry='9',other='5')
        self.assertEqual(self.save('review',4,entry='5')['reviewed'],['5'])
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('INSERT INTO manual_transfers VALUES(5,9)')
            db.commit()
        with self.assertRaises(BackupError):
            load(self.path)

    def test_zero_openings_are_already_excluded(self):
        src = self.path.with_suffix('.quickenbackup')
        src.write_bytes(sample(OPENINGS).getvalue())
        self.path = self.path.with_name('openings.q2')
        native.import_file(src,self.path)
        self.uuid = load(self.path)['settings']['uuid']
        for key in ('9','10'):
            with self.assertRaises(ValueError):
                self.save('review',entry=key)

    def test_existing_decisions_on_nonzero_openings_do_not_invalidate_a_file(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("INSERT INTO payees(id,name) VALUES (99,'Opening Balance')")
            db.execute('UPDATE transactions SET payee_id=99 WHERE id=4')
            db.execute('INSERT INTO reviewed_transfers VALUES(6)')
            db.execute('INSERT INTO manual_transfers VALUES(5,9)')
            db.commit()
        data = load(self.path)
        self.assertEqual(data['checks']['account_only'],[])
        self.assertEqual(data['checks']['unresolved'],[])
        self.assertEqual(data['settings']['links'],[['5','9']])
        self.assertEqual(data['settings']['reviewed'],['6'])
        self.save('unlink',entry='5',other='9')
        self.save('reopen',1,entry='6')
        for fields in (dict(entry='5',other='9'),dict(entry='9',other='5')):
            with self.assertRaises(ValueError):
                self.save('link',2,**fields)
        with self.assertRaises(ValueError):
            self.save('review',2,entry='6')

    def test_v3_upgrade_keeps_prices_links_and_original(self):
        old = self.path.with_name('old.q2')
        src = self.path.with_suffix('.quickenbackup')
        src.write_bytes(sample(DESTINATION+"UPDATE ZSECURITY SET ZCURRENCY='USD';").getvalue())
        with patch('q2.native.VERSION',3):
            native.import_file(src,old)
        self.uuid = load(old)['settings']['uuid']
        self.path = old
        self.save('link',entry='5',other='9')
        self.save('price',1,security='1',day='2001-01-01',price='125')
        with self.assertRaises(ValueError):
            self.save('review',2,entry='6')
        before = old.read_bytes()
        data = load(old)
        upgraded = old.with_name('new.q2')
        native.upgrade(old,upgraded)
        current = load(upgraded)
        data['settings']['version'] = 4
        self.assertEqual(current,data)
        self.assertEqual(current.market.query('prices',security='1'),
                         data.market.query('prices',security='1'))
        self.path = upgraded
        state = self.save('review',2,entry='6')
        self.assertEqual(state['links'],[['5','9']])
        self.assertEqual(state['reviewed'],['6'])
        self.assertEqual(old.read_bytes(),before)

    def test_corrupt_revision_or_reused_leg(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('INSERT INTO manual_transfers VALUES(3,9)')
            db.commit()
            with self.assertRaises(BackupError):
                load(self.path)
            db.execute('DELETE FROM edit_state')
            db.commit()
            with self.assertRaises(BackupError):
                load(self.path)

    def test_reject_damaged_pairs_outside_register_or_with_incompatible_values(self):
        with closing(sqlite3.connect(self.path)) as db:
            for a,b in [(1,2),(5,11),(5,9),(6,9)]:
                db.execute('DELETE FROM manual_transfers')
                db.execute('INSERT INTO manual_transfers VALUES(?,?)',(a,b))
                if a == 5 and b == 9:
                    db.execute("UPDATE transactions SET kind='other' WHERE id=8")
                else:
                    db.execute("UPDATE transactions SET kind='cash' WHERE id=8")
                if b == 11:
                    db.execute('UPDATE entries SET amount=-1 WHERE id=11')
                db.commit()
                with self.subTest(pair=(a,b)), self.assertRaises(BackupError):
                    load(self.path)
