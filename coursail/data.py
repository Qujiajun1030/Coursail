"""Dataset validation, reads and per-work staged writes."""
import json
import re
import traceback
from pathlib import Path

from .formats import export_records


# A separate identity is essential: CPython pools small integers and short strings.
class _CursorInt(int):
    pass


class _CursorStr(str):
    pass


def cursor_value(value):
    if type(value) is int:
        return _CursorInt(value)
    if type(value) is str:
        return _CursorStr(value)
    return json.loads(encode(value))


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def checked(name):
    if not isinstance(name, str) or not re.fullmatch(r'[\w-]+', name):
        raise ValueError('Use letters, digits, underscores or hyphens for names')
    return name


class InvalidRecord(ValueError):
    def __init__(self, dataset, field, issue):
        self.dataset, self.field = dataset, field
        super().__init__(f'{dataset}.{field}: {issue}')


def diagnostic(exc):
    frames = traceback.extract_tb(exc.__traceback__)
    frame = next((f for f in reversed(frames) if Path(f.filename).parent != Path(__file__).parent
                  and not f.filename.startswith('<frozen ') and 'concurrent/futures' not in Path(f.filename).as_posix()), None)
    try:
        msg = str(exc)
    except Exception:
        msg = 'Exception message unavailable'
    msg = re.sub(r'(?i)https?://\S+', '[url]', msg)
    msg = re.sub(r'''(?i)(token|password|cookie|authorization|api[_-]?key|secret)['"]?\s*[:=].*''',
                 r'\1=[redacted]', msg)
    msg = re.sub(r'(?i)\bbearer\s+\S+', 'Bearer [redacted]', msg)
    deterministic = isinstance(exc, (ValueError, LookupError, TypeError, AttributeError, NameError,
                                     ImportError, AssertionError, NotImplementedError, ArithmeticError))
    info = dict(error=type(exc).__name__, message=msg[:500].encode('utf8', 'replace').decode(),
                retryable=bool(getattr(exc, 'retryable', not deterministic)))
    if frame:
        info['location'] = dict(file=Path(frame.filename).name, line=frame.lineno, function=frame.name)
    if isinstance(exc, InvalidRecord):
        info.update(code='INVALID_RECORD', dataset=exc.dataset, field=exc.field)
    return info


class Dataset:
    def __init__(self, run, name, key, required, *, schema=None, on_invalid='raise', min_records=0):
        self.run, self.name, self.key = run, checked(name), key
        self.required = ((required,) if isinstance(required, str) else tuple(required)) + (key,)
        if schema is not None and not isinstance(schema, dict):
            raise TypeError('Use a schema mapping, for example {"title": str}')
        self.schema, self.on_invalid, self.minimum = dict(schema or {}), on_invalid, min_records
        if any(not isinstance(field, str) or not field.strip() for field in (*self.required, *self.schema)):
            raise ValueError('key, required and schema field names must be non-empty strings')
        if on_invalid not in ('raise', 'skip', 'isolate') or type(min_records) is not int or min_records < 0:
            raise ValueError('Use raise, skip or isolate and a nonnegative minimum')
        if not all(t in (str, int, float, bool, list, dict) for t in self.schema.values()):
            raise TypeError('Schema types must be JSON-compatible Python types')

    def signature(self):
        if not self.schema and self.on_invalid == 'raise':
            return self.required
        return [self.required, {k: v.__name__ for k, v in self.schema.items()}, self.on_invalid]

    def get(self, key, default=None):
        self.run._require_open()
        with self.run.lock:
            row = self.run.db.execute('SELECT body FROM records WHERE dataset=? AND k=?',
                                      (self.name, encode(key))).fetchone()
        return default if row is None else json.loads(row[0])

    def exists(self, key):
        return self.get(key) is not None

    def missing(self, keys):
        self.run._require_open()
        keys = list(keys)
        found = set()
        with self.run.lock:
            for i in range(0, len(keys), 500):
                part = [encode(k) for k in keys[i:i+500]]
                sql = 'SELECT k FROM records WHERE dataset=? AND k IN (' + ','.join('?'*len(part)) + ')'
                found.update(r[0] for r in self.run.db.execute(sql, (self.name, *part)))
        return [k for k in keys if encode(k) not in found]

    def count(self):
        self.run._require_open()
        with self.run.lock:
            return self.run.db.execute('SELECT COUNT(*) FROM records WHERE dataset=?', (self.name,)).fetchone()[0]

    def __iter__(self):
        self.run._require_open()
        with self.run.lock:
            cursor = self.run.db.execute('SELECT body FROM records WHERE dataset=? ORDER BY k', (self.name,))
        while True:
            with self.run.lock:
                page = cursor.fetchmany(256)
            if not page:
                break
            for body, in page:
                yield json.loads(body)

    def export(self, path, **options):
        if hasattr(self.run.local, 'buffer'):
            raise RuntimeError('Export after run.start returns, not from a worker')
        return export_records(iter(self), path, **options)

    def _validate(self, row):
        if not isinstance(row, dict):
            raise InvalidRecord(self.name, '*', 'expected an object')
        for key in self.required:
            if row.get(key) is None or isinstance(row[key], str) and not row[key].strip():
                raise InvalidRecord(self.name, key, 'required field missing or blank')
        for key, typ in self.schema.items():
            if key in row and type(row[key]) is not typ and not (
                    typ is int and isinstance(row[key], _CursorInt) or
                    typ is str and isinstance(row[key], _CursorStr)):
                raise InvalidRecord(self.name, key, f'expected {typ.__name__}')

    def put(self, row):
        body = None
        try:
            try:
                body = encode(row)
                body.encode('utf8')
            except (ValueError, TypeError, RecursionError) as exc:
                body = None
                raise InvalidRecord(self.name, '*', 'expected finite, JSON-serializable data') from exc
            self._validate(row)
        except InvalidRecord as exc:
            if self.on_invalid == 'raise':
                raise
            info = diagnostic(exc)
            if body is None:
                info['record_unavailable'] = True
            self.run._stage('invalid', (self.name, encode(info),
                                        body if self.on_invalid == 'isolate' and body is not None else 'null'))
            return
        self.run._stage('data', (self.name, encode(row[self.key]), body))

    def extend(self, rows):
        if isinstance(rows, (dict, str, bytes)):
            raise TypeError('Use put(record) for one object, extend(iterable) for multiple records')
        for row in rows:
            self.put(row)
