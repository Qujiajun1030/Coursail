import json
from pathlib import Path
import sys

from coursail import Toolkit


url, output = sys.argv[1:]
with Toolkit(concurrency=3, max_requests=7) as kit:
    http = kit.http.configure(allowed_hosts=['127.0.0.1'], retries=0, rate_limit=50)
    books = {}
    while url:
        page = kit.parse.html(http.get(url).text, base_url=url)
        for article in page.css('article[data-id]'):
            title = article.css('h2').text()
            books[int(article.attr('data-id'))] = (title, article.links('a.stock')[0])
        url = next(iter(page.links('a[rel=next]')), None)

    def detail(book_id):
        title, href = books[book_id]
        offer = http.get(href).json()['offer']
        return {'id': book_id, 'title': title, **offer}

    rows = [row for row in kit.parallel.map(detail, sorted(books)) if row['stock'] > 0]

Path(output).write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
