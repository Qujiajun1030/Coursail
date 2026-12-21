---
name: coursail
description: Build and validate resumable Coursail data collectors with Python, native HTTP, datasets, and optional JavaScript.
---

# Coursail 0.4

Choose the smallest tool that solves the user's task. Keep control flow in ordinary Python. Use `coursail describe --list` for a compact index and `coursail describe parse` (or another name) for signatures and an example. The full legacy JSON description remains available with no arguments.

- Existing input: `from coursail import parse, export_records`. `doc = parse.html(text, base_url=url)` supports `doc.css('article')`, `node.text()`, `node.attr('href')` and absolute `doc.links()`. Export an iterable of mappings with `export_records(rows, path)`.
- One tool: `with Http(...) as http`, `Parallel(4).map(fn, items)` or `with Bridge() as js` after importing the relevant symbol. Load only trusted modules.
- Several tools: `with Toolkit(concurrency=4, max_requests=10) as kit`. Configure `kit.http` before use. Use `kit.parse`, `kit.bridge`, `kit.parallel` or `kit.export_records` as needed. No automatic reporting or storage. Consume iterators inside the block.
- Use permitted sources and a reasonable rate. Validate outputs against fixtures, including missing fields, duplicates and zero values. Report actual requests, results and gaps. Do not log private data. Snapshots contain response bodies.

## Optional durable jobs

Use `Runtime` when the task needs durable workers, stored datasets or run history. `coursail init` creates a durable example. `coursail doctor --json` checks installation.

1. Write synchronous workers with one JSON argument. Stage records with `rows.put`, never `return row`. Decorate children with `@run.worker`. `run.submit(fn, arg, key=...)` schedules children only after parent commit. Do not wait for them inside the parent. Only internal writes participate in rollback.
2. Start with a small `test=True` trial. Keep the source slice under the budget. Use `allowed_hosts`, `rate_limit` and an explicit `max_bytes`. Set `min_records` for first-run coverage checks only. Trials isolate internal data, not external side effects.
3. For markup use `response.css('h1').text()` or `response.xpath('//a/@href').all()`. For JSON, `response.json()` or `response.jsonpath('$.items[*]')`. A trusted module loaded by `run.bridge.load(path)` runs in a persistent Node process. Never run untrusted code.
4. For add-only collection skip committed keys via `rows.missing(ids)`. To capture updates, fetch known records again. Save a cursor only alongside the corresponding data. Use `resume_key` to identify a stable query; do not reuse that key when the query changes. External writes may repeat.
5. Read `run.report` after exit. Check `status`, `quality`, `work.skipped`, `warnings`, `failures`, and a sample from `run.output`. Never claim complete coverage based only on success. Default JSONL is **changes**, not a full snapshot. Inside the context after `start`, call `rows.export(path)` for the full dataset. Hand over the CSV and `run.output / 'report.html'`, not the database. For multiple runs, use `coursail report RUN_DIR_1 RUN_DIR_2 -o history.html` in chronological order.
6. Diagnose with the failing handler, error code, location and events. Record only allowed public GETs (`record=path`); bodies are not redacted. Use `replay=path` for offline checks. A miss must not trigger network fallback. Do not include credentials or personal data in events or shared samples.
