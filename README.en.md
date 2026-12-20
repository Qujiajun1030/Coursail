<p align="center"><img src="docs/assets/hero.svg" width="100%" alt="Coursail — Data collection that picks up where you left off."></p>

<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong> · <a href="https://github.com/Qujiajun1030/Coursail/releases">Downloads</a> · <a href="GUIDE.en.md">Developer guide</a> · <a href="skills/coursail/SKILL.md">Agent Skill</a></p>

# ⛵ Retry the three failed articles, not all 100.

Coursail embeds resumable data collection in ordinary Python scripts. Rust handles HTTP transport, work claims and transactional writes. **No Spider class, background service or AI API key required.**

If three articles fail, run the same script again to finish those three. Once the batch closes, the next run can check for changes.

## 🚀 Try a real recovery offline

Use standard CPython 3.11+ **outside the checkout**. Choose one command for your platform. No Rust or Node.js needed.

**Windows x64**

```sh
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.3.1/coursail-0.3.1-cp311-abi3-win_amd64.whl"
```

<details><summary><b>Linux x64 (glibc 2.28+) and macOS 11+ (Apple Silicon)</b></summary>

```sh
# Linux x64
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.3.1/coursail-0.3.1-cp311-abi3-manylinux_2_28_x86_64.whl"

# macOS arm64
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.3.1/coursail-0.3.1-cp311-abi3-macosx_11_0_arm64.whl"
```

</details>

**Run the offline demo**

```sh
python -m coursail demo
```

[Downloads and checksums](https://github.com/Qujiajun1030/Coursail/releases/tag/v0.3.1) · [Build from source](GUIDE.en.md). Not on PyPI yet. Use `python -m coursail` anywhere you see `coursail` below.

```text
Coursail  /  Offline bookshop
01  Collect   2 saved, 1 simulated timeout
02  Resume    Only the failed book ran again. 3 saved in this batch.
03  Refresh   1 new, 1 updated, 2 unchanged
```

The timeout is intentional. The queue, SQLite transactions and recovery are real. Each demo creates a fresh directory with **a complete four-book CSV** and **a standalone HTML report**.

<p align="center"><img src="docs/assets/report-en.png" width="680" alt="Three actual runs: an interrupted collection, a successful recovery and an incremental refresh"></p>

## 🛠️ Start with an editable collector

```sh
coursail init my-books
python my-books/collect.py
```

Change the price **18 to 19** in `my-books/books.html` and rerun. Expect `updated: 1` and `unchanged: 2`. Swap the [local source](coursail/starter.py) for a page you have permission to collect. The CLI won't overwrite an existing folder.

Already have a script? This example runs without a network connection:

```python
from coursail import Runtime

with Runtime('library') as run:
    books = run.dataset('books', required=['title'])

    @run.worker
    def detail(book_id):
        books.put({'id': book_id, 'title': f'Logbook {book_id}'})

    def listing(_):
        for book_id in books.missing([1, 2, 3]):
            run.submit(detail, book_id)

    run.start(listing)
    books.export(run.output / 'all.csv')

print(run.report['status'], run.output / 'report.html')
```

Use `missing()` to discover new IDs only. To detect edits, fetch known records again with the same key. **Automatic JSONL contains batch changes. `export()` writes the full dataset.**

## 🧭 Pick the right tool

| What you need | Where to start |
| --- | --- |
| One request and a JSON response | Requests is enough |
| Existing spiders, pipelines or middleware | Stay with Scrapy; Coursail isn't API-compatible |
| Persistent work, recovery and change tracking in a Python script | Use Coursail's `Runtime`, `worker` and `dataset` |
| An AI assistant to build and verify a collector | Provide the [Skill](skills/coursail/SKILL.md), trial mode, fixtures and JSON diagnostics |

### Explore

- [Hacker News collector](hn.py) combines ranking, story and author data. [Node example](demo.py) reuses a local JavaScript module.
- [Developer guide](GUIDE.en.md) covers HTTP limits, CSS, XPath, JSONPath, CSV, Excel, Parquet, snapshot replay and recovery semantics.
- [Hard-exit test](test_flux.py) terminates a child process. [Local benchmark](benchmark.py) checks duplicate links, incremental requests and durable writes.
- Run `coursail doctor` to check the installation. Combine reports with `coursail report RUN_DIR_1 RUN_DIR_2 -o history.html` in chronological order. Set `html=None` on `Runtime` to disable automatic HTML.

## 🤖 A prompt for your coding assistant

> Read the Coursail Skill and run `coursail describe`. Start with `coursail init` and verify locally. Adapt it to the permitted public source I specify, track price changes by ID and use `test=True` for a bounded trial. Deliver the full CSV, HTML report and rerun command. Explain failures, skipped work and any gaps in coverage.

Trial mode isolates internal state. Defaults are 5 SDK requests, 20 record writes and a cooperative 60-second limit. **Not a sandbox.** External actions can repeat. Snapshot bodies are not automatically redacted. Respect source permissions, terms and rate limits.

## 🌊 Help shape Coursail

Today Coursail runs on a single machine. If it saved you a restart, consider a ⭐ or [tell us what got in the way](https://github.com/Qujiajun1030/Coursail/issues/new/choose).

[Contributing](CONTRIBUTING.md) · [Roadmap](ROADMAP.md) · [Build status](https://github.com/Qujiajun1030/Coursail/actions/workflows/ci.yml) · [Releases](https://github.com/Qujiajun1030/Coursail/releases)
