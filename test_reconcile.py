import unittest

import quicken
from q2.reconcile import as_of
from q2.snapshot import snapshot
from test_quicken import sample


def read(changes=""):
    with quicken.open_backup(sample(changes)) as db:
        return snapshot(db)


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
