import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from coursail import Runtime
from coursail.runtime import BudgetExceeded


class Lifecycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='.')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def runtime(self, **options):
        return Runtime('example', root=self.root, **options)

    def test_unrelated_cursor_read_does_not_alias_input(self):
        for index, value in enumerate((None, 0, False, '', 'x')):
            with self.subTest(value=value):
                with Runtime(f'case{index}', root=self.root) as run:
                    run.cursor('seen', value)
                    run.cursor('another', value)
                    run.start(lambda _: None, value)
                    signature, = run.db.execute('SELECT signature FROM batches').fetchone()
                    self.assertEqual(json.loads(signature)[2], ['input', value])

    def test_direct_scalar_cursor_identity_and_schema(self):
        with self.runtime() as run:
            page = run.cursor('page', 0)
            run.cursor('offset', 0)
            run.dataset('rows', schema={'id': int, 'title': str}).put({'id':page, 'title':run.cursor('label', 'x')})
            run.start(lambda _: None, page)
            signature, = run.db.execute('SELECT signature FROM batches').fetchone()
            self.assertEqual(json.loads(signature)[2], ['cursor', 'page'])

    def test_legacy_schema_and_input_migration(self):
        folder = self.root/'example'
        folder.mkdir()
        # 0.1 did not store cursor names. Changed input cannot prove query identity.
        db = sqlite3.connect(folder/'state.sqlite')
        try:
            db.executescript('''
                CREATE TABLE batches(id TEXT PRIMARY KEY, signature TEXT, active INTEGER);
                CREATE TABLE work(id INTEGER PRIMARY KEY, batch TEXT, handler TEXT, k TEXT,
                  payload TEXT, priority INTEGER, status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0,
                  UNIQUE(batch,handler,k));
                INSERT INTO batches VALUES('a','["1","save",0,["save"],{"rows":["id"]}]',1);
                INSERT INTO work VALUES(1,'a','save','0','0',0,'running',0);
            ''')
        finally:
            db.close()

        def save(i):
            rows.put({'id': i})

        with self.assertRaisesRegex(ValueError, 'Incompatible pending work'):
            with self.runtime() as run:
                rows = run.dataset('rows')
                run.start(save, run.cursor('different', 1))
        with self.runtime() as run:
            rows = run.dataset('rows')
            run.start(save, 0, resume_key='stable-query')
            self.assertEqual(rows.get(0), {'id': 0})
            signature, = run.db.execute('SELECT signature FROM batches').fetchone()
            self.assertEqual(json.loads(signature)[2], ['key', 'stable-query'])
        self.assertTrue(run.report['resumed'])

    def test_cancel_releases_claim_and_rolls_back_buffer(self):
        for index in range(2):
            with self.runtime(concurrency=1) as run:
                rows = run.dataset('rows')

                def save(i):
                    rows.put({'id': i})
                    if not index:
                        run.cancel()

                run.start(save, 42)
                self.assertEqual(rows.count(), index)
                if not index:
                    pending, = run.pending()
                    self.assertEqual((pending['status'], pending['attempts']), ('pending', 0))
                    self.assertFalse(run.failures())
            self.assertEqual(run.report['work']['running'], 0)
            self.assertEqual(run.report['work']['failed'], 0)
            self.assertEqual(run.report['status'], 'succeeded' if index else 'cancelled')
            self.assertEqual(run.report['cancel_reason'], None if index else 'requested')

    def test_record_limit_is_atomic(self):
        with self.assertRaises(BudgetExceeded):
            with self.runtime(test=True, max_records=1) as run:
                rows = run.dataset('rows')
                run.start(rows.extend, [{'id': 1}, {'id': 2}])
        self.assertEqual(run.report['name'], 'example')
        self.assertEqual(run.report['queue'], {'pending': 1})
        self.assertEqual(run.report['cancel_reason'], 'max_records')
        self.assertEqual(run.report['exported']['rows'], 0)

    def test_unchanged_and_minimum_reports(self):
        for minimum in (0, 0, 1):
            with self.runtime() as run:
                run.dataset('rows', min_records=minimum).put({'id': 1})
            if run.report['data']['unchanged']:
                warning, = run.report['warnings']
                self.assertEqual(warning['code'], 'MIN_RECORDS' if minimum else 'NO_CHANGES')
                self.assertEqual(run.report['status'], 'failed' if minimum else 'succeeded')

    def test_isolate_non_json_values(self):
        with self.runtime() as run:
            rows = run.dataset('rows', required='title', on_invalid='isolate')
            rows.extend([{'id': 1, 'title': 'a'}, {'id': 2, 'title': float('nan')}])
        self.assertEqual(run.report['data']['inserted'], 1)
        item = json.loads((run.output/'invalid.jsonl').read_text())
        self.assertIsNone(item['record'])
        self.assertTrue(item['error']['record_unavailable'])

    def test_all_invalid_is_not_a_partial_success(self):
        with self.runtime() as run:
            rows = run.dataset('rows', on_invalid='skip')
            run.start(rows.put, {})
        self.assertEqual(run.report['status'], 'failed')
        self.assertEqual(run.report['warnings'][-1]['code'], 'INVALID_RECORDS')

    def test_deterministic_error_and_secret_redaction(self):
        with self.runtime(retries=5) as run:
            def bad(_):
                raise IndexError("{'token': 'notpublic'}\nBearer notpublic\nHTTPS://notpublic")
            run.start(bad)
            failure, = run.failures()
        self.assertEqual(run.report['work']['retried'], 0)
        self.assertNotIn('notpublic', failure['message'])
        self.assertEqual(failure['location']['function'], 'bad')

    def test_misuse_messages(self):
        with self.assertRaisesRegex(ValueError, 'max_seconds'):
            self.runtime(max_seconds=float('nan'))
        with self.assertRaisesRegex(RuntimeError, 'inside with'):
            self.runtime().start(lambda _: None)
        with self.runtime() as run:
            rows = run.dataset('rows')
            with self.assertRaisesRegex(TypeError, 'put'):
                rows.extend({'id': 2})
            with self.assertRaisesRegex(TypeError, 'named function'):
                run.start(None)
            with self.assertRaisesRegex(TypeError, 'synchronous'):
                @run.worker
                async def mistake(_):
                    pass
        with self.assertRaisesRegex(RuntimeError, 'inside with'):
            rows.get(1)
        with self.assertRaisesRegex(RuntimeError, 'new Runtime'):
            with run:
                pass
