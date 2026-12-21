**语言：** [English](../README.md) · **简体中文**

# pngtuber-studio

[![CI](https://github.com/Vesaluna/pngtuber-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/Vesaluna/pngtuber-studio/actions/workflows/ci.yml)

基于 **Python**、**FFmpeg** 和 **Pillow** 的离线声明式 PNGTuber / 纸片人解说视频合成器，内置防漂移 JSON 剪辑渲染器（EDL）与程序化弹窗卡片渲染器。

不用在剪辑软件里手动拖口型、贴立绘、摆弹窗——只需用简洁的 JSON/TOML 描述时间轴、台词与卡片，就能在命令行里稳定复现成片。**不依赖任何 LLM API 或云服务，也不捆绑任何第三方版权素材。**

![pngtuber-studio 离线演示预览图](preview.png)

## 核心功能

- **防漂移 JSON EDL 剪辑渲染器（`pngtuber-studio edl`）**
  - 每个片段、定格延帧（`freeze`）或静止图片都会先重编码为统一帧率与 **48 kHz 精确采样数立体声 PCM**，再以 `-c:v copy` 无损拼接视频流，减少逐段取整造成的累计误差。
  - 支持在定格画面下垫入**指定区间的无缝循环 BGM**（`loop: [lo, hi]`），以及 `alen` 交叉淡入淡出。
  - 重复片段在一次任务中只渲染一次。使用 `--keep-parts` 可跨任务复用校验过的片段。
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

## 从样片到复核

在新的空目录运行上面的演示命令。样片用程序绘制的海港和合成提示音演示口型、定格与弹窗。替换 WAV 文件时请同步更新台词时长。

```bash
cd demo_output
pngtuber-studio check --folder .
pngtuber-studio compose --folder . --start 2.5 --duration 2 --preview -o detail.mp4
pngtuber-studio review preview.mp4 --edl edl.json --timeline timeline.json --cues cues.json
```

用浏览器打开 `preview.review.html`，视频要留在同一目录。选择时间点会提前 1.5 秒播放，方便听剪口。点击波形可定位，按回车记录笔记，离开页面前用 Export notes 下载 JSON。报告包含台词文本，分享前请检查内容。

- **工程检查** 读取 project.toml、spliced.mp4、timeline.json、cues.json 和可选的 cards.json。可用单独参数覆盖文件名。缺失文件或引用会报错，重叠与越界会提示复核。
- **剪辑复核** 标出定格起止、同源跳剪、台词重叠、音视频流时长差超过 50 毫秒，以及连续约 10 秒低于 −45 dBFS 的区间。波形按 8 kHz 立体声分析。静音提示不判断对白完整性，也不会自动剪辑。
- **长片** 使用 `compose --folder . --chunk 300 --jobs 2 -o final.mp4`。中断后原命令重跑。分块 MOV 保留 PCM，约每小时另需 691 MB 音频空间。校验会读取完整素材。请勿同时向同一目录提交相同任务。
- **卡片** 普通面板与终端可设置 x、y，单位为 1920 像素参考画布上的像素，纵向受字幕安全区限制。使用 `--offset` 时，锚定台词的卡片跟随台词，绝对时间卡片保持原时间。复核时传入相同偏移量。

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
