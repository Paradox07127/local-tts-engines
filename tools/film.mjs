#!/usr/bin/env node
// Films the real page while both engines speak: docs/media/demo.<language>.gif, the same with sound as .mp4, and the still
// page.<language>.png.
//
//   node tools/film.mjs zh|en        needs demo.py running with both engines installed, Google Chrome and ffmpeg
//
// Chrome runs without a window and with a profile of its own. Frames keep the times at which Chrome drew them: nothing is
// cut, joined or sped up. The page first says the line once off camera, so the film starts and ends on a finished result.
import {execFileSync, spawn} from 'node:child_process';
import {mkdirSync, mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';

const CHROME = process.env.CHROME ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const LINES = {zh: '火车还有十分钟到站，我们先去买两瓶水。', en: 'The train comes in ten minutes. Let us get some water first.'};
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

/** A page of a windowless Chrome: {run(js), send(method, params), on(method, handler), press(key), close()}. */
export async function open(url, {width, height, scale = 1, dark = false, mobile = false, args = []}) {
  const profile = mkdtempSync(join(tmpdir(), 'film-'));
  const chrome = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--mute-audio', '--no-first-run',
    '--autoplay-policy=no-user-gesture-required', ...args, 'about:blank'], {stdio: ['ignore', 'ignore', 'pipe']});
  const address = await new Promise(resolve => {
    let text = '';
    chrome.stderr.on('data', data => { text += data; const found = /ws:\/\/([^/]+)\//.exec(text); if (found) resolve(found[1]); });
  });
  const [target] = (await (await fetch(`http://${address}/json/list`)).json()).filter(each => each.type === 'page');
  const socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise(resolve => socket.onopen = resolve);
  const waiting = new Map(), handlers = {};
  let last = 0;
  socket.onmessage = ({data}) => {
    const {id, result, error, method, params} = JSON.parse(data);
    if (id) { const {resolve, reject} = waiting.get(id); waiting.delete(id); error ? reject(new Error(error.message)) : resolve(result); }
    else handlers[method]?.(params);
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    waiting.set(++last, {resolve, reject});
    socket.send(JSON.stringify({id: last, method, params}));
  });
  const run = async expression => {
    const {result, exceptionDetails} = await send('Runtime.evaluate', {expression, awaitPromise: true, returnByValue: true, userGesture: true});
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    return result.value;
  };
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor: scale, mobile});
  await send('Emulation.setEmulatedMedia', {features: [{name: 'prefers-color-scheme', value: dark ? 'dark' : 'light'}]});
  await send('Page.navigate', {url});
  while (!await run('document.readyState === "complete"')) await sleep(50);
  return {run, send, on: (method, handler) => handlers[method] = handler,
    shot: async path => writeFileSync(path, Buffer.from((await send('Page.captureScreenshot', {format: 'png'})).data, 'base64')),
    close: async () => { chrome.kill(); await new Promise(resolve => chrome.once('exit', resolve)); rmSync(profile, {recursive: true, force: true, maxRetries: 5, retryDelay: 200}); }};
}

async function film(language) {
  const media = fileURLToPath(new URL('../docs/media/', import.meta.url));
  mkdirSync(media, {recursive: true});
  const page = await open('http://127.0.0.1:48951/', {width: 800, height: 830});
  const frames = mkdtempSync(join(tmpdir(), 'frames-'));
  try {
    await page.run(`localStorage.lang = '${language}'; location.reload()`);
    await sleep(2500);
    const speak = `new Promise(async done => { $('both').click(); do await new Promise(r => setTimeout(r, 100)); while (job); done(); })`;
    await page.run(`$('text').value = ${JSON.stringify(LINES[language])}; $('text').oninput(); ${speak}`);
    const problem = await page.run(`[...document.querySelectorAll('.state.bad')].map(each => each.innerText).join()`);
    if (problem) throw new Error(problem);

    const shots = [];
    page.on('Page.screencastFrame', ({data, metadata, sessionId}) => {
      const name = `${String(shots.length).padStart(5, '0')}.png`;
      writeFileSync(join(frames, name), Buffer.from(data, 'base64'));
      shots.push({name, time: metadata.timestamp});
      page.send('Page.screencastFrameAck', {sessionId});
    });
    await page.send('Page.startScreencast', {format: 'png'});
    await sleep(700);
    await page.run(`$('text').focus(); $('text').select()`);
    for (const letter of LINES[language]) {
      await page.send('Input.insertText', {text: letter});
      await sleep(language === 'zh' ? 70 : 28);
    }
    await sleep(250);
    // When each engine's sound began, by the clock the frames are stamped with.
    await page.run(`$('text').blur(); starts = {}; setInterval(() => {
      if (playing?.start != null) starts[playing.name] ??= Date.now() / 1000 + playing.start - sound.currentTime;
    }, 10); ${speak}`);
    await sleep(1300);
    const end = Date.now() / 1000;
    await page.send('Page.stopScreencast');
    await page.shot(join(media, `page.${language}.png`));

    const list = shots.map(({name, time}, i) => `file '${name}'\nduration ${((shots[i + 1]?.time ?? end) - time).toFixed(3)}`).join('\n');
    writeFileSync(join(frames, 'list.txt'), `${list}\nfile '${shots.at(-1).name}'\n`);
    const out = join(media, `demo.${language}.gif`);
    execFileSync('ffmpeg', ['-v', 'error', '-y', '-f', 'concat', '-i', join(frames, 'list.txt'), '-vf',
      'fps=12.5,split[a][b];[a]palettegen=max_colors=64:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle', '-loop', '0', out]);
    const starts = await page.run('starts'), heard = ['breeze', 'gsv'];
    for (const name of heard) writeFileSync(join(frames, `${name}.wav`),
      Buffer.from(await page.run(`base64(wav(panes.${name}.clip.pcm, panes.${name}.clip.rate))`), 'base64'));
    execFileSync('ffmpeg', ['-v', 'error', '-y', '-f', 'concat', '-i', join(frames, 'list.txt'), ...heard.flatMap(name => ['-i', join(frames, `${name}.wav`)]),
      '-filter_complex', heard.map((name, i) => `[${i + 1}]aresample=48000,adelay=${Math.round(1000 * (starts[name] - shots[0].time))}[${name}];`).join('')
        + '[breeze][gsv]amix=normalize=0[sound];[0]fps=25,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p[picture]',
      '-map', '[picture]', '-map', '[sound]', '-movflags', '+faststart', out.replace('.gif', '.mp4')]);
    console.log(out, `${shots.length} frames, ${(end - shots[0].time).toFixed(1)} s`,
      await page.run(`JSON.stringify([...document.querySelectorAll('.pane dd')].map(each => each.innerText))`));
  } finally {
    await page.close();
    rmSync(frames, {recursive: true});
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) await film(process.argv[2] === 'en' ? 'en' : 'zh');
