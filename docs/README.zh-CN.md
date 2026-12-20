**语言：** [English](../README.md) · **简体中文**

# pngtuber-studio

[![CI](https://github.com/Vesaluna/pngtuber-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/Vesaluna/pngtuber-studio/actions/workflows/ci.yml)

基于 **Python**、**FFmpeg** 和 **Pillow** 的离线声明式 PNGTuber / 纸片人解说视频合成器，内置防漂移 JSON 剪辑渲染器（EDL）与程序化弹窗卡片渲染器。

不用在剪辑软件里手动拖口型、贴立绘、摆弹窗——只需用简洁的 JSON/TOML 描述时间轴、台词与卡片，就能在命令行里稳定复现成片。**不依赖任何 LLM API 或云服务，也不捆绑任何第三方版权素材。**

![pngtuber-studio 离线演示预览图](preview.png)

## 核心功能

- **防漂移 JSON EDL 剪辑渲染器（`pngtuber-studio edl`）**
  - 每个片段、定格延帧（`freeze`）或静止图片都会先重编码为统一帧率与 **48 kHz 精确采样数立体声 PCM**，再以 `-c:v copy` 无损拼接视频流，长视频也不会音画漂移。
  - 支持在定格画面下垫入**指定区间的无缝循环 BGM**（`loop: [lo, hi]`），以及 `alen` 交叉淡入淡出。
  - 基于内容 SHA-1 的增量片段缓存：只改了一段，就只重渲染那一段。
- **离线 PNGTuber 合成器（`pngtuber-studio compose`）**
  - 基于语音 RMS 能量包络（`hop = 0.1 s`）自动驱动 **2 态或 3 态口型**（闭 / 半开 / 张嘴），并支持情绪 `linger` 回落缓冲。
  - 分块流式 48 kHz 人声预混（`premix_voice`），数小时长视频也能保持低内存占用。
  - 平滑的**包络音量闪避**（`duck_db`、`attack`、`release`），可选 sidechain 压缩与按静音边界切分的断点续渲（`--chunk`）。
  - 支持三种布局：`vtuber`（程序化显示器边框 + 圆角内容窗 + 字幕卡片 + 5 条动态 ASS 响度条）、`side` 与 `overlay`。
  - 若当前 FFmpeg 不含 `libass`，会自动降级并保留 `.ass` 外挂字幕文件而不中断渲染。
- **程序化 macOS 风格弹窗卡片（`pngtuber-studio cards`）**
  - 纯 Pillow 绘制带柔和阴影与层叠会话排布的 RGBA 弹窗：`panel`、`browser`、`spotlight`、`alert`、`terminal`、`comment`（支持 `████` 遮挡条、马赛克剧透印章、徽章、副语言译文与配图）。
  - 任意卡片均可通过 `"image"` 字段附加一张独立图框窗口。

## 快速开始

需要 Python 3.10+ 以及 `PATH` 中的 `ffmpeg` / `ffprobe`（macOS 若需直接烧录字幕，推荐 `brew install ffmpeg-full`）。

```bash
git clone https://github.com/Vesaluna/pngtuber-studio.git
cd pngtuber-studio
pip install -e .

# 自动生成纯程序化测试素材并跑通完整 6 秒离线演示
pngtuber-studio demo --out-dir ./demo_output --frame ./demo_output/frame.png
```

## 常用命令

```bash
# 1. 将 JSON EDL 渲染为防漂移 MP4（或加 --audio-only 输出 WAV）
pngtuber-studio edl --edl edl.json -o spliced.mp4 --jobs 3

# 2. 合成底片 + PNG 立绘 + 语音 + 字幕 + 弹窗卡片
pngtuber-studio compose \
  --project project.toml \
  --recording spliced.mp4 \
  --timeline timeline.json \
  --cues cues.json \
  --cards cards.json \
  -o final.mp4 \
  --preview  # 540p 快速预览；去掉则输出 1080p

# 3. 单独预渲染弹窗卡片 PNG
pngtuber-studio cards --cards cards.json --timeline timeline.json --cues cues.json --out-dir ./cards_out
```

## 许可证

[MIT License](../LICENSE)
