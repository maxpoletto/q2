from fractions import Fraction
import unittest

from tests.test_market import BASIC, FX, WEEKEND, read, value


class AccountHistoryTests(unittest.TestCase):
    def check_days(self, book, account='3', **fields):
        result = book.query('history', account=account, **fields)
        for point in result['points']:
            balance = book.query('balances', day=point['day'])['accounts'][account]
            self.assertEqual(point['value'], balance['value'], point['day'])
            self.assertEqual(point['stale'], balance['stale'])
            self.assertEqual(point['issues'], balance['issues'])
        return result['points']

    def test_sale_split_and_weekend_opening_state(self):
        book = read(BASIC+WEEKEND).market
        points = self.check_days(book, end='2001-01-20')
        self.assertEqual(len(points),20)
        self.assertNotEqual(value(points[0]), value(points[1]))
        for point in points[4:11]:
            self.assertEqual(value(points[3]),value(point))
            self.assertEqual(point['close_day'],'2001-01-05')
        self.assertFalse(points[-2]['stale'])
        self.assertTrue(points[-1]['stale'])
        self.assertEqual(self.check_days(book, start='2001-01-07',end='2001-01-12'),points[6:12])

    def test_cash_deposits_closed_account_zero_and_empty_range(self):
        book = read(BASIC).market
        self.assertEqual(self.check_days(book, '2', end='2000-12-31'),[])
        self.assertEqual(value(self.check_days(book,'2',end='2001-01-02')[-1]),15)
        self.assertEqual([value(p) for p in self.check_days(book,'1',end='2001-01-01')],
                         [Fraction('-0.30'),Fraction('-22.30')])
        book.ledger['cash_history']['rows'].append(['2','2001-01-02','0',0,2])
        self.assertEqual(value(self.check_days(book,'2',end='2001-01-02')[-1]),0)
        book.accounts['4'] = 'USD'
        self.assertEqual(book.query('history', account='4'),dict(first=None,points=[]))

    def test_short_foreign_fund_then_inverse_reporting_without_rounding(self):
        book = read(BASIC+FX+"""
            UPDATE ZSECURITY SET ZCURRENCY='CAD';
            UPDATE ZLOTMOD SET ZAFTERUNITS=-1;
            UPDATE ZTRANSACTION SET ZUNITS=-1,ZTYPE=17 WHERE Z_PK=104;
            UPDATE ZLOT SET ZINITIALUNITS=-1,ZLATESTUNITS=-1;
        """).market
        single, = self.check_days(book,start='2001-01-02',end='2001-01-02')
        self.assertEqual(single['fx_day'],'2001-01-01')
        self.assertEqual(value(single),Fraction('-35.25')-Fraction('283.5')*5/6)
        point, = book.query('history',account='3',start='2001-01-02',end='2001-01-02',target='EUR')['points']
        self.assertEqual(value(point),value(single)*4/5)
        self.assertEqual(point['conversion'],['2001-01-01','0.8','Quicken'])
        book = read(BASIC+FX).market
        point, = book.query('history',account='3',end='2001-01-01',target='EUR')['points']
        self.assertEqual(value(point),(Fraction('-35.25')+Fraction('0.12345678')*Fraction('283.5'))*4/5)

    def test_flat_account_with_missing_changing_stale_then_conflicting_fx(self):
        book = read(BASIC).market
        book.rates = [['2001-01-02','EUR','USD','1.2','ECB'],
                      ['2001-01-03','EUR','USD','1.1','ECB'],
                      ['2001-01-12','EUR','USD','1.3','ECB'],
                      ['2001-01-12','EUR','USD','1.4','ECB']]
        points = book.query('history',account='2',target='USD',end='2001-01-12')['points']
        self.assertIsNone(points[0]['value'])
        self.assertEqual(points[0]['issues'],['Missing FX'])
        self.assertEqual(value(points[1]),18)
        self.assertEqual(value(points[2]),Fraction('16.50'))
        self.assertEqual(points[9]['conversion'],['2001-01-03','1.1','ECB'])
        self.assertFalse(points[9]['stale'])
        self.assertTrue(points[10]['stale'])
        self.assertIsNone(points[11]['value'])
        self.assertEqual(points[11]['issues'],['Conflicting FX'])

    def test_unknown_cash_positions_closes_and_date_specific_evidence(self):
        for sql in ['DELETE FROM ZLOTMOD','DELETE FROM ZSECURITYQUOTE',
                    'UPDATE ZTRANSACTION SET ZAMOUNT=NULL WHERE Z_PK=104']:
            point, = self.check_days(read(BASIC+sql).market,end='2001-01-01')
            self.assertIsNone(point['value'])
        self.check_days(read().market,end='2001-01-03')
        book = read(BASIC).market
        book.evidence = [dict(date='2001-01-02',measure='cash',account_id='3')]
        days = self.check_days(book,end='2001-01-03')
        self.assertEqual([bool(p['value']) for p in days],[True,False,True])

    def test_sold_out_position_no_longer_requires_a_price(self):
        book = read(BASIC+'DELETE FROM ZSECURITYQUOTE').market
        book.ledger['position_history']['rows'].append(['12','3','2001-01-02','0','0','0',False])
        book.ledger['cash_history']['rows'].append(['3','2001-01-02','12',0,2])
        days = self.check_days(book,end='2001-01-03')
        self.assertIsNone(days[0]['value'])
        self.assertEqual(value(days[1]),12)
        self.assertNotIn('close_day',days[-1])
        self.assertEqual(self.check_days(book,start='2001-01-03',end='2001-01-03'),days[-1:])

    def test_no_prior_day_at_earliest_supported_cutoff(self):
        book = read(BASIC).market
        book.first['3'] = '0001-01-01'
        for key in ('cash_history','position_history'):
            book.ledger[key]['rows'][0][book.ledger[key]['columns'].index('date')] = '0001-01-01'
        point, = self.check_days(book,end='0001-01-01')
        self.assertIsNone(point['value'])

    def test_reject_unknown_account_nonbasket_currency_and_bad_ranges(self):
        book = read(BASIC+FX).market
        for fields in [dict(account='4'),dict(target='CAD'),dict(target='eur'),dict(account=2),
                       dict(end='2999-01-01'),dict(start='2001-01-03',end='2001-01-02'),
                       dict(start='2019-02-29'),dict(day='2001-01-01')]:
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                book.query('history',**dict({'account':'3'},**fields))
