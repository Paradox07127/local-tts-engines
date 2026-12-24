# local-tts-engines

**English** · [中文](README.zh.md)

Two voice-cloning speech engines, **Breeze TTS 2** and **GPT-SoVITS**, side by side on your own computer: on the graphics card of a Mac or a Windows PC, without PyTorch.

[![test](https://github.com/Paradox07127/local-tts-engines/actions/workflows/test.yml/badge.svg)](https://github.com/Paradox07127/local-tts-engines/actions/workflows/test.yml) [![Code: Apache-2.0](https://img.shields.io/badge/code-Apache--2.0-0b4f8a)](LICENSE) ![Tested on macOS, Apple silicon](https://img.shields.io/badge/tested%20on-macOS%20%C2%B7%20Apple%20silicon-10131a)

![A sentence is typed into the page. The waveform of Breeze TTS 2 grows while it speaks, then that of GPT-SoVITS; each shows after how long its first sound came.](docs/media/demo.en.gif)

*The page on an M5 Max, both engines already loaded, at real speed. [The same film with sound](docs/media/demo.en.mp4) · [still picture](docs/media/page.en.png)*

### Listen

| | Breeze TTS 2 | GPT-SoVITS V5 turbo |
|---|---|---|
| Chinese | [woman](web/samples/breeze-woman-zh-calm.m4a) · [man](web/samples/breeze-man-zh-calm.m4a) | [woman](web/samples/gsv-woman-zh-calm.m4a) · [man](web/samples/gsv-man-zh-calm.m4a) |
| English | [woman](web/samples/breeze-woman-en-calm.m4a) · [man](web/samples/breeze-man-en-calm.m4a) | [woman](web/samples/gsv-woman-en-calm.m4a) · [man](web/samples/gsv-man-en-calm.m4a) |
| Japanese | – | [woman](web/samples/gsv-woman-ja-calm.m4a) · [man](web/samples/gsv-man-ja-calm.m4a) |
| Cantonese | – | [woman](web/samples/gsv-woman-yue-calm.m4a) · [man](web/samples/gsv-man-yue-calm.m4a) |
| Happy, angry, surprised | [happy](web/samples/breeze-woman-en-happy.m4a) · [angry](web/samples/breeze-woman-en-angry.m4a) · [surprised](web/samples/breeze-woman-en-surprised.m4a) | – |

- Models: Breeze TTS 2 in Q8, and GPT-SoVITS V5 turbo, both as converted by members of the community.
- Reference voices: a [woman](web/samples/voice-woman.wav) and a [man](web/samples/voice-man.wav), both speaking Chinese. Breeze made them from a written description; they are no real people. The descriptions and seeds are in [`samples.json`](web/samples/samples.json).
- All clips come from one run of `tools/record.py samples`, with a random seed each. None was replaced by a better one.
- Licence: all of them are synthetic speech for **research and non-commercial use only**, under the [BreezeBlue licence](https://huggingface.co/BreezeBlue/Breeze-TTS-2/blob/main/LICENSE).

## What it does

- Says your text in the voice of a recording of 3 to 10 seconds, without training. You can record in the page or choose a file.
- Plays while it computes, and shows when the first sound came and how long everything took.
- Lets both engines say the same line one after the other, and saves each as WAV.
- Compiles the engines and downloads the models from buttons in the page. Downloads can be cancelled and go on later.
- Shows its recorded samples when no engine runs.

| | Breeze TTS 2 | GPT-SoVITS V5 turbo |
|---|---|---|
| Languages | Chinese, English | Chinese, English, Japanese, Cantonese |
| Tone | plain, happy, angry, surprised | – |
| Sound | 24 kHz | 48 kHz |
| Model licence | research and non-commercial use only, its audio too | MIT |

Use only your own voice, or one whose owner has agreed. Recordings stay on your computer and are deleted when the tool closes.

## Quick start

```bash
git clone https://github.com/Paradox07127/local-tts-engines
cd local-tts-engines
python3.12 demo.py
```

This opens <http://127.0.0.1:48951>. Install an engine with its button, or in one command:

```bash
python3.12 demo.py --install breeze --source hf_mirror
```

| Option | Meaning |
|---|---|
| `--install breeze`, `--install gsv` | compile the engine and download its model at once |
| `--model q8_0`, `q4_k`, `f16` | which Breeze model (`q8_0` by default) |
| `--source auto`, `huggingface`, `hf_mirror` | where models come from; `auto` takes hf-mirror.com when Hugging Face does not answer |
| `--samples-only` | only the page with its samples |

To use model files you already have, set `BREEZE_MODEL_DIR` and `GSV_BASE_DIR` to their folders. Engines, models and logs go to `.local/` in this folder; delete it to remove everything.

## How it works

```mermaid
flowchart LR
  V["Your recording<br>3 to 10 s and its words"] --> P
  T["Your text"] --> P["demo.py<br>page on port 48951"]
  P --> S["voice/service.py<br>port 48952"]
  S --> B["breeze-server<br>C++, Metal or Vulkan"]
  S --> R["Text part of GPT-SoVITS<br>Python, no PyTorch"] --> G["gsv_server<br>C++, Metal or Vulkan"]
  B --> A["Sound, played<br>as it is made"]
  G --> A
```

**What others made.** Both models; the C++ engines [Breeze-TTS-2.cpp](https://github.com/HoppouAI/Breeze-TTS-2.cpp) and [gsv.cpp](https://github.com/KakaruHayate/gsv.cpp); and the converted model files.

**What we made.** 19 patches for the engines, 8 for the text part of GPT-SoVITS, one set of build scripts for macOS and Windows, the service, this page and the measurements.

| Trouble | What the patches change | Patches |
|---|---|---|
| Apple graphics could not run some steps | build the same results from operations Metal has | 3 |
| Slow first start, much memory | compile the graphics programs ahead; free the model that only studies the reference voice | 3 |
| Silent failures, unclean exits | drop the connection when speech fails halfway; leave with the program that started the engine | 6 |
| Speech unlike the original | add the punctuation and defaults the original adds | 3 |
| Hard to use inside another program | access token, list of graphics cards, quiet logs, start without Vulkan | 4 |

Each patch file begins with its reason; `voice/gsv/README.md` goes through those of GPT-SoVITS. `lock.json` pins the commit of every source and the checksum of every patch. Compiled in two different folders on the same Mac, the programs came out identical.

## Measured

Mac with M5 Max, 36 GB, macOS 27.3.1, 2026-12-24, while other work kept the machine busy (load average 21 to 49). 15 different Chinese sentences per engine, each said once. Each cell gives the median, with the lowest and highest in brackets.

| | Breeze-TTS-2, Q8 | GPT-SoVITS V5 turbo |
|---|---|---|
| First sound, 1.3 s of speech | 0.15 s (0.11–0.32) | 0.38 s (0.27–0.41) |
| First sound, 3.3 s of speech | 0.11 s (0.11–0.15) | 0.37 s (0.28–0.41) |
| First sound, about 14 s of speech | 0.17 s (0.12–0.30) | 0.44 s (0.30–0.47) |
| Time to make 1 s of speech | 0.60 s (0.55–0.77) | 0.25 s (0.22–0.32) |
| Loading the model | 3.7 s | 5.4 s |
| First sound of the very first sentence | 0.3 s | 3.0 s |
| Memory | 4.0 GB | 2.7 GB (2.9 at the peak) |

Every run is in `bench/mac-m5-max-2026-12-24.json`. This version has not been run on Windows, and no person has rated the voices.

`docs/measurements.md` has the conditions, earlier results on an RTX 3070 and a comparison with PyTorch.

## Requirements and download size

- **macOS 15 or later on Apple silicon:** Python 3.12, git, cmake, Xcode with its Metal toolchain.
- **Windows x64 (not tested):** Python 3.12, git, the C++ tools of Visual Studio, the Vulkan SDK.

| Download | Size |
|---|---|
| Breeze TTS 2 | 3.57 GB (Q8), 2.54 GB (Q4) or 6.28 GB (F16) |
| GPT-SoVITS V5 turbo with its text models | 2.64 GB |
| Python packages for the text part of GPT-SoVITS | about 0.45 GB once installed |

Model versions are fixed and every file is checked against its sha256. There are no compiled packages yet.

## Limits

- The Windows part is written, but this version has not been run on Windows. Earlier builds of the engines ran there, see `docs/measurements.md`.
- Both models are community conversions. We have not compared them with the official weights value by value.
- Whether a cloned voice sounds alike, and whether a tone is right, has not been judged by listeners.
- Both engines may misread English words inside Chinese text.
- One line has at most 300 characters. The Korean part of GPT-SoVITS is left out.

## Tests

```bash
python3.12 tests/run.py
```

Tests that need an engine or a model that is not there are skipped and say so. The badge above covers the others, on Linux and Windows.

## Licence and sources

Our code is under [Apache-2.0](LICENSE); the patches take the licence of the code they change. The Breeze model and all sound it makes, the samples here included, are for research and non-commercial use only. [`THIRD_PARTY.md`](THIRD_PARTY.md) lists every source, version and licence.

This project is not affiliated with or endorsed by BreezeBlue, the GPT-SoVITS authors, HoppouAI or KakaruHayate.

## Citation

If this helps your work, please cite the models and engines it runs:

- Breeze TTS 2, BreezeBlue (RESONIA, INC.), 2026. <https://huggingface.co/BreezeBlue/Breeze-TTS-2>
- GPT-SoVITS, RVC-Boss and contributors. <https://github.com/RVC-Boss/GPT-SoVITS>
- Breeze-TTS-2.cpp, HoppouAI. <https://github.com/HoppouAI/Breeze-TTS-2.cpp>
- gsv.cpp, KakaruHayate. <https://github.com/KakaruHayate/gsv.cpp>

and, for the patches and measurements, this repository: <https://github.com/Paradox07127/local-tts-engines>
