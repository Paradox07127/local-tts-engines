#!/usr/bin/env python3
"""Asks a running demo.py (both engines installed) for the page's recorded samples, or measures how fast the engines are.

python3.12 tools/record.py samples           writes web/samples/*.m4a and the clips of web/samples/samples.json (needs macOS)
python3.12 tools/record.py measure OUT.json  15 sentences per engine, each said once, after one that
                                             does not count; takes about two minutes

first_s: from the request to the first PCM; total_s: to the last. Nothing is played. Memory: what `footprint` gives for the
engine's processes after the sentences, and its peak."""
import base64
import http.client
import json
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / 'web/samples'
LINES = json.loads((ROOT / 'tools/lines.json').read_text(encoding='utf-8'))
WARM_UP = '你好，很高兴认识你。'
MODELS = {'breeze': 'q8_0', 'gsv': 'v5turbo'}


def ask(method, path, body=None):
    conn = http.client.HTTPConnection('127.0.0.1', 48951, timeout=180)
    try:
        conn.request(method, '/api' + path, json.dumps(body) if body is not None else None, {'Content-Type': 'application/json'})
        reply = conn.getresponse()
        data = json.loads(reply.read())
        if reply.status != 200: sys.exit(f'{path}: {data}')
        return data
    finally:
        conn.close()


def start(engine):
    """Seconds until engine is ready from being stopped."""
    ask('POST', '/stop', {'engine': engine})
    began = time.monotonic()
    ask('POST', '/start', {'engine': engine, 'model': MODELS[engine]})
    while (state := ask('GET', '/status')['engines'][engine])['state'] == 'starting': time.sleep(0.1)
    if state['state'] != 'ready': sys.exit(f'{engine}: {state}')
    return time.monotonic() - began


def speak(engine, voice, language, text, emotion='calm'):
    """(PCM, its rate, first_s, total_s)."""
    conn = http.client.HTTPConnection('127.0.0.1', 48951, timeout=180)
    try:
        began, first, pcm = time.monotonic(), None, bytearray()
        conn.request('POST', '/api/speak', json.dumps({'engine': engine, 'voice': voice, 'language': language, 'text': text, 'emotion': emotion}),
                     {'Content-Type': 'application/json'})
        reply = conn.getresponse()
        if reply.status != 200: sys.exit(f'{engine}: {reply.read()}')
        while block := reply.read1(1 << 16):
            first = first or time.monotonic() - began
            pcm += block
        return bytes(pcm), int(reply.headers['X-Sample-Rate']), first, time.monotonic() - began
    finally:
        conn.close()


def register(voice):
    return ask('POST', '/voices', {'audio': base64.b64encode((SAMPLES / voice['file']).read_bytes()).decode(),
                                   'text': voice['text'], 'language': voice['language']})['id']


def samples():
    page = json.loads((SAMPLES / 'samples.json').read_text(encoding='utf-8'))
    voices = {voice['id']: register(voice) for voice in page['voices']}
    languages = {engine: entry['languages'] for engine, entry in ask('GET', '/status')['engines'].items()}
    clips = []
    for engine in MODELS:
        start(engine)
        for name, voice in voices.items():
            speak(engine, voice, 'zh', WARM_UP)  # it also prepares the voice
            tones = ('happy', 'angry', 'surprised') if engine == 'breeze' else ('calm',)
            wanted = [('sentences', language, 'calm') for language in languages[engine]]
            wanted += [('tones', language, tone) for language in LINES['tones'] for tone in tones]
            for line, language, emotion in wanted:
                text = LINES[line][language]
                pcm, rate, first, total = speak(engine, voice, language, text, emotion)
                file = f'{engine}-{name}-{language}-{emotion if line == "sentences" or engine == "breeze" else line}.m4a'
                with tempfile.NamedTemporaryFile(suffix='.wav') as whole:
                    with wave.open(whole, 'wb') as out:
                        out.setparams((1, 2, rate, 0, 'NONE', ''))
                        out.writeframes(pcm)
                    whole.flush()
                    subprocess.run(['afconvert', '-f', 'm4af', '-d', 'aac', '-b', '64000', whole.name, str(SAMPLES / file)], check=True)
                clips.append({'engine': engine, 'voice': name, 'language': language, 'emotion': emotion, 'line': line, 'text': text, 'file': file,
                              'first_s': round(first, 3), 'total_s': round(total, 3)})
                print(file, round(len(pcm) / 2 / rate, 2), clips[-1]['first_s'], clips[-1]['total_s'], flush=True)
        ask('POST', '/stop', {'engine': engine})
    (SAMPLES / 'samples.json').write_text(json.dumps({**page, 'clips': clips}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def memory(engine):
    """{process: [MB now, peak MB]} of engine's processes, by the footprint tool of macOS."""
    listed = subprocess.run(['ps', '-axo', 'pid=,command='], capture_output=True, text=True).stdout
    names = {'breeze': ['breeze-server'], 'gsv': ['gsv_server', 'text_sidecar.py']}[engine]
    found = {}
    for line in listed.splitlines():
        pid, command = line.split(None, 1)
        name = next((name for name in names if name in command and str(ROOT) in command), None)
        if name is None: continue
        text = subprocess.run(['footprint', '-p', pid], capture_output=True, text=True).stdout
        amounts = dict(re.findall(r'(phys_footprint(?:_peak)?): (\d+(?:\.\d+)? [KMG]B)', text))
        scale = {'KB': 1 / 1024, 'MB': 1, 'GB': 1024}
        found[name] = [round(float(value.split()[0]) * scale[value.split()[1]]) for value in
                       (amounts['phys_footprint'], amounts['phys_footprint_peak'])]
    return found


def measure(out):
    voice = register(json.loads((SAMPLES / 'samples.json').read_text(encoding='utf-8'))['voices'][0])
    system = lambda *argv: subprocess.run(argv, capture_output=True, text=True).stdout.strip()
    result = {'date': time.strftime('%Y-%m-%d'), 'machine': system('sysctl', '-n', 'machdep.cpu.brand_string'),
              'memory_gib': int(system('sysctl', '-n', 'hw.memsize')) >> 30, 'macos': platform.mac_ver()[0], 'models': MODELS,
              'load_average_before': system('sysctl', '-n', 'vm.loadavg'), 'engines': {}}
    for engine in MODELS:
        entry = {'ready_s': round(start(engine), 2), 'runs': {}}
        entry['first_request_s'] = [round(value, 3) for value in speak(engine, voice, 'zh', WARM_UP)[2:]]
        for name, texts in LINES['timed'].items():
            runs = []
            for text in texts:  # no sentence twice: gsv.cpp keeps the readings of the ones it has seen
                pcm, rate, first, total = speak(engine, voice, 'zh', text)
                runs.append({'first_s': round(first, 3), 'total_s': round(total, 3), 'audio_s': round(len(pcm) / 2 / rate, 3)})
            entry['runs'][name] = runs
            print(engine, name, 'first', *(f'{value:.2f}' for value in summary([run['first_s'] for run in runs])),
                  'compute per second of speech', *(f'{value:.2f}' for value in summary([run['total_s'] / run['audio_s'] for run in runs])), flush=True)
        entry['memory_mb'] = memory(engine)
        print(engine, entry['ready_s'], entry['first_request_s'], entry['memory_mb'], flush=True)
        ask('POST', '/stop', {'engine': engine})
        result['engines'][engine] = entry
    result['load_average_after'] = system('sysctl', '-n', 'vm.loadavg')
    Path(out).write_text(json.dumps(result, indent=1) + '\n', encoding='utf-8')


def summary(values):
    return statistics.median(values), min(values), max(values)


if __name__ == '__main__':
    if sys.argv[1:] == ['samples']: samples()
    elif len(sys.argv) == 3 and sys.argv[1] == 'measure': measure(sys.argv[2])
    else: sys.exit(__doc__)
