"""Local, deterministic collection fixture and machine-readable acceptance checks."""
import argparse
import json
import tempfile
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from coursail import Runtime


def exercise(root, pages):
    calls = Counter()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            calls[self.path] += 1
            kind, value = self.path.strip('/').split('/')
            i = int(value)
            if kind == 'list':
                body = ''.join(f'<a class="book" href="/book/{n}">{n}</a>' for n in (i*2, i*2+1, i*2))
                if i+1 < pages:
                    body += f'<a rel="next" href="/list/{i+1}">next</a>'
            elif kind == 'book':
                body = f'<h1>Book {i}</h1>'
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(body.encode())

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        base = f'http://127.0.0.1:{server.server_port}'
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            summary = []
            for index in range(2):
                calls.clear()
                with Runtime('benchmark', root=root, concurrency=4) as run:
                    books = run.dataset('books', schema={'id':int, 'title':str}, required=['title'])
                    http = run.http.configure(base_url=base, allowed_hosts=['127.0.0.1'], rate_limit=500)

                    @run.worker
                    def detail(pair):
                        i, url = pair
                        with run.span('fetch_book'):
                            title = http.get(url).xpath('//h1').text()
                            books.put({'id':i,'title':title})

                    def listing(path):
                        doc = http.get(path).css('body')
                        for link in doc.css('a.book'):
                            i = int(link.text())
                            if not books.exists(i):
                                run.submit(detail,[i,link.urljoin(link.attr('href'))],key=i)
                        if next_page := doc.css('a[rel=next]').attr('href'):
                            run.submit(listing,next_page)

                    run.start(listing,'/list/0')
                    if {row['id']:row['title'] for row in books} != {i:f'Book {i}' for i in range(pages*2)}:
                        raise AssertionError('Missing or incorrect book records')
                expected = pages*2 if index == 0 else 0
                if run.report['status'] != 'succeeded' or run.report['exported']['books'] != expected:
                    raise AssertionError(run.report)
                if sum(calls.values()) != pages + expected:
                    raise AssertionError('Unexpected extra HTTP requests')
                summary.append(dict(requests=sum(calls.values()), inserted=expected, ms=run.report['duration_ms']))
            return summary
        finally:
            server.shutdown()
            thread.join()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--pages', type=int, default=100)
    parser.add_argument('--jobs', type=int, default=0, help='Also exercise N SQLite-backed jobs without HTTP')
    args = parser.parse_args()
    if args.pages < 1 or args.jobs < 0:
        parser.error('Expected positive pages and nonnegative jobs')
    with tempfile.TemporaryDirectory(dir='.') as folder:
        result = {'pages':args.pages,'runs':exercise(Path(folder),args.pages)}
        if args.jobs:
            start = time.monotonic()
            with Runtime('load',root=folder,concurrency=16) as run:
                rows = run.dataset('data')
                @run.worker
                def save(i):
                    rows.put({'id':i})
                def seed(offset):
                    for i in range(offset, min(args.jobs,offset+1000)):
                        run.submit(save,i)
                    if offset+1000 < args.jobs:
                        run.submit(seed,offset+1000)
                run.start(seed,0)
                if rows.count()!=args.jobs:
                    raise AssertionError(run.stats())
            result['load'] = dict(records=args.jobs,seconds=round(time.monotonic()-start,3))
        print(json.dumps(result))
