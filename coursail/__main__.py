"""Command line entry point. Bare `python -m coursail` keeps the v0.2 JSON contract."""
import argparse
import json
import platform
import shutil
import sys
from importlib import import_module
from pathlib import Path

from . import __version__, write_report


def doctor():
    checks = []
    for name in ('coursail._native', 'requests', 'parsel', 'jsonpath_ng', 'openpyxl', 'pyarrow'):
        try:
            import_module(name)
            ok = True
        except (ImportError, OSError):
            ok = False
        checks.append(dict(name=name, available=ok, optional=name in ('openpyxl', 'pyarrow')))
    checks.append(dict(name='node', available=bool(shutil.which('node')), optional=True))
    ready = all(c['available'] or c['optional'] for c in checks)
    return dict(version=__version__, python=platform.python_version(), platform=platform.system(),
                machine=platform.machine(), status='ready' if ready else 'incomplete', checks=checks)


def describe(name=None, *, compact=False):
    if name or compact:
        from .catalog import lookup
        return lookup(name)
    from . import Runtime
    run = Runtime('describe')
    with run.registry as registry:
        run.dataset('example')
        packages = {c['name']: c['available'] for c in doctor()['checks']}
        return dict(protocol=2, python=platform.python_version(), node=packages.pop('node'),
                    packages=packages, capabilities=registry.discover())


def init(folder):
    root = folder.resolve()
    root.mkdir(parents=True, exist_ok=False)
    for src, dst in [('starter.py', 'collect.py'), ('starter.html', 'books.html')]:
        shutil.copyfile(Path(__file__).with_name(src), root / dst)
    (root / '.gitignore').write_text('.flux/\n__pycache__/\n', encoding='utf-8')
    return dict(status='created', directory=str(root), script=str(root / 'collect.py'))


def render(inputs, output, language):
    rows = []
    for path in inputs:
        if path.is_dir():
            path = path / 'report.json'
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(raw, dict) or not {'status', 'data', 'work'} <= raw.keys():
            raise ValueError(f'Expected a Coursail report.json: {path}')
        rows.append(raw)
    if output.suffix.lower() != '.html':
        raise ValueError('Choose an .html output file.')
    if output.exists() or output.is_symlink():
        raise FileExistsError(str(output))
    write_report(output, rows, language=language)
    return dict(status='created', report=str(output.resolve()), runs=len(rows))


def parser():
    cli = argparse.ArgumentParser(prog='coursail', description='Composable data collection capabilities for AI agents.')
    cli.add_argument('--version', action='version', version='Coursail ' + __version__)
    commands = cli.add_subparsers(dest='command')
    for name, help_text in [('demo', 'Run an offline failure, recovery and update'),
                            ('init', 'Create an editable offline Python collector'),
                            ('doctor', 'Check the native engine and dependencies'),
                            ('report', 'Turn one or more run reports into offline HTML'),
                             ('describe', 'Print the machine-readable SDK contract')]:
        cmd = commands.add_parser(name, help=help_text, description=help_text)
        cmd.add_argument('--json', action='store_true', help='Write JSON for scripts and agents')
        if name in ('demo', 'report'):
            cmd.add_argument('--lang', choices=['zh', 'en'], default='en', help='Language of the HTML and summary')
        if name == 'describe':
            group = cmd.add_mutually_exclusive_group()
            group.add_argument('capability', nargs='?', help='One capability, e.g. parse or http')
            group.add_argument('--list', action='store_true', help='Summaries only')
        elif name == 'demo':
            cmd.add_argument('-o', '--output', type=Path, help='New directory (default: unique local folder)')
        elif name == 'init':
            cmd.add_argument('directory', type=Path, nargs='?', default=Path('my-collector'))
        elif name == 'report':
            cmd.add_argument('inputs', type=Path, nargs='+', help='Run directories or report.json files, oldest first')
            cmd.add_argument('-o', '--output', type=Path, default=Path('report.html'))
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    command = args.command or 'describe'
    machine = command == 'describe' or args.json
    lines = []
    try:
        if command == 'describe':
            data = describe(getattr(args, 'capability', None), compact=getattr(args, 'list', False))
        elif command == 'doctor':
            data = doctor()
            lines.append(f"Coursail {__version__}  |  Python {data['python']}  |  {data['platform']} {data['machine']}")
            for item in data['checks']:
                state = 'ok' if item['available'] else ('optional' if item['optional'] else 'MISSING')
                lines.append(f"  {item['name']:<22} {state}")
            lines.append('Ready. Try: coursail describe --list' if data['status'] == 'ready' else
                         'Install a matching wheel outside the checkout, or install requirements and run python build.py.')
        elif command == 'init':
            data = init(args.directory)
            lines = ['Created an offline collector.', f'Run: python "{data["script"]}"',
                     'Edit a price in books.html and run it again to see the change.']
        elif command == 'report':
            data = render(args.inputs, args.output, args.lang)
            lines = [('报告：' if args.lang == 'zh' else 'Report: ') + data['report']]
        else:
            from .showcase import demo
            data = demo(args.output, args.lang)
            if args.lang == 'zh':
                lines = ['Coursail  /  离线书店', '01  首采    2 条已保存，1 条模拟超时',
                         '02  续采    只重跑失败的 1 条，本批共 3 条',
                         '03  更新    1 条新增，1 条修改，2 条未变',
                         '完整目录：' + data['csv'], '打开报告：' + data['report']]
            else:
                lines = ['Coursail  /  Offline bookshop', '01  Collect   2 saved, 1 simulated timeout',
                         '02  Resume    Only the failed book ran again. 3 saved in this batch.',
                         '03  Refresh   1 new, 1 updated, 2 unchanged',
                         'Full CSV: ' + data['csv'], 'Open report: ' + data['report']]
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        reason = str(exc)
        if isinstance(exc, FileExistsError):
            reason = f'Already exists: {exc.filename or exc}. Choose a new destination; nothing was overwritten.'
        if machine:
            print(json.dumps(dict(status='error', error=type(exc).__name__, message=reason)))
        else:
            print(f'coursail: {reason}', file=sys.stderr)
        return 1
    if machine:
        print(json.dumps(data, indent=2))
    else:
        text = '\n'.join(lines)
        try:
            print(text)
        except UnicodeEncodeError:
            sys.stdout.buffer.write((text + '\n').encode('utf-8'))
    return int(data.get('status') == 'incomplete')


if __name__ == '__main__':
    raise SystemExit(main())
