import unittest

from q2.reconcile import as_of
from tests.fixtures import HISTORY, read


def by_id(rows, key):
    return {r[key]: r for r in rows}


class CashTests(unittest.TestCase):
    def test_inclusive_dates_keep_splits_downloads_and_transfers_separate(self):
        data = read("""
            UPDATE ZTRANSACTION SET ZFITRANSACTION=9 WHERE Z_PK=101;
            UPDATE ZACCOUNT SET ZCLOSEDDATE=0 WHERE Z_PK=2;
            UPDATE ZACCOUNT SET ZTYPENAME='LIABILITY' WHERE Z_PK=1;
        """)
        self.assertEqual(len(as_of(data, '1999-12-31')['cash']), 3)
        for account in as_of(data, '1999-12-31')['cash']:
            self.assertIsNone(account['amount'])
        cash = by_id(as_of(data, '2000-12-31')['cash'], 'account_id')
        self.assertEqual(cash['1']['amount'], '-0.3')
        self.assertIsNone(cash['2']['amount'])
        self.assertEqual(cash['1']['posting_gaps'], 1)
        result = as_of(data)
        self.assertEqual(result['date'], '2001-01-01')
        cash = by_id(result['cash'], 'account_id')
        self.assertEqual(cash['1']['amount'], '-22.3')
        self.assertEqual(cash['2']['amount'], '15')
        self.assertEqual(cash['3']['amount'], '-35.25')
        self.assertEqual(cash['3']['currency'], 'USD')
        self.assertEqual(as_of(data, '2001-01-02')['cash'], result['cash'])

    def test_opening_adjustment_is_counted_once_and_future_is_excluded(self):
        data = read("""
            UPDATE ZTRANSACTION SET ZAMOUNT=0.123456789, ZPLACEHOLDERTARGETBALANCE=456,
                ZPLACEHOLDERACCOUNT=1 WHERE Z_PK=100;
            UPDATE ZTRANSACTION SET ZENTEREDDATE=86400 WHERE Z_PK IN (101,103);
        """)
        early = as_of(data, '2001-01-01')
        self.assertEqual(by_id(early['cash'], 'account_id')['1']['amount'], '0.123456789')
        self.assertIn('placeholder', {row['code'] for row in early['findings']})

    def test_missing_amount_or_date_is_not_zero(self):
        data = read("""
            UPDATE ZTRANSACTION SET ZENTEREDDATE=NULL WHERE Z_PK=100;
            UPDATE ZTRANSACTION SET ZAMOUNT=NULL WHERE Z_PK=102;
            UPDATE ZTRANSACTION SET ZAMOUNT=0 WHERE Z_PK=104;
        """)
        result = as_of(data)
        cash = by_id(result['cash'], 'account_id')
        self.assertIsNone(cash['1']['amount'])
        self.assertIsNone(cash['2']['amount'])
        self.assertEqual(cash['3']['amount'], '0')
        self.assertEqual({f['transaction_id'] for f in result['findings']
                          if f['code'] in ('missing_date', 'missing_amount')}, {'100','102'})
        with self.assertRaises(ValueError):
            as_of(data, '2001-02-29')


class HoldingsTests(unittest.TestCase):
    def test_partial_sale_and_split_once(self):
        data = read(HISTORY)
        self.assertEqual(as_of(data, '1999-12-31')['lots'], [])
        for day, units, basis in [('2001-01-01','0.12345678','35.25'),
                                  ('2001-01-02','0.17345678','41.25'),
                                  ('2001-01-03','0.34691356','41.25')]:
            r = as_of(data, day)
            position, = r['holdings']
            self.assertEqual(position['units'], units)
            self.assertEqual(position['register_units'], units)
            self.assertEqual(position['cost_basis'], basis)
            self.assertFalse(position['uncertain'])
            self.assertEqual({i['code'] for i in r['findings']}, {'missing_position','unknown_action'})
        self.assertEqual(as_of(data, '2001-01-01'), as_of(read(), '2001-01-01'))

    def test_missing_history_cannot_borrow_future_snapshot(self):
        data = read(HISTORY + "DELETE FROM ZLOTMOD WHERE Z_PK=15;")
        result = as_of(data, '2001-01-01')
        self.assertIsNone(result['holdings'][0]['units'])
        self.assertIn('opening_mismatch', {i['code'] for i in result['findings']})
        self.assertTrue(result['holdings'][0]['uncertain'])

    def test_unknown_basis_and_short_position(self):
        data = read("""
            UPDATE ZLOTMOD SET ZAFTERCOSTBASIS=NULL, ZAFTERUNITS=-1;
            UPDATE ZTRANSACTION SET ZUNITS=-1, ZTYPE=17 WHERE Z_PK=104;
            UPDATE ZLOT SET ZINITIALUNITS=-1, ZLATESTUNITS=-1,
                ZINITIALCOSTBASIS=NULL,ZLATESTCOSTBASIS=NULL;
        """)
        position, = as_of(data)['holdings']
        self.assertIsNone(position['cost_basis'])
        self.assertEqual(position['units'], '-1')
        self.assertEqual(position['register_units'], '-1')

    def test_ambiguous_order_breaks_and_external_unit_errors(self):
        for change, code in [
            ("UPDATE ZTRANSACTION SET ZORDERID=1 WHERE Z_PK=111", 'ambiguous_order'),
            ("UPDATE ZLOTMOD SET ZBEFOREUNITS=9 WHERE Z_PK=17", 'discontinuity'),
            ("UPDATE ZTRANSACTION SET ZUNITS=1.1 WHERE Z_PK=110", 'unit_mismatch'),
            ("UPDATE ZLOTMOD SET ZAFTERPOSITIONUNITS=2 WHERE Z_PK=18", 'position_mismatch'),
            ("UPDATE ZLOT SET ZLATESTUNITS=1 WHERE Z_PK=14", 'latest_mismatch'),
            ("UPDATE ZTRANSACTION SET ZDENOMINATOR=0 WHERE Z_PK=112", 'split_review'),
        ]:
            with self.subTest(code=code):
                r = as_of(read(HISTORY + change))
                self.assertIn(code, {i['code'] for i in r['findings']})
                self.assertTrue(r['holdings'][0]['uncertain'])

    def test_sign_error_is_traced_once_to_the_original_movement(self):
        data = read(HISTORY + "UPDATE ZTRANSACTION SET ZUNITS=-0.12345678 WHERE Z_PK=104;")
        findings = as_of(data)['findings']
        self.assertEqual([f['transaction_id'] for f in findings if f['code']=='unit_mismatch'],
                         ['104'])
        self.assertEqual(data['position_history']['rows'][-1][3], '0.34691356')

    def test_unknown_lot_units_are_distinct_from_zero(self):
        r = as_of(read("""
            UPDATE ZLOTMOD SET ZAFTERUNITS=NULL;
            UPDATE ZLOT SET ZINITIALUNITS=NULL, ZLATESTUNITS=NULL;
        """))
        self.assertIsNone(r['holdings'][0]['units'])
        codes = {f['code'] for f in r['findings']}
        self.assertIn('incomplete_lot', codes)
        self.assertNotIn('unit_mismatch', codes)

    def test_missing_opening_dates_and_orphan_lot_changes(self):
        data = read("""
            UPDATE ZLOT SET ZINITIALTRANSACTIONDATE=NULL;
            INSERT INTO ZLOT(Z_PK,ZPOSITION) VALUES(99,888);
            INSERT INTO ZLOTMOD (Z_PK,ZLOT,ZTRANSACTION,ZTRANSACTIONDATE) VALUES(70,777,104,0);
            INSERT INTO ZLOTMOD (Z_PK,ZLOT,ZTRANSACTION,ZTRANSACTIONDATE) VALUES(71,888,999,0);
        """)
        issues = as_of(data)['findings']
        self.assertIn('99', {r['lot_id'] for r in issues if r['code']=='missing_position'})
        self.assertIn('14', {r['lot_id'] for r in issues if r['code']=='missing_date'})
        self.assertIn('777', {r['lot_id'] for r in issues if r['code']=='change_link'})
        self.assertIn('888', {r['lot_id'] for r in issues if r['code']=='change_link'})
        self.assertTrue(as_of(data)['holdings'][0]['uncertain'])

    def test_split_metadata_never_multiplies_lot_units(self):
        data = read("""
            INSERT INTO ZSECURITYSPLIT (Z_PK,ZSECURITY,ZSPLITDATE,ZNUMERATOR,ZDENOMINATOR)
                VALUES(1,11,NULL,2,1),(2,11,-86400,2,1),(3,11,86400,2,1);
        """)
        self.assertFalse(as_of(data,'2000-12-31')['holdings'])
        r = as_of(data,'2001-01-02')
        self.assertEqual(r['holdings'][0]['units'],'0.12345678')
        self.assertIn('split_review', {f['code'] for f in r['findings']})

    def test_inexact_split_undated_changes_and_unknown_movements(self):
        for statement, expected in [
            ('UPDATE ZTRANSACTION SET ZDENOMINATOR=3 WHERE Z_PK=112', 'split_review'),
            ('UPDATE ZTRANSACTION SET ZTYPE=999 WHERE Z_PK=110', 'uncertain_units'),
            ('UPDATE ZLOTMOD SET ZTRANSACTIONDATE=NULL WHERE Z_PK=15','change_link'),
            ('UPDATE ZLOTMOD SET ZBEFOREUNITS=-1 WHERE Z_PK=15','discontinuity'),
        ]:
            with self.subTest(statement=statement):
                r = as_of(read(HISTORY+statement))
                self.assertTrue(r['holdings'][0]['uncertain'])
                self.assertIn(expected, {f['code'] for f in r['findings']})
