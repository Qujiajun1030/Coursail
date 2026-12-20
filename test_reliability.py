import json
import tempfile
import unittest
from pathlib import Path

from coursail import Runtime


class Reliability(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='.')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_cursor_advances_before_detail_failure(self):
        calls = []
        for attempt in range(2):
            with Runtime('cursor', root=self.root, retries=0) as run:
                rows = run.dataset('items')

                @run.worker
                def detail(i):
                    calls.append(('detail', i))
                    if attempt == 0:
                        raise RuntimeError('temporary failure')
                    rows.put({'id': i})

                def page(i):
                    calls.append(('page', i))
                    run.submit(detail, i)
                    run.checkpoint('page', i + 1)

                run.start(page, run.cursor('page', 0))
            self.assertEqual(run.report['status'], 'partial' if not attempt else 'succeeded')
        self.assertEqual(calls, [('page', 0), ('detail', 0), ('detail', 0)])

    def test_resume_includes_direct_writes(self):
        for attempt in range(2):
            with Runtime('mix', root=self.root, retries=0) as run:
                rows = run.dataset('items')
                rows.put({'id': attempt})

                def handler(_):
                    if not attempt:
                        raise RuntimeError('interruption')
                    rows.put({'id': 2})

                run.start(handler)
        self.assertEqual(run.report['data']['inserted'], 2)
        self.assertEqual([json.loads(s)['id'] for s in (run.output/'items.jsonl').read_text().splitlines()], [0, 1, 2])

    def test_invalid_isolation(self):
        with Runtime('quality', root=self.root) as run:
            rows = run.dataset('items', required=['name'], schema={'price': float}, on_invalid='isolate')
            run.start(rows.extend, [{'id': 1, 'name': 'tea', 'price': 1.2}, {'id': 2},
                                    {'id': 3, 'name': 'coffee', 'price': 'free'}])
            self.assertEqual(rows.count(), 1)
        self.assertEqual(run.report['data']['invalid'], 2)
        self.assertEqual(run.report['status'], 'partial')
        self.assertEqual(len((run.output/'invalid.jsonl').read_text().splitlines()), 2)

    def test_failed_record_diagnostics(self):
        with Runtime('bad', root=self.root, retries=4) as run:
            rows = run.dataset('items', required=['title'])
            def save(value):
                rows.put(value)
            run.start(save, {'id': 5})
            failure, = run.failures()
        self.assertEqual(run.report['work']['retried'], 0)
        self.assertEqual(failure['field'], 'title')
        self.assertEqual(failure['location']['file'], 'test_reliability.py')
        self.assertEqual(failure['dataset'], 'items')
        self.assertFalse(failure['retryable'])

    def test_explicit_minimum(self):
        with Runtime('empty', root=self.root) as run:
            run.dataset('items', min_records=1)
            run.start(lambda _: run.skip('not found'))
        self.assertEqual(run.report['status'], 'failed')
        self.assertEqual(run.report['quality']['items']['actual'], 0)
