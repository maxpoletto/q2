from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from q2 import native, rates
from q2.snapshot import load
from tests.test_market import BASIC
from tests.test_quicken import sample

ARCHIVE = (['USD','CAD','NZD'],{
    '2000-12-28':'2,3,N/A',
    '2000-12-29':'1.25,1.5,4',
    '2001-01-02':'1.5,N/A,2',
    '2001-01-03':'1.6,2,3',
})
NOW = datetime(2001,1,3,18,tzinfo=timezone.utc)


class UpdateTests(unittest.TestCase):
    def setUp(self):
        from q2.updates import Updates
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name)/'register.q2'
        src = self.file.with_suffix('.quickenbackup')
        src.write_bytes(sample(BASIC+"UPDATE ZSECURITY SET ZCURRENCY='CAD' WHERE Z_PK=11;").getvalue())
        native.import_file(src,self.file)
        self.book = load(self.file).market
        self.updates = Updates(self.book)
        self.fetch = patch('q2.rates.history',return_value=ARCHIVE).start()
        self.addCleanup(patch.stopall)

    def test_offline_open_and_bulk_history_for_relevant_pairs_only(self):
        self.updates.run_once(NOW)
        self.fetch.assert_not_called()
        self.updates.configure('enable')
        self.updates.run_once(NOW)
        self.fetch.assert_called_once()
        book = load(self.file).market
        self.assertEqual(book.query('fx',base='USD',target='CAD')['points'],
                         [['2000-12-29','1.2','ECB'],['2001-01-03','1.25','ECB']])
        self.assertEqual(book.query('rates',day='2001-01-01')['rows'],[])
        self.assertEqual(book.query('rates',day='2001-01-02')['rows'],
                         [['2001-01-02','EUR','USD','1.5','ECB']])
        self.assertEqual(book.query('balances',day='2001-01-02')['accounts']['3']
                         ['positions'][0]['fx_day'],'2000-12-29')
        self.assertEqual(book.query('balances',day='2001-01-03')['accounts']['3']
                         ['positions'][0]['fx_day'],'2001-01-03')
        state = self.updates.status()
        self.assertEqual({r['currency']:r['gap'] for r in state['series']},{'USD':None,'CAD':'2001-01-02'})
        self.assertEqual(load(self.file)['settings']['rates'],[])
        self.assertNotIn('2000-12-29',json.dumps(load(self.file)))
        self.assertEqual(len(state['rates']),2)
        self.assertEqual(load(self.file)['settings']['revision'],0)

    def test_history_opens_with_saved_common_rate_and_manual_price(self):
        from q2 import edits, history
        from tests.test_market import value
        self.updates.configure('enable')
        self.updates.run_once(NOW)
        state = load(self.file)['settings']
        edits.save(self.file,state['uuid'],state['revision'],'price',
                   dict(security='1',day='2001-01-01',price='101.01'))
        book = self.book
        with patch('q2.history.prices',wraps=history.prices) as closes, \
             patch('q2.history.rates',wraps=history.rates) as rates_read:
            points = book.query('history',account='3',start='2001-01-02',end='2001-02-28')['points']
            self.assertLessEqual(closes.call_count,2)
            self.assertLessEqual(rates_read.call_count,2)
        self.assertEqual(points[0]['fx_day'],'2000-12-29')
        self.assertEqual(points[1]['fx_day'],'2001-01-03')
        for point in (points[0],points[1],points[-1]):
            balance = book.query('balances',day=point['day'])['accounts']['3']
            self.assertEqual(balance['positions'][0]['source'],'Manual')
            self.assertEqual(value(point),value(balance))

    def test_locks_restart_backoff_pause_and_corrections(self):
        from q2.updates import Updates
        other = Updates(load(self.file).market)
        self.updates.configure('enable')
        def concurrent(*args):
            other.run_once(NOW)
            return ARCHIVE
        self.fetch.side_effect = concurrent
        self.updates.run_once(NOW)
        other.run_once(NOW)
        self.assertEqual(self.fetch.call_count,1)
        self.fetch.side_effect = OSError
        later = NOW.replace(day=9)
        other.run_once(later)
        self.assertTrue(other.status()['series'][0]['failures'])
        self.updates.run_once(later)
        self.assertEqual(self.fetch.call_count,2)
        self.assertEqual(len(self.book.query('fx',base='USD',target='CAD')['points']),2)
        self.fetch.side_effect = None
        self.fetch.return_value = (ARCHIVE[0],{**ARCHIVE[1],'2001-01-02':'1.5,1.8,2',
                                              '2001-01-03':'1.6,2.4,3','2001-01-09':'1.5,2,3'})
        other.configure('refresh')
        other.run_once(later)
        self.assertFalse(any(s['gap'] or s['failures'] for s in other.status()['series']))
        with native.open_file(self.file) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM market_revisions').fetchone()[0],1)
        self.updates.configure('pause')
        other.run_once(NOW.replace(day=10))
        self.assertEqual(self.fetch.call_count,3)
        self.assertFalse(other.status()['enabled'])
        with self.assertRaises(ValueError):
            other.configure('unknown')

    def test_invalid_batch_no_partial_publish_and_pause_during_fetch(self):
        self.fetch.return_value = (['USD','CAD'],{'2001-01-02':'2,1','2001-01-03':'2,-1'})
        self.updates.configure('enable')
        self.updates.run_once(NOW)
        self.assertEqual(self.book.query('rates',day='2001-01-02')['rows'],[])
        self.assertTrue(self.updates.status()['series'][0]['failures'])
        self.fetch.side_effect = lambda *_: (self.updates.configure('pause'),ARCHIVE)[1]
        self.updates.configure('refresh')
        self.updates.run_once(NOW)
        self.assertEqual(self.book.query('rates',day='2001-01-02')['rows'],[])

    def test_daily_and_missed_weekend(self):
        self.fetch.return_value = (['USD','CAD'],{'2001-01-03':'1.6,2'})
        self.updates.configure('enable')
        self.updates.run_once(NOW)
        with patch.object(rates,'fetch',return_value=[('2001-01-04','CAD',3,0),('2001-01-04','USD',2,0)]) as daily:
            self.updates.run_once(NOW.replace(day=4,hour=12))
            daily.assert_not_called()
            self.updates.run_once(NOW.replace(day=4))
            daily.assert_called_once()
            self.updates.run_once(NOW.replace(day=4,hour=23))
            daily.assert_called_once()
            self.assertEqual(self.book.query('fx',base='USD',target='CAD')['points'][-1][1],'1.5')
            self.fetch.return_value = (['USD','CAD'],{'2001-01-05':'2,3','2001-01-08':'3,4'})
            self.updates.run_once(NOW.replace(day=8))
            self.assertEqual(self.fetch.call_count,2)

    def test_open_before_publication_and_delayed_feed(self):
        from q2.updates import publication_day
        self.assertEqual(publication_day(NOW.replace(day=7)),NOW.replace(day=5).date().toordinal())
        self.fetch.return_value = (['USD','CAD'],{'2001-01-03':'1.6,2'})
        self.updates.configure('enable')
        self.updates.run_once(NOW)
        with patch.object(rates,'fetch',return_value=[('2001-01-03','USD',1,0)]):
            self.updates.run_once(NOW.replace(day=4))
        self.assertEqual(self.updates.status()['series'][0]['checked_to'],'2001-01-03')
        self.assertTrue(self.updates.status()['series'][0]['failures'])
        self.fetch.return_value = (['USD','CAD'],{'2001-01-04':'1.6,2','2001-01-05':'1.5,2'})
        self.updates.run_once(NOW.replace(day=5))
        self.assertEqual(self.updates.status()['series'][0]['newest'],'2001-01-05')

    def test_empty_interval_and_new_currency(self):
        self.fetch.return_value = (['USD'],{})
        with self.assertRaises(ValueError):
            rates.interval('2001-01-01','2001-01-04',{'USD'})
        self.updates.configure('enable')
        from q2 import edits
        edits.save(self.file,self.book.store[2],0,'watch',dict(name='Example',ticker='ABC',currency='CHF'))
        self.assertIn('CHF',[s['currency'] for s in self.updates.status()['series']])

    def test_disjoint_publications_no_spurious_cross(self):
        self.fetch.return_value = (['USD','CAD'],{'2001-01-02':'1.5,N/A','2001-01-03':'N/A,2'})
        self.updates.configure('enable')
        self.updates.run_once(NOW)
        self.assertEqual(len(self.updates.status()['rates']),2)
        self.assertEqual(self.book.query('fx',base='USD',target='CAD')['points'],[])

    def test_history_and_balance_share_last_mixed_source_publication(self):
        self.book.quotes.append(['2001-01-02','EUR','CAD','1.2','Quicken'])
        self.fetch.return_value = (['USD','CAD'],{'2001-01-02':'1.5,N/A','2001-01-03':'1.6,N/A'})
        self.updates.configure('enable')
        self.updates.run_once(NOW)
        day = '2001-01-03'
        point, = self.book.query('history',account='3',start=day,end=day)['points']
        self.assertEqual(point['fx_day'],'2001-01-02')
        balance = self.book.query('balances',day=day)['accounts']['3']
        self.assertEqual(point['value'],balance['value'])
        self.assertIn(['2001-01-02','EUR','USD','1.5','ECB'],self.updates.status()['rates'])

    def test_loop_survives_file_in_use_and_stops_cleanly(self):
        with patch.object(self.updates,'run_once',side_effect=OSError), \
                patch.object(self.updates.wake,'wait',side_effect=lambda _: self.updates.stop.set()):
            self.updates._loop()
            self.assertTrue(self.updates.stop.is_set())
