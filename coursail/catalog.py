"""Small, task-specific descriptions. Inspect public signatures without constructing a run."""
import inspect
from importlib import import_module


_entries = {
    'parse': ('parse', 'Read HTML, XML and JSONPath in memory', 'html xml jsonpath urljoin',
              "print(parse.html('<h1>Sea</h1>').css('h1').text())"),
    'parallel': ('Parallel', 'Map a function over Python objects in input order', 'map each',
                 'print(list(Parallel(2).map(str.upper, ["sea", "sky"])))'),
    'http': ('Http', 'Send HTTP requests, share limits or download files', 'configure request get post client session download',
             "with Http(allowed_hosts=['example.org'], max_requests=1) as http:\n    print(http.get('https://example.org/').status_code)"),
    'bridge': ('Bridge', 'Use a trusted local module with Node.js', 'load',
               "with Bridge() as js:\n    module = js.load('parser.cjs')"),
    'export': ('export_records', 'Write iterable records to a file without SQLite', '',
               "export_records([{'id': 1}], 'items.csv')"),
    'toolkit': ('Toolkit', 'Combine HTTP, parsing, parallelism, export and JS without run files', 'discover close',
                "with Toolkit(concurrency=2) as kit:\n    print(list(kit.parallel.map(kit.parse.html, ['<b>Hi</b>']))[0].text())"),
    'runtime': ('Runtime', 'Add SQLite, durable workers, datasets and reports', 'worker submit start dataset cursor checkpoint',
                "with Runtime('library') as run:\n    run.dataset('books').put({'id': 1})"),
}


def lookup(name=None):
    if name is None:
        return {'capabilities': {k: v[1] for k, v in _entries.items()}}
    if name not in _entries:
        raise ValueError('Unknown capability. Choose ' + ', '.join(_entries))
    symbol, summary, methods, example = _entries[name]
    target = getattr(import_module('coursail'), symbol)
    signatures = {m: str(inspect.signature(getattr(target, m))) for m in methods.split()}
    if callable(target):
        signatures[symbol] = str(inspect.signature(target))
    if name == 'http':
        from .capabilities import Http
        options = inspect.signature(Http._request).parameters.values()
        signatures['request_options'] = str(inspect.Signature([p for p in options if p.kind == p.KEYWORD_ONLY]))
    return dict(name=name, description=summary, signatures=signatures,
                example=f'from coursail import {symbol}\n\n{example}')
