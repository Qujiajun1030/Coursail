"""Public Hacker News API. Refresh scores and rankings, export changed stories."""
from urllib.parse import quote

from coursail import Runtime


with Runtime('hn', concurrency=5, retries=0) as run:
    http = run.http.configure(base_url='https://hacker-news.firebaseio.com/v0/', rate_limit=3)
    stories = run.dataset('stories', key='id', required=['title', 'author'])

    @run.worker
    def story(entry):
        rank, item_id = entry
        item = http.get(f'item/{item_id}.json').json()
        if not item or item.get('deleted') or item.get('dead') or item.get('type') != 'story':
            run.skip('unavailable_or_not_story')
        author = quote(item['by'], safe='')
        user = http.get(f'user/{author}.json', cache=True).json()
        if not user:
            raise ValueError('missing author')
        stories.put(dict(id=item_id, rank=rank, title=item['title'], author=item['by'],
                         url=item.get('url'), published_at=item['time'], score=item['score'],
                         comments=item.get('descendants', 0), author_karma=user['karma'],
                         author_created_at=user['created']))

    def listing(limit):
        ids = http.get('topstories.json').json()
        if not ids:
            raise ValueError('unexpected empty list')
        for rank, item_id in enumerate(ids[:limit], 1):
            run.submit(story, [rank, item_id], key=item_id)

    run.start(listing, 100)

print(run.report, run.output.resolve())
raise SystemExit(0 if run.report['status'] == 'succeeded' else 1)
