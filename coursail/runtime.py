import ctypes as ct
import inspect
import json
import re
import sqlite3
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from .capabilities import Bridge, Http


class Kernel(ct.Structure):
    _fields_ = [(key, ct.c_uint64) for key in
                'limit retries running succeeded skipped failed retried peak inserted updated unchanged'.split()]

    def step(self, event, arg=0):
        value = step(ct.byref(self), event, arg)
        if value < 0:
            raise RuntimeError('Invalid execution transition')
        return value


ext = {'win32': 'dll', 'darwin': 'dylib'}.get(sys.platform, 'so')
step = ct.CDLL(str(Path(__file__).with_name('kernel.' + ext))).flux_step
step.argtypes = [ct.POINTER(Kernel), ct.c_uint32, ct.c_uint64]
step.restype = ct.c_int64


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def checked(name):
    if not re.fullmatch(r'[\w-]+', name):
        raise ValueError('Use letters, digits, underscores or hyphens for names')
    return name


class Dataset:
    def __init__(self, run, name, key, required):
        self.run, self.name, self.key = run, checked(name), key
        self.required = tuple(required) + (key,)

    def exists(self, key):
        with self.run.lock:
            return self.run.db.execute('SELECT 1 FROM records WHERE dataset=? AND k=?',
                                       (self.name, encode(key))).fetchone() is not None

    def put(self, row):
        if not isinstance(row, dict) or any(row.get(k) is None for k in self.required):
            raise ValueError(f'{self.name}: required fields {self.required}')
        self.run._stage('data', (self.name, encode(row[self.key]), encode(row)))

    def extend(self, rows):
        for row in rows:
            self.put(row)


class Skip(Exception):
    pass


class Runtime:
    def __init__(self, name, *, root='.flux', resume=True, concurrency=8, retries=1, version='1'):
        if not 1 <= concurrency <= 256 or not 0 <= retries <= 20:
            raise ValueError('Expected concurrency 1..256 and retries 0..20')
        self.path = Path(root) / checked(name)
        self.id = uuid.uuid4().hex
        self.output = self.path / 'runs' / self.id
        self.resume, self.version = resume, str(version)
        self.kernel = Kernel(concurrency, retries)
        self.lock, self.local = threading.RLock(), threading.local()
        self.http, self.bridge = Http(), Bridge()
        self.handlers, self.datasets, self.metrics = {}, {}, Counter()
        self.started, self.batch = False, None

    def __enter__(self):
        self.output.mkdir(parents=True)
        self.begin = time.monotonic()
        # Separate lease DB: the OS releases its write lock even on a hard kill.
        self.lease = sqlite3.connect(self.path / 'lease.sqlite', timeout=0)
        try:
            self.lease.execute('BEGIN IMMEDIATE')
            self.db = sqlite3.connect(self.path / 'state.sqlite', check_same_thread=False)
            self.db.executescript('''
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=FULL;
                CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY, signature TEXT, active INTEGER);
                CREATE TABLE IF NOT EXISTS work(id INTEGER PRIMARY KEY, batch TEXT, handler TEXT, k TEXT,
                  payload TEXT, priority INTEGER, status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0,
                  UNIQUE(batch,handler,k));
                CREATE INDEX IF NOT EXISTS ready ON work(batch,status,priority DESC,id);
                CREATE TABLE IF NOT EXISTS records(dataset TEXT,k TEXT,body TEXT,PRIMARY KEY(dataset,k));
                CREATE TABLE IF NOT EXISTS checkpoints(name TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE IF NOT EXISTS changes(run TEXT,dataset TEXT,k TEXT,body TEXT,PRIMARY KEY(run,dataset,k));
            ''')
            self.events = (self.output / 'events.jsonl').open('w', encoding='utf8', buffering=1)
            return self
        except BaseException:
            if hasattr(self, 'db'):
                self.db.close()
            self.lease.close()
            raise

    def dataset(self, name, *, key='id', required=()):
        ds = Dataset(self, name, key, required)
        if self.started or name in self.datasets or name == 'events':
            raise ValueError('Declare each dataset once before start; events is reserved')
        self.datasets[name] = ds
        return ds

    def worker(self, fn):
        if self.started or fn.__name__ in self.handlers:
            raise ValueError('Register unique handler names before start')
        self.handlers[fn.__name__] = fn
        return fn

    def submit(self, fn, value, *, key=None, priority=0):
        if not hasattr(self.local, 'buffer') or self.handlers.get(fn.__name__) is not fn:
            raise ValueError('Submit a registered @run.worker from a running worker')
        payload = encode(value)
        self._stage('work', (self.batch, fn.__name__, payload if key is None else encode(key), payload, int(priority)))

    def skip(self, reason):
        raise Skip(reason)

    def checkpoint(self, name, value):
        """Stage a cursor alongside this worker's rows and children. Use one writer per cursor."""
        self._stage('cursor', (checked(name), encode(value)))

    def cursor(self, name, default=None):
        with self.lock:
            row = self.db.execute('SELECT value FROM checkpoints WHERE name=?', (checked(name),)).fetchone()
        return default if row is None else json.loads(row[0])

    def event(self, name, **fields):
        with self.lock:
            self.events.write(encode(dict(event=name, time=time.time(), fields=fields)) + '\n')

    def inc(self, name, count=1):
        with self.lock:
            self.metrics[name] += count

    def _stage(self, kind, values):
        if hasattr(self.local, 'buffer'):
            self.local.buffer.append((kind, values))
        elif not self.started:
            self._commit(None, [(kind, values)])
        else:
            raise RuntimeError('Write inside the scheduled worker, not from another thread')

    def _commit(self, work_id, buffer):
        counts = Counter()
        with self.lock, self.db as db:
            for kind, values in buffer:
                if kind == 'cursor':
                    db.execute('INSERT OR REPLACE INTO checkpoints VALUES(?,?)', values)
                    continue
                if kind == 'work':
                    db.execute('INSERT OR IGNORE INTO work(batch,handler,k,payload,priority) VALUES(?,?,?,?,?)', values)
                    continue
                old = db.execute('SELECT body FROM records WHERE dataset=? AND k=?', values[:2]).fetchone()
                if old and old[0] == values[2]:
                    counts[7] += 1
                    continue
                counts[6 if old else 5] += 1
                db.execute('INSERT OR REPLACE INTO records VALUES(?,?,?)', values)
                db.execute('INSERT OR REPLACE INTO changes VALUES(?,?,?,?)', (self.batch or self.id, *values))
            if work_id is not None:
                db.execute("UPDATE work SET status='done' WHERE id=?", (work_id,))
        for event, count in counts.items():
            self.kernel.step(event, count)

    def _invoke(self, handler, payload):
        self.local.buffer = []
        try:
            result = self.handlers[handler](json.loads(payload))
            if inspect.iscoroutine(result):
                result.close()
            if result is not None:
                raise TypeError('Workers must be synchronous and return None. Use dataset.put and run.submit.')
            return self.local.buffer
        finally:
            del self.local.buffer

    def _claim(self):
        with self.lock, self.db as db:
            row = db.execute("""SELECT id,handler,payload,attempts FROM work WHERE batch=? AND status='pending'
                                ORDER BY priority DESC,id LIMIT 1""", (self.batch,)).fetchone()
            if row:
                db.execute("UPDATE work SET status='running' WHERE id=?", (row[0],))
            return row

    def _finish(self, future, row):
        wid, handler, _, attempts = row
        try:
            buffer = future.result()
        except Exception as exc:
            if isinstance(exc, Skip):
                self.kernel.step(3)
                status = 'skipped'
            else:
                status = 'pending' if self.kernel.step(4, attempts + 1) else 'failed'
            self.event('work.' + status, id=wid, handler=handler, attempt=attempts + 1,
                       error=type(exc).__name__, reason=str(exc) if isinstance(exc, Skip) else None)
            with self.lock, self.db as db:
                db.execute('UPDATE work SET status=?, attempts=attempts+1 WHERE id=?', (status, wid))
        else:
            self._commit(wid, buffer)
            self.kernel.step(2)

    def start(self, fn, value=None):
        if self.started:
            raise RuntimeError('One start per runtime')
        if self.handlers.get(fn.__name__) is not fn:
            self.worker(fn)
        self.started = True
        signature = encode([self.version, fn.__name__, value, sorted(self.handlers),
                            {n: d.required for n, d in self.datasets.items()}])
        with self.db as db:
            active = db.execute('SELECT id,signature FROM batches WHERE active=1').fetchone()
            if active and self.resume:
                if signature != active[1]:
                    raise ValueError('Incompatible pending work; restore original script or choose resume=False')
                self.batch = active[0]
                db.execute("UPDATE work SET status='pending' WHERE batch=? AND status='running'", (self.batch,))
                db.execute("UPDATE work SET status='pending', attempts=0 WHERE batch=? AND status='failed'", (self.batch,))
            else:
                self.batch = self.id
                db.execute('UPDATE batches SET active=0 WHERE active=1')
                db.execute('INSERT INTO batches VALUES(?,?,1)', (self.id, signature))
                db.execute('INSERT INTO work(batch,handler,k,payload,priority) VALUES(?,?,?,?,0)',
                           (self.id, fn.__name__, encode(value), encode(value)))
        self.event('batch.started', batch=self.batch, resumed=self.batch != self.id)
        running = {}
        with ThreadPoolExecutor(self.kernel.limit) as pool:
            while True:
                while self.kernel.step(0) and (row := self._claim()):
                    self.kernel.step(1)
                    running[pool.submit(self._invoke, row[1], row[2])] = row
                if not running:
                    break
                done, _ = wait(running, return_when=FIRST_COMPLETED)
                for future in done:
                    self._finish(future, running.pop(future))

    def __exit__(self, typ, exc, tb):
        try:
            k = self.kernel
            status = ['succeeded', 'partial', 'failed'][k.step(8, int(typ is not None))]
            exports = {}
            for name in self.datasets:
                exports[name] = 0
                with (self.output / f'{name}.jsonl').open('w', encoding='utf8') as out:
                    for body, in self.db.execute('SELECT body FROM changes WHERE run=? AND dataset=? ORDER BY k',
                                                 (self.batch or self.id, name)):
                        out.write(body + '\n')
                        exports[name] += 1
            self.report = dict(protocol=1, id=self.id, name=self.path.name, batch=self.batch,
                               resumed=self.batch is not None and self.batch != self.id, status=status,
                               error=typ.__name__ if typ else None, duration_ms=round((time.monotonic()-self.begin)*1000),
                               work={n: getattr(k, n) for n in ('succeeded','skipped','failed','retried','peak')},
                               data={n: getattr(k, n) for n in ('inserted','updated','unchanged')},
                               exported=exports, http=dict(self.http.stats), bridge_calls=self.bridge.calls,
                               business=dict(self.metrics))
            self.event('run.finished', status=status)
            (self.output / 'report.json').write_text(json.dumps(self.report, indent=2, ensure_ascii=False), encoding='utf8')
            if self.batch and status == 'succeeded':
                with self.db as db:
                    db.execute('UPDATE batches SET active=0 WHERE id=?', (self.batch,))
        finally:
            self.events.close()
            self.db.close()
            self.lease.close()
            self.http.close()
