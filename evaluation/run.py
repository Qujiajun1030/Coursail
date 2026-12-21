"""Run single-file collectors against identical local fixtures. CPython 3.11+."""
import argparse
from collections import Counter
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import threading


HERE = Path(__file__).resolve().parent
SOLUTIONS = {
    'stdlib': HERE / 'stdlib_solution.py',
    'coursail': HERE / 'coursail_solution.py',
    'scrapy': HERE / 'scrapy_solution.py',
}


def fixture(seed):
    rng = random.Random(seed)
    ids = rng.sample(range(100, 999), 5)
    titles = ['Tide & Time', '山海日记', 'Ocean atlas', '零点', 'Small <boats>']
    stocks = [3, 0, 7, 1, 2]
    prices = [rng.randrange(100, 10000) for _ in ids]
    prices[3] = 0
    details = [f'/stock/{i}.json' for i in ids]
    paths = [f'/shelf/?page={n}' for n in rng.sample(range(1, 100), 2)]
    routes = {}
    for number, positions in enumerate(((0, 1, 2), (2, 3, 4))):
        tags = ['<!doctype html><meta charset="utf-8"><a href="/help">Help</a>']
        for p in positions:
            tags.append(f'<article data-id="{ids[p]}"><h2>  <em>{escape(titles[p])}</em> </h2>'
                        f'<a class="stock" href="..{details[p]}">Stock</a></article>')
        if number == 0:
            tags.append(f'<a rel="next" href="{paths[1].removeprefix("/shelf/")}">Next</a>')
        routes[paths[number]] = ('text/html', '\n'.join(tags).encode())
    expected = []
    for i, title, path, stock, price in zip(ids, titles, details, stocks, prices):
        payload = {'id': i, 'offer': {'stock': stock, 'price_cents': price}}
        routes[path] = ('application/json', json.dumps(payload).encode())
        if stock > 0:
            expected.append({'id': i, 'title': title, 'stock': stock, 'price_cents': price})
    expected.sort(key=lambda row: row['id'])
    return paths[0], routes, expected


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def parse_request(self):
        if not super().parse_request():
            return False
        key = self.path if self.command == 'GET' else f'{self.command} {self.path}'
        with self.server.lock:
            self.server.hits.append(key)
        return True

    def do_GET(self):
        if self.path not in self.server.routes:
            self.send_error(404)
            return
        content_type, body = self.server.routes[self.path]
        self.send_response(200)
        self.send_header('Content-Type', content_type + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def canonical(row):
    # Distinguish JSON numbers, booleans and strings even when Python equates them.
    return json.dumps(row, sort_keys=True, ensure_ascii=False, allow_nan=False)


def grade(output, expected):
    rows = json.loads(output.read_text(encoding='utf-8'))
    if not isinstance(rows, list):
        raise ValueError('Expected one JSON array')
    actual = [canonical(row) for row in rows]
    wanted = [canonical(row) for row in expected]
    correct = sum((Counter(actual) & Counter(wanted)).values())
    return {'correct_rows': correct, 'output_rows': len(rows), 'exact': actual == wanted}


def evaluate(name, source, seed):
    code = source.read_bytes()
    result = {'name': name, 'bytes': len(code),
              'nonblank_lines': sum(bool(line.strip()) for line in code.splitlines())}
    if source == SOLUTIONS['scrapy'] and find_spec('scrapy') is None:
        return dict(result, status='untested', reason='Scrapy is not installed')
    start, routes, expected = fixture(seed)
    result.update(expected_rows=len(expected), minimum_requests=len(routes), exact=False)
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith('_proxy')}
    env.update(NO_PROXY='*', no_proxy='*')
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        work = Path(tmp)
        (work / 'solution.py').write_bytes(code)
        output = work / 'rows.json'
        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            server.lock = threading.Lock()
            server.hits = []
            server.routes = routes
            url = f'http://127.0.0.1:{server.server_port}{start}'
            thread = threading.Thread(target=partial(server.serve_forever, poll_interval=0.05))
            thread.start()
            try:
                proc = subprocess.run(
                    [sys.executable, '-I', '-B', '-X', 'utf8', str(HERE / 'worker.py'), url, str(output)],
                    cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
                )
                if proc.returncode:
                    result['error'] = proc.stderr.decode('utf-8', 'replace')[-1000:] or f'exit {proc.returncode}'
                else:
                    result.update(grade(output, expected))
            except (subprocess.TimeoutExpired, OSError, ValueError) as error:
                result['error'] = str(error)
            finally:
                server.shutdown()
                thread.join()
            with server.lock:
                hits = Counter(server.hits)
    result.update(requests=hits.total(), distinct=len(hits), unexpected=sorted(hits.keys() - routes.keys()))
    result['status'] = 'pass' if result['exact'] and hits.keys() == routes.keys() else 'fail'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('solutions', nargs='*', help='stdlib, coursail, scrapy or trusted .py paths')
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    results = []
    for name in args.solutions or SOLUTIONS:
        source = SOLUTIONS.get(name, Path(name).resolve())
        if source.suffix != '.py' or not source.is_file():
            parser.error(f'Expected a Python file or known solution, got {name!r}')
        results.append(evaluate(name, source, args.seed))
    print(json.dumps({'seed': args.seed, 'results': results}, indent=2))
    return int(any(row['status'] == 'fail' for row in results)
               or all(row['status'] == 'untested' for row in results))


if __name__ == '__main__':
    raise SystemExit(main())
