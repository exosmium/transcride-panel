"""Exercise the HTTP boundary and job lifecycle without loading speech models."""
import http.client
import importlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch


class FakeBackend:
    label = 'Test speech model'
    device = 'test'

    def transcribe(self, audio_path, *, out_prefix, progress_cb, cancel_event):
        self_test = Path(audio_path).read_bytes()
        if not self_test:
            raise RuntimeError('Empty test audio')
        progress_cb(0.5, 'transcribing')
        text = 'A test transcript.'
        outputs = {}
        for ext in ('txt', 'srt', 'vtt', 'json'):
            target = out_prefix.with_suffix('.' + ext)
            target.write_text(text)
            outputs[ext] = str(target)
        return {'text': text, 'segments': [], 'name': 'Test', 'outputs': outputs}


fake_engine = types.ModuleType('transcride_panel.engine')
fake_engine._device = 'test'
fake_engine.TranscribeError = type('TranscribeError', (RuntimeError,), {})
fake_engine.get = lambda model: FakeBackend()
fake_engine.models = lambda: [{'id': 'whisper', 'available': True, 'label': 'Test', 'device': 'test'}]
with patch.dict(sys.modules, {'transcride_panel.engine': fake_engine}):
    server = importlib.import_module('transcride_panel.server')


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.static = self.root / 'static'
        self.static.mkdir()
        self.static.joinpath('index.html').write_text('<title>Transcride Panel</title>')
        self.private_static = self.root / 'static-private'
        self.private_static.mkdir()
        self.private_static.joinpath('secret.txt').write_text('must not be served')
        self.config = patch.multiple(
            server.config, DATA_DIR=self.root / 'data', UPLOADS_DIR=self.root / 'data/uploads',
            OUTPUTS_DIR=self.root / 'data/outputs', HISTORY_DIR=self.root / 'data/history',
            MODELS_DIR=self.root / 'models', RUNTIME_DIR=self.root / 'runtime',
            WEB_DIR=self.static,
        )
        self.config.start()
        server.config.ensure_directories()
        server.JOBS.clear()
        server.CANCEL_EVENTS.clear()
        self.duration = patch.object(server, '_audio_duration', return_value=1.0)
        self.duration.start()
        self.httpd = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()
        self.duration.stop()
        self.config.stop()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        result = (response.status, response.read(), dict(response.getheaders()))
        connection.close()
        return result

    def post_json(self, path, value, headers=None):
        return self.request('POST', path, json.dumps(value),
                            {'Content-Type': 'application/json', **(headers or {})})

    def test_health_models_and_frontend(self):
        status, body, headers = self.request('GET', '/api/health')
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)['ok'])
        self.assertNotIn('Access-Control-Allow-Origin', headers)
        self.assertEqual(self.request('GET', '/api/models')[0], 200)
        self.assertIn(b'Transcride Panel', self.request('GET', '/')[1])

    def test_cross_origin_and_foreign_host_are_rejected(self):
        self.assertEqual(self.request('GET', '/api/history', headers={'Origin': 'https://example.com'})[0], 403)
        self.assertEqual(self.post_json('/api/transcribe', {}, {'Origin': 'https://example.com'})[0], 403)
        self.assertEqual(self.request('GET', '/', headers={'Host': 'example.com'})[0], 403)
        self.assertEqual(self.request('GET', '/', headers={'Origin': f'http://localhost:{self.port}'})[0], 200)

    def test_static_traversal_does_not_serve_sibling_directory(self):
        status, body, _ = self.request('GET', '/../static-private/secret.txt')
        self.assertEqual(status, 403)
        self.assertNotIn(b'must not be served', body)

    def test_download_traversal_does_not_serve_sibling_directory(self):
        output = server.config.OUTPUTS_DIR / 'job'
        sibling = server.config.OUTPUTS_DIR / 'job-private'
        output.mkdir()
        sibling.mkdir()
        (sibling / 'secret.txt').write_text('must not be served')
        server.JOBS['job'] = {'outputs_dir': str(output)}
        status, body, _ = self.request('GET', '/files/job/..%2fjob-private%2fsecret.txt')
        self.assertEqual(status, 403)
        self.assertNotIn(b'must not be served', body)

    def test_invalid_requests_are_rejected(self):
        self.assertEqual(self.request('POST', '/api/upload', b'x', {'Content-Type': 'multipart/form-data'})[0], 400)
        self.assertEqual(self.post_json('/api/transcribe', {'file_id': '../secret'})[0], 400)
        self.assertEqual(self.post_json('/api/transcribe', [1, 2])[0], 400)

    def test_upload_transcribe_download_history_delete(self):
        boundary = 'test-upload-boundary'
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="test.wav"\r\n'
                'Content-Type: audio/wav\r\n\r\nTEST AUDIO\r\n'
                f'--{boundary}--\r\n').encode()
        status, response, _ = self.request('POST', '/api/upload', body,
                                         {'Content-Type': f'multipart/form-data; boundary="{boundary}"'})
        self.assertEqual(status, 200)
        file_id = json.loads(response)['file_id']
        status, response, _ = self.post_json('/api/transcribe', {'file_id': file_id})
        self.assertEqual(status, 200)
        job_id = json.loads(response)['job_id']
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            job = json.loads(self.request('GET', '/api/job/' + job_id)[1])
            if job['status'] in ('done', 'error'):
                break
            time.sleep(0.01)
        self.assertEqual(job['status'], 'done', job)
        self.assertEqual(len(json.loads(self.request('GET', '/api/history')[1])['jobs']), 1)
        path = '/files/' + job_id + '/' + job['outputs']['txt']
        self.assertEqual(self.request('GET', path)[1], b'A test transcript.')
        self.assertEqual(self.request('DELETE', '/api/job/' + job_id)[0], 200)
        self.assertEqual(self.request('GET', '/api/job/' + job_id)[0], 404)
        self.assertEqual(list(server.config.UPLOADS_DIR.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
