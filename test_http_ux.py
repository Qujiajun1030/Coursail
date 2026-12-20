"""HTTP semantics without any external traffic."""
import tempfile
import unittest
from datetime import datetime, timezone
from email.utils import format_datetime
from unittest.mock import Mock, patch

import requests

from coursail.capabilities import Http, RequestError
from coursail.inspection import SnapshotError, Snapshots


def reply(code=200, headers=()):
    return code, list(headers), b'hello', 5


class HttpUX(unittest.TestCase):
    def setUp(self):
        transport = patch('coursail.capabilities.Transport')
        self.factory = transport.start()
        self.addCleanup(transport.stop)
        self.send = self.factory.return_value.request
        self.send.return_value = reply()
        self.base = 'http://127.0.0.1:8888/'

    def test_snapshot_preflight_including_hook(self):
        with tempfile.TemporaryDirectory(dir='.') as root:
            snapshots = Snapshots(record=root)
            http = Http(snapshots=snapshots, base_url=self.base)
            with self.assertRaises(SnapshotError):
                http.get('/', params={'api_key':'x'})
            with self.assertRaises(SnapshotError):
                http.get('/', headers={'Cookie':'example=one'})
            with self.assertRaises(SnapshotError):
                http.client(on_request=lambda r:r.headers.update({'X-Api-Key':'x'})).get('/')
            self.factory.assert_not_called()

    def test_uncacheable_responses(self):
        http = Http(base_url=self.base)
        for fields in [[('Cache-Control','private'),('Cache-Control','public')],
                       [('Cache-Control','No-Store')], [('Set-Cookie','theme=blue')],
                       [('Vary','*')], [('Cache-Control','no-cache')]]:
            with self.subTest(fields=fields):
                self.send.return_value = reply(headers=fields)
                self.send.reset_mock()
                for _ in range(2):
                    http.get('/', cache=True)
                self.assertEqual(self.send.call_count,2)
                self.assertFalse(http.cache)

    def test_hook_once_per_call_and_cache_fresh_response(self):
        before, after = Mock(), Mock()
        http = Http(base_url=self.base, on_request=before, on_response=after)
        first = http.get('/', cache=True)
        first.headers['X-Local'] = 'one'
        second = http.get('/', cache=True)
        self.assertNotIn('X-Local', second.headers)
        self.assertEqual((before.call_count, after.call_count, self.send.call_count), (2,2,1))

    def test_status_error_and_opt_out(self):
        self.send.return_value = reply(404)
        http = Http(base_url=self.base)
        with self.assertRaises(requests.HTTPError) as caught:
            http.get('/?q=not-for-logs')
        error = caught.exception
        self.assertIsInstance(error, RequestError)
        self.assertIs(error.request, error.response.request)
        self.assertNotIn('not-for-logs',str(error))
        self.assertIn('404',str(error))
        self.assertEqual(http.get('/',raise_for_status=False).status_code,404)

    def test_network_errors_child_options_and_no_post_retry(self):
        http = Http(base_url=self.base, timeout=2, retries=0, connect_timeout=1, allowed_hosts='127.0.0.1')
        child = http.session()
        self.send.side_effect = TimeoutError('failed')
        with self.assertRaises(requests.Timeout) as caught:
            child.get('/?q=restricted')
        self.assertIn('2s',str(caught.exception))
        self.assertNotIn('restricted',str(caught.exception))
        self.assertEqual(caught.exception.request.method,'GET')
        self.assertEqual(child.connect,1)
        self.send.side_effect = ConnectionError('failed')
        with self.assertRaises(requests.ConnectionError):
            Http(base_url=self.base).post('/')
        self.assertEqual(self.send.call_count,2)

    @patch('coursail.capabilities.time.sleep')
    def test_server_retry_after(self, sleep):
        http = Http(base_url=self.base, retries=1)
        self.send.side_effect = [reply(503, [('Retry-After','61')]), reply(429,[('Retry-After',
            format_datetime(datetime(2020,1,1,tzinfo=timezone.utc),usegmt=True))]),reply()]
        with self.assertRaises(requests.HTTPError):
            http.get('/')
        sleep.assert_not_called()
        self.assertTrue(http.get('/').ok)
        sleep.assert_called_once_with(.2)
        self.assertEqual(http.stats['retries'],1)

    def test_validation_and_hook_method(self):
        for options in ({'timeout':0},{'timeout':float('nan')},{'retries':1.5},{'max_bytes':-1}):
            with self.assertRaises(ValueError):
                Http(base_url=self.base).get('/',**options)
        with self.assertRaises(ValueError):
            Http(base_url=self.base,on_request=lambda req:setattr(req,'method','POST')).get('/')
        self.factory.assert_not_called()

    def test_redirect_keeps_hook_headers(self):
        self.send.side_effect = [reply(302,[('Location','/other')]),reply()]
        http = Http(base_url=self.base, on_request=lambda req:req.headers.update({'X-Page':'yes'}))
        response = http.get('/',redirects=1)
        self.assertEqual(self.send.call_args.args[2]['X-Page'],'yes')
        self.assertEqual(len(response.history),1)
        self.assertEqual(response.url,self.base+'other')
