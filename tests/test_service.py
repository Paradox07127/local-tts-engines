"""demo.py and voice/service.py together, with stand-ins for the engines: what the page asks for reaches the engine, a speech
that breaks off is seen as broken off, and other sites are refused. Needs no engine, model or graphics card."""
import base64
from functools import partial
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'voice')]
import demo  # noqa: E402
import models  # noqa: E402
import service  # noqa: E402

PCM = bytes(range(200)) * 50


class FakeEngine(BaseHTTPRequestHandler):
    """Answers as breeze-server and gsv_server do; breaks: whether the speech breaks off."""
    protocol_version, breaks, busy, seen = 'HTTP/1.1', False, 0, []

    def log_message(self, *args):
        pass

    def do_POST(self):
        cls = type(self)
        cls.seen.append((self.path, self.headers['Authorization'], self.rfile.read(int(self.headers['Content-Length']))))
        if cls.busy:
            cls.busy -= 1
            self.send_response(409)
            self.send_header('Content-Length', '0')
            return self.end_headers()
        self.send_response(200)
        self.send_header('Transfer-Encoding', 'chunked')
        self.end_headers()
        data = PCM if self.path != '/tts' else b'H' * service.WAV_HEADER + PCM
        self.wfile.write(b'%x\r\n%b\r\n' % (len(data), data))
        if cls.breaks: self.close_connection = True
        else: self.wfile.write(b'0\r\n\r\n')


def clip(seconds, channels=1):
    out = io.BytesIO()
    with wave.open(out, 'wb') as file:
        file.setparams((channels, 2, 8000, 0, 'NONE', ''))
        file.writeframes(bytes(int(seconds * 8000) * 2 * channels))
    return base64.b64encode(out.getvalue()).decode()


def serve(test, server):
    threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    return server.server_address[1]


class PageAndServiceTest(unittest.TestCase):
    def setUp(self):
        FakeEngine.breaks, FakeEngine.busy, FakeEngine.seen = False, 0, []
        self.service = service.Service(0)
        self.addCleanup(self.service.close)
        port = serve(self, self.service)
        self.port = serve(self, ThreadingHTTPServer(('127.0.0.1', 0), partial(demo.Page, service_port=port)))
        engine = serve(self, ThreadingHTTPServer(('127.0.0.1', 0), FakeEngine))
        for each in self.service.engines.values(): each.state, each.port, each.token = 'ready', engine, 'secret'

    def ask(self, method, path, body=None, **headers):
        """(status, headers, bytes) from the page's server; IncompleteRead when the answer breaks off."""
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request(method, path, json.dumps(body) if body is not None else None, {'Content-Type': 'application/json', **headers})
        reply = conn.getresponse()
        return reply.status, reply.headers, reply.read()

    def reason(self, *request, **headers):
        status, _, body = self.ask(*request, **headers)
        return status, json.loads(body)['reason']

    def voice(self, **changes):
        status, _, body = self.ask('POST', '/api/voices', {'audio': clip(4), 'text': '你好。', 'language': 'zh', **changes})
        return status, json.loads(body)

    def speech(self, **changes):
        return {'engine': 'breeze', 'text': '今天天气很好。', 'language': 'zh', 'voice': self.voice()[1]['id'], 'emotion': 'calm', **changes}

    def test_page_and_status(self):
        self.assertIn(b'<html', self.ask('GET', '/')[2])
        status = json.loads(self.ask('GET', '/api/status')[2])
        self.assertEqual(status['engines']['breeze']['languages'], ['zh', 'en'])
        self.assertEqual(status['engines']['gsv']['emotions'], [])

    def test_breeze_speech(self):
        status, headers, pcm = self.ask('POST', '/api/speak', self.speech(emotion='happy'))
        self.assertEqual((status, headers['X-Sample-Rate'], pcm), (200, '24000', PCM))
        path, token, form = FakeEngine.seen[-1]
        self.assertEqual((path, token), ('/v1/audio/speech', 'Bearer secret'))
        self.assertIn(service.INSTRUCTIONS['zh']['happy'].encode(), form)

    def test_calm_is_a_plain_clone(self):
        self.ask('POST', '/api/speak', self.speech())
        self.assertIn(b'name="instruction"\r\n\r\n\r\n', FakeEngine.seen[-1][2])

    def test_gsv_speech(self):
        status, headers, pcm = self.ask('POST', '/api/speak', self.speech(engine='gsv', text='こんにちは。', language='ja'))
        self.assertEqual((status, headers['X-Sample-Rate'], pcm), (200, '48000', PCM))
        path, _, body = FakeEngine.seen[-1]
        self.assertEqual((path, json.loads(body)['text_lang'], json.loads(body)['prompt_lang']), ('/tts', 'ja', 'zh'))

    def test_speech_that_breaks_off(self):
        FakeEngine.breaks = True
        with self.assertRaises(http.client.IncompleteRead): self.ask('POST', '/api/speak', self.speech())

    def test_a_busy_engine_is_asked_again(self):
        FakeEngine.busy = 2
        self.assertEqual(self.ask('POST', '/api/speak', self.speech())[2], PCM)

    def test_what_an_engine_cannot_do(self):
        for changes, reason in (({'language': 'ja'}, 'language'), ({'emotion': 'sleepy'}, 'emotion'), ({'text': ' '}, 'text'),
                                ({'text': '长' * 301}, 'text'), ({'voice': 'none'}, 'voice'),
                                ({'engine': 'gsv', 'emotion': 'happy'}, 'emotion'), ({'engine': 'x'}, 'engine')):
            with self.subTest(reason=reason, **changes):
                self.assertEqual(self.reason('POST', '/api/speak', self.speech(**changes))[1], reason)
        self.assertEqual(FakeEngine.seen, [])

    def test_voices(self):
        for changes, reason in (({'audio': clip(2)}, 'length'), ({'audio': clip(11)}, 'length'), ({'audio': clip(4, 2)}, 'audio'),
                                ({'audio': 'AAAA'}, 'audio'), ({'audio': '*'}, 'audio'), ({'text': ' '}, 'no_words')):
            with self.subTest(reason=reason): self.assertEqual(self.voice(**changes), (400, {'reason': reason, 'details': ''}))
        name = self.voice()[1]['id']
        path = self.service.voices[name]['path']
        self.assertTrue(path.is_file())
        self.assertEqual(self.ask('DELETE', f'/api/voices/{name}')[0], 200)
        self.assertFalse(path.exists())
        self.assertEqual(self.reason('DELETE', f'/api/voices/{name}'), (404, 'path'))

    def test_other_sites_are_refused(self):
        self.assertEqual(self.reason('GET', '/api/status', Host='evil.example:48951'), (403, 'host'))
        self.assertEqual(self.reason('POST', '/api/cancel', {}, **{'Content-Type': 'text/plain'}), (400, 'body'))

    def test_service_gone(self):
        self.service.shutdown()
        self.service.server_close()
        self.assertEqual(self.ask('GET', '/api/status')[0], 502)
        self.assertIn(b'<html', self.ask('GET', '/')[2])


class EngineProcessTest(unittest.TestCase):
    """An Engine whose server is a script: it gets ready, and its end is noticed."""
    SCRIPT = ('import http.server,sys\nclass H(http.server.BaseHTTPRequestHandler):\n def do_GET(s):\n'
              '  s.send_response(200);s.end_headers();s.wfile.write(b\'{"loaded":true}\')\n'
              'http.server.HTTPServer(("127.0.0.1",int(sys.argv[1])),H).serve_forever()')

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(service, 'LOGS', folder))
        self.enterContext(mock.patch.object(service, 'installed', lambda *_: True))
        self.engine = service.Engine('breeze', folder)
        self.addCleanup(self.engine.stop)

    def start(self, script):
        def server(model):
            self.engine.port, self.engine.token = service.free_port(), 'x'
            with (service.LOGS / 'breeze.log').open('wb') as log:
                self.engine.procs['breeze'] = service.spawn([sys.executable, '-I', '-c', script, str(self.engine.port)], log)
            return [(self.engine.port, lambda body: body.get('loaded') is True)]
        self.engine.breeze = server
        self.engine.start('q8_0')

    def wait(self, state):
        end = time.monotonic() + 20
        while (found := self.engine.status())['state'] != state:
            self.assertLess(time.monotonic(), end, found)
            time.sleep(0.05)
        return found

    def test_ready_then_stopped(self):
        self.start(self.SCRIPT)
        self.wait('ready')
        proc = self.engine.procs['breeze']
        self.engine.stop()
        self.assertIsNotNone(proc.poll())
        self.assertEqual(self.engine.status()['state'], 'stopped')

    def test_an_end_of_its_own_is_told_with_the_log(self):
        self.start('raise SystemExit("out of memory")')
        found = self.wait('failed')
        self.assertEqual((found['reason'], found['details']), ('stopped_itself', 'out of memory'))

    def two(self, text_argv, speech_argv):
        """GPT-SoVITS with its two programs replaced."""
        spawn, argvs = service.spawn, [text_argv, speech_argv]
        self.enterContext(mock.patch.object(service, 'spawn', lambda _, log, **options: spawn(argvs.pop(0), log)))
        self.enterContext(mock.patch.object(service, 'gsv_device', lambda _: 'cpu'))
        self.enterContext(mock.patch.object(service.engines, 'text_frontend', lambda: ('python', 'script')))
        self.engine = service.Engine('gsv', service.LOGS)
        self.addCleanup(self.engine.stop)

    def test_the_log_told_is_of_the_program_that_ended(self):
        self.two([sys.executable, '-I', '-c', 'raise SystemExit("no onnxruntime")'],
                 [sys.executable, '-I', '-c', 'import time; print("listening", flush=True); time.sleep(60)'])
        self.engine.start('v5turbo')
        self.assertEqual(self.wait('failed')['details'], 'no onnxruntime')

    def test_a_program_that_cannot_start_ends_the_other(self):
        self.two([sys.executable, '-I', '-c', 'import time; time.sleep(60)'], ['/no/such/program'])
        with mock.patch.object(service, 'terminate', wraps=service.terminate) as terminate: self.engine.start('v5turbo')
        self.assertEqual(self.engine.status()['state'], 'failed')
        self.assertIsNotNone(terminate.call_args.args[0].poll())


@unittest.skipIf(sys.platform == 'win32', 'no such signals on Windows')
class EndTest(unittest.TestCase):
    def test_closing_the_terminal_deletes_the_recordings(self):
        with tempfile.TemporaryDirectory() as folder:
            port = service.free_port()
            proc = subprocess.Popen([sys.executable, '-I', '-B', str(ROOT / 'voice/service.py'), '--port', str(port)],
                                    env={**os.environ, 'TMPDIR': folder}, stdout=subprocess.PIPE)
            proc.stdout.readline()
            self.assertEqual(len(os.listdir(folder)), 1)
            proc.send_signal(signal.SIGHUP)
            self.assertEqual((proc.wait(20), os.listdir(folder)), (0, []))
            proc.stdout.close()


class InstallTest(unittest.TestCase):
    def test_a_cancel_ends_the_build(self):
        installer = service.Installer()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(service, 'LOGS', Path(folder)), \
                mock.patch.object(installer, 'need_tools'), mock.patch.object(service.engines, 'built', lambda _: None), \
                mock.patch.object(service.engines, 'build', lambda _, run: run([sys.executable, '-c', 'import time; time.sleep(60)'], check=True)):
            installer.start('breeze', 'q8_0', 'auto')
            with self.assertRaises(service.Refused): installer.start('gsv', 'v5turbo', 'auto')
            started = time.monotonic()
            installer.cancel()
            self.assertLess(time.monotonic() - started, 10)
            self.assertIsNone(installer.job)

    def test_a_failed_build_says_why(self):
        installer = service.Installer()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(service, 'LOGS', Path(folder)), \
                mock.patch.object(installer, 'need_tools'), mock.patch.object(service.engines, 'built', lambda _: None), \
                mock.patch.object(service.engines, 'build', lambda _, run: run([sys.executable, '-c', 'raise SystemExit("no compiler")'], check=True)):
            installer.start('breeze', 'q8_0', 'auto')
            installer.thread.join(20)
        self.assertEqual((installer.job['state'], installer.job['reason'], installer.job['details']), ('failed', 'build', 'no compiler'))


if __name__ == '__main__':
    unittest.main()
