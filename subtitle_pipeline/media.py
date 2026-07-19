import os
import importlib.util
import json
import logging
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, List, Mapping, Optional, Sequence

from .srt import SrtBlock, dumps_srt, parse_srt
from .timing import SilenceInterval


logger = logging.getLogger(__name__)

VIDEO_SUFFIXES = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"}
AUDIO_SUFFIXES = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
SILENCE_RE = re.compile(r"silence_start:\s*(?P<start>\d+(?:\.\d+)?)|silence_end:\s*(?P<end>\d+(?:\.\d+)?)")
BREAK_AFTER = set("，。！？；：,.!?;:")
DEFAULT_VIDEO_SIZE = (1920, 1080)
DEFAULT_SUBTITLE_FONT = Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf")
KNOWN_TOOL_DIRS = [
    Path("/Users/mac/Library/Application Support/TRAE SOLO CN/ModularData/ai-agent/vm/tools/opt/ffmpeg/8.1.2/bin"),
]


def resolve_tool(
    name: str,
    workspace_root: Optional[Path] = None,
    env: Optional[Mapping[str, str]] = None,
) -> str:
    env = env if env is not None else os.environ
    explicit_path = env.get(f"{name.upper()}_PATH")
    if explicit_path and _is_executable(Path(explicit_path)):
        return explicit_path

    path_match = shutil.which(name)
    if path_match:
        return path_match

    root = workspace_root or Path(__file__).resolve().parents[2]
    bundled = root / ".tools" / f"{name}-bin" / name
    if _is_executable(bundled):
        return str(bundled)

    for tool_dir in KNOWN_TOOL_DIRS:
        known_tool = tool_dir / name
        if _is_executable(known_tool):
            return str(known_tool)

    raise RuntimeError(
        f"Required command not found: {name}. Install it or set {name.upper()}_PATH."
    )


def _is_executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def iter_media_files(path: Path) -> Iterable[Path]:
    if path.is_file():
        yield path
        return
    for item in sorted(path.rglob("*")):
        if item.suffix.lower() in VIDEO_SUFFIXES | AUDIO_SUFFIXES:
            yield item


def extract_audio(input_path: Path, audio_path: Path, overwrite: bool = False) -> None:
    if audio_path.exists() and not overwrite:
        return
    ffmpeg = resolve_tool("ffmpeg")
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg,
        "-y" if overwrite else "-n",
        "-i",
        str(input_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        str(audio_path),
    ]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode == 0:
        if result.stdout:
            print(result.stdout, end="", file=sys.stdout)
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        return
    details = "\n".join(part for part in (result.stderr, result.stdout) if part)
    if "Output file does not contain any stream" in details:
        raise RuntimeError(
            f"{input_path.name} 没有可识别的音频流，无法自动识别字幕。"
            "请换用带音轨的视频，或先把音频合并进视频后再上传。"
        )
    if result.stdout:
        print(result.stdout, end="", file=sys.stdout)
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    raise subprocess.CalledProcessError(result.returncode, command, output=result.stdout, stderr=result.stderr)


def transcribe_audio(
    audio_path: Path,
    srt_path: Path,
    model_size: str,
    language: str = "",
    progress_callback: Optional[Callable[[float], None]] = None,
) -> None:
    if srt_path.exists():
        return
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper is not installed. Run: python3 -m pip install -r requirements.txt"
        ) from exc

    model = WhisperModel(model_size, device="auto", compute_type="auto")
    kwargs = {"vad_filter": True, "word_timestamps": True}
    if language:
        kwargs["language"] = language
    segments, info = model.transcribe(str(audio_path), **kwargs)
    duration = getattr(info, "duration", 0) or 0
    blocks = []
    for block in segments_to_srt_blocks(segments):
        blocks.append(block)
        if progress_callback and duration:
            progress_callback(min(_srt_timestamp_to_seconds(block.end) / duration, 1.0))
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path.write_text(dumps_srt(blocks), encoding="utf-8")


def segments_to_srt_blocks(segments: Iterable) -> List[SrtBlock]:
    blocks = []
    for index, segment in enumerate(segments, start=1):
        start, end = _segment_timing(segment)
        blocks.append(SrtBlock(index, _format_timestamp(start), _format_timestamp(end), segment.text.strip()))
    return blocks


def _segment_timing(segment) -> tuple:
    words = [
        word
        for word in (getattr(segment, "words", None) or [])
        if getattr(word, "word", "").strip()
    ]
    if words:
        return words[0].start, words[-1].end
    return segment.start, segment.end


def _srt_timestamp_to_seconds(timestamp: str) -> float:
    hours_text, minutes_text, rest = timestamp.split(":")
    seconds_text, millis_text = rest.split(",")
    return (
        int(hours_text) * 3600
        + int(minutes_text) * 60
        + int(seconds_text)
        + int(millis_text) / 1000
    )


def detect_silences(audio_path: Path, min_duration: float = 1.2, noise_db: int = -35) -> List[SilenceInterval]:
    ffmpeg = resolve_tool("ffmpeg")
    command = [
        ffmpeg,
        "-hide_banner",
        "-i",
        str(audio_path),
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_duration}",
        "-f",
        "null",
        "-",
    ]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    return parse_silencedetect_output(result.stderr)


def parse_silencedetect_output(output: str) -> List[SilenceInterval]:
    silences: List[SilenceInterval] = []
    current_start: Optional[float] = None
    for match in SILENCE_RE.finditer(output):
        if match.group("start") is not None:
            current_start = float(match.group("start"))
        elif match.group("end") is not None and current_start is not None:
            silences.append(SilenceInterval(current_start, float(match.group("end"))))
            current_start = None
    return silences


def mux_subtitle(input_video: Path, subtitle_path: Path, output_video: Path, overwrite: bool = False) -> None:
    if output_video.exists() and not overwrite:
        return
    ffmpeg = resolve_tool("ffmpeg")
    output_video.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            ffmpeg,
            "-y" if overwrite else "-n",
            "-i",
            str(input_video),
            "-i",
            str(subtitle_path),
            "-c",
            "copy",
            "-c:s",
            "srt",
            str(output_video),
        ]
    )


def probe_video_size(input_video: Path) -> tuple:
    ffprobe = resolve_tool("ffprobe")
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(input_video),
        ],
        text=True,
        capture_output=True,
        check=True,
    )
    streams = json.loads(result.stdout).get("streams") or []
    if not streams:
        return DEFAULT_VIDEO_SIZE
    width = int(streams[0].get("width") or DEFAULT_VIDEO_SIZE[0])
    height = int(streams[0].get("height") or DEFAULT_VIDEO_SIZE[1])
    return width, height


def subtitle_font_size(video_height: int) -> int:
    return 60


def estimate_subtitle_width(text: str, font_size: int) -> int:
    width = 0.0
    for char in text:
        if char.isspace():
            width += font_size * 0.35
        elif ord(char) < 128:
            width += font_size * 0.58
        else:
            width += font_size
    return round(width)


def _split_long_token(token: str, max_width: int, font_size: int) -> List[str]:
    chunks: List[str] = []
    current = ""
    for char in token:
        candidate = current + char
        if current and estimate_subtitle_width(candidate, font_size) > max_width:
            chunks.append(current)
            current = char
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _tokenize_subtitle_text(text: str) -> List[str]:
    tokens: List[str] = []
    current = ""
    for char in text.replace("\n", " "):
        current += char
        if char in BREAK_AFTER or char.isspace():
            tokens.append(current)
            current = ""
    if current:
        tokens.append(current)
    return [token for token in tokens if token.strip()]


def wrap_subtitle_text(text: str, max_width: int, font_size: int, max_lines: int = 2) -> List[str]:
    lines: List[str] = []
    current = ""
    for token in _tokenize_subtitle_text(text):
        pieces = [token]
        if estimate_subtitle_width(token.strip(), font_size) > max_width:
            pieces = _split_long_token(token.strip(), max_width, font_size)
        for piece in pieces:
            candidate = (current + piece).strip()
            if current and estimate_subtitle_width(candidate, font_size) > max_width:
                lines.append(current.strip())
                current = piece.strip()
            else:
                current = candidate
    if current:
        lines.append(current.strip())
    return lines[:max_lines]


def _wrap_subtitle_chunks(text: str, max_width: int, font_size: int, max_lines: int = 2) -> List[List[str]]:
    all_lines: List[str] = []
    current = ""
    for token in _tokenize_subtitle_text(text):
        pieces = [token]
        if estimate_subtitle_width(token.strip(), font_size) > max_width:
            pieces = _split_long_token(token.strip(), max_width, font_size)
        for piece in pieces:
            candidate = (current + piece).strip()
            if current and estimate_subtitle_width(candidate, font_size) > max_width:
                all_lines.append(current.strip())
                current = piece.strip()
            else:
                current = candidate
    if current:
        all_lines.append(current.strip())
    return [all_lines[index : index + max_lines] for index in range(0, len(all_lines), max_lines)]


def _timestamp_to_seconds(timestamp: str) -> float:
    hours_text, minutes_text, rest = timestamp.split(":")
    seconds_text, millis_text = rest.split(",")
    return (
        int(hours_text) * 3600
        + int(minutes_text) * 60
        + int(seconds_text)
        + int(millis_text) / 1000
    )


def _format_ass_timestamp(seconds: float) -> str:
    centiseconds = round(seconds * 100)
    hours = centiseconds // 360_000
    centiseconds %= 360_000
    minutes = centiseconds // 6_000
    centiseconds %= 6_000
    secs = centiseconds // 100
    cs = centiseconds % 100
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


SUBTITLE_POSITION_RATIOS = {
    "top": 0.25,
    "middle": 0.5,
    "three_quarter": 0.75,
}


def subtitle_position_override(position: str, video_width: int, video_height: int) -> str:
    if position == "lowest":
        return rf"{{\an5\pos({round(video_width / 2)},{video_height - max(12, round(video_height * 0.025))})}}"
    ratio = SUBTITLE_POSITION_RATIOS.get(position)
    if ratio is None:
        return ""
    return rf"{{\an5\pos({round(video_width / 2)},{round(video_height * ratio)})}}"


def subtitle_anchor_position(
    position: str,
    video_width: int,
    video_height: int,
    font_size: int,
    margin_v: int,
) -> tuple[int, int]:
    ratio = SUBTITLE_POSITION_RATIOS.get(position)
    x = round(video_width / 2)
    if position == "lowest":
        return x, video_height - max(12, round(video_height * 0.025)) - round(font_size * 0.35)
    if ratio is None:
        return x, video_height - margin_v - round(font_size * 0.5)
    return x, round(video_height * ratio)


def _subtitle_background_box(lines: Sequence[str], font_size: int, video_width: int) -> tuple[int, int]:
    text_width = max((estimate_subtitle_width(line, font_size) for line in lines), default=0)
    box_width = min(round(video_width * 0.92), max(round(font_size * 2.0), text_width + round(font_size * 1.3)))
    box_height = round(font_size * (1.25 * max(1, len(lines)) + 0.55))
    return box_width, box_height


def _ass_background_event_for_chunk(
    start: float,
    end: float,
    lines: Sequence[str],
    font_size: int,
    video_width: int,
    video_height: int,
    position: str,
    margin_v: int,
) -> str:
    x, y = subtitle_anchor_position(position, video_width, video_height, font_size, margin_v)
    box_width, box_height = _subtitle_background_box(lines, font_size, video_width)
    half_width = round(box_width / 2)
    half_height = round(box_height / 2)
    drawing = f"m {-half_width} {-half_height} l {half_width} {-half_height} l {half_width} {half_height} l {-half_width} {half_height}"
    return (
        f"Dialogue: 0,{_format_ass_timestamp(start)},{_format_ass_timestamp(end)},"
        f"Background,,0,0,0,,{{\\an5\\pos({x},{y})\\p1}}{drawing}{{\\p0}}"
    )


def _ass_events_for_block(
    block: SrtBlock,
    max_width: int,
    font_size: int,
    position_override: str = "",
    background: bool = False,
    video_width: int = 0,
    video_height: int = 0,
    position: str = "bottom",
    margin_v: int = 0,
) -> List[str]:
    chunks = _wrap_subtitle_chunks(block.text, max_width, font_size)
    start = _timestamp_to_seconds(block.start)
    end = _timestamp_to_seconds(block.end)
    duration = max(0.01, end - start)
    chunk_duration = duration / max(1, len(chunks))
    events = []
    for index, lines in enumerate(chunks):
        chunk_start = start + chunk_duration * index
        chunk_end = end if index == len(chunks) - 1 else start + chunk_duration * (index + 1)
        if background and video_width and video_height:
            events.append(
                _ass_background_event_for_chunk(
                    chunk_start,
                    chunk_end,
                    lines,
                    font_size,
                    video_width,
                    video_height,
                    position,
                    margin_v,
                )
            )
            x, y = subtitle_anchor_position(position, video_width, video_height, font_size, margin_v)
            text_position = rf"{{\an5\pos({x},{y})}}"
            layer = 1
        else:
            text_position = position_override
            layer = 0
        text = text_position + r"\N".join(_escape_ass_text(line) for line in lines)
        events.append(
            f"Dialogue: {layer},{_format_ass_timestamp(chunk_start)},{_format_ass_timestamp(chunk_end)},Default,,0,0,0,,{text}"
        )
    return events


def prepare_wrapped_ass_subtitle(
    subtitle_path: Path,
    work_dir: Path,
    video_width: int,
    video_height: int,
    font_size: Optional[int] = None,
    position: str = "bottom",
    background: bool = False,
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    ass_path = work_dir / "subtitle.ass"
    font_size = font_size or subtitle_font_size(video_height)
    max_width = round(video_width * 0.75)
    margin_x = max(24, round(video_width * 0.125))
    margin_v = max(24, round(video_height * 0.06))
    position_override = subtitle_position_override(position, video_width, video_height)
    blocks = parse_srt(subtitle_path.read_text(encoding="utf-8-sig"))
    events: List[str] = []
    for block in blocks:
        events.extend(
            _ass_events_for_block(
                block,
                max_width,
                font_size,
                position_override,
                background=background,
                video_width=video_width,
                video_height=video_height,
                position=position,
                margin_v=margin_v,
            )
        )
    border_style = 1
    outline = 0 if background else 3
    shadow = 0 if background else 1
    back_colour = "&H80000000"

    ass_path.write_text(
        "\n".join(
            [
                "[Script Info]",
                "ScriptType: v4.00+",
                f"PlayResX: {video_width}",
                f"PlayResY: {video_height}",
                "WrapStyle: 0",
                "ScaledBorderAndShadow: yes",
                "",
                "[V4+ Styles]",
                "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,"
                "Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,"
                "Alignment,MarginL,MarginR,MarginV,Encoding",
                "Style: Default,Arial Unicode MS,"
                f"{font_size},&H00FFFFFF,&H000000FF,&H00000000,{back_colour},"
                f"0,0,0,0,100,100,0,0,{border_style},{outline},{shadow},2,"
                f"{margin_x},{margin_x},{margin_v},1",
                "Style: Background,Arial Unicode MS,"
                f"{font_size},&H80000000,&H000000FF,&H80000000,&H80000000,"
                "0,0,0,0,100,100,0,0,1,0,0,2,"
                f"{margin_x},{margin_x},{margin_v},1",
                "",
                "[Events]",
                "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
                *events,
                "",
            ]
        ),
        encoding="utf-8",
    )
    return ass_path


def build_subtitle_filter(subtitle_path: Path) -> str:
    escaped = str(subtitle_path).replace("\\", "\\\\").replace(":", "\\:")
    return f"subtitles={escaped}"


def prepare_filter_subtitle(subtitle_path: Path, work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    safe_path = work_dir / "subtitle.srt"
    shutil.copyfile(subtitle_path, safe_path)
    return safe_path


@dataclass(frozen=True)
class SubtitleOverlay:
    path: Path
    start: float
    end: float
    width: int
    height: int


def _load_overlay_font(font_size: int):
    try:
        from PIL import ImageFont
    except ImportError as exc:
        raise RuntimeError("Pillow is required for subtitle background overlays. Run pip install -r requirements.txt") from exc

    if DEFAULT_SUBTITLE_FONT.exists():
        return ImageFont.truetype(str(DEFAULT_SUBTITLE_FONT), font_size)
    return ImageFont.load_default()


def _measure_text_line(draw, text: str, font) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=2)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def _measure_text_bbox(draw, text: str, font) -> tuple[int, int, int, int]:
    return draw.textbbox((0, 0), text, font=font, stroke_width=2)


def render_subtitle_overlay_images(
    subtitle_path: Path,
    work_dir: Path,
    video_width: int,
    video_height: int,
    font_size: int,
    position: str = "bottom",
    background_opacity: int = 50,
) -> List[SubtitleOverlay]:
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError("Pillow is required for subtitle background overlays. Run pip install -r requirements.txt") from exc

    work_dir.mkdir(parents=True, exist_ok=True)
    font = _load_overlay_font(font_size)
    alpha = round(255 * max(0, min(100, background_opacity)) / 100)
    measure_image = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    measure_draw = ImageDraw.Draw(measure_image)
    max_width = round(video_width * 0.75)
    overlays: List[SubtitleOverlay] = []

    for block in parse_srt(subtitle_path.read_text(encoding="utf-8-sig")):
        chunks = _wrap_subtitle_chunks(block.text, max_width, font_size)
        start = _timestamp_to_seconds(block.start)
        end = _timestamp_to_seconds(block.end)
        duration = max(0.01, end - start)
        chunk_duration = duration / max(1, len(chunks))

        for index, lines in enumerate(chunks):
            chunk_start = start + chunk_duration * index
            chunk_end = end if index == len(chunks) - 1 else start + chunk_duration * (index + 1)
            line_bboxes = [_measure_text_bbox(measure_draw, line, font) for line in lines]
            line_sizes = [(bbox[2] - bbox[0], bbox[3] - bbox[1]) for bbox in line_bboxes]
            text_width = max((size[0] for size in line_sizes), default=font_size * 2)
            line_gap = round(font_size * 0.18)
            text_height = sum((size[1] for size in line_sizes), 0) + line_gap * max(0, len(lines) - 1)
            padding_x = round(font_size * 0.45)
            padding_y = round(font_size * 0.28)
            image_width = text_width + padding_x * 2
            image_height = text_height + padding_y * 2
            image = Image.new("RGBA", (image_width, image_height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            radius = max(6, round(font_size * 0.22))
            draw.rounded_rectangle((0, 0, image_width - 1, image_height - 1), radius=radius, fill=(0, 0, 0, alpha))
            y = padding_y
            for line, bbox, (line_width, line_height) in zip(lines, line_bboxes, line_sizes):
                x = round((image_width - line_width) / 2 - bbox[0])
                text_y = round(y - bbox[1])
                draw.text((x, text_y), line, font=font, fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0, 210))
                y += line_height + line_gap
            path = work_dir / f"subtitle-{len(overlays):04d}.png"
            image.save(path)
            overlays.append(SubtitleOverlay(path=path, start=chunk_start, end=chunk_end, width=image_width, height=image_height))

    return overlays


def _overlay_y_expression(position: str, video_height: int, overlay_height: int) -> str:
    margin_v = max(24, round(video_height * 0.06))
    if position == "lowest":
        lowest_margin = max(8, round(video_height * 0.015))
        return f"H-h-{lowest_margin}"
    ratio = SUBTITLE_POSITION_RATIOS.get(position)
    if ratio is None:
        return f"H-h-{margin_v}"
    y = round(video_height * ratio - overlay_height / 2)
    return str(max(0, y))


def burn_subtitle_with_image_overlays(
    input_video: Path,
    subtitle_path: Path,
    output_video: Path,
    overwrite: bool = False,
    position: str = "bottom",
    font_size: Optional[int] = None,
    background_opacity: int = 50,
) -> None:
    if output_video.exists() and not overwrite:
        return
    ffmpeg = resolve_tool("ffmpeg")
    output_video.parent.mkdir(parents=True, exist_ok=True)
    video_width, video_height = probe_video_size(input_video)
    resolved_font_size = font_size or subtitle_font_size(video_height)
    overlays = render_subtitle_overlay_images(
        subtitle_path,
        output_video.parent / ".subtitle-overlays",
        video_width,
        video_height,
        resolved_font_size,
        position=position,
        background_opacity=background_opacity,
    )
    if not overlays:
        shutil.copyfile(input_video, output_video)
        return

    command = [ffmpeg, "-y" if overwrite else "-n", "-i", str(input_video)]
    for overlay in overlays:
        command.extend(["-i", str(overlay.path)])

    filters = []
    previous = "0:v"
    for index, overlay in enumerate(overlays, start=1):
        label = f"v{index}"
        y_expr = _overlay_y_expression(position, video_height, overlay.height)
        filters.append(
            f"[{previous}][{index}:v]overlay=x=(W-w)/2:y={y_expr}:enable='between(t\\,{overlay.start:.3f}\\,{overlay.end:.3f})'[{label}]"
        )
        previous = label

    command.extend(
        [
            "-filter_complex",
            ";".join(filters),
            "-map",
            f"[{previous}]",
            "-map",
            "0:a?",
            "-c:a",
            "copy",
            str(output_video),
        ]
    )
    logger.info(
        "Burning subtitles with PNG overlays Fontsize=%s opacity=%s position=%s overlays=%s",
        resolved_font_size,
        background_opacity,
        position,
        len(overlays),
    )
    _run(command)


def burn_subtitle(
    input_video: Path,
    subtitle_path: Path,
    output_video: Path,
    overwrite: bool = False,
    position: str = "bottom",
    font_size: Optional[int] = None,
    background: bool = False,
) -> None:
    if output_video.exists() and not overwrite:
        return
    ffmpeg = resolve_tool("ffmpeg")
    output_video.parent.mkdir(parents=True, exist_ok=True)
    video_width, video_height = probe_video_size(input_video)
    resolved_font_size = font_size or subtitle_font_size(video_height)
    logger.info(
        "Burning subtitles with Fontsize=%s background=%s position=%s video=%sx%s",
        resolved_font_size,
        background,
        position,
        video_width,
        video_height,
    )
    filter_subtitle = prepare_wrapped_ass_subtitle(
        subtitle_path,
        output_video.parent / ".filter-subtitle",
        video_width,
        video_height,
        font_size=resolved_font_size,
        position=position,
        background=background,
    )
    _run(
        [
            ffmpeg,
            "-y" if overwrite else "-n",
            "-i",
            str(input_video),
            "-vf",
            build_subtitle_filter(filter_subtitle),
            "-c:a",
            "copy",
            str(output_video),
        ]
    )


def _volume(value: float, minimum: float = 0.0, maximum: float = 4.0) -> float:
    return max(minimum, min(maximum, float(value)))


def mix_dubbed_audio(
    input_video: Path,
    dubbed_audio: Path,
    output_video: Path,
    mode: str = "mix",
    original_volume: float = 0.25,
    dub_volume: float = 1.6,
    background_audio: Optional[Path] = None,
    background_volume: float = 0.8,
    overwrite: bool = False,
) -> None:
    if output_video.exists() and not overwrite:
        return
    if mode not in {"mix", "replace", "background"}:
        raise ValueError("dub mode must be 'mix', 'replace', or 'background'")

    ffmpeg = resolve_tool("ffmpeg")
    output_video.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg,
        "-y" if overwrite else "-n",
        "-i",
        str(input_video),
    ]

    dub_gain = _volume(dub_volume)
    command.extend(["-i", str(dubbed_audio)])
    filter_complex = f"[1:a]volume={dub_gain}[dub];[dub]loudnorm=I=-16:TP=-1.5:LRA=11[a]"

    command.extend([
        "-filter_complex",
        filter_complex,
        "-map",
        "0:v:0",
        "-map",
        "[a]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-shortest",
        str(output_video),
    ])
    _run(command)


def separate_background_audio(input_audio: Path, output_audio: Path, overwrite: bool = False) -> Path:
    if output_audio.exists() and not overwrite:
        return output_audio
    if importlib.util.find_spec("demucs") is None:
        raise RuntimeError("demucs is not installed. Run: python3 -m pip install -r requirements.txt")

    output_audio.parent.mkdir(parents=True, exist_ok=True)
    work_dir = output_audio.parent / ".demucs"
    command = [
        sys.executable,
        "-m",
        "demucs",
        "--two-stems=vocals",
        "-o",
        str(work_dir),
        str(input_audio),
    ]
    tool_dirs = {
        str(Path(resolve_tool("ffmpeg")).parent),
        str(Path(resolve_tool("ffprobe")).parent),
    }
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join([*tool_dirs, env.get("PATH", "")])
    _run(command, env=env)

    separated = work_dir / "htdemucs" / input_audio.stem / "no_vocals.wav"
    if not separated.exists():
        raise RuntimeError(f"Demucs did not create expected background audio: {separated}")
    shutil.copyfile(separated, output_audio)
    return output_audio


def _format_timestamp(seconds: float) -> str:
    milliseconds = round(seconds * 1000)
    hours = milliseconds // 3_600_000
    milliseconds %= 3_600_000
    minutes = milliseconds // 60_000
    milliseconds %= 60_000
    secs = milliseconds // 1000
    millis = milliseconds % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _run(command: Sequence[str], env: Optional[Mapping[str, str]] = None) -> None:
    subprocess.run(command, check=True, env=env)
