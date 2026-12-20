"""Explicit public GET snapshots and per-run capability descriptions."""
import base64
import binascii
import hashlib
import inspect
import json
import os
import re
import threading
import uuid
from copy import deepcopy
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from requests import PreparedRequest, Response
from requests.structures import CaseInsensitiveDict


class SnapshotError(RuntimeError):
    """Rejected, corrupt, or oversized snapshot. Never fall back to the network."""
    retryable = False


class SnapshotMiss(SnapshotError):
    """No exact offline match."""


_PRIVATE = re.compile(r'auth|cookie|password|passwd|token|secret|signature|session|credential|'
                      r'(^|[-_])(key|sig|jwt|sid|pwd|csrf|xsrf|api[-_]?key)([-_]|$)', re.I)
_KEEP = ('Content-Type', 'Content-Language')


def _public_get(url, method, headers):
    if not isinstance(method, str) or method.upper() != 'GET':
        raise SnapshotError('Snapshots support public GET only')
    if not isinstance(url, str) or not url or any(c.isspace() for c in url):
        raise SnapshotError('Use a fully prepared HTTP(S) URL')
    try:
        parts = urlsplit(url)
        if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None:
            raise SnapshotError('Expected a public HTTP(S) URL without user information')
        if any(_PRIVATE.search(k) for k, _ in parse_qsl(parts.query, keep_blank_values=True)):
            raise SnapshotError('Refusing a potentially sensitive query parameter')
    except ValueError:
        raise SnapshotError('Invalid request URL') from None
    if any(_PRIVATE.search(k) for k in (headers or {})):
        raise SnapshotError('Refusing a potentially sensitive request header')
    # Do not include the URL, its query, or the request headers in the recording.
    return hashlib.sha256(url.encode('utf-8')).hexdigest()


class Snapshots:
    """One exact-URL fixture per file. No network client or fallback path."""
    def __init__(self, *, record=None, replay=None, max_bytes=2_000_000):
        if record is not None and replay is not None:
            raise ValueError('Choose recording or replay, not both')
        if type(max_bytes) is not int or max_bytes <= 0:
            raise ValueError('max_bytes must be a positive integer')
        self.max_bytes = max_bytes
        self.recording, self.replaying = record is not None, replay is not None
        self.root = Path(record if self.recording else replay).resolve() if self.recording or self.replaying else None
        if self.recording:
            self.root.mkdir(parents=True, exist_ok=True)
        self._file_limit = 4 * ((max_bytes + 2) // 3) + 8192

    @staticmethod
    def validate(request):
        """Check the prepared request after hooks and before any network activity."""
        _public_get(request.url, request.method, request.headers)
        if request.body is not None:
            raise SnapshotError('Snapshot GET must not contain a body')

    def save(self, response, *, url=None, method=None, headers=None):
        if not self.recording:
            raise SnapshotError('Recording is disabled')
        request = getattr(response, 'request', None)
        url = url or getattr(request, 'url', None) or response.url
        key = _public_get(url, method or getattr(request, 'method', None), headers)
        if request is not None:
            self.validate(request)
            if request.url != url:
                raise SnapshotError('GET URL mismatch')
        if response.history or (response.url and response.url != url) or response.is_redirect:
            raise SnapshotError('Redirects cannot be replayed as an exact URL')
        control = response.headers.get('Cache-Control', '').lower()
        if 'private' in control or 'no-store' in control:
            raise SnapshotError('Refusing a private or no-store response')
        body = response.content or b''
        if len(body) > self.max_bytes:
            raise SnapshotError('Response exceeds snapshot max_bytes')
        # requests already decoded transfer/compression; never restore those headers.
        entry = {'version': 1, 'key': key, 'status': response.status_code,
                 'headers': {k: response.headers[k] for k in _KEEP if k in response.headers},
                 'encoding': response.encoding, 'body': base64.b64encode(body).decode('ascii')}
        raw = json.dumps(entry, separators=(',', ':')).encode()
        if len(raw) > self._file_limit:
            raise SnapshotError('Snapshot metadata exceeds file limit')
        dest = self.root / (key + '.json')
        tmp = dest.with_suffix('.' + uuid.uuid4().hex + '.tmp')
        try:
            with tmp.open('xb') as stream:
                stream.write(raw)
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)
        return dest

    def lookup(self, url, *, method='GET', headers=None):
        if not self.replaying:
            raise SnapshotError('Replay is disabled')
        key = _public_get(url, method, headers)
        try:
            with (self.root / (key + '.json')).open('rb') as stream:
                raw = stream.read(self._file_limit + 1)
        except FileNotFoundError:
            raise SnapshotMiss(f'No offline snapshot for GET [{key[:12]}]') from None
        if len(raw) > self._file_limit:
            raise SnapshotError('Snapshot file exceeds size limit')
        try:
            obj = json.loads(raw)
            if obj['version'] != 1 or obj['key'] != key:
                raise SnapshotError('Snapshot version or URL fingerprint mismatch')
            status, stored, encoding = obj['status'], obj['headers'], obj['encoding']
            if (type(status) is not int or not 100 <= status <= 599 or not isinstance(stored, dict)
                    or any(k not in _KEEP or not isinstance(v, str) for k, v in stored.items())
                    or (encoding is not None and not isinstance(encoding, str))):
                raise SnapshotError('Invalid snapshot metadata')
            body = base64.b64decode(obj['body'], validate=True)
        except (ValueError, KeyError, TypeError, binascii.Error):
            raise SnapshotError('Malformed snapshot') from None
        if len(body) > self.max_bytes:
            raise SnapshotError('Response exceeds snapshot max_bytes')
        response = Response()
        response.status_code, response.url = status, url
        response.headers, response.encoding = CaseInsensitiveDict(stored), encoding
        response._content, response._content_consumed = body, True
        response.request = PreparedRequest()
        response.request.method, response.request.url = 'GET', url
        response.request.headers = CaseInsensitiveDict()
        return response


def _methods(capability, methods):
    if methods is None:
        methods = [name for name, member in inspect.getmembers_static(type(capability))
                   if not name.startswith('_') and name != 'close'
                   and (inspect.isroutine(member) or isinstance(member, (staticmethod, classmethod)))]
    if isinstance(methods, dict):
        # Make the descriptor independent of caller mutation; reject non-JSON metadata.
        return json.loads(json.dumps(methods, allow_nan=False))
    if isinstance(methods, str):
        raise TypeError('Pass a list of method names or a JSON metadata mapping')
    result = {}
    for name in methods:
        if not isinstance(name, str) or name.startswith('_'):
            raise ValueError('Expected public method names')
        fn = getattr(capability, name)
        if not callable(fn):
            raise TypeError(f'{name} is not callable')
        try:
            params = inspect.signature(fn).parameters.values()
        except (TypeError, ValueError):
            result[name] = {'parameters': None}
        else:
            result[name] = {'parameters': [dict(name=p.name, kind=p.kind.name,
                required=p.default is inspect.Parameter.empty and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD))
                for p in params]}
    return result


class Registry:
    """Per-run registry. Registration transfers close ownership until shutdown."""
    def __init__(self):
        self._entries = {}
        self._lock = threading.RLock()
        self._closed = False

    def register(self, name, capability, *, description='', methods=None):
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z][\w.-]*', name):
            raise ValueError('Invalid capability name')
        if not isinstance(description, str):
            raise TypeError('description must be a string')
        with self._lock:
            if self._closed:
                raise RuntimeError('Registry is closed')
            if name in self._entries:
                raise ValueError(f'Duplicate capability: {name}')
            self._entries[name] = (capability, dict(name=name, description=description,
                                                     methods=_methods(capability, methods)))
        return capability

    def get(self, name):
        with self._lock:
            return self._entries[name][0]

    def describe(self, name):
        with self._lock:
            return deepcopy(self._entries[name][1])

    def discover(self):
        with self._lock:
            return [self.describe(name) for name in self._entries]

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            entries, self._entries = self._entries, {}
        seen, errors = set(), []
        for obj, _ in reversed(entries.values()):
            if id(obj) in seen:
                continue
            seen.add(id(obj))
            try:
                close = getattr(obj, 'close', None)
                if callable(close):
                    close()
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise ExceptionGroup('Capability shutdown failed', errors)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
