from contextlib import closing
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from q2 import edits, native
from q2.snapshot import load
from tests.test_market import BASIC
from tests.test_quicken import sample

NOW = datetime(2001,1,7,18,tzinfo=timezone.utc)
LISTING = dict(Code='TEST',Exchange='US',Name='Example',Currency='USD',Type='ETF',ISIN='US0000000001')
FIELDS = dict(security='1',symbol='TEST.US',isin='US0000000001',first='2001-01-01',last='',unit='USD')
PRICES = b'[{"date":"2001-01-02","close":257.234567890123456,"adjusted_close":120.7}]'


class EquityTests(unittest.TestCase):
    def setUp(self):
        from q2 import eod
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name)/'equity.q2'
        src = self.file.with_suffix('.quickenbackup')
        src.write_bytes(sample(BASIC).getvalue())
        native.import_file(src,self.file)
        self.data = load(self.file)
        self.book = self.data.market
        self.state = self.data['settings']
        self.open = patch.object(eod,'open_url').start()
        self.env = patch.dict('os.environ',Q2_EODHD_TOKEN='private-token')
        self.env.start()
        self.addCleanup(patch.stopall)

    def save(self,action='listing',**fields):
        self.state = edits.save(self.file,self.state['uuid'],self.state['revision'],action,fields)

    def run_feed(self,when=NOW):
        from q2.updates import Updates
        Updates(self.book).run_once(when)

    def responses(self,prices=PRICES,identity=None):
        self.open.side_effect = [BytesIO(json.dumps([identity or LISTING]).encode()),BytesIO(prices)]

    def test_opt_in_raw_decimal_overlap_and_reopen(self):
        self.run_feed()
        self.open.assert_not_called()
        self.save(**FIELDS)
        self.responses()
        self.run_feed()
        self.run_feed()
        self.assertEqual(self.open.call_count,2)
        url = self.open.call_args.args[0]
        self.assertIn('/eod/TEST.US?',url)
        self.assertIn('from=2001-01-01',url)
        self.assertIn('to=2001-01-05',url)
        self.assertNotIn('Example',url)
        self.assertNotIn(b'private-token',self.file.read_bytes())
        book = load(self.file).market
        result = book.query('prices',security='1')
        self.assertEqual(result['points'][-1],['2001-01-02','257.234567890123456','EODHD'])
        self.assertNotIn('private-token',json.dumps(result))
        self.assertEqual(book.query('balances',day='2001-01-03')['accounts']['3']['positions'][0]
                         ['price'],'257.234567890123456')
        self.responses(PRICES.replace(b'257.234567890123456',b'257.1'))
        self.run_feed(NOW.replace(day=9))
        with native.open_file(self.file) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM market_revisions').fetchone()[0],1)

    def test_missing_token_and_pause_retain_no_unapproved_downloads(self):
        self.save(**FIELDS)
        with patch.dict('os.environ',Q2_EODHD_TOKEN=''):
            self.run_feed()
        self.open.assert_not_called()
        self.save('feed',series='1',command='pause')
        self.run_feed()
        self.open.assert_not_called()
        self.save('feed',series='1',command='resume')
        def pause(url,**kwargs):
            if '/search/' in url:
                return BytesIO(json.dumps([LISTING]).encode())
            self.save('feed',series='1',command='pause')
            return BytesIO(PRICES)
        self.open.side_effect = pause
        self.run_feed()
        self.assertEqual(len(self.book.query('prices',security='1')['points']),1)

    def test_mismatched_identity_and_bad_batches(self):
        self.save(**FIELDS)
        for changes in [dict(ISIN='OTHER'),dict(Code='XXX'),dict(Currency='CHF'),dict(Exchange='SW'),
                        dict(Type='Option')]:
            self.responses(identity=dict(LISTING,**changes))
            self.run_feed()
            self.assertIn('/search/',self.open.call_args.args[0])
            self.save('feed',series='1',command='refresh')
        for batch in [b'{}',b'[]',b'invalid',PRICES.replace(b'2001',b'2002'),PRICES.replace(b'257.',b'-257.'),
                      PRICES[:-1]+b','+PRICES[1:],PRICES.replace(b'257.234567890123456',b'null'),
                      PRICES.replace(b'257.234567890123456',b'NaN')]:
            self.responses(batch)
            self.run_feed()
            self.assertEqual(len(self.book.query('prices',security='1')['points']),1)
            self.save('feed',series='1',command='refresh')

    def test_invalid_and_overlapping_aliases_listing_lifetime_and_conflicts(self):
        for extra in [dict(symbol='../../etc'),dict(symbol='TEST'),dict(isin='bad'),
                      dict(unit='CHF'),dict(first='2001-01-03',last='2001-01-01'),dict(security='999')]:
            with self.assertRaises(ValueError):
                self.save(**dict(FIELDS,**extra))
        self.save(**dict(FIELDS,last='2001-01-03'))
        with self.assertRaises(ValueError):
            self.save(**FIELDS)
        self.responses(PRICES.replace(b'01-02',b'01-01'))
        self.run_feed()
        self.assertIn('to=2001-01-03',self.open.call_args.args[0])
        self.assertEqual(self.book.query('prices',security='1')['points'][0][2],'Conflict')
        self.assertIsNone(self.book.query('balances',day='2001-01-04')['accounts']['3']['value'])
        self.save(**dict(FIELDS,symbol='NEW.US',first='2001-01-04'))
        self.responses(identity=dict(LISTING,Code='NEW'))
        self.run_feed()
        self.assertIn('from=2001-01-04',self.open.call_args.args[0])

    def test_pence_and_earliest_register_date(self):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("UPDATE securities SET currency='GBP' WHERE id=1")
        self.save(**dict(FIELDS,unit='GBX',first='1985-01-01'))
        self.responses(identity=dict(LISTING,Currency='GBX'))
        self.run_feed()
        self.assertIn('from=2000-12-31',self.open.call_args.args[0])
        self.assertEqual(self.book.query('prices',security='1')['points'][-1][1],'2.57234567890123456')

    def test_opening_weekend_uses_previous_close(self):
        self.save(**dict(FIELDS,first='1985-01-01'))
        self.book.start = '2001-01-01'
        with patch('q2.eod.request',side_effect=[[LISTING],
                [dict(date='2000-12-29',close='1.5'),dict(date='2001-01-02',close='2')]]):
            self.run_feed()
        self.assertEqual(self.book.query('prices',security='1')['points'][0][0],'2000-12-29')

    def test_quotas_throttle_other_listings_and_allow_repair(self):
        from urllib.error import HTTPError
        self.save(**FIELDS)
        self.save(**dict(FIELDS,security='2',unit='CAD',symbol='TEST.TO'))
        self.open.side_effect = HTTPError('redacted',429,'Quota',{},None)
        self.run_feed()
        self.run_feed()
        self.assertEqual(self.open.call_count,1)
        self.save('feed',series='1',command='detach')
        self.save(**dict(FIELDS,symbol='OTHER.US'))

    def test_watch_history_with_no_ledger_and_truncated_result(self):
        self.book.start = None
        self.save(**dict(FIELDS,first='1998-02-03'))
        self.responses()
        self.run_feed()
        self.assertIn('from=1998-02-03',self.open.call_args.args[0])
        from q2.updates import Updates
        row, = Updates(self.book).status()['listings']
        self.assertEqual(row['gap'],'1998-02-03')
        self.assertEqual(row['newest'],'2001-01-02')

    def test_guardrails_no_redirects_bad_metadata_or_reused_isin(self):
        from q2 import eod
        self.assertIsNone(eod.NoRedirect().redirect_request(None))
        for action,fields in [('feed',dict(series='1',command='resume')),
                              ('feed',dict(series='1',command='bad')),
                              ('listing',dict(FIELDS,url='foreign')),('listing',dict(FIELDS,symbol=42))]:
            with self.assertRaises(ValueError):
                self.save(action,**fields)
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("INSERT INTO security_ids(security_id,type,identifier) VALUES(1,'ISIN','OTHER')")
        with self.assertRaises(ValueError):
            self.save(**FIELDS)
        with self.assertRaises(ValueError):
            eod.fetch(dict(symbol='../../etc'),1,2)
        self.open.return_value = BytesIO(b'x'*1024)
        with patch('q2.eod.LIMIT',10),self.assertRaises(ValueError):
            eod.request('search/TEST')

    def test_lease_prevents_duplicate_and_detaching_keeps_source(self):
        self.save(**FIELDS)
        calls = []
        def run_concurrently(url,timeout):
            calls.append(1)
            if '/search/' in url:
                self.run_feed()
                return BytesIO(json.dumps([LISTING]).encode())
            return BytesIO(PRICES)
        self.open.side_effect = run_concurrently
        self.run_feed()
        self.assertEqual(len(calls),2)
        self.save('feed',series='1',command='detach')
        self.assertEqual(len(self.book.query('prices',security='1')['points']),1)
        with native.open_file(self.file) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM market_points').fetchone()[0],1)

    def test_pending_outside_lifetime_and_sleep_wakeup(self):
        from q2.updates import Updates
        self.save(**dict(FIELDS,first='2999-01-01'))
        self.run_feed()
        self.open.assert_not_called()
        updates = Updates(self.book)
        self.assertFalse(updates.status()['listings'][0]['pending'])
        updates.close()
        updates.run_once(NOW)
        self.open.assert_not_called()

    def test_suspiciously_short_response_and_blank_watch(self):
        self.save(**FIELDS)
        self.responses()
        self.run_feed(NOW.replace(day=22))
        from q2.updates import Updates
        self.assertEqual(Updates(self.book).status()['listings'][0]['gap'],'2001-01-03')
        self.assertEqual(self.book.query('catalog')['securities']['1']['newest'],'2001-01-02')
        self.assertIsNone(self.book.query('catalog')['securities']['1'].get('isin'))
