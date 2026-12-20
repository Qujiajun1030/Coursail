---
name: coursail
description: Build and validate resumable Coursail data collectors with Python, native HTTP, datasets, and optional JavaScript.
---

# Coursail 0.3

Start with the requested dataset. Clarify the primary key, required fields, permitted sources, rate budget, scope, output format and whether known IDs can change. Use only the capabilities you need. No server or Spider class.

1. Check `coursail doctor --json` and `coursail describe`. `coursail init my-project` creates a small editable offline collector. If importing from source, build first (`python build.py`). For installed wheels, run outside the checkout.
2. Write synchronous workers with one JSON argument. Stage records with `rows.put`, never `return row`. Decorate children with `@run.worker`. `run.submit(fn, arg, key=...)` schedules children only after parent commit. Do not wait for them inside the parent. Only internal writes participate in rollback.
3. Start with a small `test=True` trial. Keep the source slice under the budget. Use `allowed_hosts`, `rate_limit` and an explicit `max_bytes`. Set `min_records` for first-run coverage checks only. Trials isolate internal data, not external side effects.
4. For markup use `response.css('h1').text()` or `response.xpath('//a/@href').all()`. For JSON, `response.json()` or `response.jsonpath('$.items[*]')`. A trusted module loaded by `run.bridge.load(path)` runs in a persistent Node process. Never run untrusted code.
5. For add-only collection skip committed keys via `rows.missing(ids)`. To capture updates, fetch known records again. Save a cursor only alongside the corresponding data. Use `resume_key` to identify a stable query; do not reuse that key when the query changes. External writes may repeat.
6. Read `run.report` after exit. Check `status`, `quality`, `work.skipped`, `warnings`, `failures`, and a sample from `run.output`. Never claim complete coverage based only on success. Default JSONL is **changes**, not a full snapshot. Inside the context after `start`, call `rows.export(path)` for the full dataset. Hand over the CSV and `run.output / 'report.html'`, not the database. For multiple runs, use `coursail report RUN_DIR_1 RUN_DIR_2 -o history.html` in chronological order.
7. Diagnose with the failing handler, error code, location and events. Record only allowed public GETs (`record=path`); bodies are not redacted. Use `replay=path` for offline checks. A miss must not trigger network fallback. Do not include credentials or personal data in events or shared samples.
