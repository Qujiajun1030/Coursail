<p align="center"><img src="docs/assets/hero.svg" width="100%" alt="Coursail — Data collection tools for AI agents and Python."></p>

<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong> · <a href="GUIDE.en.md">Developer guide</a> · <a href="skills/coursail/SKILL.md">Agent Skill</a> · <a href="docs/architecture.md">Architecture</a> · <a href="evaluation/README.md">Evaluation</a></p>

# ⛵ Data collection tools your AI agent can combine

**Coursail provides the tools. You and your AI agent decide how to use them in ordinary Python.** Import a parser for a single page. Combine concurrency, HTTP and JavaScript to process a collection. Add `Runtime` when you need progress to survive a restart.

The Rust core handles network transport, work claims and transactional writes. Keep your Python functions, loops and third-party libraries. No Spider classes, background services or AI API keys required.

## 🚀 Install 0.4.0

Use standard CPython 3.11+ outside the source checkout. Choose one command. The wheels require no Rust compiler, and the examples run offline. Only JavaScript calls require Node.js.

**Windows x64**

```sh
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.4.0/coursail-0.4.0-cp311-abi3-win_amd64.whl"
```

**Linux x64 · glibc 2.28+**

```sh
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.4.0/coursail-0.4.0-cp311-abi3-manylinux_2_28_x86_64.whl"
```

**macOS 11+ · Apple Silicon**

```sh
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.4.0/coursail-0.4.0-cp311-abi3-macosx_11_0_arm64.whl"
```

[Downloads and checksums](https://github.com/Qujiajun1030/Coursail/releases/tag/v0.4.0) · [Build from source](GUIDE.en.md) · Run `coursail doctor` to check your installation. You can also invoke the CLI with `python -m coursail`.

## 🧩 Choose the tools you need

### Parse and export directly

Drop this snippet into an existing script to save two book titles to CSV. You can import `parse` and `export_records` independently.

```python
from coursail import parse, export_records

doc = parse.html('<h2>Sea charts</h2><h2>Logbook</h2>')
rows = [{'title': node.text()} for node in doc.css('h2')]
export_records(rows, 'titles.csv')
print(rows)
```

### Combine concurrency, parsing and HTTP with Toolkit

```python
from coursail import Toolkit

pages = ['<h1>Sea charts</h1>', '<h1>Tide tables</h1>', '<h1>Logbook</h1>']

with Toolkit(concurrency=3, max_requests=7) as kit:
    def title(html):
        return kit.parse.html(html).css('h1').text()

    print(list(kit.parallel.map(title, pages)))
```

`kit.parallel.map` runs up to three calls concurrently and yields results in input order. `max_requests=7` caps SDK network requests. This example uses zero. `Toolkit` opens no database and creates no run directory.

- **Read web pages** by passing permitted URLs and calling `kit.http.get(url).text` inside the function. See [HTTP settings and rate limits](docs/http.md).
- **Reuse JavaScript** with `kit.bridge.load('./parser.cjs').normalize(1, ' Sea ')` for trusted local modules. See [Node.js bridge](docs/bridge.md).
- **Export results** to JSON, JSONL, CSV, Excel or Parquet. See [parsing and formats](docs/formats.md).

## 🤖 Let your agent choose the approach

```sh
coursail describe --list
coursail describe parse
```

The first command lists capabilities. The second focuses on the parser. Give your coding assistant the [Agent Skill](skills/coursail/SKILL.md) and a concrete goal.

> Extract book titles and prices from my HTML samples and export a CSV. Inspect the Coursail interfaces you need and choose your own Python structure. Test blank titles, missing prices and duplicates offline. Deliver the script, sample output and verification command. Tell me which cases remain untested.

[Evaluation tasks and checks](evaluation/README.md) · [How Rust and Python share the work](docs/architecture.md)

## ⚓ Add Runtime when you need recovery

`Runtime` offers the same tools plus a persistent queue, datasets and reports. This script saves three books on its first run and skips known IDs on its second.

```python
from coursail import Runtime

with Runtime('library') as run:
    books = run.dataset('books', required=['title'])

    @run.worker
    def detail(i):
        books.put({'id': i, 'title': f'Logbook {i}'})

    def listing(_):
        for i in books.missing([1, 2, 3]):
            run.submit(detail, i)

    run.start(listing)
    books.export(run.output / 'all.csv')

print(run.report['status'], run.output / 'report.html')
```

To track price changes, fetch known records again and write them under the same key. **Automatic JSONL contains batch changes. `books.export()` writes the complete dataset.** Internal writes, child jobs and checkpoints commit together. External actions can repeat. See [storage and recovery](docs/storage.md).

### Watch a batch recover offline

```sh
coursail demo
```

The offline bookshop saves two books and simulates one timeout. The second run fetches only the missing book. The third finds one new book, one update and two unchanged records. Check the full CSV and HTML report in the output directory.

<details><summary>View the report and try an editable example</summary>

<p align="center"><img src="docs/assets/report-en.png" width="680" alt="Three runs of the offline bookshop"></p>

```sh
coursail init my-books
python my-books/collect.py
```

Change the price from 18 to 19 in `my-books/books.html`. Rerun the script and check for `updated: 1` and `unchanged: 2`.

</details>

## 🧭 Explore further

[Public API example](hn.py) · [Recording and offline replay](docs/inspection.md) · [Hard-exit test](test_flux.py) · [Local benchmark](benchmark.py) · [Contributing](CONTRIBUTING.md) · [Roadmap](ROADMAP.md)

Coursail currently runs on a single machine. Collect only data you have permission to access and store. Follow source policies and rate limits. `test=True` isolates Runtime state but cannot restrict external programs. Check response bodies for sensitive content before saving snapshots.
