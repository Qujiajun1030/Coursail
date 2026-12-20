import tempfile
import unittest
from pathlib import Path

from coursail.report import write_report


class ReportTests(unittest.TestCase):
    def render(self, runs, **options):
        with tempfile.TemporaryDirectory(dir='.') as root:
            path = Path(root) / 'nested' / 'log.html'
            self.assertEqual(write_report(path, runs, **options), path)
            return path.read_text(encoding='utf-8')

    def test_chronology_and_counts(self):
        first = dict(batch='batch-secret', status='partial', work={'failed': 1},
                     data={'inserted': 2}, duration_ms=655, exported={'books': 2},
                     quality={'books': dict(minimum=3, actual=2, passed=False)},
                     failures=[dict(error='InvalidRecord', handler='detail', field='title',
                                    location={'file': '/private/person/books.py', 'line': 13})])
        second = dict(batch=first['batch'], status='succeeded', resumed=True, duration_ms=345,
                      data={'inserted': 1}, exported={'books': 3})
        third = dict(batch='next', status='succeeded', data={'inserted': 1, 'updated': 1, 'unchanged': 2})
        page = self.render([first, second, third])
        for part in ('Runs: 3', 'Batches: 2', 'Batch 01 · Resumed from run 01', 'Batch 02',
                     'Inserted</small><b>4</b>', '1.00 s', 'Batch export <b>3</b>', 'Below minimum',
                     'InvalidRecord', 'detail', 'Field: title', 'books.py:13'):
            self.assertIn(part, page)
        self.assertNotIn('batch-secret', page)
        self.assertNotIn('private/person', page)
        self.assertLess(page.index('Partial'), page.index('Resumed from run 01'))

    def test_chinese_single_and_trial(self):
        page = self.render([dict(status='succeeded', trial=True, data={'updated': 54}, duration_ms=42,
                                 quality={'书籍': dict(actual=5, minimum=5, passed=True)})], language='zh')
        for part in ('lang="zh-CN"', '采集报告', '试运行', '书籍', '通过', '42 ms', '独立运行', '更新</small><b>54'):
            self.assertIn(part, page)
        self.assertNotIn('Run history', page)

    def test_privacy_and_static_markup(self):
        unsafe = '<img src=x onerror=alert(1)>'
        page = self.render([dict(id='private', batch='private', name='private', business={'private': 7},
                                 status=unsafe, quality={unsafe: {'minimum': unsafe}}, data={'updated': unsafe},
                                 records=[{'token': 'private'}], error={'message': 'private', 'error': unsafe},
                                 failures=[dict(location={'file': r'C:\private\app.py', 'line': 4},
                                                error='ValueError', message='private', field=unsafe, handler=unsafe)])])
        for part in ('<img', '<script', 'private', 'onerror=', 'https:', 'http:', 'href=', 'src='):
            self.assertNotIn(part, page)
        self.assertIn('app.py:4', page)
        self.assertIn("default-src 'none'", page)

    def test_malformed_reports_and_empty(self):
        page = self.render([None, dict(batch=[], status={}, data='bad', work=5,
                                      error={'location': None}, quality={1: []},
                                      duration_ms=float('inf'), failures=[False, 'asd'])])
        self.assertIn('Unknown', page)
        self.assertIn('No runs', self.render([]))
        with self.assertRaises(ValueError):
            self.render([], language='other')
