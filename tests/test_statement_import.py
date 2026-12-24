from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from q2 import edits, history, native, statement_import
from q2.snapshot import load
from tests.fixtures import sample
from tests.test_statements import BATCH, BANK, CARD, INV, booking, sgml, statement, xml


def camt(*rows, closing='10'):
    return statement_import.File(xml(statement(''.join(rows),closing)))


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test.q2'
        src = self.path.with_suffix('.quickenbackup')
        src.write_bytes(sample().getvalue())
        native.import_file(src,self.path)
        self.store = load(self.path).market.store

    def inspect(self, file, account=None):
        with history.connect(*self.store) as db:
            return file.preview(db,0,account)

    def confirm(self, file, preview, choices, **overrides):
        args = {k:preview[k] for k in ('account','revision','key')}
        with history.connect(*self.store,write=True) as db:
            return file.confirm(db,0,choices=choices,**{**args,**overrides})

    def test_review_candidates_and_preserve_splits_and_transfers(self):
        before = self.path.read_bytes()
        f = camt(booking('0.30','DBIT','0001'),
                 booking('15','DBIT','B',day='2001-01-01'),booking('6',ref='C'),closing='0.7')
        p = self.inspect(f)
        self.assertEqual(p['account'],'1')
        self.assertEqual(before,self.path.read_bytes())
        a,b,c = p['rows']
        self.assertEqual(a['matches'][0]['id'],'1')
        self.assertEqual(a['matches'][0]['entries'],2)
        self.assertIn('ID',a['reason'])
        self.assertTrue(b['matches'][0]['transfer'])
        self.assertEqual([r['choice'] for r in (a,b,c)],['','','add'])
        with self.assertRaises(ValueError):
            self.inspect(f,'3')
        for bad in (['1','2'],['1','3','add'],['1','','add'],['1','2',None],['1','2','12345']):
            with self.assertRaises(ValueError):
                self.confirm(f,p,bad)
        receipt = self.confirm(f,p,['1','2','skip'])
        self.assertEqual((receipt['added'],receipt['matched'],receipt['skipped']),(0,2,1))
        with native.open_file(self.path) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM download_matches').fetchone()[0],3)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM entries').fetchone()[0],8)
            self.assertTrue(db.execute('SELECT * FROM transfers').fetchone())
        self.assertTrue(self.inspect(f,'1')['processed'])

    def test_batch_replay_backup_and_overlap(self):
        row = booking('0.30','DBIT',details=BATCH,day='2001-01-20')
        f = camt(row,closing='9.7')
        p = self.inspect(f,'1')
        with self.assertRaises(edits.Conflict):
            self.confirm(f,p,['add'],key='outdated')
        with self.assertRaises(edits.Conflict):
            self.confirm(f,p,['add'],account='2')
        result = self.confirm(f,p,['add'])
        self.assertEqual(result['added'],1)
        self.assertEqual(result['total'],'-0.3')
        restored = self.path.with_name('restored.q2')
        native.backup(self.path,restored)
        self.store = load(restored).market.store
        with native.open_file(restored) as db:
            self.assertEqual([r[0] for r in db.execute(
                'SELECT amount FROM entries WHERE transaction_id=? ORDER BY sequence',result['ids'])],
                [-10000000,-20000000])
        replay = self.inspect(f,'2')
        self.assertTrue(replay['processed'])
        with self.assertRaises(ValueError):
            self.confirm(f,replay,['add'])
        overlap = camt(row,booking('3',ref='B'),closing='12.7')
        new = self.inspect(overlap)
        self.assertEqual(new['account'],'1')
        self.assertIn('previous',new['suggestion'].lower())
        self.assertEqual(new['rows'][0]['matches'][0]['id'],result['ids'][0])
        self.assertEqual(new['rows'][0]['choice'],'')
        self.assertTrue(self.inspect(overlap,'2')['issues'])

    def test_ambiguous_repeated_and_conflicting_ids(self):
        row = booking('0.30','DBIT','')
        f = camt(row,row,booking('1',ref='0001'),booking('2',ref='0001'),closing='12.4')
        p = self.inspect(f,'1')
        self.assertTrue(all(not r['choice'] for r in p['rows']))
        self.assertFalse(p['rows'][2]['matches'])
        self.assertIn('ID',p['rows'][2]['reason'])
        with self.assertRaises(ValueError):
            self.confirm(f,p,['1','1','skip','skip'])
        self.assertEqual(self.confirm(f,p,['1','add','skip','skip'])['added'],1)

    def test_card_and_atomic_rollback(self):
        f = statement_import.File(CARD)
        self.assertFalse(self.inspect(f)['account'])
        p = self.inspect(f,'1')
        original = statement_import.post
        def interrupt(*args):
            original(*args)
            raise RuntimeError
        with patch.object(statement_import,'post',interrupt),self.assertRaises(RuntimeError):
            self.confirm(f,p,['add','add'])
        self.assertEqual(p,self.inspect(f,'1'))
        edits.save(self.path,self.store[-1],0,'account',dict(account='1',name='Viseca',group=None))
        with self.assertRaises(edits.Conflict):
            self.confirm(f,p,['add','add'])
        new = self.inspect(f)
        self.assertEqual(new['account'],'1')
        self.assertEqual(self.confirm(f,new,['add','add'])['total'],'1.8')
        with native.open_file(self.path) as db:
            row = db.execute("SELECT entered_date,posted_date,amount,fi_note FROM transactions WHERE reference='trans1'").fetchone()
            self.assertEqual(tuple(row[:3]),('2001-01-03','2001-01-04',-120000000))
            self.assertIn('USD',row[3])

    def test_blocked_imports_and_bank_qfx(self):
        for f in (camt(booking()),camt(booking('0.000000001'),closing='10.000000001'),
                  camt(),statement_import.File(sgml(INV))):
            p = self.inspect(f,'3' if f.sections[0]['investment'] else '1')
            self.assertTrue(p['issues'])
            with self.assertRaises(ValueError):
                self.confirm(f,p,['add']*len(p['rows']))
        bank = statement_import.File(('<OFX>'+BANK+'</OFX>').encode())
        for invalid in (-1,None,True,1):
            with history.connect(*self.store) as db,self.assertRaises(ValueError):
                bank.preview(db,invalid)
        self.assertEqual(self.confirm(bank,self.inspect(bank,'1'),['add'])['total'],'-3.1')

    def test_investment_comparison_matches_units_and_security(self):
        with history.connect(*self.store,write=True) as db:
            db.execute("""INSERT INTO security_ids(security_id,type,identifier)
                       SELECT security_id,'CUSIP','TESTCUSIP' FROM positions WHERE id=1""")
            db.execute('UPDATE investment_events SET units=101000000 WHERE transaction_id=5')
        f = statement_import.File(sgml(INV))
        a = self.inspect(f,'3')['rows'][0]['matches']
        self.assertEqual(a[0]['id'],'5')
        cash = statement_import.File(('<OFX>'+BANK.replace('EUR','USD')+'</OFX>').encode())
        self.assertFalse(self.inspect(cash,'3')['rows'][0]['matches'])
        income = INV.replace('REINVEST','INCOME').replace('1.01<UNITPRICE','0<UNITPRICE').replace('10.20','-35.25')
        with history.connect(*self.store,write=True) as db:
            db.execute('UPDATE investment_events SET units=0 WHERE transaction_id=5')
        for name,expected in [('TESTCUSIP',True),('OTHER',False)]:
            f = statement_import.File(sgml(income.replace('TESTCUSIP',name)))
            self.assertEqual(bool(self.inspect(f,'3')['rows'][0]['matches']),expected)
        with patch.object(statement_import,'MAX_MATCHES',0),self.assertRaisesRegex(ValueError,'Too many'):
            self.inspect(camt(booking('15','DBIT')),'1')

    def test_compare_reported_positions_and_cash_without_changing_review(self):
        book = load(self.path).market
        camt_file = camt(booking(),closing='12.3')
        with history.connect(*self.store,write=True) as db:
            db.execute("""INSERT INTO security_ids(security_id,type,identifier)
                       SELECT security_id,'CUSIP','TESTCUSIP' FROM positions WHERE id=1""")
        with history.connect(*self.store) as db:
            cash = camt_file.preview(db,0,'1')
            statement_import.compare(db,book,cash)
            self.assertEqual(cash['ledger_closing'],'-22.3')
            f = statement_import.File(sgml(INV.replace('42.2','1.13345678')))
            p = f.preview(db,0,'3')
            key = p['key']
            statement_import.compare(db,book,p)
            pos, = p['positions']
            self.assertEqual(pos['ledger'],'0.12345678')
            self.assertTrue(pos['agrees'])
            self.assertEqual(pos['projected'],'1.13345678')
            self.assertEqual(f.preview(db,0,'3')['key'],key)
            p['rows'][0]['matches'] = [dict(id='5')]
            statement_import.compare(db,book,p)
            self.assertFalse(p['positions'][0]['agrees'])
            self.assertEqual(p['positions'][0]['projected'],'0.12345678')
            p = statement_import.File(sgml(INV.replace('TESTCUSIP','UNKNOWN'))).preview(db,0,'3')
            statement_import.compare(db,book,p)
            self.assertIsNone(p['positions'][0]['projected'])
            book.ledger['position_history']['rows'][0][3] = None
            p = f.preview(db,0,'3')
            statement_import.compare(db,book,p)
            self.assertTrue(p['positions'][0]['register_only'])
            self.assertTrue(p['positions'][0]['agrees'])
            book.ledger['position_history']['rows'][0][5] = None
            statement_import.compare(db,book,p)
            self.assertIsNone(p['positions'][0]['projected'])
            p['account'] = '1'
            statement_import.compare(db,book,p)
            self.assertEqual(p['positions'][0]['ledger'],'0')
        with history.connect(*self.store,write=True) as db:
            db.execute("INSERT INTO securities(name) VALUES('Another fund')")
            db.execute("""INSERT INTO security_ids(security_id,type,identifier)
                       SELECT max(id),'CUSIP','TESTCUSIP' FROM securities""")
            self.assertIsNone(statement_import.identifiers(db)['CUSIP','TESTCUSIP'])
