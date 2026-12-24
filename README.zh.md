# local-tts-engines

[English](README.md) · **中文**

两个能模仿声音的语音引擎，**Breeze TTS 2** 和 **GPT-SoVITS**，放在你自己的电脑上对比着听。用 Mac 或 Windows 电脑的显卡算，不装 PyTorch。

[![test](https://github.com/Paradox07127/local-tts-engines/actions/workflows/test.yml/badge.svg)](https://github.com/Paradox07127/local-tts-engines/actions/workflows/test.yml) [![Code: Apache-2.0](https://img.shields.io/badge/code-Apache--2.0-0b4f8a)](LICENSE) ![Tested on macOS, Apple silicon](https://img.shields.io/badge/tested%20on-macOS%20%C2%B7%20Apple%20silicon-10131a)

![在页面里打一句话。Breeze TTS 2 边念边画出波形，接着是 GPT-SoVITS，各自显示多久出第一声。](docs/media/demo.zh.gif)

*M5 Max 上的真实页面，两个引擎已经加载好，没有加速。[同一段录像，带声音](docs/media/demo.zh.mp4) · [静态图](docs/media/page.zh.png)*

### 听一听

| | Breeze TTS 2 | GPT-SoVITS V5 turbo |
|---|---|---|
| 中文 | [女声](web/samples/breeze-woman-zh-calm.m4a) · [男声](web/samples/breeze-man-zh-calm.m4a) | [女声](web/samples/gsv-woman-zh-calm.m4a) · [男声](web/samples/gsv-man-zh-calm.m4a) |
| 英文 | [女声](web/samples/breeze-woman-en-calm.m4a) · [男声](web/samples/breeze-man-en-calm.m4a) | [女声](web/samples/gsv-woman-en-calm.m4a) · [男声](web/samples/gsv-man-en-calm.m4a) |
| 日文 | – | [女声](web/samples/gsv-woman-ja-calm.m4a) · [男声](web/samples/gsv-man-ja-calm.m4a) |
| 粤语 | – | [女声](web/samples/gsv-woman-yue-calm.m4a) · [男声](web/samples/gsv-man-yue-calm.m4a) |
| 开心、生气、惊讶 | [开心](web/samples/breeze-woman-zh-happy.m4a) · [生气](web/samples/breeze-woman-zh-angry.m4a) · [惊讶](web/samples/breeze-woman-zh-surprised.m4a) | – |

- 模型：Breeze TTS 2 的 Q8 版和 GPT-SoVITS V5 turbo，都是社区作者转换的版本。
- 参考声音：一个[女声](web/samples/voice-woman.wav)、一个[男声](web/samples/voice-man.wav)，说的都是中文。它们由 Breeze 按文字描述生成，不是真人。描述和种子写在 [`samples.json`](web/samples/samples.json)。
- 全部样音来自 `tools/record.py samples` 的同一次运行，每段的种子随机，没有哪一段换成更好的。
- 许可：全部是合成语音，按 [BreezeBlue 许可](https://huggingface.co/BreezeBlue/Breeze-TTS-2/blob/main/LICENSE)**只能用于研究和非商业用途**。

## 它能做什么

- 用一段 3 到 10 秒的录音里的声音念你写的话，不用训练。可以在页面里录，也可以选文件。
- 边算边播，显示多久出第一声、全部算完用了多久。
- 让两个引擎先后念同一句话，各自能存成 WAV。
- 在页面上点按钮就能编译引擎、下载模型。下载能取消，以后接着下。
- 引擎没运行时，播放录好的示例。

| | Breeze TTS 2 | GPT-SoVITS V5 turbo |
|---|---|---|
| 语言 | 中文、英文 | 中文、英文、日文、粤语 |
| 语气 | 平常、开心、生气、惊讶 | – |
| 声音 | 24 kHz | 48 kHz |
| 模型许可 | 限研究和非商业用途，生成的声音也一样 | MIT |

只用你自己的声音，或者得到本人同意的声音。录音只留在你的电脑上，关掉工具就删除。

## 快速开始

```bash
git clone https://github.com/Paradox07127/local-tts-engines
cd local-tts-engines
python3.12 demo.py
```

它会打开 <http://127.0.0.1:48951>。在页面上点按钮安装引擎，或者用一条命令：

```bash
python3.12 demo.py --install breeze --source hf_mirror
```

| 选项 | 意思 |
|---|---|
| `--install breeze`、`--install gsv` | 马上编译这个引擎并下载它的模型 |
| `--model q8_0`、`q4_k`、`f16` | 用哪个 Breeze 模型（默认 `q8_0`） |
| `--source auto`、`huggingface`、`hf_mirror` | 从哪里下载模型；`auto` 在连不上 Hugging Face 时改用 hf-mirror.com |
| `--samples-only` | 只打开页面听示例 |

已经有模型文件时，把 `BREEZE_MODEL_DIR` 和 `GSV_BASE_DIR` 设成它们所在的文件夹。引擎、模型和日志都放在本文件夹的 `.local/` 里，删掉它就全部清除。

## 怎么做到的

```mermaid
flowchart LR
  V["你的录音<br>3 到 10 秒，加上说的话"] --> P
  T["你写的话"] --> P["demo.py<br>页面，端口 48951"]
  P --> S["voice/service.py<br>端口 48952"]
  S --> B["breeze-server<br>C++，Metal 或 Vulkan"]
  S --> R["GPT-SoVITS 的文字处理<br>Python，不用 PyTorch"] --> G["gsv_server<br>C++，Metal 或 Vulkan"]
  B --> A["声音<br>边算边播"]
  G --> A
```

**别人做的：** 两个模型；C++ 引擎 [Breeze-TTS-2.cpp](https://github.com/HoppouAI/Breeze-TTS-2.cpp) 和 [gsv.cpp](https://github.com/KakaruHayate/gsv.cpp)；转换好格式的模型文件。

**我们做的：** 19 个引擎补丁、8 个 GPT-SoVITS 文字处理补丁、macOS 和 Windows 共用的编译脚本、本机服务、这个页面和实测。

| 问题 | 补丁怎么改 | 补丁数 |
|---|---|---|
| 苹果显卡算不了其中几步 | 用 Metal 支持的运算拼出同样的结果 | 3 |
| 第一次启动慢，占内存多 | 提前编译好显卡程序；只在分析参考声音时用的模型，用完就放掉 | 3 |
| 出错不说，退不干净 | 念到一半失败就断开连接；启动它的程序没了，引擎也退出 | 6 |
| 念得和官方版不一样 | 补上官方版会加的标点和默认参数 | 3 |
| 不方便放进别的程序里 | 访问口令、显卡列表、安静的日志、没有 Vulkan 也能启动 | 4 |

每个补丁文件开头写着原因（英文）；`voice/gsv/README.md` 逐个说明 GPT-SoVITS 的补丁。`lock.json` 写死每份源码的提交号和每个补丁的校验值。在同一台 Mac 的两个文件夹里各编译一次，得到的程序一模一样。

## 实测数字

Mac，M5 Max，36 GB，macOS 27.3.1，2026-12-24；测的时候机器上还有别的任务在跑（平均负载 21 到 49）。每个引擎念 15 句不同的中文，每句念一次。格子里是中位数，括号里是最小和最大值。

| | Breeze-TTS-2，Q8 | GPT-SoVITS V5 turbo |
|---|---|---|
| 第一声，1.3 秒长的话 | 0.15 秒（0.11–0.32） | 0.38 秒（0.27–0.41） |
| 第一声，3.3 秒长的话 | 0.11 秒（0.11–0.15） | 0.37 秒（0.28–0.41） |
| 第一声，约 14 秒长的话 | 0.17 秒（0.12–0.30） | 0.44 秒（0.30–0.47） |
| 算出 1 秒声音要用 | 0.60 秒（0.55–0.77） | 0.25 秒（0.22–0.32） |
| 载入模型 | 3.7 秒 | 5.4 秒 |
| 启动后第一句的第一声 | 0.3 秒 | 3.0 秒 |
| 内存 | 4.0 GB | 2.7 GB（最高 2.9） |

每一次的结果都在 `bench/mac-m5-max-2026-12-24.json`。这个版本没有在 Windows 上跑过，也没有请人给声音打过分。

测试条件、以前在 RTX 3070 上的结果、和 PyTorch 版的比较都在 `docs/measurements.md`（英文）。

## 系统要求和下载大小

- **苹果芯片的 Mac，macOS 15 以上：** Python 3.12、git、cmake、Xcode（含 Metal 工具链）。
- **64 位 Windows（没有测过）：** Python 3.12、git、Visual Studio 的 C++ 工具、Vulkan SDK。

| 下载 | 大小 |
|---|---|
| Breeze TTS 2 | 3.57 GB（Q8）、2.54 GB（Q4）或 6.28 GB（F16） |
| GPT-SoVITS V5 turbo 和它的文字模型 | 2.64 GB |
| GPT-SoVITS 文字处理用的 Python 包 | 装好后约 0.45 GB |

模型版本固定，每个文件都核对 sha256。还没有编译好的安装包。

## 限制

- Windows 部分写好了，但这个版本没有在 Windows 上跑过。引擎的旧版本在 Windows 上跑过，见 `docs/measurements.md`。
- 两套模型都是社区转换的版本，我们没有逐项核对它们和官方权重是否等价。
- 模仿得像不像、语气对不对，没有请人听过打分。
- 中文里夹英文单词时，两个引擎都可能读错。
- 一句最多 300 个字。GPT-SoVITS 的韩语部分没有带上。

## 测试

```bash
python3.12 tests/run.py
```

缺引擎或模型的测试会跳过并写明原因。上面的徽章只代表其余测试，在 Linux 和 Windows 上跑。

## 许可和来源

我们的代码是 [Apache-2.0](LICENSE)；补丁沿用它所改代码的许可。Breeze 的模型和它生成的所有声音，包括这里的示例，只能用于研究和非商业用途。每份来源、版本和许可列在 [`THIRD_PARTY.md`](THIRD_PARTY.md)（英文）。

本项目和 BreezeBlue、GPT-SoVITS 作者、HoppouAI、KakaruHayate 都没有隶属关系，也没有得到他们的认可。

## 引用

如果它对你的工作有帮助，请引用它运行的模型和引擎：

- Breeze TTS 2，BreezeBlue（RESONIA, INC.），2026。<https://huggingface.co/BreezeBlue/Breeze-TTS-2>
- GPT-SoVITS，RVC-Boss 和贡献者。<https://github.com/RVC-Boss/GPT-SoVITS>
- Breeze-TTS-2.cpp，HoppouAI。<https://github.com/HoppouAI/Breeze-TTS-2.cpp>
- gsv.cpp，KakaruHayate。<https://github.com/KakaruHayate/gsv.cpp>

用到补丁或实测时，请引用本仓库：<https://github.com/Paradox07127/local-tts-engines>
