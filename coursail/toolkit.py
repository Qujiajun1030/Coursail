"""Lightweight, composable capabilities for scripts and AI-generated programs.

Toolkit deliberately does not open SQLite, create a run, or emit a report. Use
Runtime when a task needs durable work, recovery, datasets, or audit history.
"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from .bridge import Bridge
from .capabilities import Http
from .formats import export_records, parse
from .inspection import Registry, Snapshots


class Parallel:
    """Bounded in-memory mapping with ordered results."""
    def __init__(self, concurrency=8):
        if type(concurrency) is not int or not 1 <= concurrency <= 256:
            raise ValueError('concurrency must be an integer from 1 to 256')
        self.limit = concurrency

    def map(self, fn, inputs, *, concurrency=None):
        limit = self.limit if concurrency is None else concurrency
        if type(limit) is not int or not 1 <= limit <= self.limit:
            raise ValueError('concurrency must fit the toolkit limit')
        with ThreadPoolExecutor(limit) as pool:
            queue = deque()
            for item in inputs:
                queue.append(pool.submit(fn, item))
                if len(queue) == limit:
                    yield queue.popleft().result()
            for job in queue:
                yield job.result()

    def each(self, fn, inputs, *, concurrency=None):
        for _ in self.map(fn, inputs, concurrency=concurrency):
            pass


def _attach(owner, concurrency, max_requests, record, replay, check, emit=None):
    parallel = Parallel(concurrency)
    registry = owner.registry = Registry()
    owner.http = registry.register('http', Http(
        snapshots=Snapshots(record=record, replay=replay), max_requests=max_requests,
        emit=emit, check=check), description='HTTP client with shared request budget')
    owner.bridge = registry.register('bridge', Bridge(), description='Load trusted JavaScript in Node.js')
    owner.parse = registry.register('parse', parse, description='HTML, XML and JSONPath')
    owner.parallel = registry.register('parallel', parallel, description='Ordered bounded map over Python objects')
    owner.export_records = export_records


class Toolkit:
    """A small capability container for ordinary Python programs.

    ``Toolkit`` owns HTTP, parsing, bridge, and bounded parallelism. It has no
    workflow lifecycle. The same capabilities are available on ``Runtime``.
    """
    def __init__(self, *, concurrency=8, max_requests=None, record=None, replay=None):
        self._closed = False
        _attach(self, concurrency, max_requests, record, replay, self._check)

    def _check(self):
        if self._closed:
            raise RuntimeError('Toolkit is closed')

    def discover(self):
        return self.registry.discover()

    def close(self):
        self._closed = True
        self.registry.close()

    def __enter__(self):
        self._check()
        return self

    def __exit__(self, *args):
        self.close()
