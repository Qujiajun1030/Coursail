"""Optional parsers and single-pass, atomic dataset exports."""
from __future__ import annotations

import csv
import json
import os
import tempfile
from collections.abc import Iterable, Mapping
from functools import lru_cache
from importlib import import_module
from itertools import chain, islice
from pathlib import Path
from urllib.parse import urljoin


def _optional(module, package=None):
    try:
        return import_module(module)
    except ImportError as exc:
        raise ImportError(
            f'Cannot load {module}. Install {package or module.split(".")[0]} '
            'or run python -m pip install -r requirements-formats.txt'
        ) from exc


class Selection:
    """A sequence of matched nodes. Singular accessors read the first match."""

    def __init__(self, nodes, base_url):
        self._nodes = list(nodes)
        self.base_url = base_url

    def __len__(self):
        return len(self._nodes)

    def __getitem__(self, index):
        nodes = self._nodes[index] if isinstance(index, slice) else [self._nodes[index]]
        return Selection(nodes, self.base_url)

    def css(self, query):
        return Selection((m for n in self._nodes for m in n.css(query)), self.base_url)

    def xpath(self, query, namespaces=None, **variables):
        return Selection((m for n in self._nodes for m in n.xpath(
            query, namespaces=namespaces, **variables)), self.base_url)

    def get(self, default=None):
        return self._nodes[0].get() if self else default

    def getall(self):
        return [node.get() for node in self._nodes]

    all = getall

    def text(self, default=None, *, strip=True):
        if not self:
            return default
        node = self._nodes[0]
        value = ''.join(node.root.itertext()) if hasattr(node.root, 'itertext') else node.get()
        return value.strip() if strip else value

    def attr(self, name, default=None):
        return getattr(self._nodes[0].root, 'attrib', {}).get(name, default) if self else default

    def attrs(self, name):
        return [value for node in self if (value := node.attr(name)) is not None]

    def urljoin(self, href):
        return urljoin(self.base_url or '', href)

    def links(self, selector='a[href]', attr='href'):
        return [self.urljoin(href) for href in self.css(selector).attrs(attr)]


@lru_cache(maxsize=128)
def _jsonpath(expression):
    return _optional('jsonpath_ng.ext', 'jsonpath-ng').parse(expression)


class _Parse:
    urljoin = staticmethod(urljoin)

    @staticmethod
    def html(text: str, base_url=None):
        selector = _optional('parsel').Selector(
            text=text, type='html', base_url=base_url, huge_tree=False)
        base = selector.css('base::attr(href)').get()
        return Selection([selector], urljoin(base_url or '', base) if base else base_url)

    @staticmethod
    def xml(text: str | bytes, base_url=None, *, namespaces=None):
        parsel = _optional('parsel')
        etree = _optional('lxml.etree')
        parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
        root = etree.fromstring(text, parser=parser, base_url=base_url)
        selector = parsel.Selector(root=root, type='xml', namespaces=namespaces)
        return Selection([selector], base_url)

    @staticmethod
    def jsonpath(data, expression: str):
        if isinstance(data, (str, bytes, bytearray)):
            data = json.loads(data)
        return [m.value for m in _jsonpath(expression).find(data)]


parse = _Parse()


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _records(records):
    for index, record in enumerate(records, 1):
        if not isinstance(record, Mapping) or not all(isinstance(k, str) for k in record):
            raise TypeError(f'Record {index} must be a mapping with string keys')
        yield dict(record)


def _write_json(rows, stream, lines):
    count = 0
    if not lines:
        stream.write('[')
    for row in rows:
        if count and not lines:
            stream.write(',')
        stream.write(_json(row))
        if lines:
            stream.write('\n')
        count += 1
    if not lines:
        stream.write(']\n')
    return count


def _table(rows, columns):
    if columns is None:
        first = next(rows, None)
        if first is None:
            return [], iter(())
        columns, rows = list(first), chain([first], rows)
    if isinstance(columns, str):
        raise TypeError('columns must be a sequence of names, not a string')
    names = list(columns)
    if not names or not all(isinstance(n, str) and n for n in names) or len(names) != len(set(names)):
        raise ValueError('Expected distinct, non-empty column names')

    def values():
        for index, row in enumerate(rows, 1):
            extra = row.keys() - names
            if extra:
                raise ValueError(f'Unexpected columns in record {index}: {sorted(extra)}; specify columns')
            yield [row.get(n) for n in names]

    return names, values()


def _cell(value):
    return _json(value) if isinstance(value, (dict, list, tuple)) else value


def _write_csv(rows, names, stream, *, delimiter=',', safe_csv=True):
    def protect(value):
        value = _cell(value)
        if safe_csv and isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
            return "'" + value
        return value

    writer = csv.writer(stream, delimiter=delimiter)
    if names:
        writer.writerow(map(protect, names))
    count = 0
    for count, row in enumerate(rows, 1):
        writer.writerow(map(protect, row))
    return count


def _write_excel(rows, names, path, *, sheet_name='Records'):
    excel = _optional('openpyxl')
    if len(names) > 16384:
        raise ValueError('Excel supports up to 16384 columns')
    book = excel.Workbook(write_only=True)
    sheet = book.create_sheet(sheet_name)

    def cell(value):
        value = _cell(value)
        if isinstance(value, int) and abs(value) >= 10**15:
            value = str(value)
        if not isinstance(value, str):
            return value
        if len(value) > 32767:
            raise ValueError('Excel text exceeds 32767 characters')
        result = excel.cell.WriteOnlyCell(sheet, value=value)
        result.data_type = 's'  # Collected text is data, not an Excel formula.
        return result

    count = 0
    try:
        if names:
            sheet.append([cell(n) for n in names])
        for count, row in enumerate(rows, 1):
            if count >= 1048576:
                raise ValueError('Excel row limit exceeded')
            sheet.append([cell(v) for v in row])
    finally:
        # Finalize the write-only XML streams even if the input iterator raises.
        book.save(path)
    return count


def _write_parquet(rows, names, path, *, batch_size=4096, compression='snappy', schema=None):
    pa = _optional('pyarrow')
    pq = _optional('pyarrow.parquet')
    if not isinstance(batch_size, int) or batch_size <= 0:
        raise ValueError('batch_size must be a positive integer')
    if schema is not None and names != schema.names:
        raise ValueError('Parquet columns must match schema.names')
    count, writer = 0, None
    try:
        while True:
            batch = list(islice(rows, batch_size))
            if not batch and writer is not None:
                break
            table = pa.Table.from_pydict({n: [row[i] for row in batch] for i, n in enumerate(names)})
            if schema is None:
                schema = table.schema
            if writer is None:
                writer = pq.ParquetWriter(path, schema, compression=compression)
            if not batch:
                break
            writer.write_table(table.cast(schema, safe=True))
            count += len(batch)
    finally:
        if writer is not None:
            writer.close()
    return count


def export_records(records: Iterable[Mapping], path, *, format=None, columns=None, **options) -> int:
    """Replace a local export on success only; return row count excluding headers."""
    target = Path(path)
    kind = (format or target.suffix).lower().lstrip('.')
    kind = {'ndjson': 'jsonl', 'excel': 'xlsx'}.get(kind, kind)
    if kind not in {'json', 'jsonl', 'csv', 'xlsx', 'parquet'}:
        raise ValueError(f'Unknown export format: {kind}')
    rows = _records(records)
    if kind in ('json', 'jsonl'):
        if columns is not None or options:
            raise TypeError('JSON and JSONL do not accept table options')
    else:
        if kind == 'parquet' and columns is None and options.get('schema') is not None:
            columns = options['schema'].names
        names, rows = _table(rows, columns)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix='.' + kind, delete=False) as file:
        temp = Path(file.name)
    try:
        if kind == 'xlsx':
            count = _write_excel(rows, names, temp, **options)
        elif kind == 'parquet':
            count = _write_parquet(rows, names, temp, **options)
        elif kind == 'csv':
            with temp.open('w', encoding=options.pop('encoding', 'utf-8-sig'), newline='') as out:
                count = _write_csv(rows, names, out, **options)
        else:
            with temp.open('w', encoding='utf-8', newline='') as out:
                count = _write_json(rows, out, kind == 'jsonl')
        os.replace(temp, target)
        return count
    finally:
        temp.unlink(missing_ok=True)
