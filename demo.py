"""Offline catalogue: python demo.py [--add]"""
import json
import sys
from pathlib import Path

from coursail import Runtime

source = {1: '  Tea ', 2: 'Coffee', 3: 'Milk'}
if '--add' in sys.argv:
    source[4] = ' Cocoa '

with Runtime('catalogue', version='1', concurrency=3) as run:
    products = run.dataset('products', key='id', required=['name'])
    parser = run.bridge.load(Path(__file__).with_name('parser.cjs'))

    @run.worker
    def detail(product_id):
        products.put(parser.normalize(product_id, source[product_id]))

    def listing(offset):
        page = list(source)[offset:offset + 2]
        for product_id in page:
            if not products.exists(product_id):
                run.submit(detail, product_id)
            else:
                run.inc('already_seen')
        if offset + 2 < len(source):
            run.submit(listing, offset + 2)

    run.start(listing, 0)

print(json.dumps(run.report, indent=2))
print(run.output.resolve())
sys.exit(0 if run.report['status'] == 'succeeded' else 1)
