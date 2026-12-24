"""The local voice service: installs, starts and speaks with the two engines, over HTTP on this computer only.

python3.12 -I voice/service.py [--port 48952] [--with-parent]

GET  /status                                       engines, their models and the install that runs
POST /install {engine, model, source}              builds the engine and downloads its model; one at a time
POST /cancel                                       stops the install; what was downloaded stays for the next one
POST /start   {engine, model}    POST /stop {engine}
POST /voices  {audio, text, language}              audio: a WAV in base64; answers {id}. Kept in a temporary folder until
                                                   DELETE /voices/<id> or the service ends
POST /speak   {engine, text, language, voice, emotion}   mono s16le PCM as it is made; X-Sample-Rate says how fast. The
                                                   connection drops without its last chunk when the speech fails
Every POST body is JSON. source: auto, huggingface or hf_mirror. Standard library only.

Requests must name this computer as their host and send JSON, so no web page of another site can use the service.
"""
import argparse
import base64
import binascii
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import wave

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engines  # noqa: E402
import models  # noqa: E402

LOGS = models.VOICE.parent / '.local/logs'
HOST = '127.0.0.1'
INSTRUCTIONS = json.loads((models.VOICE / 'breeze/instructions.json').read_text(encoding='utf-8'))
LANGUAGES = {'breeze': ('zh', 'en'), 'gsv': ('zh', 'en', 'ja', 'yue')}
EMOTIONS = ('calm', *INSTRUCTIONS['zh'])
EMOTION_CFG = '1.5'  # how strongly Breeze follows an instruction; a plain clone has none and takes 1
MAX_TEXT = 300  # characters
SPLIT = '600'  # breeze-server speaks longer text sentence by sentence, as one go ends after 60 s; a Chinese character counts 3
VOICE_S = (3, 10)  # seconds GPT-SoVITS wants of a reference
MAX_BODY = 8 << 20
READY_S = 300
WAV_HEADER = 44  # what gsv_server sends before its PCM
BUSY_S = 3  # seconds a request that breeze-server answers 409 is sent again: it may still finish one that was cut off


class Refused(Exception):
    """An answer that is no 200: status, reason, details."""


def free_port():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def terminate(proc):
    """Ends proc and what it started."""
    if proc.poll() is not None: return
    if engines.PLATFORM == 'windows-x64':
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)], capture_output=True)
    else:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


def spawn(argv, log, **options):
    """argv with its output in log, in a process group of its own."""
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                            start_new_session=True, **options)


def tail(path):
    lines = [line.strip() for line in path.read_text(encoding='utf-8', errors='replace').splitlines() if line.strip()]
    return '\n'.join(lines[-6:])


class Installer:
    """Builds and downloads what one engine needs. job: None, or what the page shows of the install."""

    def __init__(self):
        self.job, self.stop, self.thread, self.lock = None, threading.Event(), None, threading.Lock()

    def start(self, engine, model, source):
        with self.lock:
            if self.thread and self.thread.is_alive(): raise Refused(409, 'busy')
            self.stop.clear()
            self.job = {'engine': engine, 'model': model, 'state': 'running', 'step': 'build', 'done': 0, 'total': 0}
            self.thread = threading.Thread(target=self.run, args=(engine, model, source), daemon=True)
            self.thread.start()

    def cancel(self):
        self.stop.set()
        if self.thread: self.thread.join(15)

    def show(self, step, done=0, total=0):
        self.job = {**self.job, 'step': step, 'done': done, 'total': total}

    def run(self, engine, model, source):
        try:
            if not engines.built(engine):
                self.show('build')
                self.need_tools()
                engines.build(engine, self.command(engine, lambda: self.show('build', *self.compiled(engine))))
            if engine == 'gsv' and not engines.text_frontend():
                self.show('text')
                engines.prepare_text_frontend(self.command('text', lambda: None))
            models.download(models.files(engine, model), source, self.stop, self.show)
            self.job = None
        except models.Cancelled:
            self.job = None
        except models.Failed as error:
            self.job = {**self.job, 'state': 'failed', 'reason': error.args[0], 'details': ' '.join(map(str, error.args[1:]))}
        except OSError as error:
            self.job = {**self.job, 'state': 'failed', 'reason': 'files', 'details': str(error)}
        except Exception as error:
            self.job = {**self.job, 'state': 'failed', 'reason': 'unexpected', 'details': repr(error)}
            raise

    @staticmethod
    def need_tools():
        if engines.PLATFORM is None: raise models.Failed('system')
        missing = [name for name in ('git', *(('cmake',) if sys.platform == 'darwin' else ())) if not shutil.which(name)]
        if sys.platform == 'darwin' and subprocess.run(['xcrun', '-f', 'metal'], capture_output=True).returncode:
            missing.append('Xcode (Metal)')
        if missing: raise models.Failed('tools', ', '.join(missing))

    @staticmethod
    def compiled(engine):
        """(done, total) by the last progress mark of the engine's build log."""
        try:
            log = (engines.CACHE / f'{engine}-build/work/build.log').read_text(encoding='utf-8', errors='replace')
        except OSError:
            return 0, 0
        marks = re.findall(r'^\[\s*(\d+)(?:%|/(\d+))\]', log, re.M)
        return (int(marks[-1][0]), int(marks[-1][1] or 100)) if marks else (0, 0)

    def command(self, name, progress):
        """A subprocess.run for engines.py that a cancel ends; its output goes to .local/logs/install-<name>.log."""
        def run(argv, check, **options):
            LOGS.mkdir(parents=True, exist_ok=True)
            path = LOGS / f'install-{name}.log'
            with path.open('ab') as log:
                proc = spawn(argv, log, **options)
                try:
                    while proc.poll() is None:
                        progress()
                        if self.stop.wait(0.5): raise models.Cancelled
                finally:
                    terminate(proc)
            if proc.returncode: raise models.Failed('text_part' if name == 'text' else 'build', tail(path))
        return run


class Engine:
    """One engine's processes. state: stopped, starting, ready or failed (reason, details)."""

    def __init__(self, name, voices):
        self.name, self.voices = name, voices
        self.state, self.reason, self.details, self.model = 'stopped', None, None, None
        self.procs, self.port, self.token = {}, None, None  # name of its log -> process
        self.lock, self.speaking, self.run = threading.Lock(), threading.Lock(), 0

    def status(self):
        with self.lock:
            if self.state == 'ready' and any(proc.poll() is not None for proc in self.procs.values()):
                self.end('failed', 'stopped_itself')
            return {'state': self.state, 'reason': self.reason, 'details': self.details, 'model': self.model}

    def start(self, model):
        with self.lock:
            if self.state in ('starting', 'ready') and self.model == model: return
            if not installed(self.name, model): raise Refused(409, 'not_installed')
            self.end('starting')
            self.model = model
            LOGS.mkdir(parents=True, exist_ok=True)
            try:
                checks = (self.breeze if self.name == 'breeze' else self.gsv)(model)
            except OSError as error:
                self.end('failed', 'stopped_itself')
                self.details = str(error)
                return
            threading.Thread(target=self.await_ready, args=(self.run, checks), daemon=True).start()

    def stop(self):
        with self.lock: self.end('stopped')

    def end(self, state, reason=None):
        """Ends the processes; the lock is held."""
        ended = next((log for log, proc in self.procs.items() if proc.poll() is not None), self.name)
        details = tail(LOGS / f'{ended}.log') if reason else None
        for proc in reversed(self.procs.values()): terminate(proc)
        self.run += 1
        self.procs, self.state, self.reason, self.details = {}, state, reason, details

    def breeze(self, model):
        self.port, self.token = free_port(), secrets.token_urlsafe(24)
        with (LOGS / 'breeze.log').open('wb') as log:
            self.procs['breeze'] = spawn([str(engines.built('breeze')), str(models.breeze_file(model).path), '--host', HOST, '--port', str(self.port),
                            '--ws-port', '-1', '--split-chars', SPLIT, '--parallel', '1', '--token', self.token,
                            '--parent-pid', str(os.getpid())], log, cwd=self.voices)
        return [(self.port, lambda body: body.get('loaded') is True)]

    def gsv(self, model):
        python, script = engines.text_frontend()
        text_port, self.port, self.token = free_port(), free_port(), secrets.token_urlsafe(24)
        env = {**os.environ, 'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '2', 'ORT_NUM_THREADS': '2',
               **models.text_environment()}
        server = str(engines.built('gsv'))
        with (LOGS / 'gsv.log').open('wb') as log, (LOGS / 'gsv-text.log').open('wb') as text_log:
            self.procs['gsv-text'] = spawn([str(python), '-I', '-B', '-X', 'utf8', str(script), '--host', HOST, '--port', str(text_port),
                          '--parent-pid', str(os.getpid())], text_log, env=env, cwd=self.voices)
            self.procs['gsv'] = spawn([server, '--models', str(models.GSV_DIR), '--device', gsv_device(server), '--host', HOST,
                            '--port', str(self.port), '--sidecar', f'{HOST}:{text_port}', '--token', self.token,
                            '--allow-path', str(self.voices), '--log-dir', str(LOGS), '--parent-pid', str(os.getpid())],
                           log, env=env, cwd=self.voices)
        return [(text_port, lambda body: body.get('ready') is True),
                (self.port, lambda body: body.get('engine') == 'ready' and body.get('sidecar') is True)]

    def await_ready(self, run, checks):
        deadline = time.monotonic() + READY_S
        for port, ready in checks:
            while True:
                with self.lock:
                    if self.run != run: return  # stopped or started again
                    if any(proc.poll() is not None for proc in self.procs.values()): return self.end('failed', 'stopped_itself')
                    if time.monotonic() > deadline: return self.end('failed', 'too_slow')
                if ready(self.health(port)): break
                time.sleep(0.1)
        with self.lock:
            if self.run == run: self.state = 'ready'

    def health(self, port):
        conn = http.client.HTTPConnection(HOST, port, timeout=2)
        try:
            conn.request('GET', '/health', headers={'Authorization': f'Bearer {self.token}'})
            reply = conn.getresponse()
            return json.loads(reply.read()) if reply.status == 200 else {}
        except (OSError, http.client.HTTPException, ValueError):
            return {}
        finally:
            conn.close()

    def speak(self, text, language, voice, emotion):
        """(the engine's connection, its open answer, the PCM's sample rate)."""
        if self.state != 'ready': raise Refused(409, 'not_ready')
        if self.name == 'breeze':
            path, body, kind, rate = '/v1/audio/speech', *breeze_request(text, language, voice, emotion), 24000
        else:
            path, kind, rate = '/tts', 'application/json', 48000
            body = json.dumps({'text': text, 'text_lang': language, 'ref_audio_path': str(voice['path']), 'prompt_text': voice['text'],
                               'prompt_lang': voice['language'], 'stream': True}).encode()
        deadline = time.monotonic() + BUSY_S
        while True:
            conn = http.client.HTTPConnection(HOST, self.port, timeout=120)
            try:
                conn.request('POST', path, body, {'Authorization': f'Bearer {self.token}', 'Content-Type': kind})
                reply = conn.getresponse()
                if reply.status == 200:
                    if self.name == 'gsv': reply.read(WAV_HEADER)
                    return conn, reply, rate
                said = reply.read(400).decode('utf-8', 'replace')
            except (OSError, http.client.HTTPException) as error:
                conn.close()
                raise Refused(502, 'speech_failed', type(error).__name__)
            conn.close()
            if reply.status != 409 or time.monotonic() > deadline: raise Refused(502, 'speech_failed', said)
            time.sleep(0.1)


def gsv_device(server):
    """gsv_server's --device: the discrete GPU with the most memory, else the first integrated one, else cpu."""
    listed = subprocess.run([server, '--list-devices'], capture_output=True, text=True, encoding='utf-8', errors='replace').stdout
    gpus = [(kind == 'GPU', float(total), -int(number)) for number, kind, total in
            re.findall(r'^\s*#(\d+)\s+(GPU|iGPU)\s+.*\([\d.]+/([\d.]+) GiB free\)\s*$', listed, re.M)]
    return f'gpu:{-max(gpus)[2]}' if gpus else 'cpu'


def breeze_request(text, language, voice, emotion):
    """(body, content type) of breeze-server's speech form."""
    fields = {'text': text, 'ref_text': voice['text'], 'seed': str(secrets.randbelow(2**31)),
              'instruction': INSTRUCTIONS[language].get(emotion, ''), 'cfg_scale': EMOTION_CFG if emotion != 'calm' else '1'}
    boundary = secrets.token_hex(16)
    body = b''.join(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
                    for name, value in fields.items())
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="ref_audio"; filename="voice.wav"\r\n'
             'Content-Type: application/octet-stream\r\n\r\n').encode() + voice['path'].read_bytes()
    return body + f'\r\n--{boundary}--\r\n'.encode(), f'multipart/form-data; boundary={boundary}'


def installed(engine, model):
    return bool(engines.built(engine) and (engine == 'breeze' or engines.text_frontend())
                and all(file.here() for file in models.files(engine, model)))


class Service(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != 'nt'  # on Windows it would let two programs share the port

    def __init__(self, port):
        super().__init__((HOST, port), Handler)
        self.folder = Path(tempfile.mkdtemp(prefix='local-tts-voices-')).resolve()
        self.installer = Installer()
        self.engines = {name: Engine(name, self.folder) for name in LANGUAGES}
        self.voices = {}

    def close(self):
        self.installer.cancel()
        for engine in self.engines.values(): engine.stop()
        shutil.rmtree(self.folder, ignore_errors=True)
        self.server_close()

    def status(self):
        def left(engine, model): return sum(file.bytes for file in models.files(engine, model) if not file.here())
        choices = {'breeze': [(entry['id'], entry['name'], entry['bytes']) for entry in models.BREEZE['models']],
                   'gsv': [('v5turbo', 'V5 turbo', sum(file.bytes for file in models.gsv_files()))]}
        return {'system': engines.PLATFORM, 'install': self.installer.job, 'max_text': MAX_TEXT, 'voice_s': VOICE_S,
                'engines': {name: {**engine.status(), 'languages': LANGUAGES[name],
                                   'emotions': EMOTIONS if name == 'breeze' else (),
                                   'built': bool(engines.built(name) and (name == 'breeze' or engines.text_frontend())),
                                   'models': [{'id': key, 'name': label, 'bytes': total, 'left': left(name, key),
                                               'default': name == 'gsv' or key == models.DEFAULT_BREEZE}
                                              for key, label, total in choices[name]]}
                            for name, engine in self.engines.items()}}

    def add_voice(self, body):
        text, language = body['text'].strip(), body['language']
        if not text: raise Refused(400, 'no_words')
        if language not in LANGUAGES['gsv']: raise Refused(400, 'language')
        try:
            data = base64.b64decode(body['audio'], validate=True)
            with wave.open(io.BytesIO(data)) as clip:
                seconds, shape = clip.getnframes() / clip.getframerate(), (clip.getnchannels(), clip.getsampwidth())
        except (binascii.Error, wave.Error, EOFError, ZeroDivisionError):
            raise Refused(400, 'audio')
        if shape != (1, 2): raise Refused(400, 'audio')
        if not VOICE_S[0] <= seconds <= VOICE_S[1]: raise Refused(400, 'length')
        name = secrets.token_hex(8)
        path = self.folder / f'{name}.wav'
        path.write_bytes(data)
        self.voices[name] = {'path': path, 'text': text, 'language': language}
        return {'id': name}


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def answer(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_request(self, work):
        # A page of another site that resolves its own name to this computer still names itself as the host.
        if self.headers.get('Host', '').rsplit(':', 1)[0] not in (HOST, 'localhost'):
            self.close_connection = True
            return self.answer(403, {'reason': 'host'})
        try:
            body = work()
            if body is not None: self.answer(200, body)
        except Refused as error:
            self.answer(error.args[0], {'reason': error.args[1], 'details': ' '.join(error.args[2:])})

    def body(self, **fields):
        """The JSON object sent, with the fields named and of the type given; Refused otherwise."""
        length = int(self.headers.get('Content-Length') or 0)
        if self.headers.get('Content-Type') != 'application/json' or length > MAX_BODY:
            self.close_connection = True  # the body stays unread
            raise Refused(400, 'body')
        try:
            body = json.loads(self.rfile.read(length))
        except ValueError:
            raise Refused(400, 'body')
        if not isinstance(body, dict) or any(not isinstance(body.get(name), kind) for name, kind in fields.items()):
            raise Refused(400, 'body')
        return body

    def engine_body(self, **fields):
        """body() that names an engine, and a model of it when it names one."""
        body = self.body(engine=str, **fields)
        if body['engine'] not in LANGUAGES: raise Refused(400, 'engine')
        if 'model' in fields and body['model'] not in (
                [entry['id'] for entry in models.BREEZE['models']] if body['engine'] == 'breeze' else ['v5turbo']):
            raise Refused(400, 'model')
        return body

    def do_GET(self):
        self.handle_request(lambda: self.server.status() if self.path == '/status' else self.missing())

    def do_DELETE(self):
        def work():
            voice = self.server.voices.pop(self.path.removeprefix('/voices/'), None)
            if voice is None: return self.missing()
            voice['path'].unlink()
            return {}
        self.handle_request(work)

    def do_POST(self):
        routes = {'/install': self.install, '/cancel': self.cancel, '/start': self.start, '/stop': self.stop,
                  '/voices': lambda: self.server.add_voice(self.body(audio=str, text=str, language=str)), '/speak': self.speak}
        self.handle_request(routes.get(self.path, self.missing))

    def missing(self):
        self.close_connection = True
        raise Refused(404, 'path')

    def install(self):
        body = self.engine_body(model=str, source=str)
        self.server.installer.start(body['engine'], body['model'], body['source'])
        return {}

    def cancel(self):
        self.body()
        self.server.installer.cancel()
        return {}

    def start(self):
        body = self.engine_body(model=str)
        self.server.engines[body['engine']].start(body['model'])
        return {}

    def stop(self):
        self.server.engines[self.engine_body()['engine']].stop()
        return {}

    def speak(self):
        body = self.engine_body(text=str, language=str, voice=str, emotion=str)
        engine, text = self.server.engines[body['engine']], body['text'].strip()
        if not text or len(text) > MAX_TEXT: raise Refused(400, 'text')
        if body['language'] not in LANGUAGES[engine.name]: raise Refused(400, 'language')
        if body['emotion'] not in (EMOTIONS if engine.name == 'breeze' else ('calm',)): raise Refused(400, 'emotion')
        voice = self.server.voices.get(body['voice'])
        if voice is None: raise Refused(404, 'voice')
        with engine.speaking:
            conn, reply, rate = engine.speak(text, body['language'], voice, body['emotion'])
            self.send_response(200)
            self.send_header('Content-Type', 'audio/pcm')
            self.send_header('X-Sample-Rate', str(rate))
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            try:
                while block := reply.read1(1 << 16):  # raises when the engine dropped the connection
                    self.wfile.write(b'%x\r\n%b\r\n' % (len(block), block))
                self.wfile.write(b'0\r\n\r\n')
            except (OSError, http.client.HTTPException):
                self.close_connection = True
            finally:
                conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--port', type=int, default=48952)
    parser.add_argument('--with-parent', action='store_true', help='end when standard input closes, as it does when the program that holds it ends')
    args = parser.parse_args()
    service = Service(args.port)
    done = threading.Event()
    for name in {'SIGINT', 'SIGTERM', 'SIGHUP'} & set(dir(signal)): signal.signal(getattr(signal, name), lambda *_: done.set())
    if args.with_parent: threading.Thread(target=lambda: (sys.stdin.read(), done.set()), daemon=True).start()
    threading.Thread(target=service.serve_forever, daemon=True).start()
    print(f'http://{HOST}:{args.port}', flush=True)
    while not done.wait(1): pass  # Windows delivers Ctrl+C only between waits
    service.shutdown()
    service.close()


if __name__ == '__main__':
    main()
