"""Post-transaction values are independent of the register's display order."""

from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from q2 import edits, history, native
from q2.snapshot import load
from tests.fixtures import BASIC, FX, HISTORY, WEEKEND, read, sample, value


def running(book):
    return book.query('register',day='2001-01-02')['running']


class RunningBalanceTests(unittest.TestCase):
    def test_numeric_source_order_before_id_and_posting_date(self):
        book = read(BASIC+"""
            UPDATE ZTRANSACTION SET ZORDERID=CASE Z_PK WHEN 103 THEN 1 ELSE 2 END;
            UPDATE ZTRANSACTION SET ZPOSTEDDATE=-86400 WHERE Z_PK=101;
        """).market
        balances = running(book)
        # IDs 100 and 103 are splits. 101 and 102 are reciprocal legs.
        self.assertEqual([balances[k]['cash'] for k in ('100','103','101','102')],
                         ['-0.3','-7.3','-22.3','15'])
        self.assertEqual(value(balances['103']),Fraction('-7.30'))
        self.assertFalse(any(b.get('fallback') for b in balances.values()))
        self.assertEqual(set(balances),{'100','101','102','103','104'})
        self.assertGreater(balances['103']['rank'],balances['101']['rank'])

    def test_missing_and_tied_orders_have_stable_numeric_fallback(self):
        for change in ('', 'UPDATE ZTRANSACTION SET ZORDERID=7;'):
            balances = running(read(BASIC+change+"""
                UPDATE ZTRANSACTION SET Z_PK=9 WHERE Z_PK=103;
                UPDATE ZCASHFLOWTRANSACTIONENTRY SET ZPARENT=9 WHERE ZPARENT=103;
            """).market)
            self.assertEqual(balances['9']['cash'],'-7.3')
            self.assertTrue(balances['9']['fallback'])
            self.assertTrue(balances['101']['fallback'])
            self.assertFalse(balances['102'].get('fallback'))

    def test_zero_unknown_and_undated_amounts(self):
        book = read(BASIC+"""
            UPDATE ZTRANSACTION SET ZAMOUNT=0.3 WHERE Z_PK=101;
            UPDATE ZTRANSACTION SET ZAMOUNT=NULL WHERE Z_PK=103;
            UPDATE ZTRANSACTION SET ZENTEREDDATE=NULL WHERE Z_PK=102;
        """).market
        balances = running(book)
        self.assertEqual(balances['101']['value'],['0','1'])
        for key in ('103','102'):
            self.assertIsNone(balances[key]['value'])
            self.assertIn('Unknown cash',balances[key]['issues'])
        self.assertIn('Missing date',balances['102']['issues'])
        balances = running(read(BASIC+'UPDATE ZTRANSACTION SET ZENTEREDDATE=NULL WHERE Z_PK=103').market)
        self.assertIsNone(balances['100']['cash'])

    def test_partial_sale_and_end_of_day_agreement(self):
        book = read(BASIC+WEEKEND).market
        balances = running(book)
        self.assertEqual(value(balances['110']),Fraction('-35.25')+Fraction('.22345678')*Fraction('283.5'))
        self.assertEqual(value(balances['111']),Fraction('-30.25')+Fraction('.17345678')*Fraction('283.5'))
        self.assertEqual(balances['110']['close_day'],'2001-01-01')
        for key,day in [('104','2001-01-01'),('111','2001-01-02'),('112','2001-01-05')]:
            expected, = book.query('history',account='3',start=day,end=day)['points']
            self.assertEqual(balances[key]['value'],expected['value'])
            self.assertEqual(balances[key]['stale'],expected['stale'])

    def test_cash_activity_on_both_sides_of_split(self):
        for changes,day,price in [
            (WEEKEND,345600,'2255.34'),
            (HISTORY,172800,'283.5'),
            (HISTORY+"""INSERT INTO ZSECURITYQUOTE (Z_PK,ZSECURITY,ZQUOTEDATE,ZCLOSINGPRICE)
                VALUES (30,11,172800,141.75);""",172800,'283.5'),
        ]:
            book = read(BASIC+changes+f"""
                INSERT INTO ZTRANSACTION (Z_PK,Z_ENT,ZACCOUNT,ZENTEREDDATE,ZORDERID,ZAMOUNT)
                VALUES (114,40,3,{day},0,-0.001),(113,40,3,{day},2,2);
            """).market
            balances = running(book)
            before = Fraction('-30.251')+Fraction('.17345678')*Fraction(price)
            self.assertEqual(value(balances['114']),before)
            self.assertEqual(value(balances['112']),before)
            self.assertEqual(value(balances['113']),before+2)

    def test_missing_position_and_evidence_do_not_leak_backwards(self):
        book = read("UPDATE ZSECURITY SET ZCURRENCY='USD'; UPDATE ZTRANSACTION SET ZORDERID=Z_PK;").market
        balances = running(book)
        self.assertIsNotNone(balances['104']['value'])
        self.assertEqual(balances['105']['issues'],['Missing position'])
        book.evidence = [dict(account_id='1',date='2001-01-01')]
        balances = running(book)
        self.assertEqual(balances['101']['issues'],[])
        self.assertEqual(balances['103']['issues'],['Check reference'])

    def test_missing_price_and_units(self):
        for sql,reason in [('DELETE FROM ZSECURITYQUOTE','Missing close'),
                           ('DELETE FROM ZLOTMOD','Review units')]:
            result = running(read(BASIC+sql).market)['104']
            self.assertIsNone(result['value'])
            self.assertIn(reason,result['issues'])
            self.assertEqual(result['cash'],'-35.25')

    def test_bad_account_link_does_not_break_other_balances(self):
        rows = running(read(BASIC+'UPDATE ZTRANSACTION SET ZACCOUNT=777 WHERE Z_PK=103').market)
        self.assertIsNone(rows['103']['value'])
        self.assertIn('Unknown currency',rows['103']['issues'])
        self.assertEqual(value(rows['101']),Fraction('-15.30'))

    def test_exact_fx_and_stale_sources(self):
        book = read(BASIC+FX+"""
            UPDATE ZSECURITY SET ZCURRENCY='CAD' WHERE Z_PK=11;
            INSERT INTO ZTRANSACTION (Z_PK,Z_ENT,ZACCOUNT,ZENTEREDDATE,ZAMOUNT)
              VALUES(120,40,3,950400,-0.000000001);
        """).market
        row = running(book)['120']
        self.assertEqual(value(row),Fraction('-35.250000001')+Fraction('.12345678')*Fraction('283.5')*5/6)
        self.assertEqual(row['fx_day'],'2001-01-01')
        self.assertTrue(row['stale'])

    def test_manual_repricing_no_per_row_queries_and_empty_register(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'sample.q2'
            native.create(path)
            self.assertEqual(running(load(path).market),{})
            source = path.with_suffix('.quickenbackup')
            source.write_bytes(sample(BASIC+WEEKEND).getvalue())
            book = path.with_name('invest.q2')
            native.import_file(source,book)
            data = load(book)
            market = data.market
            old = running(market)
            edits.save(book,data['settings']['uuid'],0,'price',
                       dict(security='1',day='2001-01-01',price='400'))
            with patch('q2.history.prices',wraps=history.prices) as prices:
                new = running(market)
                self.assertLessEqual(prices.call_count,2)
            self.assertEqual(sum(new[k]['value']!=old[k]['value'] for k in new),3)
