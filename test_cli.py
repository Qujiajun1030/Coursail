import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from coursail.__main__ import main


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir='.')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def call(self, *args, code=0):
        buf = io.StringIO()
        with redirect_stdout(buf):
            result = main([str(a) for a in args] + (['--json'] if args else []))
        self.assertEqual(result, code, buf.getvalue())
        return json.loads(buf.getvalue())

    def test_contract_and_doctor(self):
        self.assertEqual(self.call(), self.call('describe'))
        with patch('coursail.__main__.shutil.which', return_value=None), \
             patch('coursail.__main__.import_module', return_value=None):
            self.assertEqual(self.call('doctor')['status'], 'ready')
        with patch('coursail.__main__.import_module', side_effect=ImportError):
            self.assertEqual(self.call('doctor', code=1)['status'], 'incomplete')

    @unittest.skipUnless(find_spec('parsel'), 'Install parsel')
    def test_demo_and_report(self):
        with patch('socket.create_connection', side_effect=AssertionError), \
             patch('coursail.capabilities.Transport', side_effect=AssertionError), \
             patch('subprocess.Popen', side_effect=AssertionError):
            demo = self.call('demo', '--lang', 'zh', '-o', self.root / 'demo')
        self.assertEqual([r['data']['inserted'] for r in demo['runs']], [2, 1, 1])
        self.assertEqual([r['business']['details'] for r in demo['runs']], [3, 1, 4])
        with open(demo['csv'], encoding='utf-8-sig', newline='') as f:
            self.assertEqual({row['id']:row['price'] for row in csv.DictReader(f)},
                             {'atlas':'16', 'tide':'12', 'stars':'24', 'log':'8'})
        self.assertIn('采集报告', Path(demo['report']).read_text(encoding='utf-8'))
        runs = [self.root / 'demo/.flux/books/runs' / r['id'] for r in demo['runs']]
        result = self.call('report', runs[0], runs[1]/'report.json', '-o', self.root / 'two.html')
        self.assertIn('Resumed from run 01', Path(result['report']).read_text(encoding='utf-8'))
        self.call('report', runs[0], '-o', result['report'], code=1)
        self.call('demo', '-o', self.root / 'demo', code=1)

    def test_init_preserves_files(self):
        path = self.root / 'My Books'
        self.call('init', path)
        script = path / 'collect.py'
        compile(script.read_text(encoding='utf-8'), str(script), 'exec')
        script.write_text('custom', encoding='utf-8')
        self.call('init', path, code=1)
        self.assertEqual(script.read_text(encoding='utf-8'), 'custom')

    def test_invalid_report(self):
        malformed = self.root / 'broken.json'
        malformed.write_text('{}', encoding='utf-8')
        self.assertEqual(self.call('report', malformed, code=1)['error'], 'ValueError')
        self.call('report', self.root / 'missing', code=1)

    def test_automatic_report(self):
        from coursail import Runtime
        with Runtime('test', root=self.root, html='zh') as run:
            run.dataset('books').put({'id': 1, 'title': 'NOT-IN-SUMMARY'})
        page = (run.output / 'report.html').read_text(encoding='utf-8')
        self.assertIn('采集报告', page)
        self.assertNotIn('NOT-IN-SUMMARY', page)
        with Runtime('nohtml', root=self.root, html=None) as run:
            pass
        self.assertFalse((run.output / 'report.html').exists())
        self.assertTrue((run.output / 'report.json').is_file())
