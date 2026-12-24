# Third-party work

Our own code (`demo.py`, `web/`, `tools/`, `tests/`, and in `voice/` everything but the patches) is under Apache-2.0, see `LICENSE`. The patches take the licence of the code they change. This project is not affiliated with, or endorsed by, any project named here.

No model weights and no compiled programs are in this repository. `demo.py` downloads or compiles them on the user's computer.

## Engine sources, fetched and compiled by `voice/*/build.py`

| What | Version | Licence | Our patches |
|---|---|---|---|
| [Breeze-TTS-2.cpp](https://github.com/HoppouAI/Breeze-TTS-2.cpp) | `155e608` | Apache-2.0 | `voice/breeze/patches/` 0001–0008 (Apache-2.0) |
| [ggml](https://github.com/ggml-org/ggml), inside Breeze-TTS-2.cpp | `36da571` | MIT | `voice/breeze/patches/` 0009, 0010 (MIT) |
| [gsv.cpp](https://github.com/KakaruHayate/gsv.cpp) | v0.1.3, `5737e83` | MIT | `voice/gsv/patches/` 0002–0007, 0009 (MIT) |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) (its ggml) | `f0c41e0` | MIT | `voice/gsv/patches/` 0001, 0008 (MIT) |
| cpp-httplib, nlohmann/json, pocketfft, xxHash, inside the above | – | MIT, MIT, BSD-3-Clause, BSD-2-Clause | – |

Their licence texts are in `voice/breeze/LICENSES/` and `voice/gsv/LICENSES/`.

## The text part of GPT-SoVITS

`voice/gsv/stage_frontend.py` takes it from gsv.cpp v0.1.3, which carries a copy of [GPT-SoVITS](https://github.com/RVC-Boss/GPT-SoVITS)'s text code (MIT) and of [G2PW](https://github.com/GitYCC/g2pW) (Apache-2.0), and applies `voice/gsv/patches/frontend/` (MIT; the changes to G2PW Apache-2.0). Two dictionaries come from [nltk_data](https://github.com/nltk/nltk_data) `550b662`: `cmudict` and `averaged_perceptron_tagger`. The Python packages it runs with are pinned in `voice/gsv/requirements-frontend.lock` and come from PyPI under MIT, BSD, Apache-2.0, MPL-2.0 and PSF licences; PyTorch is not among them.

## Models, downloaded by `voice/models.py`

Both sets are conversions by members of the community, not the official files. We have not compared them with the official weights value by value. The exact files, sizes and checksums are in `voice/breeze/models.json` and `voice/gsv/base_manifest.json`.

| What | From | Licence |
|---|---|---|
| Breeze TTS 2 (GGUF) | [HoppouAI/Breeze-TTS-2.cpp](https://huggingface.co/HoppouAI/Breeze-TTS-2.cpp) at `e4fae64`, converted from [BreezeBlue/Breeze-TTS-2](https://huggingface.co/BreezeBlue/Breeze-TTS-2) | [BreezeBlue Research and Non-Commercial License](https://huggingface.co/BreezeBlue/Breeze-TTS-2/blob/main/LICENSE) 1.1: the weights, models derived from them and the audio they make may be used for research and non-commercial purposes only |
| GPT-SoVITS V5 turbo (GGUF) with its text models | [KakaruHayate/GSV.CPP](https://huggingface.co/KakaruHayate/GSV.CPP) at `9bee803`, converted from GPT-SoVITS's weights | MIT by its model card; the G2PW model in it is Apache-2.0, and `lid.176.bin` is [fastText's language identification model](https://fasttext.cc/docs/en/language-identification.html), CC BY-SA 3.0 |
| Japanese dictionary | [open_jtalk](https://github.com/r9y9/open_jtalk) v1.11.1 | BSD-style, in its `COPYING` |

## Sample recordings in `web/samples/` and `docs/media/`

All were made by us with the two engines. The two sample voices were made by Breeze TTS 2 from a written description (`made_with` in `samples.json`); they are no real people. Every other recording uses one of them as its reference. **All of them, those of GPT-SoVITS included, are for research and non-commercial use only**, under the BreezeBlue licence above. They are synthetic speech.

Breeze TTS 2 is licensed under the BreezeBlue Research and Non-Commercial License Agreement. Copyright (c) 2026 RESONIA, INC. All Rights Reserved.
