import json
import shutil
import subprocess
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import Future
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests


class Http:
    def __init__(self):
        self.lock = threading.Lock()
        self.local = threading.local()
        self.clients, self.cache, self.next_at = [], {}, {}
        self.stats = Counter()
        self.configure()

    def configure(self, base_url='', timeout=15, retries=2, rate_limit=5, headers=None):
        if timeout <= 0 or retries < 0 or rate_limit <= 0 or self.clients:
            raise ValueError('Configure once before requesting; use positive timeout and rate_limit')
        self.base, self.timeout, self.retries = base_url, timeout, retries
        self.interval, self.headers = 1 / rate_limit, headers or {}
        return self

    def get(self, url, *, params=None, cache=False):
        url = requests.Request('GET', urljoin(self.base, url), params=params).prepare().url
        if not cache:
            return self._fetch(url)
        with self.lock:
            previous = self.cache.get(url)
            if previous is None:
                self.cache[url] = future = Future()
            else:
                self.stats['cache_hits'] += 1
        if previous is not None:
            return previous.result()
        try:
            future.set_result(self._fetch(url))
        except BaseException as exc:
            future.set_exception(exc)
            with self.lock:
                self.cache.pop(url)
            raise
        return future.result()

    def _fetch(self, url):
        host = urlsplit(url).hostname
        if not hasattr(self.local, 'client'):
            self.local.client = requests.Session()
            with self.lock:
                self.clients.append(self.local.client)
        for attempt in range(self.retries + 1):
            with self.lock:
                now = time.monotonic()
                slot = max(now, self.next_at.get(host, 0))
                self.next_at[host] = slot + self.interval
            time.sleep(slot - now)
            with self.lock:
                self.stats['requests'] += 1
                self.stats['retries'] += int(attempt > 0)
            try:
                r = self.local.client.get(url, headers=self.headers, timeout=self.timeout, allow_redirects=False)
                with self.lock:
                    self.stats[str(r.status_code)] += 1
                    self.stats['bytes'] += len(r.content)
                if r.is_redirect:
                    raise requests.HTTPError('Explicit redirect handling required', response=r)
                r.raise_for_status()
                return r
            except requests.HTTPError as exc:
                if exc.response.status_code not in (408, 429, 500, 502, 503, 504) or attempt == self.retries:
                    raise
                delay = exc.response.headers.get('Retry-After', '')
                if delay and (not delay.isdecimal() or int(delay) > 60):
                    raise
                time.sleep(max(int(delay or 0), 0.2 * 2**attempt))
            except (requests.Timeout, requests.ConnectionError):
                if attempt == self.retries:
                    raise
                time.sleep(0.2 * 2**attempt)

    def close(self):
        for client in self.clients:
            client.close()


class Bridge:
    def __init__(self):
        self.calls = 0
        self.lock = threading.Lock()

    def load(self, path, timeout=10):
        module = Path(path).resolve(strict=True)
        node = shutil.which('node')
        if not node:
            raise RuntimeError('Node.js is required for JS modules')
        bridge = self

        class Module:
            def __getattr__(self, name):
                def call(*args):
                    with bridge.lock:
                        bridge.calls += 1
                    with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
                        src.write(json.dumps(args, allow_nan=False).encode())
                        src.seek(0)
                        subprocess.run([node, str(Path(__file__).with_name('invoke.cjs')), str(module), name],
                                       stdin=src, stdout=dst, check=True, timeout=timeout)
                        dst.seek(0)
                        return json.load(dst)
                return call
        return Module()
