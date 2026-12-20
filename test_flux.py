import shutil
import os
import sqlite3
import subprocess
import sys
import uuid
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from coursail import Runtime


def crash_case(root, crash):
    with Runtime('recovery', root=root, concurrency=1) as r:
        data = r.dataset('items')

        @r.worker
        def detail(i):
            with (Path(root)/'calls').open('a') as f:
                f.write(str(i))
            data.put({'id': i})
            r.checkpoint('page', i)
            if i == 2:
                r.submit(detail, 3)
                if crash:
                    os._exit(23)

        def listing(_):
            for i in [1, 2, 1]:
                r.submit(detail, i)

        r.start(listing)
    return r


class Tests(unittest.TestCase):
    def setUp(self):
        # Use ordinary inherited workspace permissions, not tempfile's private Windows 0700 mode.
        self.root = Path.cwd()/'.flux'/'tests'/uuid.uuid4().hex
        self.root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root)

    def test_hard_exit(self):
        p = subprocess.run([sys.executable, __file__, 'crash', str(self.root)])
        self.assertEqual(p.returncode, 23)
        db = sqlite3.connect(self.root/'recovery/state.sqlite')
        self.assertEqual(db.execute('select count(*) from records').fetchone()[0], 1)
        self.assertEqual(db.execute('select value from checkpoints').fetchone()[0], '1')
        db.close()
        r = crash_case(self.root, False)
        self.assertTrue(r.report['resumed'])
        self.assertEqual((self.root/'calls').read_text(), '1223')
        self.assertEqual(r.report['data']['inserted'], 2)
        self.assertEqual(r.report['exported']['items'], 3)
        with Runtime('recovery', root=self.root) as next_run:
            self.assertEqual(next_run.cursor('page'), 3)

    def test_failure_then_resume(self):
        for broken in (True, False):
            with Runtime('resume', root=self.root, retries=0) as r:
                ds = r.dataset('rows')

                def page(i):
                    ds.put({'id':i})
                    r.checkpoint('last', i)
                    if broken:
                        raise ValueError('bad page')
                r.start(page, 42)
                self.assertEqual(r.cursor('last'), None if broken else 42)
            self.assertEqual(r.report['status'], 'failed' if broken else 'succeeded')
            self.assertEqual(r.report['resumed'], not broken)

    def test_incremental(self):
        for price, expected in [(2,'inserted'), (2,'unchanged'), (3,'updated')]:
            with Runtime('prices', root=self.root) as r:
                d = r.dataset('products')
                self.assertEqual(d.exists(7), expected != 'inserted')
                r.start(d.put, {'id':7, 'price':price})
            self.assertEqual(r.report['data'][expected], 1)
            self.assertEqual(r.report['exported']['products'], int(expected!='unchanged'))

    def test_retry_and_failure(self):
        with Runtime('errors', root=self.root) as r:
            d = r.dataset('records', required=['name'])
            attempts = []

            @r.worker
            def work(i):
                if i == 1 and not attempts:
                    attempts.append(i)
                    raise RuntimeError('transient error')
                if i == 3:
                    r.skip('not needed')
                d.put({'id':i,'name':'test'})
                if i == 2:
                    d.put({'id':4})

            def seed(_):
                for i in range(1,4):
                    r.submit(work, i)
            r.start(seed)
        self.assertEqual(r.report['status'], 'partial')
        self.assertEqual(r.report['work']['retried'], 1)
        self.assertEqual(r.report['work']['skipped'], 1)
        self.assertEqual(r.report['exported']['records'], 1)
        with self.assertRaises(ValueError):
            with Runtime('errors', root=self.root, version='2') as r:
                r.start(seed)

    def test_http_and_cache(self):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                calls.append(self.path)
                self.send_response(503 if len(calls) == 1 else 200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

        with ThreadingHTTPServer(('127.0.0.1',0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with Runtime('http', root=self.root) as r:
                    url = f'http://127.0.0.1:{server.server_port}/items'
                    for _ in range(2):
                        self.assertTrue(r.http.get(url, cache=True).json()['ok'])
            finally:
                server.shutdown()
        self.assertEqual(len(calls), 2)
        self.assertEqual(r.report['http']['cache_hits'], 1)

    def test_bridge(self):
        with Runtime('node', root=self.root) as r:
            fn = r.bridge.load(Path(__file__).with_name('parser.cjs'))
            self.assertEqual(fn.normalize(1, ' 茶 '), {'id':1,'name':'茶'})

    def test_lease(self):
        with Runtime('locked', root=self.root):
            with self.assertRaises(sqlite3.OperationalError):
                with Runtime('locked', root=self.root):
                    self.fail()


if __name__ == '__main__':
    if sys.argv[1:2] == ['crash']:
        crash_case(sys.argv[2], True)
    else:
        unittest.main()
