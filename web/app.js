// The page: live against the voice service that demo.py puts at /api, else on the recorded samples in samples/.
const $ = id => document.getElementById(id);
const make = (tag, props = {}, ...kids) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...kids);
  return node;
};
const ENGINES = ['breeze', 'gsv'], RATE = 48000, MINE = 'mine';
let lang = localStorage.lang ?? (navigator.language.startsWith('zh') ? 'zh' : 'en');
let status = null;       // the service's /status, null while none answers
let samples;             // samples/samples.json
let sound = null;        // the AudioContext, made at the first click
let job = null;          // the speech under way: {abort}
let typed = null;        // the visitor's words, kept while the samples show theirs
let playing = null;      // {name, start, from, sources} of the pane that sounds
const mine = {clip: null, id: null, sent: null};  // the visitor's own voice: WAV bytes, the service's id and what was sent for it
const uploaded = {};     // sample voice -> the service's id
const panes = {};
const pick = {language: lang, voice: null, emotion: 'calm'};

const t = (key, ...args) => {
  const text = TEXT[lang][key];
  return typeof text === 'function' ? text(...args) : text;
};
const seconds = value => value.toFixed(2) + ' ' + t('s');
const gb = bytes => (bytes / 1e9).toFixed(2) + ' GB';

class Problem extends Error {}

async function api(path, body, method = 'POST', signal) {
  let reply;
  try {
    reply = await fetch('/api' + path, {method, signal, ...(body && {body: JSON.stringify(body)}), headers: {'Content-Type': 'application/json'}});
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Problem('gone');
  }
  if (reply.status === 502 && !reply.headers.get('Content-Type')?.includes('json')) throw new Problem('gone');
  if (!reply.ok) {
    const {reason, details} = await reply.json();
    throw Object.assign(new Problem(reason), {details});
  }
  return reply;
}

// ---- choices

function choices(box, name, options, chosen, onpick) {
  box.replaceChildren(...options.map(({value, label, disabled}) => {
    const input = make('input', {type: 'radio', name, value, checked: value === chosen, disabled: !!disabled});
    input.onchange = () => onpick(value);
    return make('label', {}, input, make('span', {textContent: label}));
  }));
}

const canSpeak = name => status?.engines[name].languages.includes(pick.language)
  ?? samples.clips.some(clip => clip.engine === name && clip.language === pick.language);

function sampleFor(name) {
  const fits = samples.clips.filter(clip => clip.engine === name && clip.language === pick.language);
  const voice = pick.voice === MINE ? samples.voices[0].id : pick.voice;
  const emotion = name === 'breeze' ? pick.emotion : 'calm', line = pick.emotion === 'calm' ? 'sentences' : 'tones';
  return fits.find(clip => clip.voice === voice && clip.emotion === emotion && clip.line === line);
}

function drawChoices() {
  if (!status && pick.voice === MINE) pick.voice = samples.voices[0].id;
  const again = change => value => {
    change(value);
    drawChoices();
    if (!status || !$('text').dataset.own) fillText();
    if (!job) for (const name of ENGINES) panes[name].showSample();
  };
  choices($('languages'), 'language', ['zh', 'en', 'ja', 'yue'].map(value => ({value, label: t('languages')[value]})), pick.language,
    again(value => {
      pick.language = value;
      if (!canSpeak('breeze')) pick.emotion = 'calm';
    }));
  choices($('voices'), 'voice', [...samples.voices.map(voice => ({value: voice.id, label: t('voices')[voice.id]})),
    ...(status ? [{value: MINE, label: t('mine')}] : [])], pick.voice, again(value => pick.voice = value));
  choices($('tones'), 'tone', ['calm', 'happy', 'angry', 'surprised'].map(value => ({value, label: t('tones')[value],
    disabled: !canSpeak('breeze')})), pick.emotion, again(value => pick.emotion = value));
  $('mine').hidden = pick.voice !== MINE;
  $('text').readOnly = !status;
}

function fillText() {
  $('text').value = (sampleFor('breeze') ?? sampleFor('gsv')).text;
  delete $('text').dataset.own;
}

// ---- sound

function wake() {
  sound ??= new AudioContext({sampleRate: RATE});
  return sound.resume();
}

function wav(samples16, rate) {
  const out = new DataView(new ArrayBuffer(44 + samples16.length * 2));
  const word = (at, text) => [...text].forEach((letter, i) => out.setUint8(at + i, letter.charCodeAt(0)));
  word(0, 'RIFF'); out.setUint32(4, 36 + samples16.length * 2, true); word(8, 'WAVEfmt ');
  out.setUint32(16, 16, true); out.setUint16(20, 1, true); out.setUint16(22, 1, true); out.setUint32(24, rate, true);
  out.setUint32(28, rate * 2, true); out.setUint16(32, 2, true); out.setUint16(34, 16, true);
  word(36, 'data'); out.setUint32(40, samples16.length * 2, true);
  new Int16Array(out.buffer, 44).set(samples16);
  return out.buffer;
}

const toBuffer = (part, rate) => {
  const buffer = sound.createBuffer(1, part.length, rate), channel = buffer.getChannelData(0);
  for (let i = 0; i < part.length; i++) channel[i] = part[i] / 32768;
  return buffer;
};

function silence() {
  playing?.sources.forEach(source => { source.onended = null; source.stop(); });
  const was = playing;
  playing = null;
  was?.done();
  if (was) panes[was.name].draw();
}

/** Starts pane name's sound at once; add(part, rate) puts more behind it. The promise `end` resolves once it is over or stopped. */
function play(name) {
  silence();
  let done, next = 0, open = true;
  const end = new Promise(resolve => done = resolve);
  const mineNow = playing = {name, sources: [], start: null, done, end};
  const over = () => { if (playing === mineNow) { playing = null; panes[name].draw(); } done(); };
  mineNow.add = (part, rate) => {
    const source = sound.createBufferSource();
    source.buffer = toBuffer(part, rate);
    source.connect(sound.destination);
    next = Math.max(next, sound.currentTime + 0.05);  // a chunk that comes late starts late, not over the one before
    mineNow.start ??= next;
    source.start(next);
    next += source.buffer.duration;
    mineNow.sources.push(source);
    source.onended = () => { mineNow.sources.shift(); if (!open && !mineNow.sources.length) over(); };
  };
  mineNow.close = () => { open = false; if (!mineNow.sources.length) over(); };
  const tick = () => { if (playing === mineNow) { panes[name].draw(); requestAnimationFrame(tick); } };
  tick();
  for (const each of ENGINES) panes[each].buttons();
  return mineNow;
}

// ---- one engine's part of the page

class Pane {
  constructor(name) {
    this.name = name;
    this.clip = null;  // {pcm, rate, first, total, sample, text, language}
    this.message = null;  // {key, args, bad} over the engine's own state
    this.title = make('h2', {textContent: t('engines')[name]});
    this.state = make('p', {className: 'state'});
    this.state.setAttribute('role', 'status');
    this.said = make('p', {className: 'said'});
    this.canvas = make('canvas');
    this.first = make('dd'); this.total = make('dd'); this.length = make('dd');
    this.speakButton = make('button', {type: 'button', onclick: () => speak([name])});
    this.playButton = make('button', {type: 'button', onclick: () => this.replay()});
    this.save = make('button', {type: 'button', onclick: () => this.download()});
    this.free = make('button', {type: 'button', onclick: () => this.release()});
    this.setup = make('div', {className: 'setup'});
    this.labels = [make('dt'), make('dt'), make('dt')];
    $('panes').append(this.node = make('article', {className: 'pane'}, make('div', {className: 'head'}, this.title, this.state),
      this.canvas, this.said, make('dl', {}, make('div', {}, this.labels[0], this.first), make('div', {}, this.labels[1], this.total),
        make('div', {}, this.labels[2], this.length)),
      make('div', {className: 'bar'}, this.speakButton, this.playButton, this.save, this.free), this.setup));
  }

  get engine() { return status?.engines[this.name]; }
  /** The installed model that speaks: the one in use, else the default, else any. */
  get model() {
    if (!this.engine?.built) return null;
    const here = this.engine.models.filter(model => !model.left);
    return (here.find(model => model.id === this.engine.model) ?? here.find(model => model.default) ?? here[0])?.id ?? null;
  }

  async showSample() {
    const sample = sampleFor(this.name), wanted = this.wanted = {};
    if (!sample) {
      this.clip = this.message = null;
      return drawButtons();
    }
    const data = await (await fetch('samples/' + sample.file)).arrayBuffer();
    const decoded = (await new OfflineAudioContext(1, 1, RATE).decodeAudioData(data)).getChannelData(0);
    if (this.wanted !== wanted) return;
    this.message = null;
    this.clip = {pcm: Int16Array.from(decoded, value => Math.max(-32768, Math.min(32767, value * 32768))), rate: RATE,
      first: sample.first_s, total: sample.total_s, sample: true, text: sample.text, language: sample.language};
    drawButtons();
  }

  say(key, bad, ...args) {
    this.message = key && {key, bad, args};
    this.show();
  }

  show() {
    this.title.textContent = t('engines')[this.name];
    [t('first'), t('total'), t('length')].forEach((text, i) => this.labels[i].textContent = text);
    const {clip} = this;
    this.said.textContent = clip ? (clip.sample ? t('sample_of', clip.text) : clip.text) : '';
    this.first.textContent = clip?.first ? seconds(clip.first) : '–';
    this.total.textContent = clip?.total ? seconds(clip.total) : '–';
    this.length.textContent = clip ? seconds(clip.pcm.length / clip.rate) : '–';
    let text = '', bad = false;
    if (this.message) {
      text = t(this.message.key, ...this.message.args);
      bad = this.message.bad;
    } else if (!canSpeak(this.name)) text = t('no_language', t('languages')[pick.language]);
    else if (!status) text = t('recorded');
    else if (this.engine.state === 'failed') {
      text = t('reasons')[this.engine.reason] + '\n' + (this.engine.details ?? '');
      bad = true;
    } else if (this.engine.state === 'starting') text = t('loading');
    else if (!this.model) text = t('not_installed');
    else text = t(this.engine.state === 'ready' ? 'ready' : 'asleep');
    if (this.state.textContent !== text) this.state.textContent = text;
    this.state.classList.toggle('bad', !!bad);
    this.buttons();
    this.showSetup();
    this.draw();
  }

  buttons() {
    this.speakButton.textContent = t('speak_with', t('engines')[this.name]);
    this.speakButton.hidden = !status || !this.model;
    this.speakButton.disabled = !!job || !canSpeak(this.name);
    this.playButton.textContent = t(playing?.name === this.name ? 'halt' : 'play');
    this.playButton.disabled = !this.clip || !!job;
    this.save.textContent = t('save');
    this.save.disabled = !this.clip || !!job;
    this.free.textContent = t('free');
    this.free.hidden = this.engine?.state !== 'ready';
    this.free.disabled = !!job;
  }

  showSetup() {
    const running = status?.install?.engine === this.name ? status.install : null;
    const others = this.engine?.models.filter(model => model.left || !this.engine.built);
    this.setup.hidden = !status || (!running && !!this.model);
    if (this.setup.hidden) {
      this.bar = null;
      return this.setup.replaceChildren();
    }
    if (running?.state === 'running') {
      if (!this.bar) {
        this.setupKey = null;
        this.step = make('p');
        this.step.setAttribute('role', 'status');
        this.bar = make('progress');
        this.setup.replaceChildren(this.step, this.bar, make('button', {type: 'button', textContent: t('cancel'), onclick: event => {
          event.target.disabled = true;
          api('/cancel', {}).then(refresh, lost);
        }}));
      }
      const {step, done, total} = running;
      this.step.textContent = t('steps')[step] + (step === 'download' ? ` ${gb(done)} / ${gb(total)}` : step === 'build' && total ? ` ${Math.round(100 * done / total)}%` : '');
      if (total) { this.bar.max = total; this.bar.value = done; } else this.bar.removeAttribute('value');
      return;
    }
    this.bar = null;
    const busy = status.install?.state === 'running';
    const key = JSON.stringify([lang, running, others, busy]);  // redrawn only when it changes, or a choice in it would be lost
    if (this.setupKey === key && this.setup.childElementCount) return;
    this.setupKey = key;
    const parts = [];
    if (running) parts.push(make('p', {className: 'state bad', textContent: t('reasons')[running.reason] + '\n' + running.details}));
    const model = make('select', {id: this.name + '-model'}), source = make('select', {id: this.name + '-source'});
    model.setAttribute('aria-label', t('model'));
    source.setAttribute('aria-label', t('source'));
    model.append(...others.map(each => make('option', {value: each.id, selected: each.default,
      textContent: t('model_option', each.name, gb(each.bytes), each.left < each.bytes ? gb(each.left) : null, each.default && others.length > 1)})));
    source.append(...Object.entries(t('sources')).map(([value, textContent]) => make('option', {value, textContent})));
    parts.push(make('p', {textContent: t('licences')[this.name]}), make('div', {className: 'bar'}, model, source, make('button', {
      type: 'button', className: 'main', textContent: t('install'), disabled: busy,
      onclick: () => api('/install', {engine: this.name, model: model.value, source: source.value}).then(refresh, lost)})));
    this.setup.replaceChildren(...parts);
  }

  draw() {
    const {canvas, clip} = this, scale = devicePixelRatio, width = canvas.clientWidth, height = canvas.clientHeight;
    if (!width) return;
    if (canvas.width !== width * scale) { canvas.width = width * scale; canvas.height = height * scale; }
    const pen = canvas.getContext('2d'), style = getComputedStyle(this.node);
    pen.setTransform(scale, 0, 0, scale, 0, 0);
    pen.clearRect(0, 0, width, height);
    if (!clip?.pcm.length) return;
    const bars = Math.floor(width / 4), per = clip.pcm.length / bars;
    const at = playing?.name === this.name && playing.start !== null ? (sound.currentTime - playing.start) * clip.rate / per : Infinity;
    if (clip.peaks?.length !== bars || clip.drawn !== clip.pcm.length) {
      clip.drawn = clip.pcm.length;
      clip.peaks = Array.from({length: bars}, (_, bar) => {
        let peak = 0;
        for (let i = Math.floor(bar * per); i < (bar + 1) * per; i += 8) peak = Math.max(peak, Math.abs(clip.pcm[i]));
        return peak / 32768;
      });
    }
    const loudest = Math.max(...clip.peaks, 0.1);
    clip.peaks.forEach((peak, bar) => {
      const tall = Math.max(2, peak / loudest * (height - 20));
      pen.fillStyle = style.getPropertyValue(bar <= at ? '--own' : '--line');
      pen.fillRect(bar * 4, (height - tall) / 2, 3, tall);
    });
  }

  async replay() {
    if (playing?.name === this.name) { silence(); return this.buttons(); }
    await wake();
    const now = play(this.name);
    now.add(this.clip.pcm, this.clip.rate);
    now.close();
    await now.end;
    this.buttons();
  }

  download() {
    const link = make('a', {href: URL.createObjectURL(new Blob([wav(this.clip.pcm, this.clip.rate)], {type: 'audio/wav'})),
      download: `${this.name}-${this.clip.language}-${new Date().toLocaleTimeString('sv').replaceAll(':', '')}.wav`});
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  }

  release() {
    api('/stop', {engine: this.name}).then(refresh, lost);
  }

  /** Has the engine say text and plays it as it comes. */
  async speak(text, voice, {language, emotion}, signal) {
    this.wanted = null;
    this.clip = null;
    if (this.engine.state !== 'ready') {
      this.say('loading');
      await api('/start', {engine: this.name, model: this.model}, 'POST', signal);
      while (await refresh(), this.engine?.state === 'starting') {
        await new Promise(resolve => setTimeout(resolve, 200));
        signal.throwIfAborted();
      }
      if (!status) throw new Problem('gone');
      if (this.engine.state !== 'ready') throw new Problem('engine');
    }
    this.say('thinking');
    const start = performance.now();
    const reply = await api('/speak', {engine: this.name, text, language, voice,
      emotion: this.name === 'breeze' ? emotion : 'calm'}, 'POST', signal);
    const rate = +reply.headers.get('X-Sample-Rate'), reader = reply.body.getReader(), now = play(this.name);
    signal.addEventListener('abort', silence, {once: true});
    let pcm = new Int16Array(0), odd = new Uint8Array(0), first = null;
    try {
      for (;;) {
        let block;
        try {
          block = await reader.read();
        } catch (error) {
          if (signal.aborted) throw error;
          throw new Problem('broke_off');
        }
        if (block.done) break;
        const bytes = new Uint8Array(odd.length + block.value.length);
        bytes.set(odd); bytes.set(block.value, odd.length);
        odd = bytes.slice(bytes.length & ~1);
        const part = new Int16Array(bytes.buffer, 0, bytes.length >> 1);
        if (!part.length) continue;
        first ??= (performance.now() - start) / 1000;
        const all = new Int16Array(pcm.length + part.length);
        all.set(pcm); all.set(part, pcm.length);
        pcm = all;
        this.clip = {pcm, rate, first, text, language};
        now.add(part, rate);
        this.say('speaking');
      }
      if (!pcm.length) throw new Problem('no_sound');
      this.clip.total = (performance.now() - start) / 1000;
      this.say('speaking');
    } finally {
      now.close();
    }
    await now.end;
    signal.throwIfAborted();
    this.say(null);
  }
}

// ---- speaking

const base64 = buffer => new Promise(resolve => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result.split(',')[1]);
  reader.readAsDataURL(new Blob([buffer]));
});

/** The decoded sound as a mono 16-bit WAV. */
async function monoWav(data) {
  const heard = await new OfflineAudioContext(1, 1, RATE).decodeAudioData(data);
  const mixer = new OfflineAudioContext(1, heard.length, RATE), source = mixer.createBufferSource();
  source.buffer = heard;
  source.connect(mixer.destination);
  source.start();
  const one = (await mixer.startRendering()).getChannelData(0);
  return {seconds: heard.duration, peak: one.reduce((most, value) => Math.max(most, Math.abs(value)), 0), wav: wav(Int16Array.from(one, value => Math.max(-1, Math.min(1, value)) * 32767), RATE)};
}

/** The service's id of the chosen voice, which is sent once. */
async function voiceId() {
  if (pick.voice !== MINE) {
    const voice = samples.voices.find(each => each.id === pick.voice);
    if (!uploaded[voice.id]) {
      const {wav: clip} = await monoWav(await (await fetch('samples/' + voice.file)).arrayBuffer());
      uploaded[voice.id] = (await (await api('/voices', {audio: await base64(clip), text: voice.text, language: voice.language})).json()).id;
    }
    return uploaded[voice.id];
  }
  const text = $('said').value.trim(), language = $('said-language').value, sent = text + '\n' + language;
  if (!mine.clip) throw new Problem('no_clip');
  if (mine.sent !== sent) {
    const old = mine.id;
    mine.id = mine.sent = null;
    if (old) await api('/voices/' + old, null, 'DELETE').catch(error => {
      if (error.message !== 'path') throw error;  // a service started since then never had it
    });
    mine.id = (await (await api('/voices', {audio: await base64(mine.clip), text, language})).json()).id;
    mine.sent = sent;
  }
  return mine.id;
}

function forgetVoices() {
  for (const key in uploaded) delete uploaded[key];
  mine.id = mine.sent = null;
}

async function speak(names) {
  if (!status) {  // the recorded samples one after the other
    job = {abort: silence};
    drawButtons();
    try {
      await wake();
      for (const name of names.filter(each => panes[each].clip)) {
        if (!job) break;
        const now = play(name);
        now.add(panes[name].clip.pcm, panes[name].clip.rate);
        now.close();
        await now.end;
      }
    } finally {
      job = null;
      drawButtons();
    }
    return;
  }
  const text = $('text').value.trim();
  const control = new AbortController(), picked = {...pick};
  silence();
  job = {abort: () => control.abort()};
  drawButtons();
  let name = names[0];
  try {
    await wake();
    if (!text) throw new Problem('text');
    if (text.length > status.max_text) throw new Problem('text');
    const voice = await voiceId();
    for (name of names) await panes[name].speak(text, voice, picked, control.signal);
  } catch (error) {
    if (error.name === 'AbortError') panes[name].say(null);
    else if (error instanceof Problem) {
      if (error.message === 'voice') forgetVoices();
      if (error.message === 'gone') {
        await lost(error);
        await Promise.all(ENGINES.map(each => panes[each].showSample())).catch(() => {});  // demo.py may be gone as well
      }
      if (error.message === 'engine') panes[name].say(null);  // its state says why
      else panes[name].say('problem', true, error.message, error.details);
    } else throw error;
  } finally {
    job = null;
    if (status) await refresh();
    drawButtons();
  }
}

function drawButtons() {
  const able = ENGINES.filter(name => canSpeak(name) && (status ? panes[name].model : panes[name].clip));
  $('both').textContent = t(status ? 'both' : 'both_samples');
  $('both').disabled = !!job || able.length < 1;
  $('halt').disabled = !job;
  for (const name of ENGINES) panes[name].show();
}

// ---- the visitor's own voice

let recorder = null;

function mineSays(key, ...args) {
  $('mine-state').textContent = key ? t(key, ...args) : '';
}

async function takeVoice(data) {
  if (!status) return;
  let clip;
  try {
    clip = await monoWav(data);
  } catch {
    return mineSays('not_sound');
  }
  const [least, most] = status.voice_s;
  if (clip.seconds < least || clip.seconds > most) return mineSays('wrong_length', clip.seconds.toFixed(1), least, most);
  if (clip.peak < 0.01) return mineSays('silent');
  mine.clip = clip.wav;
  mine.sent = null;
  if ($('heard').src) URL.revokeObjectURL($('heard').src);
  $('heard').src = URL.createObjectURL(new Blob([clip.wav], {type: 'audio/wav'}));
  $('heard').hidden = false;
  mineSays('voice_ready', clip.seconds.toFixed(1));
}

async function record() {
  if (recorder) return recorder.stop();
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: false, noiseSuppression: false}});
  } catch {
    return mineSays('no_microphone');
  }
  const parts = [], began = performance.now(), most = status.voice_s[1];
  recorder = new MediaRecorder(stream);
  const clock = setInterval(() => {
    const now = (performance.now() - began) / 1000;
    mineSays('recording', now.toFixed(0), most);
    if (now >= most - 0.2) recorder.stop();
  }, 100);
  recorder.ondataavailable = event => parts.push(event.data);
  recorder.onstop = async () => {
    clearInterval(clock);
    stream.getTracks().forEach(track => track.stop());
    recorder = null;
    $('record').textContent = t('record');
    takeVoice(await new Blob(parts).arrayBuffer());
  };
  recorder.start();
  $('record').textContent = t('record_stop');
}

// ---- the page as a whole

function table(id, {head, rows}) {
  $(id).replaceChildren(make('thead', {}, make('tr', {}, ...head.map(textContent => make('th', {textContent})))),
    make('tbody', {}, ...rows.map(row => make('tr', {}, ...row.map((cell, i) => {
      const td = make('td', {}, ...[cell].flat().map(part => part.link ? make('a', {href: part.link, textContent: part.text}) : part));
      td.dataset.head = head[i];
      return td;
    })))));
}

function translate() {
  document.documentElement.lang = {zh: 'zh-CN', en: 'en'}[lang];
  for (const node of document.querySelectorAll('[data-t]')) node.textContent = t(node.dataset.t);
  for (const node of document.querySelectorAll('[data-label]')) node.setAttribute('aria-label', t(node.dataset.label));
  $('language').textContent = t('other_language');
  $('record').textContent = t(recorder ? 'record_stop' : 'record');
  for (const id of ['patches', 'measured', 'older', 'downloads']) table(id, t(id));
  $('limit-list').replaceChildren(...t('limits').map(item => make('li', {}, ...[item].flat().map(part =>
    part.link ? make('a', {href: part.link, textContent: part.text}) : part))));
  const said = $('said-language').value || 'zh';
  $('said-language').replaceChildren(...['zh', 'en', 'ja', 'yue'].map(value =>
    make('option', {value, textContent: t('languages')[value], selected: value === said})));
  if (!$('said').dataset.own && !mine.clip && !recorder) {
    $('said').value = t('read_this');
    $('said-language').value = lang;
  }
  mineSays(null);
  if (!samples) return;
  for (const name of ENGINES) panes[name].bar = null;
  showMode();
  drawChoices();
  drawButtons();
}

function showMode() {
  $('mode').textContent = t(status ? 'mode_live' : 'mode_samples');
}

/** Reads the service's status. Without one the page goes over to the samples. */
async function refresh() {
  const had = !!status;
  try {
    status = await (await api('/status', null, 'GET')).json();
  } catch {
    status = null;
    forgetVoices();
    recorder?.stop();
  }
  if (had !== !!status) {
    showMode();
    drawChoices();
    if (!status) {
      typed = $('text').dataset.own ? $('text').value : null;
      fillText();
    } else if (typed !== null) {
      $('text').value = typed;
      $('text').dataset.own = '1';
    }
    if (!job) for (const name of ENGINES) panes[name].showSample();
  }
  drawButtons();
}

function lost(error) {
  if (error.message !== 'gone') for (const name of ENGINES) panes[name].show();
  return refresh();
}

async function begin() {
  samples = await (await fetch('samples/samples.json')).json();
  pick.voice = samples.voices[0].id;
  for (const name of ENGINES) panes[name] = new Pane(name);
  translate();
  fillText();
  await refresh();
  for (const name of ENGINES) panes[name].showSample();
  const watch = () => setTimeout(async () => {
    if (!job && !document.hidden) await refresh();
    watch();
  }, status ? 1000 : 5000);
  watch();
}

$('form').onsubmit = event => {
  event.preventDefault();
  speak(ENGINES.filter(name => canSpeak(name) && (!status || panes[name].model)));
};
$('halt').onclick = () => { job?.abort(); if (!status) job = null; };
$('text').oninput = () => $('text').dataset.own = '1';
$('said').oninput = () => $('said').dataset.own = '1';
$('record').onclick = record;
$('pick').onclick = () => $('file').click();
$('file').onchange = async () => {
  const [file] = $('file').files;
  $('file').value = '';
  if (file) takeVoice(await file.arrayBuffer());
};
$('language').onclick = () => { localStorage.lang = lang = lang === 'zh' ? 'en' : 'zh'; translate(); };
document.addEventListener('visibilitychange', () => { if (!document.hidden && !job && samples) refresh(); });
addEventListener('resize', () => ENGINES.forEach(name => panes[name]?.draw()));
matchMedia('(prefers-color-scheme: dark)').onchange = () => ENGINES.forEach(name => panes[name]?.draw());
begin();
