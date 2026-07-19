import asyncio
import time
from pathlib import Path
from typing import List

from .media import resolve_tool, _run
from .srt import parse_srt

DEFAULT_EDGE_TTS_VOICE = "zh-CN-YunyangNeural"
DEFAULT_EDGE_TTS_RATE = "+20%"

EDGE_TTS_VOICES = [
    {"label": "普通女声", "value": "zh-CN-XiaoxiaoNeural"},
    {"label": "普通男声", "value": "zh-CN-YunxiNeural"},
    {"label": "新闻男声", "value": "zh-CN-YunjianNeural"},
    {"label": "温柔女声", "value": "zh-CN-XiaoyiNeural"},
    {"label": "可爱活泼男声", "value": "zh-CN-YunxiaNeural"},
    {"label": "专业新闻男声", "value": "zh-CN-YunyangNeural"},
]

EDGE_TTS_VOICE_VALUES = {voice["value"] for voice in EDGE_TTS_VOICES}


def normalize_edge_tts_voice(voice: str) -> str:
    return voice if voice in EDGE_TTS_VOICE_VALUES else DEFAULT_EDGE_TTS_VOICE


def srt_timestamp_to_seconds(timestamp: str) -> float:
    hours_text, minutes_text, rest = timestamp.split(":")
    seconds_text, millis_text = rest.split(",")
    return (
        int(hours_text) * 3600
        + int(minutes_text) * 60
        + int(seconds_text)
        + int(millis_text) / 1000
    )


class TtsProvider:
    def synthesize(self, text: str, output_path: Path, voice: str) -> None:
        raise NotImplementedError


class EdgeTtsProvider(TtsProvider):
    def synthesize(self, text: str, output_path: Path, voice: str) -> None:
        try:
            import edge_tts
        except ImportError as exc:
            raise RuntimeError("edge-tts is not installed. Run: python3 -m pip install -r requirements.txt") from exc

        async def save_audio() -> None:
            communicate = edge_tts.Communicate(text, voice, rate=DEFAULT_EDGE_TTS_RATE)
            await communicate.save(str(output_path))

        asyncio.run(save_audio())


def synthesize_with_retries(
    provider: TtsProvider,
    text: str,
    output_path: Path,
    voice: str,
    max_attempts: int = 4,
    initial_delay: float = 1.0,
) -> None:
    last_error = None
    for attempt in range(1, max_attempts + 1):
        try:
            provider.synthesize(text, output_path, voice)
            return
        except Exception as error:
            last_error = error
            if output_path.exists():
                output_path.unlink()
            if attempt == max_attempts:
                break
            time.sleep(initial_delay * attempt)
    raise RuntimeError(f"TTS synthesis failed after {max_attempts} attempts: {last_error}") from last_error


def build_tts_provider(name: str) -> TtsProvider:
    if name == "edge":
        return EdgeTtsProvider()
    raise ValueError(f"Unsupported dubbing provider: {name}")


def create_dubbed_audio(
    subtitle_path: Path,
    output_audio: Path,
    provider_name: str = "edge",
    voice: str = DEFAULT_EDGE_TTS_VOICE,
    overwrite: bool = False,
) -> None:
    if output_audio.exists() and not overwrite:
        return

    blocks = parse_srt(subtitle_path.read_text(encoding="utf-8-sig"))
    if not blocks:
        raise ValueError("Cannot create AI dubbing from an empty subtitle file")

    provider = build_tts_provider(provider_name)
    if provider_name == "edge":
        voice = normalize_edge_tts_voice(voice)
    segment_dir = output_audio.parent.parent / "dubbing_segments" / output_audio.stem
    segment_dir.mkdir(parents=True, exist_ok=True)
    output_audio.parent.mkdir(parents=True, exist_ok=True)

    segment_paths: List[Path] = []
    for block in blocks:
        segment_path = segment_dir / f"{block.number:04d}.mp3"
        if overwrite or not segment_path.exists() or segment_path.stat().st_size == 0:
            synthesize_with_retries(provider, block.text.replace("\n", " "), segment_path, voice)
        segment_paths.append(segment_path)

    _mix_segments_on_timeline(blocks, segment_paths, output_audio, overwrite=overwrite)


def _mix_segments_on_timeline(blocks, segment_paths: List[Path], output_audio: Path, overwrite: bool = False) -> None:
    ffmpeg = resolve_tool("ffmpeg")
    duration = max(srt_timestamp_to_seconds(block.end) for block in blocks) + 0.5
    command = [
        ffmpeg,
        "-y" if overwrite else "-n",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-t",
        f"{duration:.3f}",
    ]
    for segment_path in segment_paths:
        command.extend(["-i", str(segment_path)])

    delayed_labels = []
    filter_parts = []
    for index, block in enumerate(blocks, start=1):
        delay_ms = round(srt_timestamp_to_seconds(block.start) * 1000)
        label = f"a{index}"
        filter_parts.append(f"[{index}:a]adelay={delay_ms}|{delay_ms}[{label}]")
        delayed_labels.append(f"[{label}]")
    filter_parts.append(
        f"[0:a]{''.join(delayed_labels)}amix=inputs={len(delayed_labels) + 1}:duration=first:dropout_transition=0:normalize=0[mixed]"
    )
    filter_parts.append("[mixed]loudnorm=I=-16:TP=-1.5:LRA=11[out]")
    command.extend(["-filter_complex", ";".join(filter_parts), "-map", "[out]", "-t", f"{duration:.3f}", str(output_audio)])
    _run(command)
