"""Requests-compatible preparation and response parsing over the Rust transport."""
import os
import hashlib
import tempfile
import threading
import time
from collections import Counter, OrderedDict
from concurrent.futures import Future
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from requests.structures import CaseInsensitiveDict

from ._native import Transport
from .formats import parse
from .inspection import Snapshots, SnapshotError


class RequestError(requests.RequestException):
    # HTTP retries have already been applied. Do not replay the entire worker.
    retryable = False


class Response(requests.Response):
    def css(self, selector):
        return parse.html(self.text, base_url=self.url).css(selector)

    def xpath(self, expression):
        return parse.html(self.text, base_url=self.url).xpath(expression)

    def jsonpath(self, expression):
        return parse.jsonpath(self.json(), expression)

    def urljoin(self, path):
        return urljoin(self.url, path)


class Http:
    def __init__(self, *, snapshots=None, max_requests=None, check=None, parent=None, emit=None, **options):
        self.snapshots = snapshots or Snapshots()
        self.parent = parent
        self.emit = parent.emit if parent else emit
        self.lock = parent.lock if parent else threading.RLock()
        self.stats = parent.stats if parent else Counter()
        self.check = check or (lambda: None)
        self.max_requests = max_requests
        self.transport = None
        self.cache, self.children = OrderedDict(), []
        self.configure(**options)

    def configure(self, base_url='', timeout=15, retries=2, rate_limit=5, headers=None, *,
                  connect_timeout=10, max_bytes=10_000_000, cookies=False, allowed_hosts=None,
                  cache_size=64, on_request=None, on_response=None):
        if self.transport or self.children or self.cache:
            raise ValueError('Configure HTTP before use')
        if not 0 < timeout <= 86400 or not 0 <= retries <= 10 or max_bytes < 1 or cache_size < 1:
            raise ValueError('Invalid HTTP limits')
        if cookies and (self.snapshots.recording or self.snapshots.replaying):
            raise SnapshotError('Use a stateless client for public snapshots')
        self.base, self.timeout, self.retries = base_url, timeout, retries
        self.headers = CaseInsensitiveDict({'User-Agent': 'Coursail/0.2'})
        self.headers.update(headers or {})
        self.allowed = None if allowed_hosts is None else {host.lower() for host in allowed_hosts}
        self.max_bytes, self.cache_size = max_bytes, cache_size
        self.rate, self.connect, self.cookies = rate_limit, connect_timeout, cookies
        self.before, self.after = on_request, on_response
        return self

    def client(self, **options):
        options.setdefault('allowed_hosts', self.allowed)
        options['rate_limit'] = min(self.rate, options.get('rate_limit',self.rate))
        options['max_bytes'] = min(self.max_bytes, options.get('max_bytes',self.max_bytes))
        options.setdefault('base_url', self.base)
        child = Http(snapshots=self.snapshots, max_requests=self.max_requests, check=self.check,
                     parent=self, **options)
        with self.lock:
            self.children.append(child)
        return child

    def session(self, **options):
        return self.client(cookies=True, **options)

    def get(self, url, **kwargs):
        return self.request('GET', url, **kwargs)

    def post(self, url, **kwargs):
        return self.request('POST', url, **kwargs)

    def put(self, url, **kwargs):
        return self.request('PUT', url, **kwargs)

    def patch(self, url, **kwargs):
        return self.request('PATCH', url, **kwargs)

    def delete(self, url, **kwargs):
        return self.request('DELETE', url, **kwargs)

    def request(self, method, url, **options):
        return self._request(method, url, None, **options)

    def _request(self, method, url, destination, *, params=None, headers=None, json=None, data=None, files=None,
                 cache=False, timeout=None, max_bytes=None, redirects=0, retries=None, raise_for_status=True):
        self.check()
        method = method.upper()
        if method not in {'HEAD','GET','POST','PATCH','PUT','DELETE','OPTIONS'}:
            raise ValueError('Unsupported method')
        if not 0 <= redirects <= 10 or retries is not None and not 0 <= retries <= 10:
            raise ValueError('Invalid redirects or retries')
        merged = self.headers.copy()
        merged.update(headers or {})
        req = requests.Request(method, urljoin(self.base, url), params=params, headers=merged,
                               json=json, data=data, files=files).prepare()
        if self.before:
            self.before(req)
        if self.snapshots.recording or self.snapshots.replaying:
            if method != 'GET' or req.body is not None or redirects:
                raise SnapshotError('Snapshot mode supports only public GET without redirects')
        if cache and (self.cookies or method != 'GET' or req.body is not None or
                      any(k in req.headers for k in ('Authorization', 'Cookie'))):
            raise ValueError('Cache only stateless public GETs')
        limit = self.max_bytes if max_bytes is None else min(self.max_bytes, max_bytes)
        if limit <= 0:
            raise ValueError('max_bytes must be positive')
        key = (req.url, tuple(sorted(req.headers.items())), redirects, limit, raise_for_status)
        if cache:
            with self.lock:
                prior = self.cache.get(key)
                if prior is None:
                    self.cache[key] = future = Future()
                else:
                    self.stats['cache_hits'] += 1
                    self.cache.move_to_end(key)
            if prior:
                return prior.result()
        try:
            self._allow(req.url)
            if self.snapshots.replaying:
                response = self.snapshots.lookup(req.url, method=method, headers=req.headers)
                response.__class__ = Response
                if len(response.content) > limit:
                    raise ValueError('Response exceeded max_bytes')
                with self.lock:
                    self.stats['replayed'] += 1
            else:
                attempts = (self.retries if method in ('HEAD','GET') else 0) if retries is None else retries
                history = []
                while True:
                    response = self._fetch(req, timeout if timeout is not None else self.timeout, limit, attempts, destination)
                    if not response.is_redirect:
                        break
                    if len(history) == redirects or method not in ('GET','HEAD'):
                        raise RequestError('Redirect disallowed or limit reached', response=response)
                    target = urljoin(req.url, response.headers['Location'])
                    if urlsplit(target)[:2] != urlsplit(req.url)[:2]:
                        raise RequestError('Cross-origin redirects require an explicit request', response=response)
                    history.append(response)
                    req = requests.Request(method, target, headers=merged).prepare()
                response.history = history
                if self.snapshots.recording:
                    self.snapshots.save(response)
            if self.after:
                self.after(response)
            if raise_for_status and response.status_code >= 400:
                raise RequestError(f'HTTP {response.status_code}', response=response)
            if cache:
                future.set_result(response)
                with self.lock:
                    while len(self.cache) > self.cache_size:
                        self.cache.popitem(last=False)
            return response
        except BaseException as exc:
            if cache:
                future.set_exception(exc)
                with self.lock:
                    if self.cache.get(key) is future:
                        del self.cache[key]
            raise

    def _allow(self, url):
        host = urlsplit(url).hostname
        client = self
        while client:
            if client.allowed is not None and host not in client.allowed:
                raise RequestError('Host not in allowed_hosts')
            client = client.parent

    def _transport(self):
        if self.transport is None:
            parent = self.parent._transport() if self.parent else None
            self.transport = Transport(min(self.rate,self.parent.rate) if parent else self.rate,
                                       self.connect, self.cookies, parent)
        return self.transport

    def _fetch(self, req, timeout, limit, retries, destination):
        body = req.body or b''
        if isinstance(body, str):
            body = body.encode()
        if not isinstance(body, bytes):
            raise TypeError('Use a bytes body, JSON, form or files')
        headers = {k: v for k,v in req.headers.items() if k.lower() not in ('content-length','transfer-encoding','host')}
        for attempt in range(retries+1):
            self.check()
            with self.lock:
                if self.max_requests is not None and self.stats['requests'] >= self.max_requests:
                    raise RequestError('Request budget exhausted')
                transport = self._transport()
                self.stats['requests'] += 1
                self.stats['retries'] += int(attempt>0)
                self.stats['inflight'] += 1
            begin = time.monotonic()
            code = None
            delay = 0.2 * 2**attempt
            try:
                code, fields, content, size = transport.request(req.method, req.url, headers, body, timeout, limit, destination)
                response = Response()
                response.request, response.url = req, req.url
                response.status_code, response.headers = code, CaseInsensitiveDict(fields)
                response._content, response._content_consumed = bytes(content), True
                response.encoding = requests.utils.get_encoding_from_headers(response.headers)
                with self.lock:
                    self.stats[str(code)] += 1
                    self.stats['bytes'] += size
                if code not in (408,429,500,502,503,504) or attempt == retries:
                    return response
                value = response.headers.get('Retry-After','')
                if value and (not value.isdecimal() or int(value)>60):
                    return response
                delay = max(delay, int(value or 0))
            except (TimeoutError, ConnectionError) as exc:
                with self.lock:
                    self.stats['errors'] += 1
                if attempt == retries:
                    raise RequestError(str(exc)) from exc
            finally:
                duration = round((time.monotonic()-begin)*1000)
                with self.lock:
                    self.stats['inflight'] -= 1
                    self.stats['duration_ms'] += duration
                if self.emit:
                    self.emit('http.attempt', method=req.method, host=urlsplit(req.url).hostname,
                              status=code, duration_ms=duration, attempt=attempt+1)
            time.sleep(delay)

    def download(self, url, path, *, sha256=None, **options):
        if self.snapshots.recording or self.snapshots.replaying or options.get('cache'):
            raise ValueError('Use get() for cached or recorded downloads')
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
        try:
            response = self._request('GET', url, tmp, **options)
            if not 200 <= response.status_code < 300:
                raise RequestError('Download failed', response=response)
            if sha256:
                with tmp.open('rb') as stream:
                    if hashlib.file_digest(stream, 'sha256').hexdigest() != sha256.lower():
                        raise ValueError('Download checksum mismatch')
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        return path

    def close(self):
        for child in self.children:
            child.close()
        self.children.clear()
        self.cache.clear()
        self.transport = None
