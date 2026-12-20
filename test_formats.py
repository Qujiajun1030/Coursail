import csv
import json
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from coursail.formats import export_records, parse


@unittest.skipUnless(find_spec('parsel'), 'install parsel')
class MarkupTests(unittest.TestCase):
    def test_html(self):
        page = parse.html('''<base href="../shop/"><p><a href="a"> Tea <b>茶</b></a>
                             <a href="/b">Coffee</a><a>none</a></p>''',
                          base_url='https://example.org/all/1')
        anchors = page.css('p').css('a')
        self.assertEqual([a.text() for a in anchors], ['Tea 茶', 'Coffee', 'none'])
        self.assertEqual(anchors.attrs('href'), ['a', '/b'])
        self.assertEqual(page.links(), ['https://example.org/shop/a', 'https://example.org/b'])
        self.assertEqual(anchors[0].urljoin('a'), page.links()[0])
        self.assertEqual(page.css('a::attr(href)').getall(), ['a', '/b'])
        self.assertEqual(page.xpath('//a/@href').all(), ['a', '/b'])
        self.assertEqual(page.css('h1').text('missing'), 'missing')
        self.assertIsNone(anchors[-1].attr('href'))
        self.assertEqual(parse.urljoin('https://example.org', '/a'), 'https://example.org/a')

    def test_xml(self):
        doc = parse.xml(b'<feed xmlns="urn:feed"><entry id="3">Hi</entry></feed>',
                        namespaces={'f': 'urn:feed'})
        self.assertEqual(doc.xpath('//f:entry[@id=$id]/text()', id='3').get(), 'Hi')
        self.assertEqual(doc.xpath('//f:entry').attr('id'), '3')
        with self.assertRaises(SyntaxError):
            parse.xml('<bad>')


class PathTests(unittest.TestCase):
    @unittest.skipUnless(find_spec('jsonpath_ng'), 'install jsonpath-ng')
    def test_jsonpath(self):
        data = {'items': [{'id': 1}, {'id': 2}]}
        self.assertEqual(parse.jsonpath(data, '$.items[*].id'), [1, 2])
        self.assertEqual(parse.jsonpath(json.dumps(data), '$.items[?(@.id > 1)].id'), [2])
        self.assertEqual(parse.jsonpath(data, '$.missing'), [])


class ExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = [{'id': 1, 'title': '茶,\nTea'}, {'id': 2, 'title': '=1+2'}]

    def test_json(self):
        for fmt in ('json', 'jsonl'):
            path = self.root / 'subdir' / ('records.' + fmt)
            self.assertEqual(export_records(iter(self.data), path), 2)
            body = path.read_text(encoding='utf8')
            rows = json.loads(body) if fmt == 'json' else list(map(json.loads, body.splitlines()))
            self.assertEqual(rows, self.data)
            self.assertEqual(export_records(iter(()), path), 0)
            self.assertEqual(path.read_text().strip(), '[]' if fmt == 'json' else '')

    def test_csv(self):
        path = self.root / 'records.csv'
        self.assertEqual(export_records(iter(self.data), path, columns=['title', 'id', 'extra']), 2)
        with path.open(encoding='utf-8-sig', newline='') as file:
            self.assertEqual(list(csv.reader(file)), [
                ['title', 'id', 'extra'], ['茶,\nTea', '1', ''], ["'=1+2", '2', '']])

    def test_preserve_previous_file(self):
        path = self.root / 'existing.csv'
        path.write_text('original')
        with self.assertRaisesRegex(ValueError, 'Unexpected columns'):
            export_records(iter([{'id': 1}, {'new': 2}]), path)
        self.assertEqual(path.read_text(), 'original')
        self.assertEqual(list(self.root.iterdir()), [path])

    @unittest.skipUnless(find_spec('openpyxl'), 'install openpyxl')
    def test_excel(self):
        from openpyxl import load_workbook
        path = self.root / 'records.xlsx'
        self.assertEqual(export_records(iter(self.data), path, sheet_name='表'), 2)
        book = load_workbook(path, read_only=True)
        try:
            sheet = book['表']
            self.assertEqual(sheet['B2'].value, '茶,\nTea')
            self.assertEqual(sheet['B3'].data_type, 's')
            self.assertEqual(sheet['B3'].value, '=1+2')
        finally:
            book.close()

    @unittest.skipUnless(find_spec('pyarrow'), 'install pyarrow')
    def test_parquet(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        path = self.root / 'records.parquet'
        self.assertEqual(export_records(iter(self.data), path, batch_size=1), 2)
        self.assertEqual(pq.read_table(path).to_pylist(), self.data)
        schema = pa.schema([('id', pa.int32())])
        self.assertEqual(export_records([], path, schema=schema), 0)
        self.assertEqual(pq.read_schema(path), schema)

    def test_invalid_arguments(self):
        with self.assertRaises(ValueError):
            export_records([], self.root/'unsupported.txt')
        with self.assertRaises(TypeError):
            export_records(['not a record'], self.root/'out.json')


if __name__ == '__main__':
    unittest.main()
