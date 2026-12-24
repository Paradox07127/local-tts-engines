#!/usr/bin/env python3
"""Opens the voice tool: python3.12 demo.py

Serves web/ at http://127.0.0.1:48951 and hands /api/ on to the voice service (voice/service.py), which it starts unless one
answers already. Both listen on this computer only. Standard library only.

  --install breeze|gsv   also install this engine at once (the page has buttons for it)
  --model ID             which Breeze model: q8_0 (default, 3.57 GB), q4_k (2.54 GB) or f16 (6.28 GB)
  --source NAME          where models come from: auto (default), huggingface or hf_mirror
  --samples-only         only the page with its recorded samples
  --no-browser           do not open the page
"""
import argparse
from functools import partial
import http.client
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import webbrowser

ROOT = Path(__file__).resolve().parent
HOST = '127.0.0.1'
CHUNK = 1 << 16


def ask(port, method, path, body=None, timeout=30):
    """(status, JSON) of the service on port; OSError when none answers."""
    conn = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        conn.request(method, path, json.dumps(body) if body is not None else None, {'Content-Type': 'application/json'})
        reply = conn.getresponse()
        return reply.status, json.loads(reply.read())
    finally:
        conn.close()


class Page(SimpleHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, '.js': 'text/javascript', '.m4a': 'audio/mp4'}

    def __init__(self, *args, service_port, **options):
        self.service_port = service_port
        super().__init__(*args, directory=str(ROOT / 'web'), **options)

    def log_message(self, *args):
        pass

    def handle(self):
        try: super().handle()
        except ConnectionError: pass  # the browser drops requests for audio it no longer needs

    def end_headers(self):
        self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    def do_GET(self):
        self.pass_on() if self.path.startswith('/api/') else super().do_GET()

    def do_POST(self):
        self.pass_on()

    def do_DELETE(self):
        self.pass_on()

    def pass_on(self):
        """Sends the request to the service and its answer back as it comes. The Host the browser named goes along: the
        service refuses pages of other sites by it."""
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        conn = http.client.HTTPConnection(HOST, self.service_port, timeout=180)
        try:
            if not self.path.startswith('/api/'): return self.send_error(404)
            headers = {name: self.headers[name] for name in ('Host', 'Content-Type') if self.headers[name]}
            try:
                conn.request(self.command, self.path.removeprefix('/api'), body or None, headers)
                reply = conn.getresponse()
            except (OSError, http.client.HTTPException):
                return self.send_error(502)
            self.send_response(reply.status)
            for name in ('Content-Type', 'Content-Length', 'X-Sample-Rate'):
                if reply.headers[name]: self.send_header(name, reply.headers[name])
            chunked = reply.headers['Content-Length'] is None
            if chunked: self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            while block := reply.read1(CHUNK):
                self.wfile.write(b'%x\r\n%b\r\n' % (len(block), block) if chunked else block)
            if chunked: self.wfile.write(b'0\r\n\r\n')
        except (OSError, http.client.HTTPException):
            self.close_connection = True  # without the last chunk, so the page sees that the speech broke off
        finally:
            conn.close()


def start_service(port):
    """The service's process, None when one answers on port already."""
    try:
        if ask(port, 'GET', '/status')[0] == 200: return None
    except (OSError, ValueError):
        pass
    proc = subprocess.Popen([sys.executable, '-I', str(ROOT / 'voice/service.py'), '--port', str(port), '--with-parent'],
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
    while proc.poll() is None:
        try:
            ask(port, 'GET', '/status')
            return proc
        except OSError:
            time.sleep(0.1)
    sys.exit(f'The voice service did not start; is port {port} in use?')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--port', type=int, default=48951)
    parser.add_argument('--service-port', type=int, default=48952)
    parser.add_argument('--install', choices=('breeze', 'gsv'))
    parser.add_argument('--model', choices=('q8_0', 'q4_k', 'f16'), default='q8_0')
    parser.add_argument('--source', choices=('auto', 'huggingface', 'hf_mirror'), default='auto')
    parser.add_argument('--samples-only', action='store_true')
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12) and not args.samples_only:
        sys.exit(f'This is Python {sys.version_info[0]}.{sys.version_info[1]}; the text part of GPT-SoVITS needs Python 3.12: python3.12 demo.py')
    ThreadingHTTPServer.allow_reuse_address = os.name != 'nt'  # on Windows it would let two programs share the port
    try:
        page = ThreadingHTTPServer((HOST, args.port), partial(Page, service_port=args.service_port))
    except OSError:
        sys.exit(f'Port {args.port} is in use. If the tool is open already, go to http://{HOST}:{args.port}')
    service = None if args.samples_only else start_service(args.service_port)
    done = threading.Event()
    for name in {'SIGINT', 'SIGTERM', 'SIGHUP'} & set(dir(signal)): signal.signal(getattr(signal, name), lambda *_: done.set())
    threading.Thread(target=page.serve_forever, daemon=True).start()
    if args.install:
        model = args.model if args.install == 'breeze' else 'v5turbo'
        status, body = ask(args.service_port, 'POST', '/install', {'engine': args.install, 'model': model, 'source': args.source})
        if status != 200: print(f'Not installing: {body["reason"]}', flush=True)
    print(f'http://{HOST}:{args.port}   Ctrl+C ends it', flush=True)
    if not args.no_browser: webbrowser.open(f'http://{HOST}:{args.port}')
    while not done.wait(1): pass  # Windows delivers Ctrl+C only between waits
    page.shutdown()
    if service:
        service.stdin.close()  # the service ends its engines and leaves
        service.wait(30)


if __name__ == '__main__':
    main()
