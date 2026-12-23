from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import quicken
from q2 import server
from q2.snapshot import load
from q2.reconcile import as_of
from tests.test_quicken import sample


EVIDENCE = """
    ALTER TABLE ZACCOUNT ADD ZONLINEBANKINGLEDGERBALANCEDATE;
    ALTER TABLE ZACCOUNT ADD ZONLINEBANKINGLEDGERBALANCEAMOUNT;
    UPDATE ZACCOUNT SET ZONLINEBANKINGLEDGERBALANCEDATE=0,
        ZONLINEBANKINGLEDGERBALANCEAMOUNT=15 WHERE Z_PK=2;
    CREATE TABLE ZFISTATEMENT (Z_PK, ZACCOUNT, ZDATEASOF, ZAVAILCASH, ZDELETIONCOUNT);
    CREATE TABLE ZFIPOSITION (Z_PK,ZFISTATEMENT,ZUNIQUEID,ZUNIQUEIDTYPE,ZUNITS,ZDELETIONCOUNT);
    INSERT INTO ZSECURITYID (Z_PK,ZSECURITY,ZUNIQUEID,ZUNIQUEIDTYPE) VALUES(7,11,'F','TEST');
    INSERT INTO ZFISTATEMENT VALUES(88,3,0,42,0),(89,3,0,12,1);
    INSERT INTO ZFIPOSITION VALUES (90,88,'F','TEST',0.12345678,0),
        (91,88,'A','TEST',0.1,0),(92,89,'F','TEST',12,0),(93,88,'F','TEST',0,1);
"""
HEADER = 'date,account_id,position_id,measure,currency,value,places\n'


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / 'example.quickenbackup'
        self.source.write_bytes(sample(EVIDENCE).getvalue())
        self.refs = self.root / 'refs.csv'

    def test_institution_sources_and_reader_limitation(self):
        data = load(self.source)
        obs = as_of(data)['observations']
        self.assertEqual(len(obs), 4)
        by_key = {o['source_key']: o for o in obs}
        self.assertEqual(by_key['position:90']['status'], 'exact')
        self.assertEqual(by_key['position:91']['status'], 'unmapped')
        self.assertEqual(by_key['available:88']['status'], 'context')
        self.assertEqual(by_key['ledger:2']['status'], 'ambiguous')
        self.assertFalse(as_of(data,'2001-01-02')['observations'])
        export = self.root / 'reader.sqlite'
        with quicken.open_backup(self.source) as db:
            quicken.export(db, export)
        without = as_of(load(export))
        self.assertEqual(without['observations'], [])
        self.assertEqual(without['cash'], as_of(data)['cash'])

    def test_duplicate_identifiers_and_zero(self):
        more = """
        INSERT INTO ZSECURITY (Z_PK) VALUES(12);
        INSERT INTO ZPOSITION (Z_PK,ZACCOUNT,ZSECURITY) VALUES (13,3,12);
        INSERT INTO ZSECURITYID (Z_PK,ZSECURITY,ZUNIQUEID,ZUNIQUEIDTYPE) VALUES(8,12,'F','TEST');
        UPDATE ZFIPOSITION SET ZUNITS=0 WHERE Z_PK=90;
        """
        self.source.write_bytes(sample(EVIDENCE+more).getvalue())
        obs = as_of(load(self.source))['observations']
        self.assertEqual([o['status'] for o in obs if o['measure']=='units'], ['unmapped','unmapped'])
        self.source.write_bytes(sample(EVIDENCE+"UPDATE ZFIPOSITION SET ZUNITS=0;").getvalue())
        obs = as_of(load(self.source))['observations']
        self.assertEqual(next(o['status'] for o in obs if o['source_key']=='position:90'), 'ambiguous')

    def test_report_precision_sign_and_conflicts(self):
        self.refs.write_text(HEADER +
            '2001-01-01,3,12,units,,0.1235,4\n'
            '2001-01-01,3,12,basis,USD,34.25,\n'
            '2001-01-01,1,,cash,EUR,-22.3,\n'
            '2001-01-01,1,,cash,EUR,22.3,\n'
            '2001-01-01,2,,cash,USD,15,\n'
            '2001-01-01,3,,cash,USD,0,\n'
            '2000-12-31,1,,cash,EUR,-0.30,\n')
        data = load(self.source, self.refs)
        obs = [o for o in as_of(data)['observations'] if o['source']=='report']
        self.assertEqual([o['status'] for o in obs],
                         ['precision','difference','conflict','conflict','currency','difference'])
        self.assertEqual(obs[1]['delta'], '1')
        self.assertEqual(obs[-1]['delta'], '-35.25')
        self.assertEqual(as_of(data, '2000-12-31')['observations'][0]['status'], 'exact')

    def test_invalid_reports(self):
        for line in ['wrong,3,12,units,,12,', '2001-01-01,3,12,units,,1e9,',
                     '20010101,3,12,units,,1,', '2001-01-01,3,12,units,,1',
                     '2001-01-01,3,,cash,USD,1,"2', '2001-01-01,03,,cash,USD,5,',
                     '2001-01-01,3,12,units,,nan,', '2001-01-01,3,,cash,USD,5.012,2',
                     '2001-01-01,3,,cash,USD,0,-1']:
            self.refs.write_text(HEADER+line+'\n')
            with self.subTest(line=line), self.assertRaises(ValueError):
                load(self.source, self.refs)
        self.refs.write_text('wrong,columns\n')
        with self.assertRaises(ValueError):
            load(self.source, self.refs)

    def test_agreeing_references_can_disagree_with_the_register(self):
        # Half-even ties on a precision boundary depend on the last displayed digit.
        for rounded, expected in [('12.34', 'difference'), ('12.35', 'conflict')]:
            self.refs.write_text(HEADER +
                '2001-01-01,1,,cash,EUR,12.345,\n'
                f'2001-01-01,1,,cash,EUR,{rounded},2\n')
            obs = as_of(load(self.source, self.refs))['observations']
            self.assertEqual([o['status'] for o in obs if o['source']=='report'], [expected]*2)

    def test_prior_day_units_are_a_clue_only_on_the_movement_date(self):
        from tests.test_reconcile import HISTORY
        self.source.write_bytes(sample(HISTORY+EVIDENCE+"""
            UPDATE ZFISTATEMENT SET ZDATEASOF=86400;
            INSERT INTO ZFISTATEMENT VALUES(95,3,259200,0,0);
            INSERT INTO ZFIPOSITION VALUES(96,95,'F','TEST',0.17345678,0);
        """).getvalue())
        data = load(self.source)
        first = next(o for o in as_of(data,'2001-01-02')['observations']
                     if o['source_key']=='position:90')
        self.assertEqual(first['status'], 'difference')
        self.assertEqual(first['delta'], '0.05')
        self.assertIn('prior day', first['reason'])
        later = next(o for o in as_of(data,'2001-01-04')['observations']
                     if o['source_key']=='position:96')
        self.assertEqual(later['status'], 'difference')
        self.assertNotIn('prior day', later['reason'])

    def test_missing_and_uncertain_values_are_never_verified(self):
        self.source.write_bytes(sample(EVIDENCE+"""
            UPDATE ZACCOUNT SET ZONLINEBANKINGLEDGERBALANCEAMOUNT=NULL;
            UPDATE ZTRANSACTION SET ZUNITS=NULL WHERE Z_PK=104;
        """).getvalue())
        self.refs.write_text(HEADER + '1999-01-01,3,12,basis,USD,0,\n')
        data = load(self.source, self.refs)
        self.assertEqual(as_of(data,'1999-01-01')['observations'][0]['status'],'missing')
        obs = {o['source_key']:o['status'] for o in as_of(data)['observations']}
        self.assertEqual(obs['ledger:2'], 'missing')
        self.assertEqual(obs['position:90'], 'ambiguous')

    def test_orphan_statements_and_absent_position_table(self):
        self.source.write_bytes(sample(EVIDENCE + """
            DROP TABLE ZFIPOSITION;
            UPDATE ZFISTATEMENT SET ZACCOUNT=NULL;
        """).getvalue())
        from q2.native import import_file
        destination = self.root / 'new.q2'
        import_file(self.source, destination)
        obs = as_of(load(destination))['observations']
        self.assertEqual(obs[1]['status'], 'unmapped')
        self.assertIsNone(obs[1]['account_id'])

    def test_invalid_institution_date_stops_import(self):
        self.source.write_bytes(sample(EVIDENCE + "UPDATE ZFISTATEMENT SET ZDATEASOF=1e99").getvalue())
        with self.assertRaisesRegex(quicken.BackupError, 'Invalid date'):
            load(self.source)

    def test_differences_can_be_located_without_printing_private_records(self):
        self.refs.write_text(HEADER + '2000-12-31,1,,cash,EUR,-12345.67,2\n')
        args = ['reconcile', str(self.source), '--references', str(self.refs)]
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(server.main(args), 0)
            result = out.getvalue()
            self.assertIn('2000-12-31', result)
            self.assertIn('difference', result)
            self.assertNotIn('12345.67', result)
            self.assertNotIn('Compte', result)
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(server.main(args + ['--as-of', '1999-01-01']), 0)
            self.assertIn('No reference at this cutoff', out.getvalue())

    def test_cli_privacy_and_details(self):
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(server.main(['reconcile', str(self.source)]), 0)
            self.assertNotIn('Savings',out.getvalue())
            self.assertIn('institution',out.getvalue())
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(server.main(['reconcile', str(self.source), '--as-of', '2000-12-31', '--json']), 0)
            self.assertEqual(json.loads(out.getvalue())['date'], '2000-12-31')
        with redirect_stderr(StringIO()):
            self.assertEqual(server.main(['reconcile', str(self.source), '--as-of', 'invalid']),1)
