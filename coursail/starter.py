"""Run twice, then change a price in books.html and run again."""
from pathlib import Path

from coursail import Runtime

HERE = Path(__file__).resolve().parent


def main():
    with Runtime('books', root=HERE / '.flux') as run:
        books = run.dataset('books', required=['title'], schema={'price': int})

        # For a public page, replace the source with run.http.get(url).text.
        source = (HERE / 'books.html').read_text(encoding='utf-8')
        items = {a.attr('data-id'): a for a in run.parse.html(source).css('article')}
        if not items or None in items:
            raise ValueError('Expected <article data-id="..."> elements in books.html')

        @run.worker
        def detail(code):
            item = items[code]
            books.put({'id': code, 'title': item.css('h2').text(),
                       'price': int(item.css('span').text())})

        def listing(_):
            for code in items:
                run.submit(detail, code)

        run.start(listing)
        books.export(run.output / 'all.csv')

    print(run.report['status'], run.report['data'])
    print('Full catalogue:', run.output / 'all.csv')
    print('Report:', run.output / 'report.html')
    if run.report['status'] != 'succeeded':
        raise SystemExit('Check report.html, fix the book in books.html and rerun to resume by ID.')


if __name__ == '__main__':
    main()
