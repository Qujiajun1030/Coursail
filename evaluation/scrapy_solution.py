import json
from pathlib import Path
import sys

import scrapy
from scrapy.crawler import CrawlerProcess


url, output = sys.argv[1:]
rows = []


class Catalog(scrapy.Spider):
    name = 'catalog'
    start_urls = [url]

    def parse(self, response):
        for article in response.css('article[data-id]'):
            title = article.xpath('string(h2)').get().strip()
            href = article.css('a.stock::attr(href)').get()
            yield response.follow(href, self.detail, cb_kwargs={'title': title})
        href = response.css('a[rel=next]::attr(href)').get()
        if href:
            yield response.follow(href, self.parse)

    def detail(self, response, title):
        item = response.json()
        if item['offer']['stock'] > 0:
            rows.append({'id': item['id'], 'title': title, **item['offer']})


process = CrawlerProcess(settings={
    'CONCURRENT_REQUESTS': 3, 'TELNETCONSOLE_ENABLED': False,
    'HTTPPROXY_ENABLED': False, 'ROBOTSTXT_OBEY': False, 'RETRY_ENABLED': False,
})
process.crawl(Catalog)
process.start()
rows.sort(key=lambda row: row['id'])
Path(output).write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
