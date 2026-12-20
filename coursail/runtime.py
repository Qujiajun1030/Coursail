"""Explicit lifecycle and Python callback adapter for the native Coursail engine."""
import json
import math
import sqlite3
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
from inspect import iscoroutine, iscoroutinefunction, isasyncgenfunction, isgeneratorfunction
from pathlib import Path

from ._native import Controller, Store
from .bridge import Bridge
from .capabilities import Http
from .data import Dataset, checked, cursor_value, diagnostic, encode
from .formats import parse
from .inspection import Registry, Snapshots
from .report import write_report


class Skip(Exception):
    pass


class BudgetExceeded(RuntimeError):
    retryable = False


class Parallel:
    """Bounded, ordered in-memory mapping, separate from durable workers."""
    def __init__(self, limit):
        self.limit = limit

    def map(self, fn, inputs, *, concurrency=None):
        from collections import deque
        limit = self.limit if concurrency is None else concurrency
        if not 1 <= limit <= self.limit:
            raise ValueError('Concurrency must fit runtime limit')
        with ThreadPoolExecutor(limit) as pool:
            queue = deque()
            for item in inputs:
                queue.append(pool.submit(fn, item))
                if len(queue) >= limit:
                    yield queue.popleft().result()
            for job in queue:
                yield job.result()

    def each(self, fn, inputs, *, concurrency=None):
        for _ in self.map(fn, inputs, concurrency=concurrency):
            pass


class Runtime:
    def __init__(self, name, *, root='.flux', resume=True, concurrency=8, retries=1, version='1',
                 test=False, max_requests=None, max_records=None, max_seconds=None,
                 record=None, replay=None, max_buffer=10000, progress=None, html='en'):
        if html not in ('en', 'zh', None):
            raise ValueError("Choose html='en', html='zh' or html=None")
        self.html = html
        if (any(type(v) is not int for v in (concurrency, retries, max_buffer)) or
                not 1 <= concurrency <= 256 or not 0 <= retries <= 20 or max_buffer < 1):
            raise ValueError('Expected concurrency 1..256, retries 0..20 and positive max_buffer')
        for label, limit in [('max_requests', max_requests), ('max_records', max_records)]:
            if limit is not None and (type(limit) is not int or limit < 0):
                raise ValueError(f'{label} must be a nonnegative integer')
        if max_seconds is not None and (type(max_seconds) not in (int, float) or not math.isfinite(max_seconds)
                                        or max_seconds < 0):
            raise ValueError('max_seconds must be finite and nonnegative')
        if progress is not None and not callable(progress):
            raise TypeError('progress must be a callback accepting a stats dictionary')
        self.id = uuid.uuid4().hex
        self.name = checked(name)
        self.test = test or replay is not None
        self.path = Path(root) / self.name
        if self.test:
            self.path = self.path / 'trials' / self.id
        self.output = self.path / 'runs' / self.id
        self.resume, self.version = resume, str(version)
        self.kernel = Controller(concurrency, retries)
        self.lock, self.local = threading.RLock(), threading.local()
        self.handlers, self.datasets, self.metrics = {}, {}, Counter()
        self.started, self.batch, self.cancelled = False, None, False
        self._closed = False
        self._cancel_reason = None
        self._cursor_inputs = []
        self._stack = ExitStack()
        self.max_buffer = max_buffer
        self.progress = progress
        self._last_update = 0
        self.max_records = 20 if self.test and max_records is None else max_records
        self.max_seconds = 60 if self.test and max_seconds is None else max_seconds
        if self.test and max_requests is None:
            max_requests = 5
        self.registry = Registry()
        self.http = self.registry.register('http', Http(snapshots=Snapshots(record=record, replay=replay),
                                                    max_requests=max_requests, check=self._check,
                                                    emit=self.event), description='HTTP client')
        self.bridge = self.registry.register('bridge', Bridge(), description='Persistent Node.js worker')
        self.parse = self.registry.register('parse', parse, description='HTML, XML and JSONPath')
        self.parallel = self.registry.register('parallel', Parallel(concurrency), description='Non-durable bounded map')
        self.registry.register('runtime', self, methods=['dataset','submit','worker','start','cursor','checkpoint',
                                                        'event','span','stats','failures','pending','cancel'])

    def __enter__(self):
        if hasattr(self, 'begin'):
            raise RuntimeError('Create a new Runtime for each with block')
        self.output.mkdir(parents=True)
        self.begin = time.monotonic()
        try:
            lease = sqlite3.connect(self.path / 'lease.sqlite', timeout=0)
            self._stack.callback(lease.close)
            lease.execute('BEGIN IMMEDIATE')
            path = self.path / 'state.sqlite'
            self.db = sqlite3.connect(path, check_same_thread=False)
            self._stack.callback(self.db.close)
            self.db.executescript('''
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=FULL;
                CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY, signature TEXT, active INTEGER);
                CREATE TABLE IF NOT EXISTS work(id INTEGER PRIMARY KEY, batch TEXT, handler TEXT, k TEXT,
                  payload TEXT, priority INTEGER, status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0,
                  diagnostic TEXT, UNIQUE(batch,handler,k));
                CREATE INDEX IF NOT EXISTS ready ON work(batch,status,priority DESC,id);
                CREATE TABLE IF NOT EXISTS records(dataset TEXT,k TEXT,body TEXT,PRIMARY KEY(dataset,k));
                CREATE TABLE IF NOT EXISTS checkpoints(name TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE IF NOT EXISTS changes(run TEXT,dataset TEXT,k TEXT,body TEXT,PRIMARY KEY(run,dataset,k));
                CREATE TABLE IF NOT EXISTS rejects(batch TEXT,dataset TEXT,error TEXT,body TEXT);
            ''')
            if 'diagnostic' not in {col[1] for col in self.db.execute('PRAGMA table_info(work)')}:
                self.db.execute('ALTER TABLE work ADD COLUMN diagnostic TEXT')
            self.db.commit()
            self.store = Store(str(path.resolve()))
            self._stack.callback(self.store.close)
            self.events = self._stack.enter_context((self.output/'events.jsonl').open('w', encoding='utf8', buffering=1))
            self._stack.callback(self.registry.close)
            self.event('run.started', trial=self.test)
            return self
        except BaseException:
            self._closed = True
            self._stack.close()
            raise

    def _require_open(self):
        if self._closed or not hasattr(self, 'store'):
            raise RuntimeError('Use this operation inside with Runtime(...) as run:')

    def dataset(self, name, *, key='id', required=(), schema=None, on_invalid='raise', min_records=0):
        checked(name)
        if self.started or name.casefold() in {'events','invalid',*(n.casefold() for n in self.datasets)}:
            raise ValueError('Declare unique datasets before start; events and invalid are reserved')
        ds = Dataset(self, name, key, required, schema=schema, on_invalid=on_invalid, min_records=min_records)
        self.registry.register('data.' + name, ds, description='Committed records and staged writes')
        self.datasets[name] = ds
        return ds

    def worker(self, fn):
        if not callable(fn) or not hasattr(fn, '__name__'):
            raise TypeError('Pass a named function, not its return value')
        if iscoroutinefunction(fn) or isasyncgenfunction(fn) or isgeneratorfunction(fn):
            raise TypeError('Use a synchronous worker without yield; write with dataset.put or run.submit')
        if self.started or fn.__name__ in self.handlers:
            raise ValueError('Register unique handler names before start')
        self.handlers[fn.__name__] = fn
        return fn

    def submit(self, fn, value, *, key=None, priority=0):
        if not hasattr(self.local, 'buffer') or not callable(fn) or self.handlers.get(getattr(fn,'__name__',None)) is not fn:
            raise ValueError('Submit a registered @run.worker from a running worker')
        if not -(2**63) <= int(priority) < 2**63:
            raise ValueError('priority must fit a signed 64-bit integer')
        payload = encode(value)
        self._stage('work', (self.batch, fn.__name__, payload if key is None else encode(key), payload, int(priority)))

    def skip(self, reason):
        raise Skip(reason)

    def checkpoint(self, name, value):
        self._stage('cursor', (checked(name), encode(value)))

    def cursor(self, name, default=None):
        self._require_open()
        with self.lock:
            row = self.db.execute('SELECT value FROM checkpoints WHERE name=?', (checked(name),)).fetchone()
            value = default if row is None else json.loads(row[0])
            if not self.started and value is not None and not isinstance(value, bool):
                value = cursor_value(value)
                self._cursor_inputs.append((name, value, encode(value)))
            return value

    def event(self, name, **fields):
        with self.lock:
            self.events.write(encode(dict(event=name, time=time.time(), run=self.id,
                                          work=getattr(self.local, 'wid', None),
                                          span=getattr(self.local, 'span', None), fields=fields)) + '\n')

    @contextmanager
    def span(self, label):
        parent = getattr(self.local, 'span', None)
        self.local.span = uuid.uuid4().hex
        start = time.monotonic()
        outcome = 'failed'
        try:
            self.event('span.started', label=label, parent=parent)
            yield
            outcome = 'succeeded'
        finally:
            self.event('span.finished', label=label, status=outcome, ms=round((time.monotonic()-start)*1000, 2))
            self.local.span = parent

    def inc(self, name, count=1):
        with self.lock:
            self.metrics[name] += count

    def cancel(self):
        self._cancel_reason = self._cancel_reason or 'requested'
        self.cancelled = True

    def _check(self):
        self._require_open()
        if self.cancelled or self.max_seconds is not None and time.monotonic() - self.begin >= self.max_seconds:
            self._cancel_reason = self._cancel_reason or 'max_seconds'
            self.cancelled = True
            raise BudgetExceeded(f'Run cancelled: {self._cancel_reason}')

    def _stage(self, kind, values):
        self._check()
        if hasattr(self.local, 'buffer'):
            if len(self.local.buffer) >= self.max_buffer:
                raise ValueError('Work buffer full: split this work into smaller pages')
            self.local.buffer.append((kind, values))
        elif not self.started:
            self._commit(None, [(kind, values)])
        else:
            raise RuntimeError('Write inside the scheduled worker, not from another thread')

    def _commit(self, work_id, buffer):
        with self.lock:
            k = self.kernel
            if self.max_records is not None:
                n = sum(kind == 'data' for kind, _ in buffer)
                if k.inserted + k.updated + k.unchanged + n > self.max_records:
                    self._cancel_reason = 'max_records'
                    self.cancelled = True
                    raise BudgetExceeded('Record budget exceeded; current work was not committed')
            if isinstance(work_id, list):
                counts = self.store.commit_group(work_id, self.batch, encode(buffer))
            else:
                counts = self.store.commit(work_id, self.batch or self.id, encode(buffer))
            k.committed(counts, sum(kind == 'invalid' for kind, _ in buffer))

    def _invoke(self, wid, handler, payload):
        self.local.buffer, self.local.wid = [], wid
        started = time.monotonic()
        try:
            self._check()
            result = self.handlers[handler](json.loads(payload))
            if iscoroutine(result):
                result.close()
            if result is not None:
                raise TypeError('Workers must be synchronous and return None. Use dataset.put and run.submit.')
            self._check()
            return self.local.buffer
        finally:
            self.event('work.duration', handler=handler, ms=round((time.monotonic()-started)*1000, 2))
            del self.local.buffer, self.local.wid

    def _finish(self, future, row, group):
        wid, handler, _, attempts = row
        try:
            buffer = future.result()
        except Exception as exc:
            info = diagnostic(exc)
            if isinstance(exc, Skip):
                info.update(reason=info['message'], retryable=False)
            status = self.kernel.finish('skip' if isinstance(exc, Skip) else 'error', attempts+1, info['retryable'])
            info.update(id=wid, handler=handler, attempt=attempts+1)
            self.store.finish(wid, status, encode(info))
            self.event('work.'+status, **info)
        else:
            if self.max_records is not None:
                self._commit(wid, buffer)
                self.kernel.finish('success', attempts+1, False)
            else:
                group.append((wid, buffer))

    def _open_batch(self, fn, value, resume_key):
        # For cursor inputs persist the cursor identity, not its volatile current position.
        cursor = next((name for name,current,snapshot in self._cursor_inputs
                       if value is current and encode(value) == snapshot), None)
        self._cursor_inputs.clear()
        identity = ['cursor', cursor] if cursor else ['input', value]
        if resume_key is not None:
            identity = ['key', resume_key]
        spec = [sorted(self.handlers), {n: d.signature() for n,d in self.datasets.items()}]
        signature = encode(['v2', fn.__name__, identity, *spec, self.version])
        legacy = encode([self.version, fn.__name__, value, *spec])
        with self.db as db:
            active = db.execute('SELECT id,signature FROM batches WHERE active=1').fetchone()
            if active and self.resume:
                # A legacy signature never recorded a cursor name. Do not infer that
                # a different input belonged to the same query, even for a cursor.
                if active[1] not in (signature, legacy):
                    raise ValueError('Incompatible pending work; restore original script, version and input '
                                     'or use a different root. resume=False abandons this pending batch.')
                self.batch = active[0]
                db.execute('UPDATE batches SET signature=? WHERE id=?',(signature,self.batch))
                db.execute("UPDATE work SET status='pending' WHERE batch=? AND status='running'", (self.batch,))
                db.execute("UPDATE work SET status='pending', attempts=0 WHERE batch=? AND status='failed'", (self.batch,))
                db.execute('INSERT OR REPLACE INTO changes SELECT ?,dataset,k,body FROM changes WHERE run=?',
                           (self.batch, self.id))
                db.execute('UPDATE rejects SET batch=? WHERE batch=?', (self.batch,self.id))
            else:
                self.batch = self.id
                db.execute('UPDATE batches SET active=0 WHERE active=1')
                db.execute('INSERT INTO batches VALUES(?,?,1)', (self.id, signature))
                db.execute('INSERT INTO work(batch,handler,k,payload,priority) VALUES(?,?,?,?,0)',
                           (self.id, fn.__name__, encode(value), encode(value)))

    def start(self, fn, value=None, *, resume_key=None):
        self._require_open()
        if self.started:
            raise RuntimeError('One start per runtime')
        if not callable(fn) or self.handlers.get(getattr(fn,'__name__',None)) is not fn:
            self.worker(fn)
        self._open_batch(fn, value, resume_key)
        self.started = True
        self.event('batch.started', batch=self.batch, resumed=self.batch != self.id)
        try:
            self._drain()
        finally:
            # The executor has joined; no worker can still commit these claims.
            if self.kernel.running:
                with self.lock, self.db as db:
                    db.execute("UPDATE work SET status='pending' WHERE batch=? AND status='running'", (self.batch,))

    def _drain(self):
        running = {}
        with ThreadPoolExecutor(self.kernel.limit) as pool:
            while not self.cancelled:
                self._check()
                rows = self.store.claim(self.batch, self.kernel.capacity())
                self.kernel.dispatch(len(rows))
                for row in rows:
                    running[pool.submit(self._invoke, *row[:3])] = row
                if not running:
                    break
                if time.monotonic() - self._last_update >= 1:
                    self._last_update = time.monotonic()
                    snapshot = self.stats()
                    self.event('run.progress', **snapshot)
                    if self.progress:
                        self.progress(snapshot)
                done, _ = wait(running, timeout=0.5, return_when=FIRST_COMPLETED)
                if self.cancelled:
                    break
                group = []
                for future in done:
                    self._finish(future, running.pop(future), group)
                if group:
                    self._commit([wid for wid,_ in group], [op for _,ops in group for op in ops])
                    for _ in group:
                        self.kernel.finish('success', 1, False)

    def failures(self, limit=100):
        self._require_open()
        with self.lock:
            batch = self.batch or self.db.execute('SELECT id FROM batches WHERE active=1').fetchone()
            if not batch:
                return []
            if isinstance(batch, tuple):
                batch = batch[0]
            return [json.loads(info) if info else {'id':wid} for wid,info in self.db.execute(
                "SELECT id, diagnostic FROM work WHERE batch=? AND status='failed' ORDER BY id LIMIT ?", (batch,limit))]

    def pending(self, limit=100):
        """Return identifiers only; serialized business inputs may be sensitive."""
        self._require_open()
        with self.lock:
            rows = self.db.execute('''SELECT id,handler,status,attempts FROM work WHERE batch=COALESCE(?,
                (SELECT id FROM batches WHERE active=1)) AND status IN ('pending','running','failed')
                ORDER BY priority DESC,id LIMIT ?''', (self.batch, limit))
            return [dict(id=i,handler=h,status=s,attempts=n) for i,h,s,n in rows]

    def stats(self):
        self._require_open()
        with self.lock:
            state = dict(self.db.execute('SELECT status,count(*) FROM work WHERE batch=? GROUP BY status',(self.batch,)))
            k = self.kernel
            with self.http.lock:
                network = dict(self.http.stats)
            return dict(duration_ms=round((time.monotonic()-self.begin)*1000), queue=state,
                        work=dict(succeeded=k.succeeded, skipped=k.skipped, failed=k.failed,
                                  retried=k.retried, peak=k.peak, running=state.get('running', 0)),
                        data={n:getattr(k,n) for n in ('inserted','updated','unchanged','invalid')},
                        http=network, bridge_calls=self.bridge.calls, bridge=self.bridge.stats,
                        business=dict(self.metrics))

    def _settle(self, exc):
        batch = self.batch or self.id
        exports, quality = {}, {}
        for name, ds in self.datasets.items():
            exports[name] = 0
            with (self.output/f'{name}.jsonl').open('w',encoding='utf8') as out:
                for body, in self.db.execute('SELECT body FROM changes WHERE run=? AND dataset=? ORDER BY k',
                                             (batch,name)):
                    out.write(body+'\n')
                    exports[name] += 1
            quality[name] = dict(actual=exports[name], minimum=ds.minimum, passed=exports[name]>=ds.minimum)
        rejects = self.db.execute('SELECT dataset,error,body FROM rejects WHERE batch=?',(batch,))
        invalid_batch = 0
        with (self.output/'invalid.jsonl').open('w',encoding='utf8') as out:
            for dataset,error,body in rejects:
                invalid_batch += 1
                out.write(encode(dict(dataset=dataset, error=json.loads(error), record=json.loads(body)))+'\n')
        warnings = []
        for name, check in quality.items():
            if not check['passed']:
                warnings.append(dict(code='MIN_RECORDS', dataset=name, **check))
        if self.datasets and not any(exports.values()) and not warnings:
            warnings.append(dict(code='NO_CHANGES', message='No changes exported. Check skips, failures and unchanged records.'))
        if invalid_batch:
            warnings.append(dict(code='INVALID_RECORDS', count=invalid_batch, file='invalid.jsonl'))
        status = self.kernel.settle(exc is not None, all(q['passed'] for q in quality.values()))
        if invalid_batch and status == 'succeeded':
            status = 'partial'
        if invalid_batch and not any(exports.values()) and self.kernel.unchanged == 0:
            status = 'failed'
        if self.cancelled or isinstance(exc, KeyboardInterrupt):
            status = 'cancelled'
            self._cancel_reason = self._cancel_reason or 'interrupt'
        self.report = dict(protocol=2, id=self.id, name=self.name, batch=self.batch, trial=self.test,
                           resumed=batch!=self.id, status=status, error=diagnostic(exc) if exc else None,
                           warnings=warnings, cancel_reason=self._cancel_reason,
                           exported=exports, quality=quality, batch_invalid=invalid_batch,
                           failures=self.failures() if self.batch else [], **self.stats())
        self.event('run.finished', status=status, cancel_reason=self._cancel_reason, warnings=warnings)
        (self.output/'report.json').write_text(json.dumps(self.report,indent=2,ensure_ascii=False),encoding='utf8')
        if self.html:
            write_report(self.output / 'report.html', [self.report], language=self.html)
        if self.batch and not self.kernel.failed and not self.kernel.running and exc is None and status != 'cancelled':
            with self.db as db:
                db.execute('UPDATE batches SET active=0 WHERE id=?',(self.batch,))

    def __exit__(self, typ, exc, tb):
        try:
            self._settle(exc)
        finally:
            self._closed = True
            self._stack.close()
