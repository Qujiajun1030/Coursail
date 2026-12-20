import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from requests import Request, Response

from coursail.inspection import Registry, SnapshotError, SnapshotMiss, Snapshots


def fixture(url='https://example.org/data?page=2&order=desc', *, method='GET', headers=None):
    r = Response()
    r.request = Request(method, url, headers=headers).prepare()
    r.url, r.status_code = r.request.url, 200
    r.headers.update({'Content-Type': 'application/json; charset=utf-8',
                      'Set-Cookie': 'example=sensitive', 'X-Private': 'do not store'})
    r.encoding = 'utf-8'
    r._content, r._content_consumed = '{"name":"茶"}'.encode(), True
    return r


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.record = Snapshots(record=self.root)
        self.replay = Snapshots(replay=self.root)

    def test_roundtrip_and_exact_match(self):
        response = fixture(headers={'User-Agent':'not-persisted'})
        file = self.record.save(response)
        for forbidden in ('example.org', 'order=desc', 'sensitive', 'do not store', 'not-persisted'):
            self.assertNotIn(forbidden, file.read_text())
        with patch('requests.sessions.Session.send', side_effect=AssertionError('network')):
            r = self.replay.lookup(response.url)
            self.assertIsInstance(r, Response)
            self.assertEqual(r.request.url, response.url)
            self.assertEqual(r.json(), {'name':'茶'})
            self.assertEqual(r.text, response.text)
            self.assertEqual(r.headers['content-type'], response.headers['Content-Type'])
            self.assertNotIn('Set-Cookie', r.headers)
            for url in ('https://example.org/data?order=desc&page=2', response.url + '&extra=1'):
                with self.assertRaises(SnapshotMiss):
                    self.replay.lookup(url)

    def test_opt_in_and_limits(self):
        r = fixture()
        with self.assertRaises(ValueError):
            Snapshots(record=self.root, replay=self.root)
        with self.assertRaises(SnapshotError):
            Snapshots().save(r)
        with self.assertRaises(SnapshotError):
            Snapshots(record=self.root, max_bytes=5).save(r)
        self.assertEqual(list(self.root.iterdir()), [])
        dest = self.record.save(r)
        with self.assertRaises(SnapshotError):
            Snapshots(replay=self.root, max_bytes=5).lookup(r.url)
        dest.write_bytes(b'not-json')
        with self.assertRaises(SnapshotError):
            self.replay.lookup(r.url)

    def test_reject_private_or_non_get(self):
        r = fixture()
        r.headers['Cache-Control'] = 'private'
        for response in (r, fixture(method='POST'), fixture('https://example.org/?access_token=x'),
                         fixture('https://example.org/?api_key=x'), fixture(headers={'Cookie':'a=b'}),
                         fixture(headers={'Authorization':'restricted'})):
            with self.assertRaises(SnapshotError):
                self.record.save(response)
        with self.assertRaises(SnapshotError):
            self.replay.lookup(r.url, headers={'X-Api-Key': 'x'})
        self.assertEqual(list(self.root.iterdir()), [])

    def test_status_and_binary(self):
        r = fixture()
        r.status_code, r._content = 404, b'\x00\xff'
        self.record.save(r)
        restored = self.replay.lookup(r.url)
        self.assertEqual(restored.status_code, 404)
        self.assertEqual(b''.join(restored.iter_content(1)), r.content)


class RegistryTests(unittest.TestCase):
    def test_discovery(self):
        class Parser:
            @property
            def no_read(self):
                raise AssertionError('property access during discovery')

            def parse(self, data, *, key='private-default'):
                return data[key]

        with Registry() as reg:
            p = reg.register('parser', Parser(), description='parse rows')
            self.assertIs(reg.get('parser'), p)
            with self.assertRaises(ValueError):
                reg.register('parser', Parser())
            data = reg.discover()
            self.assertNotIn('private-default', json.dumps(data))
            params = data[0]['methods']['parse']['parameters']
            self.assertEqual([arg['required'] for arg in params], [True, False])
            data[0]['methods'].clear()
            self.assertIn('parse', reg.describe('parser')['methods'])
            reg.register('custom', p, methods={'parse': {'input':'record'}})
            self.assertEqual(reg.describe('custom')['methods']['parse']['input'], 'record')
        with self.assertRaises(RuntimeError):
            reg.register('after', p)

    def test_close_in_reverse_order_even_on_error(self):
        closed = []

        class Resource:
            def __init__(self, name):
                self.name = name

            def close(self):
                closed.append(self.name)
                if self.name == 'second':
                    raise ValueError('test')

        reg = Registry()
        reg.register('first', Resource('first'))
        second = reg.register('second', Resource('second'))
        reg.register('alias', second)
        with self.assertRaises(ExceptionGroup):
            reg.close()
        reg.close()
        self.assertEqual(closed, ['second','first'])


if __name__ == '__main__':
    unittest.main()
