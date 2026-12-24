"""The engine binaries that breeze/build.py and gsv/build.py make, kept in .local/cache/<engine>-server/ under a digest of
what they are built from, so an engine is compiled again only when one of its sources changes; and GPT-SoVITS's text front
end with the Python packages it needs, in .local/cache/gsv-text/ by the same rule. Standard library only.

python3.12 -I voice/engines.py breeze|gsv   builds the engine unless it is there and prints the server's path
python3.12 -I voice/engines.py text         prepares the text front end unless it is there and prints its script's path
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

VOICE = Path(__file__).resolve().parent
CACHE = VOICE.parent / '.local/cache'
PLATFORM = {'darwin': 'macos-arm64', 'win32': 'windows-x64'}.get(sys.platform)
# The files each build.py writes, the server first.
FILES = {'breeze': {'macos-arm64': ('breeze-server',), 'windows-x64': ('breeze-server.exe',)},
         'gsv': {'macos-arm64': ('gsv_server',),
                 'windows-x64': ('gsv_server.exe', 'ggml.dll', 'ggml-base.dll', 'ggml-cpu.dll', 'ggml-vulkan.dll')}}


TEXT_PYTHON = 'Scripts/python.exe' if sys.platform == 'win32' else 'bin/python'


def digest(inputs):
    return hashlib.sha256(b''.join(hashlib.sha256(path.read_bytes()).digest() for path in inputs)).hexdigest()[:16]


def key(engine):
    source = VOICE / engine
    return digest([source / 'lock.json', source / 'build.py', VOICE / 'engine_build.py', *sorted((source / 'patches').glob('*.patch'))])


def built(engine):
    """The path of engine's server as this checkout builds it, None until it is built."""
    folder = CACHE / f'{engine}-server' / f'{PLATFORM}-{key(engine)}'
    files = FILES[engine].get(PLATFORM, ())
    return folder / files[0] if files and all((folder / name).is_file() for name in files) else None


def build(engine, run=subprocess.run):
    """built(), after building it when it is not there. run: called with the build's argv; CalledProcessError when it fails."""
    if server := built(engine):
        return server
    folder = CACHE / f'{engine}-server' / f'{PLATFORM}-{key(engine)}'
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.build-', dir=folder.parent) as temporary:
        run([sys.executable, '-I', str(VOICE / engine / 'build.py'), temporary], check=True)
        folder.mkdir(exist_ok=True)
        for name in FILES[engine][PLATFORM]:
            os.replace(Path(temporary) / name, folder / name)
    return built(engine)


def text_folder():
    gsv = VOICE / 'gsv'
    return CACHE / 'gsv-text' / digest([gsv / name for name in (
        'lock.json', 'frontend.lock.json', 'stage_frontend.py', 'requirements-frontend.lock', 'requirements-wheel-build.lock')]
        + sorted((gsv / 'patches/frontend').glob('*.patch')))


def text_frontend():
    """(the Python that runs the text front end, its script), None until it is prepared."""
    folder = text_folder()
    return (folder / 'venv' / TEXT_PYTHON, folder / 'app/tools/text_sidecar.py') if (folder / 'ready').is_file() else None


def prepare_text_frontend(run=subprocess.run):
    """text_frontend(), after preparing it when it is not there."""
    if found := text_frontend():
        return found
    folder, gsv = text_folder(), VOICE / 'gsv'
    shutil.rmtree(folder, ignore_errors=True)  # an interrupted one; a venv cannot be built aside and moved
    folder.mkdir(parents=True)
    run([sys.executable, '-I', str(gsv / 'stage_frontend.py'), str(folder / 'app')], check=True)
    run([sys.executable, '-I', '-m', 'venv', str(folder / 'venv')], check=True)
    python = folder / 'venv' / TEXT_PYTHON
    pip = [str(python), '-I', '-m', 'pip', '--disable-pip-version-check', 'install', '--require-hashes']
    run([*pip, '--only-binary', ':all:', '-r', str(gsv / 'requirements-wheel-build.lock')], check=True)
    # pyopenjtalk's setup.py runs the cmake that is first on PATH: the venv's.
    path = os.pathsep.join([str(python.parent), os.environ['PATH']])
    # --no-deps: the lock is complete but for g2p-en's distance, which nothing of it imports.
    run([*pip, '--no-deps', '--no-build-isolation', '--only-binary', ':all:', '--no-binary', 'jieba,pyopenjtalk', '-r',
         str(gsv / 'requirements-frontend.lock')], check=True, env={**os.environ, 'PATH': path})
    (folder / 'ready').touch()
    return text_frontend()


if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] not in (*FILES, 'text'): sys.exit(__doc__)
    if PLATFORM is None: sys.exit('the engines build on macOS (Apple silicon) and Windows only')
    print(prepare_text_frontend()[1] if sys.argv[1] == 'text' else build(sys.argv[1]))
