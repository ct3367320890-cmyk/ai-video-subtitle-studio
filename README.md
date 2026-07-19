# Subtitle Pipeline

Local-first pipeline for generating Chinese subtitles from videos.

## What It Does

For videos without subtitles:

```text
video -> ffmpeg audio extraction -> faster-whisper transcription -> source SRT
      -> OpenAI translation -> zh-CN SRT -> optional mux/burn/dub
```

For videos with an existing subtitle file:

```text
video + source.srt -> OpenAI translation -> zh-CN SRT -> optional mux/burn/dub
```

## Setup

Install `ffmpeg` first. On macOS with Homebrew:

```bash
brew install ffmpeg
```

Install Python dependencies:

```bash
cd /Volumes/外接硬盘256/Youtube/subtitle-pipeline
python3 -m venv /Users/mac/.local/share/subtitle-pipeline-venv
/Users/mac/.local/share/subtitle-pipeline-venv/bin/python -m pip install --upgrade pip setuptools wheel
/Users/mac/.local/share/subtitle-pipeline-venv/bin/python -m pip install -r requirements.txt
```

Configure DeepSeek translation:

```bash
export DEEPSEEK_API_KEY="sk-your-key"
export DEEPSEEK_BASE_URL="https://api.deepseek.com"
export DEEPSEEK_MODEL="deepseek-v4-flash"
```

DeepSeek also supports `deepseek-v4-pro`. The older `deepseek-chat` and
`deepseek-reasoner` aliases are still accepted by the UI, but DeepSeek's
official docs mark them for deprecation on 2026-07-24.

## Web UI

Run the standalone web app:

```bash
cd /Volumes/外接硬盘256/Youtube/subtitle-pipeline
/Users/mac/.local/share/subtitle-pipeline-venv/bin/python web.py --port 8788
```

Open:

```text
http://127.0.0.1:8788
```

The web page lets you upload a media file, optionally upload an existing source
subtitle, configure DeepSeek `Base URL`, `API Key`, and model, then download the
generated subtitle or video output. The API key is used only for the submitted
job and is not written to a config file.

`web.py` defaults `HF_ENDPOINT` to `https://hf-mirror.com` so faster-whisper can
download models on networks where `huggingface.co` is slow or unreachable. To
use the official Hugging Face endpoint instead:

```bash
/Users/mac/.local/share/subtitle-pipeline-venv/bin/python web.py --hf-endpoint https://huggingface.co
```

## Usage

Generate Chinese subtitles from a video with no existing subtitles:

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN
```

Translate an existing source subtitle file:

```bash
python3 pipeline.py /path/to/video.mp4 --subtitle /path/to/video.en.srt --target zh-CN
```

Batch process a directory:

```bash
python3 pipeline.py /Volumes/外接硬盘256/Youtube/metube-downloads --batch --target zh-CN
```

Mux subtitles into an MKV without re-encoding video:

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN --mux
```

Burn subtitles into an MP4:

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN --burn
```

Generate AI Chinese dubbing with a built-in Edge TTS voice:

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN --dub --dub-voice zh-CN-XiaoxiaoNeural
```

Available Edge TTS Mandarin voices:

- `zh-CN-XiaoxiaoNeural` - 普通女声
- `zh-CN-YunxiNeural` - 普通男声
- `zh-CN-YunjianNeural` - 新闻男声
- `zh-CN-XiaoyiNeural` - 温柔女声
- `zh-CN-YunxiaNeural` - 可爱活泼男声
- `zh-CN-YunyangNeural` - 专业新闻男声

Burn subtitles and add AI Chinese dubbing in the same export:

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN --burn --dub --dub-mode mix --original-volume 0.25
```

Dry-run translation logic without calling OpenAI:

```bash
python3 pipeline.py /path/to/video.mp4 --target zh-CN --translator noop
```

## Outputs

By default files are written under `outputs/`:

```text
outputs/
  audio/
  source_srt/
  zh_srt/
  dubbed_audio/
  dubbing_segments/
  videos/
```

The important files are:

- `outputs/source_srt/<name>.source.srt`
- `outputs/zh_srt/<name>.zh-CN.srt`
- `outputs/videos/<name>.zh-CN.mkv` when using `--mux`
- `outputs/videos/<name>.zh-CN.burned.mp4` when using `--burn`
- `outputs/dubbed_audio/<name>.zh-CN.dub.wav` when using `--dub`
- `outputs/videos/<name>.zh-CN.dubbed.mp4` when using `--dub`
- `outputs/videos/<name>.zh-CN.dubbed.burned.mp4` when using `--burn --dub`

## Notes

- If the original video has no subtitles, the pipeline uses faster-whisper to listen to the audio and create the source SRT.
- If you pass `--subtitle`, speech recognition is skipped.
- Existing outputs are reused unless you pass `--overwrite`.
- `--source-language en` can improve recognition if you know the speech language.
