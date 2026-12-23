import json
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from q2 import native
from q2.snapshot import load
from tests.test_quicken import sample
from tests.test_reconcile import HISTORY, read


BASIC = """
    UPDATE ZSECURITY SET ZCURRENCY='USD';
    DELETE FROM ZTRANSACTION WHERE Z_PK=105;
    DELETE FROM ZCASHFLOWTRANSACTIONENTRY WHERE ZPARENT=105;
    INSERT INTO ZSECURITY (Z_PK,ZNAME,ZTICKER,ZCURRENCY)
        VALUES (18,'Also Test','TEST','CAD'),(19,'A private fund',NULL,'USD');
    INSERT INTO ZSECURITYQUOTE (Z_PK,ZSECURITY,ZQUOTEDATE,ZCLOSINGPRICE)
        VALUES (20,18,0,954), (21,19,0,112), (22,19,86400,0);
"""
FX = """
    INSERT INTO ZFOREXQUOTE VALUES (1,'EUR','USD',0,1.25,0,0),
        (2,'EUR','CAD',0,1.50,0,0),(3,'EUR','CAD',86400,2,0,0);
"""

WEEKEND = HISTORY+"""
    UPDATE ZTRANSACTION SET ZENTEREDDATE=345600,ZNUMERATOR=20 WHERE Z_PK=112;
    UPDATE ZLOTMOD SET ZTRANSACTIONDATE=345600,ZAFTERUNITS=ZAFTERUNITS*10,
        ZAFTERPOSITIONUNITS=3.4691356 WHERE ZTRANSACTION=112;
    UPDATE ZLOTMOD SET ZAFTERUNITS=2.4691356 WHERE Z_PK=20;
    UPDATE ZLOT SET ZLATESTTRANSACTIONDATE=345600,
        ZLATESTUNITS=CASE Z_PK WHEN 14 THEN 2.4691356 ELSE 1 END;
    UPDATE ZSECURITYSPLIT SET ZSPLITDATE=604800,ZNUMERATOR=1,ZDENOMINATOR=0.05;
    INSERT INTO ZSECURITYQUOTE (Z_PK,ZSECURITY,ZQUOTEDATE,ZCLOSINGPRICE)
        VALUES(33,11,259200,2255.34),(34,11,345600,2255.34),(35,11,950400,108.36);
"""


def value(account):
    return Fraction(*map(int,account['value']))


class ValuationTests(unittest.TestCase):
    def query(self, changes='', day='2001-01-01'):
        data = read(BASIC+changes)
        self.assertNotIn('283.5',json.dumps(data))
        return data.market.query('balances',day=day)['accounts']['3']

    def test_exact_cash_once_and_no_future_closes(self):
        account = self.query(HISTORY)
        self.assertEqual(value(account), Fraction('-35.25')+Fraction('0.12345678')*Fraction('283.5'))
        self.assertFalse(account['issues'])
        self.assertEqual(account['positions'][0]['price'],'283.5')
        self.assertIsNone(self.query(day='2000-12-31')['value'])
        self.assertTrue(self.query(day='2001-01-12')['stale'])

    def test_independent_charts_and_unheld_duplicate_tickers(self):
        book = read(BASIC+FX).market
        catalog = book.query('catalog')
        self.assertEqual(catalog['start'],'2000-12-31')
        self.assertEqual(len(catalog['securities']),3)
        self.assertTrue(catalog['securities']['18']['ambiguous'])
        self.assertEqual(catalog['securities']['18']['newest'],'2001-01-01')
        self.assertEqual(catalog['securities']['19']['oldest'],'2001-01-01')
        self.assertEqual(book.query('prices',security='18')['points'][0][:2],['2001-01-01','954'])
        self.assertEqual(len(book.query('prices',security='19')['points']),1)
        self.assertEqual(book.query('prices',security='11',start='2001-01-02')['points'],[])
        self.assertEqual(book.query('fx',base='USD',target='CAD')['points'],
                         [['2001-01-01','1.2','Quicken']])
        self.assertEqual(book.query('fx',base='CAD',target='USD')['points'][0][1],'0.833333333333333333')
        for action,args in [('prices',dict(security='TEST')),('prices',dict(security='11',end='oops')),
                            ('prices',dict(security='11',start='2005-01-01',end='2000-01-01')),
                            ('fx',dict(base='USD',target='USD')),('other',{}),('balances',dict(day=4))]:
            with self.assertRaises(ValueError):
                book.query(action,**args)

    def test_conflicting_fx_and_irrelevant_rows(self):
        from q2.market import exchange
        day = '2001-01-01'
        rows = [[day,'USD','CAD','1.23','ECB'],[day,'CAD','EUR','0.9','Manual'],
                [day,'CHF','CHF','2','Quicken'],[day,'CHF','',None,'Quicken'],
                ['2001-01-02','USD','CAD','2','ECB']]
        pair = lambda: list(exchange(rows,'USD','EUR',day,day))[0]
        self.assertEqual(pair()[2],'ECB / Manual')
        rows.append([day,'USD','CAD','1.23','ECB'])
        self.assertEqual(pair()[2],'ECB / Manual')
        rows.append([day,'USD','CAD','0.9','ECB'])
        self.assertIsNone(pair()[1])
        rows.append([day,'USD','EUR','1','Quicken'])
        self.assertEqual(pair()[1],1)

    def test_references_unknown_cash_currency_and_empty_positions(self):
        book = read(BASIC).market
        book.accounts['1'] = None
        book.evidence = [dict(date='2001-01-01',measure='units',account_id='3')]*2
        book.ledger['position_history']['rows'].append(['20','1','2001-01-01',None,None,'0',False])
        book.ledger['position_history']['rows'].append(['21',None,'2001-01-01','1',None,'1',False])
        book.positions['19'] = book.positions['18'] = book.positions['12']
        for pid in ('18','19'):
            book.ledger['position_history']['rows'].append([pid,'1','2001-01-01',None,None,'1',True])
        results = book.query('balances',day='2001-01-01')['accounts']
        self.assertEqual(results['3']['issues'],['Check reference'])
        self.assertIsNone(results['1']['value'])
        self.assertEqual(len(results['1']['positions']),2)
        self.assertEqual(results['1']['issues'].count('Unpriced holdings'),1)
        self.assertIn('Missing position',read().market.query('balances',day='2001-01-01')['accounts']['3']['issues'])

    def test_empty_register_has_no_default_valuation_cutoff(self):
        from q2.commands import reconcile_command
        from contextlib import redirect_stdout
        from io import StringIO
        with TemporaryDirectory() as folder:
            path = Path(folder)/'empty.q2'
            native.create(path)
            with redirect_stdout(StringIO()) as out:
                reconcile_command([str(path),'--json'])
            self.assertNotIn('valuation',json.loads(out.getvalue()))

    def test_split_never_reuses_unadjusted_pre_split_price(self):
        changes = HISTORY+"""
            INSERT INTO ZSECURITYQUOTE (Z_PK,ZSECURITY,ZQUOTEDATE,ZCLOSINGPRICE)
              VALUES (23,11,86400,200),(24,11,172800,100);
        """
        self.assertEqual(value(self.query(changes,'2001-01-02')),value(self.query(changes,'2001-01-03')))
        self.assertEqual(value(self.query(HISTORY,'2001-01-02')),value(self.query(HISTORY,'2001-01-03')))

    def test_friday_lot_split_and_monday_market_date(self):
        book = read(BASIC+WEEKEND).market
        def result(day):
            return book.query('balances',day='2001-01-'+day)['accounts']['3']
        before = value(result('04'))
        for day in ('05','06','07','08','09'):
            with self.subTest(day=day):
                account = result(day)
                self.assertEqual(value(account),before)
                position, = account['positions']
                self.assertEqual(position['price'],'112.767')
                self.assertEqual(position['units'],'3.4691356')
                self.assertEqual(position['raw_price'],'2255.34')
        self.assertEqual(result('12')['positions'][0]['price'],'108.36')
        series = book.query('prices',security='11')
        self.assertEqual(series['points'][-2][1],'2255.34')
        self.assertEqual(series['adjusted'][-2:],['112.767','108.36'])
        self.assertEqual(series['splits'],[['2001-01-08','20','1']])
        self.assertEqual(book.query('prices',security='11',end='2001-01-07')['splits'],[])

    def test_adjusted_prices_without_a_holding_and_duplicate_reverse_splits(self):
        book = read(BASIC+"""
            INSERT INTO ZSECURITYSPLIT (Z_PK,ZSECURITY,ZSPLITDATE,ZNUMERATOR,ZDENOMINATOR)
            VALUES (41,18,86400,2,1),(42,18,86400,1,0.5),(43,18,172800,1,4),
                   (44,18,259200,1,1),(45,18,345600,0,1);
        """).market
        series = book.query('prices',security='18',end='2001-01-04')
        self.assertEqual(series['adjusted'],['1908'])
        self.assertEqual(len(series['splits']),2)
        self.assertEqual(book.query('prices',security='18')['adjusted'],[None])

    def test_ambiguous_or_mismatched_splits_need_review(self):
        for sql in ['UPDATE ZSECURITYSPLIT SET ZNUMERATOR=2',
                    'UPDATE ZSECURITYSPLIT SET ZSPLITDATE=691200',
                    'UPDATE ZSECURITYSPLIT SET ZDENOMINATOR=0',
                    '''INSERT INTO ZSECURITYSPLIT (Z_PK,ZSECURITY,ZSPLITDATE,ZNUMERATOR,ZDENOMINATOR)
                       VALUES(40,11,604800,2,1)''']:
            self.assertIsNone(self.query(WEEKEND+sql,'2001-01-12')['value'])

    def test_uncorroborated_or_duplicate_entries_cannot_reprice_a_close(self):
        conflict = WEEKEND+'UPDATE ZSECURITYSPLIT SET ZNUMERATOR=2'
        self.assertIsNone(self.query(conflict,'2001-01-05')['value'])
        for change in [
            'DELETE FROM ZSECURITYSPLIT',
            """INSERT INTO ZTRANSACTION
                (Z_PK,Z_ENT,ZACCOUNT,ZENTEREDDATE,ZORDERID,ZAMOUNT,ZTYPE,ZPOSITION,ZUNITS,ZNUMERATOR,ZDENOMINATOR)
                VALUES (113,50,3,172800,2,0,23,12,0,2,1)""",
            'DELETE FROM ZLOTMOD WHERE ZTRANSACTION=112; DELETE FROM ZTRANSACTION WHERE Z_PK=112',
        ]:
            with self.subTest(change=change):
                account = self.query(HISTORY+change,'2001-01-03')
                self.assertIsNone(account['value'])
                self.assertIn('Review split and close',account['positions'][0]['issues'])

    def test_unknown_units_fx_currency_multiplier_or_cash_withheld(self):
        for change in [
                'DELETE FROM ZLOTMOD',
                'UPDATE ZTRANSACTION SET ZUNITS=3 WHERE Z_PK=104',
                'UPDATE ZSECURITY SET ZCURRENCY=NULL',
                'UPDATE ZSECURITY SET ZSHARESPERCONTRACT=100',
                'UPDATE ZSECURITY SET ZCURRENCY="JPY"',
                'UPDATE ZTRANSACTION SET ZAMOUNT=NULL WHERE Z_PK=104',
                'UPDATE ZSECURITYQUOTE SET ZCLOSINGPRICE=-1',
                'INSERT INTO ZSECURITYQUOTE (Z_PK,ZSECURITY,ZQUOTEDATE,ZCLOSINGPRICE) VALUES (30,11,0,1)']:
            with self.subTest(change=change):
                account = self.query(change)
                self.assertIsNone(account['value'])
                self.assertTrue(account['issues'])

    def test_fund_nav_short_and_prior_same_day_fx(self):
        changes = FX+"""
            UPDATE ZSECURITY SET ZCURRENCY='CAD', ZTICKER=NULL;
            UPDATE ZLOTMOD SET ZAFTERUNITS=-1;
            UPDATE ZTRANSACTION SET ZUNITS=-1,ZTYPE=17 WHERE Z_PK=104;
            UPDATE ZLOT SET ZINITIALUNITS=-1,ZLATESTUNITS=-1;
        """
        account = self.query(changes,'2001-01-02')
        self.assertEqual(value(account),Fraction('-35.25')-Fraction('283.5')*5/6)
        self.assertEqual(account['positions'][0]['fx_day'],'2001-01-01')

    def test_native_and_quicken_agree_and_cli_uses_same_cutoff(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from q2.commands import reconcile_command
        with TemporaryDirectory() as folder:
            path = Path(folder)/'a.q2'
            source = path.with_suffix('.quickenbackup')
            source.write_bytes(sample(BASIC+FX).getvalue())
            native.import_file(source,path)
            data = load(path)
            expected = data.market.query('balances',day='2001-01-01')
            self.assertEqual(value(expected['accounts']['3']), value(self.query(FX)))
            with redirect_stdout(StringIO()) as output:
                reconcile_command([str(path),'--json','--as-of','2001-01-01'])
            self.assertEqual(json.loads(output.getvalue())['valuation'],expected)
