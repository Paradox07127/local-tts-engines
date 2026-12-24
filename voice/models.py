"""The model files of both engines: which ones there are, where they are kept, and their download.

A file is downloaded through <name>.partial, which the next download goes on with, and takes its name only once its sha256 is
the pinned one. BREEZE_MODEL_DIR and GSV_BASE_DIR name folders that already hold the files. Standard library only.
"""
from dataclasses import dataclass
import errno
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import urllib.error
import urllib.request

VOICE = Path(__file__).resolve().parent
ROOT = VOICE.parent / '.local/models'
BREEZE = json.loads((VOICE / 'breeze/models.json').read_text(encoding='utf-8'))
GSV = json.loads((VOICE / 'gsv/base_manifest.json').read_text(encoding='utf-8'))
BREEZE_DIR = Path(os.environ.get('BREEZE_MODEL_DIR') or ROOT / 'breeze' / BREEZE['commit'][:7]).absolute()
GSV_DIR = Path(os.environ.get('GSV_BASE_DIR') or ROOT / 'gsv' / GSV['version']).absolute()
DEFAULT_BREEZE = next(model['id'] for model in BREEZE['models'] if model.get('default'))
HOSTS = {'huggingface': 'https://huggingface.co/', 'hf_mirror': 'https://hf-mirror.com/'}
SPACE_MARGIN = 256 << 20  # bytes a download leaves free on its disk
RETRIES = 5  # failed attempts per file
TIMEOUT_S = 30
HEAD_TIMEOUT_S = 5  # auto takes the mirror when Hugging Face does not answer a HEAD within it
CHUNK = 1 << 20


class Cancelled(Exception):
    """The stop Event was set."""


class Failed(Exception):
    """args: a reason ('disk_space', 'other_file', 'download', 'sha256', 'unpack' and service.py's own), then details."""


@dataclass(frozen=True)
class File:
    path: Path
    url: str
    bytes: int
    sha256: str
    unpack: Path | None = None  # the folder that the tar.gz's one top folder becomes; the archive is not kept

    def here(self):
        if self.unpack: return self.unpack.is_dir()
        return self.path.is_file() and self.path.stat().st_size == self.bytes

    @property
    def partial(self):
        return self.path.with_name(self.path.name + '.partial')


def breeze_file(model):
    entry = next(entry for entry in BREEZE['models'] if entry['id'] == model)
    return File(BREEZE_DIR / entry['file'], f'{HOSTS["huggingface"]}{BREEZE["repo"]}/resolve/{BREEZE["commit"]}/{entry["file"]}',
                entry['bytes'], entry['sha256'])


def gsv_files():
    return [File(GSV_DIR / entry['name'], entry['url'], entry['bytes'], entry['sha256'],
                 GSV_DIR / entry['unpack'] if 'unpack' in entry else None) for entry in GSV['files']]


def files(engine, model):
    return [breeze_file(model)] if engine == 'breeze' else gsv_files()


def text_environment():
    """The variables that tell GPT-SoVITS's text front end where its data is."""
    data = GSV_DIR / 'frontend'
    return {'GSV_G2PW_MODEL': str(data / 'g2pw'), 'GSV_BERT_DIR': str(data / 'bert_tokenizer'),
            'NLTK_DATA': str(GSV_DIR / 'nltk_data'), 'GSV_FAST_LANGDETECT': str(data / 'fast_langdetect'),
            'OPEN_JTALK_DICT_DIR': str(data / 'open_jtalk_dic_utf_8-1.11')}


def pick_host(source, url):
    """The HOSTS key for url: source when it names one; for 'auto', Hugging Face when it answers, else the mirror."""
    if source in HOSTS: return source
    try:
        urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=HEAD_TIMEOUT_S).close()
    except urllib.error.HTTPError as error:
        error.close()  # an answer all the same
    except (OSError, http.client.HTTPException):
        return 'hf_mirror'
    return 'huggingface'


def size(path):
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


def fetch(url, file, stop, progress):
    """Brings file.partial to file.bytes, going on where it ends. progress(bytes in the partial)."""
    failures = 0
    while (have := size(file.partial)) != file.bytes:
        if have > file.bytes:
            file.partial.unlink()
            continue
        if failures == RETRIES: raise Failed('download', url)
        if failures and stop.wait(2 ** (failures - 1)): raise Cancelled
        try:
            request = urllib.request.Request(url, headers={'Range': f'bytes={have}-'} if have else {})
            if stop.is_set(): raise Cancelled
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                if stop.is_set(): raise Cancelled  # before a 200 answer empties the partial
                start = re.match(r'bytes (\d+)-', response.headers.get('Content-Range') or '')
                resumed = response.status == 206 and start and int(start[1]) == have
                # A server that ignores Range sends the whole file with 200; any other range cannot be appended.
                if response.status == 206 and not resumed: raise OSError('the server sent another range')
                done = have if resumed else 0
                with file.partial.open('ab' if resumed else 'wb') as out:
                    while done < file.bytes:
                        if stop.is_set(): raise Cancelled
                        block = response.read1(min(CHUNK, file.bytes - done))
                        if not block: raise OSError('the connection ended early')
                        out.write(block)
                        done += len(block)
                        progress(done)
        except (OSError, http.client.HTTPException) as error:
            if getattr(error, 'errno', None) == errno.ENOSPC: raise Failed('disk_space')
            if isinstance(error, urllib.error.HTTPError):
                error.close()
                if error.code == 416: file.partial.unlink(missing_ok=True)
            failures += 1


def digest(path, stop):
    found = hashlib.sha256()
    with path.open('rb') as source:
        while block := source.read(CHUNK * 4):
            if stop.is_set(): raise Cancelled
            found.update(block)
    return found.hexdigest()


def unpack(file):
    file.unpack.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.unpack-', dir=file.unpack.parent) as temporary:
        try:
            with tarfile.open(file.partial, 'r:gz') as archive: archive.extractall(temporary, filter='data')
        except tarfile.TarError as error:
            raise Failed('unpack', file.path.name, error)
        tops = list(Path(temporary).iterdir())
        if len(tops) != 1: raise Failed('unpack', file.path.name)
        os.replace(tops[0], file.unpack)
    file.partial.unlink()


def download(wanted, source, stop, progress):
    """Downloads the files of wanted that are missing. progress(step, bytes done, bytes in all): step is 'download' or
    'verify'."""
    missing = [file for file in wanted if not file.here()]
    if not missing: return
    # A file here has its name only once it is complete, so another one of that name is the user's own.
    if other := next((file.path for file in missing if not file.unpack and file.path.exists()), None): raise Failed('other_file', other)
    for file in missing: file.path.parent.mkdir(parents=True, exist_ok=True)
    total, before = sum(file.bytes for file in missing), 0
    left = sum(file.bytes - min(size(file.partial), file.bytes) for file in missing)
    if shutil.disk_usage(missing[0].path.parent).free < left + SPACE_MARGIN: raise Failed('disk_space')
    host = None
    for file in missing:
        url = file.url
        if url.startswith(HOSTS['huggingface']):
            host = host or pick_host(source, url)
            url = HOSTS[host] + url.removeprefix(HOSTS['huggingface'])
        progress('download', before + size(file.partial), total)
        fetch(url, file, stop, lambda done: progress('download', before + done, total))
        progress('verify', before + file.bytes, total)
        if digest(file.partial, stop) != file.sha256:
            file.partial.unlink()
            raise Failed('sha256', file.path.name)
        if file.unpack: unpack(file)
        else: os.replace(file.partial, file.path)
        before += file.bytes
