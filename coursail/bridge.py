"""A lazily started Node process per bridge, with concurrent JSON-line RPC."""
import base64
import json
import math
import queue
import shutil
import subprocess
import threading
import time
from concurrent.futures import Future
from pathlib import Path


class BridgeError(RuntimeError):
    def __init__(self, message, *, name='BridgeError', stack='', index=None):
        super().__init__(message)
        self.name, self.stack, self.index = name, stack, index


class BridgeTimeout(BridgeError, TimeoutError):
    pass


def _encode(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {'$coursail': 'bytes', 'value': base64.b64encode(bytes(value)).decode('ascii')}
    if isinstance(value, (list, tuple)):
        return [_encode(v) for v in value]
    if isinstance(value, dict):
        if not all(isinstance(k, str) for k in value):
            raise TypeError('Bridge object keys must be strings')
        obj = {k: _encode(v) for k, v in value.items()}
        if '$coursail' in obj:
            return {'$coursail': 'object', 'value': list(obj.items())}
        return obj
    if isinstance(value, int) and abs(value) > 2**53 - 1:
        raise ValueError('Use a string for integers outside JavaScript safe range')
    return value


def _decode(obj):
    if obj.get('$coursail') == 'bytes':
        return base64.b64decode(obj['value'], validate=True)
    if obj.get('$coursail') == 'object':
        return dict(obj['value'])
    return obj


class _Worker:
    """One process generation. Its threads never route replies to a successor."""
    def __init__(self, stats, lock):
        node = shutil.which('node')
        if not node:
            raise BridgeError('Node.js is required for JS modules')
        self.stats, self.lock = stats, lock
        self.pending = {}
        self.outbox = queue.SimpleQueue()
        self.stopped = False
        self.proc = subprocess.Popen([node, str(Path(__file__).with_name('worker.cjs'))],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.threads = [threading.Thread(target=fn, daemon=True, name=fn.__name__)
                        for fn in (self._read_node, self._write_node)]
        for thread in self.threads:
            thread.start()

    def _write_node(self):
        try:
            with self.proc.stdin as stream:
                while (line := self.outbox.get()) is not None:
                    if self.stopped:
                        break
                    stream.write(line)
                    stream.flush()
                    with self.lock:
                        self.stats['bytes_sent'] += len(line)
        except OSError as exc:
            self.stop(f'Cannot send to Node: {exc}')

    def _read_node(self):
        try:
            with self.proc.stdout as stream:
                for line in stream:
                    msg = json.loads(line, object_hook=_decode)
                    with self.lock:
                        if self.stopped:
                            return
                        self.stats['bytes_received'] += len(line)
                        future = self.pending[msg['id']]
                        if 'error' in msg:
                            future.set_exception(BridgeError(**msg['error']))
                        else:
                            future.set_result(msg['result'])
                        del self.pending[msg['id']]
        except Exception as exc:
            self.stop(f'Invalid Node response: {exc}')
        finally:
            self.stop('Node worker exited before returning a result')

    def stop(self, reason):
        with self.lock:
            if self.stopped:
                return
            self.stopped = True
            self.outbox.put(None)
            if self.proc.poll() is None:
                self.proc.kill()
            self.proc.wait()
            for future in self.pending.values():
                future.set_exception(BridgeError(reason))
            self.pending.clear()


class _Module:
    def __init__(self, bridge, path, timeout):
        self._bridge, self._path, self._timeout = bridge, path, timeout

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return lambda *args: self.call(name, *args)

    def call(self, name, *args):
        return self._bridge._invoke(self._path, name, [args], self._timeout, False)[0]

    def batch(self, name, rows):
        """Each row is one argument list. JS evaluates the rows in order."""
        args = list(rows)
        if any(not isinstance(row, (tuple, list)) for row in args):
            raise TypeError('Each batch row must be a list or tuple of arguments')
        return self._bridge._invoke(self._path, name, args, self._timeout, True)


class Bridge:
    def __init__(self):
        self._lock = threading.RLock()
        self._worker = None
        self._closed = False
        self._stats = dict.fromkeys(('calls', 'batches', 'items', 'errors', 'timeouts',
                                     'starts', 'restarts', 'inflight', 'peak', 'duration_ms',
                                     'bytes_sent', 'bytes_received'), 0)

    @property
    def calls(self):
        with self._lock:
            return self._stats['calls']

    @property
    def stats(self):
        with self._lock:
            return self._stats.copy()

    def load(self, path, timeout=10):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('timeout must be positive and finite')
        with self._lock:
            if self._closed:
                raise BridgeError('Bridge is closed')
        return _Module(self, str(Path(path).resolve(strict=True)), timeout)

    def _invoke(self, path, name, rows, timeout, batch):
        start = time.monotonic()
        stats = self._stats
        with self._lock:
            if self._closed:
                raise BridgeError('Bridge is closed')
            stats['calls'] += 1
            request_id = stats['calls']
            stats['batches'] += int(batch)
            stats['items'] += len(rows)
            stats['inflight'] += 1
            stats['peak'] = max(stats['peak'], stats['inflight'])
        try:
            payload = dict(id=request_id, path=path, name=name, rows=_encode(rows))
            line = (json.dumps(payload, allow_nan=False) + '\n').encode()
            future = Future()
            with self._lock:
                if self._closed:
                    raise BridgeError('Bridge is closed')
                if not self._worker or self._worker.stopped:
                    self._worker = _Worker(stats, self._lock)
                    stats['starts'] += 1
                    stats['restarts'] = stats['starts'] - 1
                worker = self._worker
                worker.pending[request_id] = future
                worker.outbox.put(line)
            try:
                return future.result(timeout)
            except TimeoutError:
                with self._lock:
                    stats['timeouts'] += 1
                    worker.stop('Node worker recycled after a concurrent call timed out')
                raise BridgeTimeout(f'{name} exceeded {timeout}s; Node worker recycled') from None
        except Exception:
            with self._lock:
                stats['errors'] += 1
            raise
        finally:
            with self._lock:
                stats['inflight'] -= 1
                stats['duration_ms'] += (time.monotonic() - start) * 1000

    def close(self):
        with self._lock:
            self._closed = True
            worker = self._worker
            if worker:
                worker.stop('Bridge is closed')
        if worker:
            for thread in worker.threads:
                thread.join()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
