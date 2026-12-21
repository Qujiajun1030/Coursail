import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path

from coursail import Http, Parallel, Runtime, Toolkit, export_records, parse
from coursail.catalog import lookup


class Tools(unittest.TestCase):
    def test_no_state(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            with Toolkit(concurrency=2, max_requests=0) as kit:
                self.assertIs(kit.parse, parse)
                self.assertIs(kit.export_records, export_records)
                self.assertEqual(list(kit.parallel.map(lambda s: parse.html(s).text(), ['<b>A</b>'])), ['A'])
                self.assertEqual(kit.bridge.stats['starts'], 0)
                self.assertIsNone(kit.http.transport)
                self.assertNotIn('runtime', [x['name'] for x in kit.discover()])
                child = kit.http.session()
            self.assertEqual(list(Path('.').iterdir()), [])
            with self.assertRaises(RuntimeError):
                child.get('https://example.org')
            with self.assertRaises(RuntimeError):
                with kit:
                    pass

    def test_ordered_bounded(self):
        source = iter(range(100))
        results = Parallel(2).map(str, source)
        self.assertEqual(next(results), '0')
        self.assertEqual(next(source), 2)
        results.close()
        with self.assertRaises(ValueError):
            Parallel(True)
        with self.assertRaises(ValueError):
            Toolkit(max_requests=-1)

    def test_independent_http(self):
        with Http(max_requests=0) as http:
            self.assertIsNone(http.transport)
        with self.assertRaises(RuntimeError):
            http.client()

    def test_export_and_registry(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'items.json'
            with Toolkit() as kit:
                kit.registry.register('custom', str.upper, methods={})
                self.assertEqual(kit.registry.get('custom')('sea'), 'SEA')
                self.assertEqual(kit.export_records(({'id': i} for i in range(2)), path), 2)
            self.assertEqual(json.loads(path.read_bytes()), [{'id': 0}, {'id': 1}])
            with Runtime('shared', root=d) as run:
                self.assertIsInstance(run.parallel, Parallel)
                self.assertIs(run.export_records, export_records)

    def test_cli(self):
        def call(*args):
            return subprocess.run([sys.executable, '-m', 'coursail', 'describe', *args], capture_output=True)
        index = json.loads(call('--list').stdout)['capabilities']
        self.assertIn('toolkit', index)
        for name in index:
            entry = lookup(name)
            compile(entry['example'], name, 'exec')
            self.assertTrue(entry['signatures'])
        self.assertEqual(json.loads(call('parse').stdout), lookup('parse'))
        self.assertIn('Selection.links', lookup('parse')['signatures'])
        self.assertIn('max_bytes', lookup('http')['signatures']['request_options'])
        self.assertEqual(json.loads(call('unknown').stdout)['status'], 'error')

    def test_parse_import_without_native(self):
        code = 'import sys; from coursail import parse, export_records; assert "coursail._native" not in sys.modules'
        subprocess.run([sys.executable, '-c', code], check=True)
