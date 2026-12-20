"""An offline, reproducible demonstration of a partial batch and its recovery."""
import tempfile
from pathlib import Path

from . import Runtime, write_report


def demo(destination=None, language='en'):
    if destination is None:
        root = Path(tempfile.mkdtemp(prefix='coursail-demo-', dir='.')).resolve()
    else:
        root = Path(destination).resolve()
        root.mkdir(parents=True, exist_ok=False)
    source = Path(__file__).with_name('starter.html').read_text(encoding='utf-8')
    reports = []
    for step in range(3):
        with Runtime('books', root=root / '.flux', retries=0, html=language) as run:
            books = run.dataset('books', required=['title'], schema={'price': int})
            catalogue = {a.attr('data-id'): a for a in run.parse.html(source).css('article')}

            @run.worker
            def detail(code):
                run.inc('details')
                if step == 0 and code == 'stars':
                    raise TimeoutError('Simulated offline interruption')
                item = catalogue[code]
                books.put({'id': code, 'title': item.css('h2').text(), 'price': int(item.css('span').text())})

            def listing(_):
                for code in catalogue:
                    run.submit(detail, code)

            run.start(listing)
            if step == 2:
                total = books.export(root / 'books.csv')
        reports.append(run.report)
        if step == 1:
            source = source.replace('<span>18</span>', '<span>16</span>').replace(
                '</html>', '<article data-id="log"><h2>Logbook</h2><span>8</span></article></html>')

    first, recovery, update = reports
    if not (first['status'] == 'partial' and first['work']['failed'] == 1 and first['data']['inserted'] == 2
            and first['failures'][0]['error'] == 'TimeoutError' and recovery['resumed']
            and first['batch'] == recovery['batch'] and recovery['business']['details'] == 1
            and recovery['status'] == update['status'] == 'succeeded' and recovery['exported']['books'] == 3
            and update['data']['updated'] == update['data']['inserted'] == 1
            and update['data']['unchanged'] == 2 and total == 4):
        raise RuntimeError(f'Demo did not reach the expected result. Check {root / ".flux"}.')
    report = write_report(root / 'report.html', reports, language=language)
    return dict(status='succeeded', records=total, runs=reports, report=str(report),
                csv=str(root / 'books.csv'), directory=str(root))
