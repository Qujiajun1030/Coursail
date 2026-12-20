# ⛵ Coursail

[简体中文](README.md) · **English**

**Coursail is a capability-oriented data collection framework built around Rust and designed for AI agents.**

> Empower AI with capabilities, not constraints.

Write ordinary Python functions to decide what to collect and how. Combine HTTP requests, concurrent scheduling, JavaScript calls, and storage as needed. Coursail saves progress and reports which records changed and which jobs failed.

No Spider class or background service is required. A unit of work can fetch a listing page or combine results from several APIs. If the process stops, rerun the same script to pick up unfinished work.

**0.1 prototype** · [Offline demo](demo.py) · [Hacker News example](hn.py) · [Recovery tests](test_flux.py)

## 🚀 Run from source

Use Python 3.11+ and stable Rust. The offline demo, JavaScript bridge, and full test suite also need Node.js 20+. Tested on Windows x64 with Python 3.15, Node 26, and rustc 1.96. Coursail is not on PyPI. Keep scripts in the repository root or add it to `PYTHONPATH`.

```sh
git clone https://github.com/Qujiajun1030/Coursail.git
cd Coursail
python -m pip install -r requirements.txt
python build.py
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
- **HTTP.** Before the first GET, use `run.http.configure(base_url='https://example.org/', timeout=15, retries=2, rate_limit=5)` to set requests per second per host. `run.http.get(path, params=..., cache=True)` returns a `requests.Response`. Use the optional run-wide URL cache only for public data under one identity. GET only, no automatic redirects, one session per thread, no shared login state.
- **JavaScript.** `run.bridge.load('./parser.cjs').normalize(value)` starts a Node process per call. It supports JSON arguments and promises, with a 10-second default timeout. Only load trusted local modules. This is not a sandbox.

## 🔄 Recovery and reports

Upgrading from Flux? Rebuild with `python build.py`. The old `from flux import Runtime` import and `.flux` state directory still work.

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

Version 0.1 runs work concurrently on one computer or server. It does not yet distribute a batch across multiple machines.

The [Rust kernel](kernel.rs) controls concurrency slots, work transitions, retry decisions, write counters, and final status. The [Python SDK](coursail/runtime.py) calls it via `ctypes` and currently handles threads, HTTP, SQLite, exports, and the Node bridge. There is no native Tokio HTTP stack, built-in CSS/XPath layer, full request middleware, or large-scale benchmark yet. This is not a drop-in Scrapy replacement.
