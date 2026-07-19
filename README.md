# AI Video Subtitle Studio

一个本地优先的视频字幕与 AI 配音处理工具，支持从视频中自动识别语音、生成 SRT 字幕、翻译为中文字幕、自动烧录字幕，并可生成中文 AI 配音视频。

## 功能特点

- 自动从视频音频中识别语音并生成源语言 SRT 字幕
- 支持上传已有字幕文件，跳过语音识别直接翻译
- 支持将字幕翻译为简体中文
- 支持导出 `.srt` 字幕文件
- 支持将字幕封装进 MKV 视频
- 支持将中文字幕烧录进 MP4 视频
- 支持 Edge TTS 中文 AI 配音
- 支持字幕烧录与 AI 配音同时导出
- 提供本地 Web 页面，方便上传视频、配置模型并下载结果

## 处理流程

无字幕视频：

```text
视频 -> ffmpeg 提取音频 -> faster-whisper 语音识别 -> 源语言 SRT -> AI 翻译 -> 中文 SRT -> 可选封装/烧录/配音
```

已有字幕视频：

```text
视频 + 源字幕 SRT -> AI 翻译 -> 中文 SRT -> 可选封装/烧录/配音
```

## 环境准备

先安装 `ffmpeg`。macOS 可使用 Homebrew：

```bash
brew install ffmpeg
```

安装 Python 依赖：

```bash
cd /Volumes/外接硬盘256/Youtube/subtitle-pipeline
python3 -m venv /Users/mac/.local/share/subtitle-pipeline-venv
/Users/mac/.local/share/subtitle-pipeline-venv/bin/python -m pip install --upgrade pip setuptools wheel
/Users/mac/.local/share/subtitle-pipeline-venv/bin/python -m pip install -r requirements.txt
```

## 模型配置

DeepSeek 翻译配置：

```bash
export DEEPSEEK_API_KEY="sk-your-key"
export DEEPSEEK_BASE_URL="https://api.deepseek.com"
export DEEPSEEK_MODEL="deepseek-v4-flash"
```

OpenAI 翻译配置：

```bash
export OPENAI_API_KEY="sk-your-key"
export OPENAI_TRANSLATION_MODEL="gpt-5.6-luna"
```

也可以参考 `config.example.env` 中的配置示例。

## 启动 Web 页面

```bash
cd /Volumes/外接硬盘256/Youtube/subtitle-pipeline
/Users/mac/.local/share/subtitle-pipeline-venv/bin/python web.py --port 8788
```

打开：

```text
http://127.0.0.1:8788
```

页面支持上传视频文件，也可以额外上传已有源字幕文件。API Key 只在当前任务中使用，不会写入配置文件。

默认情况下，`web.py` 会将 `HF_ENDPOINT` 设置为 `https://hf-mirror.com`，方便在 Hugging Face 下载较慢或不可达时获取 faster-whisper 模型。如需使用官方 Hugging Face 地址：

```bash
/Users/mac/.local/share/subtitle-pipeline-venv/bin/python web.py --hf-endpoint https://huggingface.co
```

## 命令行用法

从无字幕视频生成中文字幕：

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN
```

翻译已有字幕：

```bash
python3 pipeline.py /path/to/video.mp4 --subtitle /path/to/video.en.srt --target zh-CN
```

批量处理目录：

```bash
python3 pipeline.py /Volumes/外接硬盘256/Youtube/metube-downloads --batch --target zh-CN
```

将字幕封装进 MKV，不重新编码视频：

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN --mux
```

将中文字幕烧录进 MP4：

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN --burn
```

生成中文 AI 配音：

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN --dub --dub-voice zh-CN-XiaoxiaoNeural
```

烧录字幕并同时加入中文 AI 配音：

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN --burn --dub --dub-mode mix --original-volume 0.25
```

不调用真实翻译接口，进行 dry-run 测试：

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN --translator noop
```

## 中文配音音色

内置常用 Edge TTS 中文音色：

- `zh-CN-XiaoxiaoNeural`：普通女声
- `zh-CN-YunxiNeural`：普通男声
- `zh-CN-YunjianNeural`：新闻男声
- `zh-CN-XiaoyiNeural`：温柔女声
- `zh-CN-YunxiaNeural`：可爱活泼男声
- `zh-CN-YunyangNeural`：专业新闻男声

## 输出文件

默认输出到 `outputs/` 目录：

```text
outputs/
  audio/
  source_srt/
  zh_srt/
  dubbed_audio/
  dubbing_segments/
  videos/
```

常见输出：

- `outputs/source_srt/<name>.source.srt`：源语言字幕
- `outputs/zh_srt/<name>.zh-CN.srt`：中文字幕
- `outputs/videos/<name>.zh-CN.mkv`：封装字幕后的 MKV
- `outputs/videos/<name>.zh-CN.burned.mp4`：烧录字幕后的 MP4
- `outputs/dubbed_audio/<name>.zh-CN.dub.wav`：中文 AI 配音音频
- `outputs/videos/<name>.zh-CN.dubbed.mp4`：中文配音视频
- `outputs/videos/<name>.zh-CN.dubbed.burned.mp4`：中文配音并烧录字幕的视频

## 说明

- 原视频没有字幕时，工具会使用 faster-whisper 从音频中识别语音并生成源字幕。
- 传入 `--subtitle` 时会跳过语音识别，直接翻译已有字幕。
- 默认会复用已有输出文件，如需重新生成可传入 `--overwrite`。
- 如果已知源视频语言，可使用 `--source-language en` 等参数提高识别效果。
