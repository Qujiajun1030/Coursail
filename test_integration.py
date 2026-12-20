import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from coursail import Runtime
from coursail.capabilities import RequestError
from coursail.inspection import SnapshotMiss


class HttpTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='.')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.calls = calls = []

        class Server(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append((self.command, self.path))
                content = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                self.send_response({'/redirect':302, '/fail':503}.get(self.path, 200))
                if self.path == '/redirect':
                    self.send_header('Location','/ok')
                if self.path == '/init':
                    self.send_header('Set-Cookie','theme=blue; Path=/')
                self.send_header('Content-Type','application/json')
                self.end_headers()
                self.wfile.write(json.dumps(dict(body=content.decode(), cookie=self.headers.get('Cookie'),
                                                custom=self.headers.get('X-Value'))).encode())

            do_POST = do_PUT = do_PATCH = do_DELETE = do_GET

        self.server = ThreadingHTTPServer(('127.0.0.1',0), Server)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_methods_and_sessions(self):
        with Runtime('methods', root=self.root) as r:
            client = r.http.configure(base_url=self.url, rate_limit=500)
            self.assertEqual(client.post('/p',json={'x':1},headers={'X-Value':'a'}).json()['custom'],'a')
            self.assertEqual(client.put('/p',data={'a':2}).json()['body'],'a=2')
            self.assertEqual(client.patch('/p',data=b'raw').json()['body'],'raw')
            self.assertTrue(client.delete('/p').ok)
            self.assertEqual(client.get('/redirect',redirects=1).url,self.url+'/ok')
            with self.assertRaises(ValueError):
                client.get('/ok',max_bytes=2)
            session = client.session()
            session.get('/init')
            self.assertEqual(session.get('/ok').json()['cookie'],'theme=blue')
            self.assertIsNone(client.get('/ok').json()['cookie'])
            with self.assertRaises(RequestError):
                client.client(allowed_hosts=['example.org']).get('/ok')

    def test_no_nested_retries(self):
        with Runtime('retries',root=self.root,retries=4) as r:
            r.http.configure(retries=1)
            def fail(_):
                r.http.get(self.url+'/fail')
            r.start(fail)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(r.report['work']['retried'],0)

    def test_offline_trial(self):
        fixtures = self.root/'fixtures'
        with Runtime('sample',root=self.root,record=fixtures) as run:
            run.dataset('items').put({'id':1})
            run.http.get(self.url+'/ok')
        self.server.shutdown()
        with Runtime('sample',root=self.root,replay=fixtures) as run:
            self.assertEqual(run.dataset('items').count(),0)
            self.assertTrue(run.http.get(self.url+'/ok').ok)
            with self.assertRaises(SnapshotMiss):
                run.http.get(self.url+'/not-recorded')
        self.assertEqual(len(self.calls),1)
        self.assertTrue(run.report['trial'])

    def test_trial_budget_and_parallel(self):
        with Runtime('limits',root=self.root,test=True,max_requests=1) as r:
            self.assertEqual(list(r.parallel.map(str,[4,3,2])),['4','3','2'])
            r.http.get(self.url)
            with self.assertRaises(RequestError):
                r.http.get(self.url)
            self.assertIn('http', [entry['name'] for entry in r.registry.discover()])
            self.assertEqual(r.stats()['http']['requests'],1)

    def test_full_export(self):
        with Runtime('export',root=self.root) as r:
            ds = r.dataset('items')
            ds.extend([{'id':3}, {'id':2}])
            self.assertEqual(ds.missing([2,4,5]),[4,5])
            self.assertEqual(ds.export(self.root/'all.csv'),2)
            self.assertEqual(ds.get(3),{'id':3})

    def test_atomic_download(self):
        with Runtime('files',root=self.root) as r:
            dest = r.http.download(self.url, self.root/'file.json')
            before = dest.read_bytes()
            self.assertTrue(json.loads(before))
            with self.assertRaisesRegex(ValueError, 'checksum'):
                r.http.download(self.url, dest, sha256='wrong')
            self.assertEqual(dest.read_bytes(), before)
