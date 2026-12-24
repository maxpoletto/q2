from contextlib import redirect_stderr, redirect_stdout
import gzip
from http.client import HTTPConnection
from io import StringIO
import json
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from q2 import server
from tests.fixtures import read, sample


class LocalServerTests(unittest.TestCase):
    def setUp(self):
        self.start(server.RegisterServer({"test": "private memo"}))

    def start(self, httpd):
        self.httpd = httpd
        self.addCleanup(self.httpd.server_close)
        worker = Thread(target=self.httpd.serve_forever, args=(0.01,))
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.httpd.shutdown)
        self.origin, token = self.httpd.url.split('/#')
        self.auth = {'Authorization': 'Bearer ' + token}

    def request(self, path='/snapshot', method='GET', body=None, **headers):
        client = HTTPConnection(*self.httpd.server_address, timeout=3)
        try:
            client.request(method, path, body=body, headers=headers)
            response = client.getresponse()
            body = response.read()
            self.assertIn('no-store', response.getheader('Cache-Control'))
            self.assertIsNone(response.getheader('Access-Control-Allow-Origin'))
            return response, body
        finally:
            client.close()

    def test_private_endpoint(self):
        self.assertTrue(self.origin.startswith('http://127.0.0.1:'))
        response, body = self.request(Origin=self.origin, **self.auth)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader('Content-Encoding'), 'gzip')
        self.assertEqual(json.loads(gzip.decompress(body)), {"test": "private memo"})
        for headers in [{}, {'Authorization': 'Bearer wrong'}, {**self.auth, 'Host': 'other'},
                        {**self.auth, 'Origin': 'null'}, {**self.auth, 'Origin': 'https://other'}]:
            with self.subTest(headers=list(headers)), redirect_stderr(StringIO()) as errors:
                response, body = self.request(**headers)
                self.assertEqual(response.status, 403)
                self.assertNotIn(b'private', body)
                self.assertEqual(errors.getvalue(), '')

    def test_asset_access(self):
        response, page = self.request('/')
        self.assertEqual(response.status, 200)
        self.assertIn("default-src 'none'", response.getheader('Content-Security-Policy'))
        self.assertNotIn(b'private memo', page)
        self.assertNotIn(self.httpd.url.split('#')[1].encode(), page)
        for path in ['/../quicken.sql', '/data/', '/.git', '/snapshot?auth=x', '/%2e%2e']:
            self.assertEqual(self.request(path, **self.auth)[0].status, 404)
        for method in ['PUT', 'HEAD', 'OPTIONS', 'POST', 'DELETE']:
            self.assertEqual(self.request(method=method, **self.auth)[0].status, 405)

    def test_only_authorized_local_market_queries(self):
        self.start(server.RegisterServer(read()))
        def query(data, **extra):
            return self.request('/market','POST',json.dumps(data),Origin=self.origin,
                                **{'Content-Type':'application/json'},**extra)
        price = dict(action='prices',security='11')
        self.assertEqual(query(price)[0].status,403)
        self.assertEqual(query(dict(price,end='0'),**self.auth)[0].status,400)
        self.assertEqual(query(dict(price,action='account'),**self.auth)[0].status,400)
        self.httpd.save(dict(action='rates',revision=0,quotes=[('2001-01-02','USD',11,1)]))
        self.assertEqual(self.httpd.market.rates[0][3],'1.1')
        self.assertEqual(query(dict(price,url='foreign'),**self.auth)[0].status,400)
        self.assertEqual(query(dict(action='updates'),**self.auth)[0].status,403)
        self.assertEqual(json.loads(query(price,**self.auth)[1])['points'][0][1],'283.5')
        daily = dict(action='history',account='2',target='EUR',end='2001-01-01')
        self.assertEqual(query(daily)[0].status,403)
        self.assertEqual(query(dict(daily,account='missing'),**self.auth)[0].status,400)
        self.assertEqual(json.loads(query(daily,**self.auth)[1])['points'][0]['value'],['15','1'])
        register = dict(action='register',day='2001-01-02')
        self.assertEqual(query(register)[0].status,403)
        self.assertEqual(query(dict(register,account='1'),**self.auth)[0].status,400)
        result = json.loads(query(register,**self.auth)[1])
        self.assertEqual(result['running']['102']['value'],result['accounts']['2']['value'])

    def test_cancelled_market_response_does_not_attempt_a_second_response(self):
        from http.client import RemoteDisconnected
        self.start(server.RegisterServer(read()))
        with patch.object(server.Handler,'json_response',side_effect=BrokenPipeError), \
             self.assertRaises(RemoteDisconnected):
            self.request('/market','POST',json.dumps(dict(action='history',account='2',end='2001-01-01')),
                         Origin=self.origin,**self.auth,**{'Content-Type':'application/json'})

    def test_market_status_control(self):
        self.assertEqual(self.request('/market','POST','{}',Origin=self.origin,**self.auth,
                                      **{'Content-Type':'application/json'})[0].status,403)
        from q2 import native
        with TemporaryDirectory() as folder:
            path = Path(folder)/'register.q2'
            native.create(path)
            self.start(server.RegisterServer(server.load(path),path))
            def market(**fields):
                return self.request('/market','POST',json.dumps(dict(action='updates',**fields)),
                                    Origin=self.origin,**self.auth,**{'Content-Type':'application/json'})
            self.assertEqual(market(url='other')[0].status,400)
            self.assertEqual(market(command='invalid')[0].status,400)
            self.assertEqual(market(command='pause')[0].status,200)
            self.assertFalse(json.loads(market()[1])['enabled'])
            self.httpd.save(dict(action='watch',revision=0,name='Fund',ticker='TEST',currency='USD'))
        self.assertEqual(market()[0].status,503)

    def test_protected_edits(self):
        headers = {**self.auth,'Origin':self.origin,'Content-Type':'application/json'}
        def post(body='{}',**kwargs):
            return self.request('/settings','POST',body,**kwargs)[0].status
        for omit in ['Origin','Authorization']:
            self.assertEqual(post(**{k:v for k,v in headers.items() if k!=omit}),403)
        for key in ['Authorization','Host','Origin']:
            self.assertEqual(post(**{**headers,key:'other'}),403)
        self.assertEqual(post(**{**headers,'Content-Type':'text/plain'}),415)
        self.assertEqual(post(' ' * 5000,**headers),413)
        for body in ['[', '[]', '{}', '{"action":"unknown","revision":0}']:
            self.assertEqual(post(body,**headers),400)
        self.assertEqual(post('{"action":"account","revision":0}',**headers),403)
        self.assertEqual(post(**{**headers, 'Transfer-Encoding':'chunked'}),400)

    def test_rates_in_memory_only_and_refresh_failure(self):
        body = '{"action":"rates","revision":0}'
        def post(payload):
            return self.request('/settings','POST',payload,Origin=self.origin,
                                **self.auth,**{'Content-Type':'application/json'})
        with patch('q2.rates.fetch',return_value=[('2025-02-21','USD',104,2)]) as refresh:
            self.assertEqual(post('{"action":"rates","revision":0,"url":"custom"}')[0].status,400)
            refresh.assert_not_called()
            self.assertEqual(post(body)[0].status,200)
        with patch('q2.rates.fetch',side_effect=OSError):
            self.assertEqual(post(body)[0].status,502)
        data = json.loads(gzip.decompress(self.request(**self.auth)[1]))
        self.assertEqual(data['settings']['rates'],[['2025-02-21','EUR','USD','1.04','ECB']])

    def test_empty_launch_rejects_refresh_without_network_request(self):
        self.start(server.RegisterServer(None))
        with patch('q2.rates.fetch') as fetch:
            response,_ = self.request('/settings','POST','{"action":"rates","revision":0}',
                                      Origin=self.origin,**self.auth,**{'Content-Type':'application/json'})
            self.assertEqual(response.status,403)
            fetch.assert_not_called()

    def test_historical_rate_lookup_preserves_current_rates_and_validates_day(self):
        def post(day):
            body = json.dumps(dict(action='rates',revision=0,day=day))
            return self.request('/settings','POST',body,Origin=self.origin,
                                **self.auth,**{'Content-Type':'application/json'})
        with patch('q2.rates.fetch_on') as fetch:
            for bad in (None,'',False,'20260102','2026-02-29','2999-12-01','file:///p'):
                self.assertEqual(post(bad)[0].status,400)
            fetch.assert_not_called()
            fetch.side_effect = [[('2025-01-03','USD',105,2)],[],[('2003-02-03','USD',108,2)]]
            self.assertEqual(post('2025-01-03')[0].status,200)
            self.assertEqual(post('2003-02-02')[0].status,404)
            response,body = post('2003-02-03')
            self.assertEqual(response.status,200)
            self.assertEqual([r[0] for r in json.loads(body)['rates']],['2003-02-03','2025-01-03'])

    def test_review_endpoints_require_authorization_and_update_the_snapshot(self):
        from q2 import native
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'register.q2'
            src = path.with_suffix('.quickenbackup')
            src.write_bytes(sample().getvalue())
            native.import_file(src,path)
            self.start(server.RegisterServer(server.load(path),path))

            def post(action, revision, **auth):
                body = json.dumps(dict(action=action,revision=revision,entry='6'))
                return self.request('/settings','POST',body,Origin=self.origin,
                                    **auth,**{'Content-Type':'application/json'})[0].status

            self.assertEqual(post('review',0),403)
            self.assertEqual(post('review',0,**self.auth),200)
            self.assertEqual(post('reopen',0,**self.auth),409)
            data = json.loads(gzip.decompress(self.request(**self.auth)[1]))
            self.assertEqual(data['settings']['reviewed'],['6'])
            self.assertEqual(data['checks']['unresolved'],[['6','4']])
            self.assertEqual(post('reopen',1,**self.auth),200)
            self.assertEqual(server.load(path)['settings']['reviewed'],[])

    def test_edit_conflict_refreshes_snapshot_and_replaced_file_is_rejected(self):
        from q2 import native, edits
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'register.q2'
            src = path.with_suffix('.quickenbackup')
            src.write_bytes(sample().getvalue())
            native.import_file(src,path)
            self.start(server.RegisterServer(server.load(path),path))
            def save(revision):
                fields = dict(account='1',name='New',group='Work')
                body = json.dumps(dict(action='account',revision=revision,**fields))
                return self.request('/settings','POST',body,Origin=self.origin,
                                    **self.auth,**{'Content-Type':'application/json'})
            response,body = save(0)
            self.assertEqual(response.status,200)
            state = json.loads(body)
            self.assertEqual(state['accounts']['1']['name'],'New')
            self.assertEqual(save(-1)[0].status,400)
            saved = edits.save(path,state['uuid'],1,'account',dict(account='1',name='Other',group=None))
            self.assertEqual(save(1)[0].status,409)
            data = json.loads(gzip.decompress(self.request(**self.auth)[1]))
            self.assertEqual(data['settings'],saved)
            path.rename(path.with_suffix('.old'))
            native.create(path)
            self.assertEqual(save(2)[0].status,503)

    def test_statement_session_is_private_revision_bound_and_atomic(self):
        from base64 import b64encode
        from q2 import native
        from tests.test_statements import CARD

        def post(action,auth=True,**args):
            payload = json.dumps(dict(action=action,**args))
            return self.request('/statement','POST',payload,Origin=self.origin,
                                **(self.auth if auth else {}),**{'Content-Type':'application/json'})

        self.assertEqual(post('open')[0].status,403)
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'register.q2'
            src = path.with_suffix('.quickenbackup')
            src.write_bytes(sample().getvalue())
            native.import_file(src,path)
            self.start(server.RegisterServer(server.load(path),path))
            start = self.request(**self.auth)[1]
            opening = dict(content=b64encode(CARD).decode(),revision=0)
            self.assertEqual(post('open',False,**opening)[0].status,403)
            self.assertEqual(post('open',content='!')[0].status,400)
            self.assertEqual(post('open',revision=0,content=42)[0].status,400)
            self.assertEqual(post('open',revision=0,content='!!!')[0].status,400)
            self.assertIn(b'CSV',post('open',revision=0,content='QkFE')[1])
            self.assertEqual(post('other',session=[])[0].status,400)
            for _ in range(5):
                res,body = post('open',**opening)
                self.assertEqual(res.status,200)
            token = json.loads(body)['session']
            self.assertEqual(post('cancel',session=token)[0].status,200)
            fields = dict(session=token,index=0,account='1',revision=0)
            self.assertEqual(post('preview',**fields)[0].status,400)
            fields['session'] = json.loads(post('open',**opening)[1])['session']
            self.assertEqual(post('other',**fields)[0].status,400)
            self.assertEqual(post('preview',**fields,amount='0')[0].status,400)
            p = json.loads(post('preview',**fields)[1])
            self.assertEqual(post('confirm',**fields)[0].status,400)
            fields.update(key=p['key'],choices=['add','add'])
            self.assertEqual(post('confirm',**dict(fields,key='stale'))[0].status,409)
            with patch('q2.server.compressed',side_effect=ValueError):
                self.assertEqual(post('confirm',**fields)[0].status,400)
            self.assertEqual(self.request(**self.auth)[1],start)
            self.assertEqual(server.load(path)['settings']['revision'],0)
            self.assertEqual(json.loads(post('confirm',**fields)[1])['added'],2)
            after = json.loads(gzip.decompress(self.request(**self.auth)[1]))
            self.assertEqual(after,server.load(path))
            self.assertEqual(after['settings']['revision'],1)
            self.assertEqual(post('open',**opening)[0].status,409)
            self.assertEqual(post('confirm',**fields)[0].status,400)

    def test_asset_error_does_not_log_paths(self):
        with patch.object(server, 'WEB', Path('/nonexistent/q2/assets')), \
             redirect_stderr(StringIO()) as errors:
            with self.assertRaises(ConnectionError):
                self.request('/')
        self.assertIn('browser request', errors.getvalue())
        self.assertNotIn('assets', errors.getvalue())


class LaunchTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.source = self.home / 'test été.quickenbackup'
        self.source.write_bytes(sample().getvalue())
        home = patch('pathlib.Path.home', return_value=self.home)
        home.start()
        self.addCleanup(home.stop)

    def launch(self, *args, browser=True):
        with patch.object(server.RegisterServer, 'serve_forever', side_effect=KeyboardInterrupt), \
             patch('webbrowser.open', return_value=browser) as open_browser, \
             redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            status = server.main(list(map(str, args)))
        self.assertNotIn(str(self.source), err.getvalue())
        return status, open_browser, out.getvalue()

    def test_config_and_recovery(self):
        self.assertEqual(self.launch()[0], 0)
        config = self.home / '.config' / 'q2' / 'last-file'
        self.assertFalse(config.exists())
        status, launched, out = self.launch(self.source)
        self.assertEqual(status, 0)
        self.assertTrue(launched.called)
        self.assertNotIn('#', out)
        self.assertEqual(config.read_text('utf-8'), str(self.source.resolve()))
        with patch('q2.server.load', wraps=server.load) as load:
            self.assertEqual(self.launch()[0], 0)
            load.assert_called_once_with(self.source.resolve())
        bad = self.home / 'other'
        self.assertEqual(self.launch(bad)[0], 1)
        self.assertFalse(bad.exists())
        self.assertEqual(config.read_text('utf-8'), str(self.source.resolve()))
        self.source.unlink()
        self.assertEqual(self.launch()[0], 0)
        self.assertFalse(self.source.exists())

    def test_browser_fallback(self):
        status, launched, out = self.launch('--no-browser', self.source)
        self.assertEqual(status, 0)
        self.assertFalse(launched.called)
        self.assertIn('/#', out)
        status, launched, out = self.launch(browser=False)
        self.assertTrue(launched.called)
        self.assertEqual(status, 0)
        self.assertIn('/#', out)

    def test_import_and_restore_do_not_replace_last_file(self):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            target = self.home / 'migrated.q2'
            self.assertEqual(self.launch('--references', self.source)[0], 1)
            self.assertEqual(self.launch('import', self.source, target)[0], 0)
            self.assertEqual(self.launch(target)[0], 0)
            self.assertEqual(self.launch('import', self.home / 'missing', target)[0], 1)
            self.assertEqual(self.launch('restore', target, target)[0], 1)
            self.assertEqual(self.launch('reconcile', target)[0], 0)
        last = self.home / '.config' / 'q2' / 'last-file'
        self.assertEqual(last.read_text('utf-8'), str(target.resolve()))

    def test_module_entry_and_browser_error(self):
        with patch('sys.argv', ['q2']), patch('webbrowser.open', side_effect=OSError), \
             patch.object(server.RegisterServer, 'serve_forever', side_effect=KeyboardInterrupt), \
             redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()), \
             self.assertRaises(SystemExit) as exit_status:
            runpy.run_module('q2', run_name='__main__')
        self.assertEqual(exit_status.exception.code, 0)
        self.assertIn('/#', out.getvalue())
