import json
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from coursail.bridge import Bridge, BridgeError, BridgeTimeout


@unittest.skipUnless(shutil.which('node'), 'Node.js required')
class BridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'adapter.mjs'
        self.path.write_text('''
            let calls = 0;
            export function next() { return [process.pid, ++calls]; }
            export function echo(x) { return x; }
            export function bytes(x) { return new Uint8Array(Buffer.concat([x, Buffer.from([42])])); }
            export async function delayed(x) {
                await new Promise(resolve => setTimeout(resolve, 60 - x));
                return x;
            }
            export function positive(x) {
                if (x < 0) throw new RangeError('negative');
                return x;
            }
            export function hang() { return new Promise(() => {}); }
            export function crash() { process.exit(11); }
        ''', encoding='utf8')
        self.bridge = Bridge()
        self.addCleanup(self.bridge.close)
        self.module = self.bridge.load(self.path)

    def test_reuse_batch_and_metrics(self):
        pid, n = self.module.next()
        self.assertEqual(n, 1)
        self.assertEqual(self.bridge.load(self.path).next(), [pid, 2])
        self.assertEqual(self.module.batch('next', [(), ()]), [[pid, 3], [pid, 4]])
        parser = self.bridge.load(Path(__file__).with_name('parser.cjs'))
        self.assertEqual(parser.normalize(42, ' 茶 '), {'id': 42, 'name': '茶'})
        stats = self.bridge.stats
        self.assertEqual((self.bridge.calls, stats['items'], stats['batches'], stats['starts']), (4, 5, 1, 1))
        self.assertGreater(stats['bytes_received'], 0)
        self.assertGreater(stats['bytes_sent'], 0)
        json.dumps(stats)

    def test_binary_and_marker_collision(self):
        data = {'$coursail': 'bytes', 'value': ['茶', bytes(range(256)) * 1024, b'']}
        self.assertEqual(self.module.echo(data), data)
        self.assertEqual(self.module.bytes(memoryview(b'\0\xff')), b'\0\xff*')
        with self.assertRaises(ValueError):
            self.module.echo(2**60)

    def test_concurrent_routing(self):
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(self.module.delayed, range(32))), list(range(32)))
        self.assertGreater(self.bridge.stats['peak'], 1)
        self.assertEqual(self.bridge.stats['inflight'], 0)
        self.assertEqual(self.bridge.stats['starts'], 1)

    def test_js_error_and_reuse(self):
        with self.assertRaises(BridgeError) as caught:
            self.module.batch('positive', [(1,), (-1,), (2,)])
        error = caught.exception
        self.assertEqual((error.name, str(error), error.index), ('RangeError', 'negative', 1))
        self.assertIn('adapter.mjs', error.stack)
        with self.assertRaisesRegex(BridgeError, 'Missing exported function'):
            self.module.missing()
        self.assertEqual(self.module.positive(9), 9)
        self.assertEqual(self.bridge.stats['starts'], 1)
        self.assertEqual(self.bridge.stats['errors'], 2)

    def test_timeout_rebuild(self):
        self.module.next()
        with self.assertRaises(BridgeTimeout):
            self.bridge.load(self.path, timeout=0.15).hang()
        self.assertEqual(self.module.next()[1], 1)
        self.assertEqual(self.bridge.stats['timeouts'], 1)
        self.assertEqual(self.bridge.stats['restarts'], 1)

    def test_exit_rebuild_and_close(self):
        with self.assertRaises(BridgeError):
            self.module.crash()
        self.assertEqual(self.module.echo('alive'), 'alive')
        self.assertEqual(self.bridge.stats['restarts'], 1)
        self.bridge.close()
        self.bridge.close()
        with self.assertRaises(BridgeError):
            self.module.next()


if __name__ == '__main__':
    unittest.main()
