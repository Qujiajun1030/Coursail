# ⛵ Coursail · Developer guide

[Home](README.en.md) · [简体中文](GUIDE.md) · **English**

**Coursail is a capability-oriented data collection framework built around Rust and designed for AI agents.**

> Empower AI with capabilities, not constraints.

Write ordinary Python functions to decide what to collect and how. Combine HTTP requests, concurrent scheduling, JavaScript calls, and storage as needed. Coursail saves progress and reports which records changed and which jobs failed.

No Spider class or background service is required. A unit of work can fetch a listing page or combine results from several APIs. If the process stops, rerun the same script to pick up unfinished work.

**0.3** · [Node demo](demo.py) · [Hacker News example](hn.py) · [Agent guide](skills/coursail/SKILL.md) · [Recovery tests](test_reliability.py)

## 🚀 Run from source

Use standard CPython 3.11+. A [wheel](https://github.com/Qujiajun1030/Coursail/releases) needs no Rust compiler; run it outside the source tree. Source builds require stable Rust, a C compiler and linker, and on Linux, OpenSSL development files and pkg-config. The JavaScript example and full test suite need Node.js 20+. The CLI demo does not. Coursail is not on PyPI.

```sh
git clone https://github.com/Qujiajun1030/Coursail.git
cd Coursail
python -m pip install -r requirements.txt
python build.py
python -m coursail demo
python -m pip install -r requirements-formats.txt
python demo.py
python demo.py --add
python demo.py --add
python -m unittest -v
```

With fresh state, the three demo runs insert **3, 1, then 0** records. The catalogue is local; the asynchronous Node function is real. The HTTP tests use a loopback server. For a live example, `python hn.py` reads the first 100 positions on the Hacker News top list and looks up authors. Timestamps are Unix seconds. Respect the source's access rules.

## 🧩 Write a resumable collector

Save this in the repository root and run it twice. The first run writes three records. The next skips known IDs. No network or Node.js required.

```python
from coursail import Runtime

with Runtime('sample', version='1', concurrency=4, retries=1) as run:
    rows = run.dataset('rows', key='id', required=['name'])

    @run.worker
    def detail(i):
        rows.put({'id': i, 'name': f'item {i}'})

    def listing(_):
        for i in range(3):
            if not rows.exists(i):
                run.submit(detail, i)

    run.start(listing)

print(run.output, run.report)
```

## 🤖 API notes for agents

- **Execution.** One context is one run. Call `start(fn, value=None)` at most once; it blocks until the queue drains. The entry function registers automatically. Decorate other workers with `@run.worker`. Give each a unique name and one JSON argument (string object keys). Workers must be synchronous and return `None`, not generators or coroutines. For direct writes, use `rows.put` without `start`.
- **Scheduling.** `run.submit(fn, value, key=..., priority=0)` takes effect when the parent commits. Deduplication uses batch, function name, and key (default: entire input). Higher priority runs first. `run.skip(reason)` discards staged changes and marks the work skipped. `run.inc(name)` and `run.event(name, **fields)` record attempts immediately, even on rollback. Keep sensitive fields out of telemetry.
- **Records.** `rows.put(dict)` and `rows.extend(records)` require a non-null key and required fields. Canonical JSON comparison distinguishes inserts, updates, and unchanged records. Last commit wins for concurrent writes to the same key. `exists` sees committed records only. To detect updates, fetch known IDs again as in [hn.py](hn.py).
- **Cursors.** Read `run.cursor('since', default=0)` and stage `run.checkpoint('since', next_value)`. Use one sequential writer per cursor. A worker's records, cursor, child submissions, and completion marker commit together. Dispatching children does not mean they have finished. Split large inputs into pages: staged changes live in memory. Direct writes commit separately.
- **HTTP.** Use `run.http.configure(base_url='https://example.org/', allowed_hosts=['example.org'], retries=2, rate_limit=5)` before requesting. GET, POST, PUT, PATCH and DELETE are supported. GET/HEAD retry by default. Redirects are off unless explicitly allowed for same-origin GET/HEAD. Use `session()` for isolated cookies and `download(url, path, sha256=...)` for streamed files. Cache only public stateless GETs.
- **JavaScript.** `run.bridge.load('./parser.cjs').normalize(value)` uses a persistent Node process per runtime. Promises, binary data and batches are supported. Only load trusted local modules. See [bridge](docs/bridge.md).
- **Parse and export.** Use `response.css('h1').text()`, `response.xpath('//a/@href').all()`, `response.jsonpath('$.items[*]')` and `rows.export('all.csv')`. Excel and Parquet require optional dependencies. See [formats](docs/formats.md).
- **Trials.** `test=True` and `replay=directory` use a separate trial database. Defaults: 5 SDK network requests, 20 attempted record writes in committed buffers, 60 seconds cooperative time limit. These do not constrain external libraries. `record=directory` stores public GET bodies without automatic body redaction. Replay misses fail without live fallback. See [snapshots](docs/inspection.md).
- **Quality.** `run.dataset('articles', schema={'title':str}, required=['title'], min_records=1, on_invalid='isolate')` checks exported changes and stores rejected records locally. `skip` stores diagnostics only; default `raise` rolls back that work. Use zero as the minimum when unchanged runs are expected.
- **Operations.** Use `run.parallel.map` for bounded non-durable maps, `run.stats()` for live counts, `run.failures()` for diagnostics, `run.span('parse')` for timing, and `run.registry.discover()` for capability descriptions. Limit staged operations to `max_buffer` (default 10,000) per worker. Split larger inputs by page.

## 🔄 Recovery and reports

Back up `.flux` before upgrading. Rebuild with `python build.py`. The old `from flux import Runtime` import still works. On first use, older databases get a diagnostic column and a rejection table. For changing inputs, pass a stable `resume_key` to `run.start` and never reuse that key for unrelated queries.

State lives in `.flux/<name>/state.sqlite` under the working directory. Only one run may use that location at a time. After retries are exhausted, other work continues. With `resume=True` (default), the next invocation retries unfinished and failed work from the open batch. A successful batch closes; the next invocation starts a new one. Recovery checks the entry point, initial input, handler names, required fields, and `version`. Bump the version manually when logic changes. `resume=False` abandons pending work but keeps records and cursors. Change `root` or the name for full isolation.

Workers can run more than once. Atomicity covers internal SQLite writes, **not external side effects**. Each normal exit produces `runs/<id>/report.json`, `events.jsonl`, and one change file per dataset. A hard exit may leave no report. After recovery, JSONL includes changes across the batch (last record per key). `data` counts writes during this invocation; `exported` counts output rows. Check `status`, `work.failed`, `work.skipped`, and events. Verify source coverage separately. Old batches are not pruned automatically.

### Which records should I fetch?

| Goal | Strategy | Trade-off |
| --- | --- | --- |
| Discover new IDs | Check `rows.exists(id)` before submitting detail work | Saves requests but misses changes to known records |
| Track changes | Fetch details and write every record with the same key | Detects edits; unchanged rows stay out of the export |
| Continue an ordered feed | Persist a source-provided cursor alongside page records | Requires a stable cursor and a single writer |

To verify recovery locally, run `python -m unittest -v test_flux.Tests.test_hard_exit`. The test terminates a child process during item 2. Item 1 stays committed; item 2 runs again and dispatches item 3. The resumed run inserts two records, but the batch export contains all three.

### Troubleshooting

| Symptom | What to check |
| --- | --- |
| Native library missing | Run `python build.py` from the repository root, then restart Python. |
| Empty JSONL | Check `data`, `business`, and `work.failed` in the report. An empty change set can be correct. |
| Incompatible pending work | Restore the original script and inputs to finish the batch, or use a different `root` to start in isolation. |
| Database locked | Check for another run with the same name and state directory. |

## 🛠️ Implementation status

Version 0.3 runs work concurrently on one computer or server. It does not distribute a batch across multiple machines.

The [Rust kernel](native/src/lib.rs) provides Tokio/reqwest HTTP transport, transactional SQLite writes, work claims, concurrency slots, retry decisions and settlement via PyO3. The [Python SDK](coursail/runtime.py) handles worker threads, database initialization and reads, exports, and Node process management. This is not a drop-in Scrapy replacement; comparative throughput has not been established.
