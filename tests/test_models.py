"""The download of voice/models.py against a server on this computer: it goes on where it stopped, takes nothing whose sha256
is another one, and can be stopped."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'voice'))
import models  # noqa: E402

DATA = bytes(range(256)) * 20000  # 5 MB


class Files(BaseHTTPRequestHandler):
    ranges, cut, ignore_range, body = [], 0, False, DATA

    def log_message(self, *args):
        pass

    def do_GET(self):
        cls, wanted = type(self), self.headers.get('Range')
        cls.ranges.append(wanted)
        start = int(wanted[6:-1]) if wanted and not cls.ignore_range else 0
        data = cls.body[start:]
        self.send_response(206 if start else 200)
        if start: self.send_header('Content-Range', f'bytes {start}-{len(cls.body) - 1}/{len(cls.body)}')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        if cls.cut:
            data, cls.cut = data[:cls.cut], 0
        self.wfile.write(data)


class DownloadTest(unittest.TestCase):
    def setUp(self):
        Files.ranges, Files.cut, Files.ignore_range, Files.body = [], 0, False, DATA
        server = ThreadingHTTPServer(('127.0.0.1', 0), Files)
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f'http://127.0.0.1:{server.server_address[1]}/file'
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.stop = threading.Event()
        self.steps = []

    def file(self, data=DATA, unpack=None):
        return models.File(self.root / 'a/file', self.url, len(data), hashlib.sha256(data).hexdigest(), unpack)

    def download(self, file):
        models.download([file], 'auto', self.stop, lambda *step: self.steps.append(step))

    def test_whole_file(self):
        file = self.file()
        self.download(file)
        self.assertEqual(file.path.read_bytes(), DATA)
        self.assertFalse(file.partial.exists())
        self.assertEqual(self.steps[-1], ('verify', len(DATA), len(DATA)))
        self.download(file)
        self.assertEqual(Files.ranges, [None], 'a file that is there was downloaded again')

    def test_goes_on_where_it_stopped(self):
        file = self.file()
        file.path.parent.mkdir()
        file.partial.write_bytes(DATA[:1_000_000])
        self.download(file)
        self.assertEqual(Files.ranges, ['bytes=1000000-'])
        self.assertEqual(file.path.read_bytes(), DATA)

    def test_connection_lost(self):
        Files.cut = 3 << 20
        file = self.file()
        self.download(file)
        self.assertEqual(Files.ranges, [None, f'bytes={3 << 20}-'])
        self.assertEqual(file.path.read_bytes(), DATA)

    def test_server_that_ignores_the_range(self):
        Files.ignore_range = True
        file = self.file()
        file.path.parent.mkdir()
        file.partial.write_bytes(DATA[:1_000_000])
        self.download(file)
        self.assertEqual(file.path.read_bytes(), DATA)

    def test_changed_file_is_refused(self):
        Files.body = DATA[:-1] + b'x'
        file = self.file()
        with self.assertRaises(models.Failed) as failed: self.download(file)
        self.assertEqual(failed.exception.args[0], 'sha256')
        self.assertEqual(list(file.path.parent.iterdir()), [])

    def test_stopped_keeps_what_came(self):
        file = self.file()
        with self.assertRaises(models.Cancelled):
            models.download([file], 'auto', self.stop, lambda step, done, total: done > 2 << 20 and self.stop.set())
        self.assertFalse(file.path.exists())
        self.assertGreater(file.partial.stat().st_size, 2 << 20)
        self.stop.clear()
        self.download(file)
        self.assertEqual(file.path.read_bytes(), DATA)

    def test_stopping_before_a_server_without_ranges_answers_keeps_what_came(self):
        file = self.file()
        file.path.parent.mkdir(parents=True, exist_ok=True)
        file.partial.write_bytes(DATA[:1000])
        self.stop.set()
        with self.assertRaises(models.Cancelled): self.download(file)
        self.assertEqual(file.partial.stat().st_size, 1000)

    def test_a_file_of_the_users_own_is_left_alone(self):
        file = self.file()
        file.path.parent.mkdir(parents=True, exist_ok=True)
        file.path.write_bytes(b'mine')
        with self.assertRaises(models.Failed) as failed: self.download(file)
        self.assertEqual(failed.exception.args[0], 'other_file')
        self.assertEqual(file.path.read_bytes(), b'mine')

    def test_an_archive_that_cannot_be_unpacked_is_told(self):
        Files.body = b'no archive at all'
        with self.assertRaises(models.Failed) as failed: self.download(self.file(Files.body, self.root / 'words'))
        self.assertEqual(failed.exception.args[0], 'unpack')

    def test_full_disk(self):
        with mock.patch.object(models.shutil, 'disk_usage', return_value=mock.Mock(free=1 << 20)):
            with self.assertRaises(models.Failed) as failed: self.download(self.file())
        self.assertEqual(failed.exception.args[0], 'disk_space')

    def test_archive_becomes_its_folder(self):
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode='w:gz') as archive:
            member = tarfile.TarInfo('top/words.txt')
            member.size = 5
            archive.addfile(member, io.BytesIO(b'words'))
        Files.body = packed.getvalue()
        file = self.file(Files.body, self.root / 'words')
        self.assertFalse(file.here())
        self.download(file)
        self.assertEqual((self.root / 'words/words.txt').read_bytes(), b'words')
        self.assertTrue(file.here())

    def test_mirror(self):
        url = models.breeze_file('q8_0').url
        self.assertEqual(models.pick_host('hf_mirror', url), 'hf_mirror')
        with mock.patch.object(models.urllib.request, 'urlopen', side_effect=OSError):
            self.assertEqual(models.pick_host('auto', url), 'hf_mirror')


class PinTest(unittest.TestCase):
    def test_every_model_file_is_pinned(self):
        for file in [models.breeze_file(entry['id']) for entry in models.BREEZE['models']] + models.gsv_files():
            with self.subTest(file.url):
                self.assertRegex(file.sha256, r'^[0-9a-f]{64}$')
                self.assertGreater(file.bytes, 0)
                self.assertRegex(file.url, r'/resolve/[0-9a-f]{40}/|/releases/download/')

    def test_the_locks_name_the_patches_as_they_are(self):
        for engine in ('breeze', 'gsv'):
            folder = models.VOICE / engine
            pinned = {folder / patch['file']: patch['sha256'] for patches in
                      json.loads((folder / 'lock.json').read_text(encoding='utf-8'))['patches'].values() for patch in patches}
            if engine == 'gsv':
                front = json.loads((folder / 'frontend.lock.json').read_text(encoding='utf-8'))['patches']
                pinned |= {folder / 'patches/frontend' / name: sha256 for name, sha256 in front.items()}
            self.assertEqual(set(pinned), set((folder / 'patches').rglob('*.patch')))
            for path, sha256 in pinned.items():
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), sha256, path.name)


if __name__ == '__main__':
    unittest.main()
