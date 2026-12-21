from html.parser import HTMLParser
import json
from pathlib import Path
import sys
from urllib.parse import urljoin
from urllib.request import urlopen


class Catalog(HTMLParser):
    def __init__(self):
        super().__init__()
        self.books = {}
        self.in_title = False
        self.next_page = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'article':
            self.book_id = int(attrs['data-id'])
        elif tag == 'h2':
            self.in_title = True
            self.title = ''
        elif tag == 'a' and attrs.get('class') == 'stock':
            self.books[self.book_id] = (self.title.strip(), attrs['href'])
        elif tag == 'a' and attrs.get('rel') == 'next':
            self.next_page = attrs['href']

    def handle_endtag(self, tag):
        if tag == 'h2':
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def fetch(url):
    with urlopen(url, timeout=5) as response:
        return response.read().decode('utf-8')


url, output = sys.argv[1:]
books = {}
while url:
    page = Catalog()
    page.feed(fetch(url))
    for book_id, (title, href) in page.books.items():
        books[book_id] = (title, urljoin(url, href))
    url = urljoin(url, page.next_page) if page.next_page else None

rows = []
for book_id, (title, href) in sorted(books.items()):
    offer = json.loads(fetch(href))['offer']
    if offer['stock'] > 0:
        rows.append({'id': book_id, 'title': title, **offer})
Path(output).write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
