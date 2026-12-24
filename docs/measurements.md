# Measurements

Times: *first sound* runs from the request to the first audio data, *compute per second* is the time to make all the audio divided by its length (below 1 is faster than playback).

## This version, Mac

`bench/mac-m5-max-2026-12-24.json` holds every run. It was made with `python3.12 tools/record.py measure OUT.json` against a running `demo.py`: the engines built from this repository, one at a time, the sample voice `web/samples/voice-woman.wav`, 15 Chinese sentences (`timed` in `tools/lines.json`: five each of about 1.3, 3.3 and 14 seconds), each said once, after one that does not count, nothing played. Memory is what the macOS `footprint` tool gives, which includes memory used by the graphics part. Other work ran on the machine; the load averages are in the file.

## Earlier builds

These come from our own test records, which are not in this repository because they use reference voices we may not publish. The engines were earlier builds with fewer patches.

| Date | Machine | Engine and model | Lines | Compute per second | First sound (median) | Memory |
|---|---|---|---|---|---|---|
| 2026-12-18 | M5 Max, 36 GB | Breeze-TTS-2.cpp, Q8 | 30 Chinese, with a tone, guidance 1.5 | 0.61 | 0.24 s | 3.8 GiB resident |
| 2026-12-18 | M5 Max, 36 GB | Breeze-TTS-2.cpp, Q4 | the same | 0.46 | 0.19 s | 2.9 GiB resident |
| 2026-12-18 | M5 Max, 36 GB | Breeze-TTS-2.cpp, F16 | the same | 0.80 | 0.42 s | 6.6 GiB resident |
| 2026-12-18 | RTX 3070, Windows, Vulkan | Breeze-TTS-2.cpp, Q8 | the same | 0.48 | 0.23 s | 4.7 GiB more graphics memory |
| 2026-12-04 | M5 Max, 36 GB | gsv.cpp, V5 turbo | 7 Chinese × 3 | 0.32 | 0.59 s | – |
| 2026-12-04 | M5 Max, 36 GB | GPT-SoVITS, PyTorch 2.8, MPS, fp16 | the same | 1.06 | 3.42 s | no speech came out |
| 2026-11-30 | RTX 3070, Windows, Vulkan | gsv.cpp, V5 turbo | 18 Chinese runs | 0.20 | 0.31 s | – |
| 2026-11-30 | RTX 3070, Windows, CUDA | GPT-SoVITS V5 turbo, PyTorch | the same | 0.21 | 0.50 s | – |

- PyTorch on the Mac: a speech recogniser found no speech in any of the 21 recordings. The same setup on the processor in fp32 read its test sentence correctly, so the fault lies in fp16 on MPS. The machine was short of memory at the time, which also slowed it.
- Tones: a program (SenseVoice's emotion tag) judged Breeze Q8 on the Mac with five lines per tone, 2026-12-18: happy 5 of 5, angry 5 of 5, surprised 4 of 5, calm 4 of 5, sad 3 of 5, worried 0 of 5. The tag is a weak judge, and a person has not checked them.
- Precision: Breeze Q8 and F16 from the same author differed within the noise (speaker similarity 0.745 and 0.732; tone right in 21 and 20 of 30 lines).
