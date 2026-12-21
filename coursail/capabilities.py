"""Requests-compatible preparation and response parsing over the Rust transport."""
import os
import hashlib
import tempfile
import threading
import time
from collections import Counter, OrderedDict
from concurrent.futures import Future
from copy import deepcopy
from datetime import timedelta
from email.utils import parsedate_to_datetime
from http import HTTPStatus
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from requests.structures import CaseInsensitiveDict

from . import __version__
from ._native import Transport
from .formats import parse
from .inspection import Snapshots, SnapshotError


class RequestError(requests.RequestException):
    # HTTP retries have already been applied. Do not replay the entire worker.
    retryable = False


class HTTPError(RequestError, requests.HTTPError):
    pass


class RequestTimeout(RequestError, requests.Timeout):
    pass


class ConnectionFailure(RequestError, requests.ConnectionError):
    pass


class RedirectError(RequestError, requests.TooManyRedirects):
    pass


def _number(value, minimum, maximum=86400):
    return type(value) in (int, float) and minimum <= value <= maximum


def _count(value):
    return type(value) is int and 0 <= value <= 10


def _retry_after(value):
    """None: do not retry rather than ignore a long or invalid Retry-After."""
    if not value:
        return 0
    try:
        if value.isdecimal():
            seconds = int(value)
        else:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                return None
            seconds = max(0, date.timestamp() - time.time())
    except (ValueError, OverflowError, OSError, TypeError):
        return None
    return seconds if seconds <= 60 else None


def _cacheable(response):
    control = response.headers.get('Cache-Control', '').lower()
    return (200 <= response.status_code < 300 and not response.history
            and 'Set-Cookie' not in response.headers and response.headers.get('Vary') != '*'
            and not any(d in control for d in ('private', 'no-store', 'no-cache', 'max-age=0')))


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
        if max_requests is not None and (type(max_requests) is not int or max_requests < 0):
            raise ValueError('max_requests must be a nonnegative integer')
        self._closed = False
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
        if (not _number(timeout, .001) or not _number(connect_timeout, .001)
                or not _number(rate_limit, .001, 100000) or not _count(retries)
                or type(max_bytes) is not int or max_bytes < 1 or type(cache_size) is not int or cache_size < 1):
            raise ValueError('Invalid HTTP limits')
        if any(h is not None and not callable(h) for h in (on_request, on_response)):
            raise TypeError('HTTP hooks must be callable')
        if isinstance(allowed_hosts, str):
            allowed_hosts = [allowed_hosts]
        if cookies and (self.snapshots.recording or self.snapshots.replaying):
            raise SnapshotError('Use a stateless client for public snapshots')
        self.base, self.timeout, self.retries = base_url, timeout, retries
        self.headers = CaseInsensitiveDict({'User-Agent': f'Coursail/{__version__}'})
        self.headers.update(headers or {})
        self.allowed = None if allowed_hosts is None else {host.lower() for host in allowed_hosts}
        self.max_bytes, self.cache_size = max_bytes, cache_size
        self.rate, self.connect, self.cookies = rate_limit, connect_timeout, cookies
        self.before, self.after = on_request, on_response
        return self

    def client(self, **options):
        if self._closed:
            raise RuntimeError('HTTP client is closed')
        options.setdefault('allowed_hosts', self.allowed)
        options['rate_limit'] = min(self.rate, options.get('rate_limit',self.rate))
        options['max_bytes'] = min(self.max_bytes, options.get('max_bytes',self.max_bytes))
        options.setdefault('base_url', self.base)
        options.setdefault('timeout', self.timeout)
        options.setdefault('connect_timeout', self.connect)
        options.setdefault('retries', self.retries)
        options.setdefault('cache_size', self.cache_size)
        child = Http(snapshots=self.snapshots, max_requests=self.max_requests, check=self.check,
                     parent=self, **options)
        with self.lock:
            self.children.append(child)
        return child

    def session(self, **options):
        return self.client(cookies=True, **options)

    def get(self, url, **kwargs):
        return self.request('GET', url, **kwargs)

    def head(self, url, **kwargs):
        return self.request('HEAD', url, **kwargs)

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
        if self._closed:
            raise RuntimeError('HTTP client is closed')
        self.check()
        method = method.upper()
        if method not in {'HEAD','GET','POST','PATCH','PUT','DELETE','OPTIONS'}:
            raise ValueError('Unsupported method')
        if not _count(redirects) or retries is not None and not _count(retries):
            raise ValueError('Invalid redirects or retries')
        timeout = self.timeout if timeout is None else timeout
        if not _number(timeout, .001):
            raise ValueError('timeout must be 0.001..86400 seconds')
        if max_bytes is not None and (type(max_bytes) is not int or max_bytes <= 0):
            raise ValueError('max_bytes must be a positive integer')
        merged = self.headers.copy()
        merged.update(headers or {})
        req = requests.Request(method, urljoin(self.base, url), params=params, headers=merged,
                               json=json, data=data, files=files).prepare()
        if self.before:
            self.before(req)
        if req.method != method:
            raise ValueError('on_request cannot change the HTTP method')
        self._allow(req.url)
        if self.snapshots.recording or self.snapshots.replaying:
            self.snapshots.validate(req)
            if redirects:
                raise SnapshotError('Snapshots do not support redirects')
        if cache:
            try:
                self.snapshots.validate(req)
            except SnapshotError as exc:
                raise ValueError('Cache only stateless public GETs') from exc
            if self.cookies:
                raise ValueError('Cache only stateless public GETs')
            control = req.headers.get('Cache-Control', '').lower()
            cache = not any(d in control for d in ('no-store','no-cache','private','max-age=0'))
        limit = self.max_bytes if max_bytes is None else min(self.max_bytes, max_bytes)
        attempts = (self.retries if method in ('HEAD','GET') else 0) if retries is None else retries
        if cache:
            response = self._cached(req, timeout, limit, attempts, redirects)
        else:
            response = self._send(req, timeout, limit, attempts, redirects, destination)
        if self.after:
            self.after(response)
        if raise_for_status and response.status_code >= 400:
            raise HTTPError(f'HTTP {response.status_code} {response.reason or ""} ({method} {urlsplit(req.url).hostname})',
                            response=response)
        return response

    def _cached(self, req, timeout, limit, attempts, redirects):
        key = (req.url, tuple(sorted(req.headers.items())), redirects, limit, timeout, attempts)
        with self.lock:
            prior = self.cache.get(key)
            if prior is None:
                self.cache[key] = future = Future()
            else:
                self.cache.move_to_end(key)
        if prior:
            cached = prior.result()
            if cached is None:  # A private response cannot be shared even with concurrent waiters.
                return self._send(req, timeout, limit, attempts, redirects, None)
            with self.lock:
                self.stats['cache_hits'] += 1
            return deepcopy(cached)
        try:
            response = self._send(req, timeout, limit, attempts, redirects, None)
            cached = deepcopy(response) if _cacheable(response) else None
        except BaseException as exc:
            future.set_exception(exc)
            with self.lock:
                if self.cache.get(key) is future:
                    del self.cache[key]
            raise
        future.set_result(cached)
        with self.lock:
            if cached is None and self.cache.get(key) is future:
                del self.cache[key]
            while len(self.cache) > self.cache_size:
                self.cache.popitem(last=False)
        return response

    def _send(self, req, timeout, limit, attempts, redirects, destination):
        if self.snapshots.replaying:
            response = self.snapshots.lookup(req.url, method=req.method, headers=req.headers)
            response.__class__ = Response
            response.request = req
            if len(response.content) > limit:
                raise ValueError('Response exceeded max_bytes')
            with self.lock:
                self.stats['replayed'] += 1
            return response
        history = []
        while True:
            response = self._fetch(req, timeout, limit, attempts, destination)
            if not response.is_redirect:
                break
            if len(history) == redirects or req.method not in ('GET','HEAD'):
                raise RedirectError('Redirect disallowed or limit reached', response=response)
            target = urljoin(req.url, response.headers['Location'])
            if urlsplit(target)[:2] != urlsplit(req.url)[:2]:
                raise RedirectError('Cross-origin redirects require an explicit request', response=response)
            history.append(response)
            req = requests.Request(req.method, target, headers=req.headers).prepare()
            self._allow(req.url)
        response.history = history
        if self.snapshots.recording:
            self.snapshots.save(response)
        return response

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
                response.elapsed = timedelta(seconds=time.monotonic()-begin)
                try:
                    response.reason = HTTPStatus(code).phrase
                except ValueError:
                    response.reason = ''
                controls = [v for name,v in fields if name.lower() == 'cache-control']
                if controls:
                    response.headers['Cache-Control'] = ', '.join(controls)
                response._content, response._content_consumed = bytes(content), True
                response.encoding = requests.utils.get_encoding_from_headers(response.headers)
                with self.lock:
                    self.stats[str(code)] += 1
                    self.stats['bytes'] += size
                if code not in (408,429,500,502,503,504) or attempt == retries:
                    return response
                value = _retry_after(response.headers.get('Retry-After',''))
                if value is None:
                    return response
                delay = max(delay, value)
            except (TimeoutError, ConnectionError) as exc:
                with self.lock:
                    self.stats['errors'] += 1
                if attempt == retries:
                    kind = RequestTimeout if isinstance(exc, TimeoutError) else ConnectionFailure
                    detail = f'timeout ({timeout}s limit)' if kind is RequestTimeout else 'connection failed'
                    raise kind(f'{req.method} {urlsplit(req.url).hostname}: {detail} after {attempt+1} attempt(s)',
                               request=req) from exc
            finally:
                duration = round((time.monotonic()-begin)*1000)
                with self.lock:
                    self.stats['inflight'] -= 1
                    self.stats['duration_ms'] += duration
                if self.emit:
                    self.emit('http.attempt', method=req.method, host=urlsplit(req.url).hostname,
                              status=code, duration_ms=duration, attempt=attempt+1)
            # Don't wait for a retry which would exceed the shared request budget.
            with self.lock:
                if self.max_requests is not None and self.stats['requests'] >= self.max_requests:
                    raise RequestError('Request budget exhausted', request=req)
            # Honour cooperative cancellation during long server backoffs.
            while delay > 0:
                self.check()
                time.sleep(min(.25, delay))
                delay -= .25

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

    def __enter__(self):
        if self._closed:
            raise RuntimeError('HTTP client is closed')
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self._closed = True
        for child in self.children:
            child.close()
        self.children.clear()
        self.cache.clear()
        self.transport = None
