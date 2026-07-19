import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .dubbing import DEFAULT_EDGE_TTS_VOICE, create_dubbed_audio
from .media import (
    burn_subtitle_with_image_overlays,
    burn_subtitle,
    detect_silences,
    extract_audio,
    mix_dubbed_audio,
    mux_subtitle,
    transcribe_audio,
)
from .paths import OutputPaths
from .srt import dumps_srt, parse_srt, remove_sentence_periods_from_blocks
from .timing import adjust_blocks_for_silence
from .title_corrections import apply_title_based_corrections
from .translate import Translator, build_translator, translate_srt_blocks


ProgressCallback = Callable[[int, str, str], None]


@dataclass(frozen=True)
class PipelineOptions:
    output_dir: Path
    target_language: str = "zh-CN"
    translator: str = "openai"
    model_size: str = "medium"
    source_language: str = ""
    external_subtitle: Optional[Path] = None
    mux: bool = False
    burn: bool = False
    subtitle_position: str = "bottom"
    subtitle_font_size: int = 60
    subtitle_background: bool = False
    subtitle_background_opacity: int = 50
    dub: bool = False
    dub_provider: str = "edge"
    dub_voice: str = DEFAULT_EDGE_TTS_VOICE
    dub_mode: str = "mix"
    original_volume: float = 0.25
    dub_volume: float = 1.6
    background_volume: float = 0.2
    overwrite: bool = False


def process_file(input_path: Path, options: PipelineOptions) -> OutputPaths:
    return process_file_with_translator(input_path, options, build_translator(options.translator))


def process_file_with_translator(
    input_path: Path,
    options: PipelineOptions,
    translator: Translator,
    progress_callback: Optional[ProgressCallback] = None,
) -> OutputPaths:
    def report(progress: int, stage: str, message: str) -> None:
        if progress_callback:
            progress_callback(progress, stage, message)

    paths = OutputPaths.for_input(
        input_path,
        options.output_dir,
        options.target_language,
        subtitle_font_size=options.subtitle_font_size,
        subtitle_background=options.subtitle_background,
        subtitle_background_opacity=options.subtitle_background_opacity,
    )
    paths.ensure_dirs()
    report(2, "queued", "任务已创建")

    if options.external_subtitle:
        report(18, "source", "正在复用或复制原文字幕")
        if paths.source_srt.exists() and not options.overwrite:
            pass
        else:
            shutil.copyfile(options.external_subtitle, paths.source_srt)
        report(35, "source", "原文字幕已就绪")
    else:
        report(5, "audio", "正在提取音频")
        extract_audio(input_path, paths.audio, overwrite=options.overwrite)
        report(15, "transcribe", "音频已提取，正在识别字幕")
        transcribe_audio(
            paths.audio,
            paths.source_srt,
            model_size=options.model_size,
            language=options.source_language,
            progress_callback=lambda ratio: report(
                15 + int(ratio * 45),
                "transcribe",
                f"正在识别字幕 {int(ratio * 100)}%",
            ),
        )
        report(60, "transcribe", "原文字幕已生成")
        report(61, "timing", "正在根据静音段校正字幕时间轴")
        silences = detect_silences(paths.audio)
        if silences:
            source_blocks = parse_srt(paths.source_srt.read_text(encoding="utf-8-sig"))
            adjusted_blocks = adjust_blocks_for_silence(source_blocks, silences)
            paths.source_srt.write_text(dumps_srt(adjusted_blocks), encoding="utf-8")
        report(62, "timing", "字幕时间轴已校正")

    if not paths.translated_srt.exists() or options.overwrite:
        report(63, "translate", "正在读取原文字幕")
        blocks = parse_srt(paths.source_srt.read_text(encoding="utf-8-sig"))
        blocks = apply_title_based_corrections(blocks, input_path)
        report(65, "translate", f"正在翻译 {len(blocks)} 段字幕")
        translated = translate_srt_blocks(blocks, translator, options.target_language)
        translated = remove_sentence_periods_from_blocks(translated)
        paths.translated_srt.write_text(dumps_srt(translated), encoding="utf-8")
        report(85, "translate", "中文字幕已生成")

    if options.mux:
        report(88, "mux", "正在封装软字幕视频")
        mux_subtitle(input_path, paths.translated_srt, paths.muxed_video, overwrite=options.overwrite)
        report(94, "mux", "软字幕视频已生成")
    if options.dub:
        report(86, "dub", "正在生成 AI 中文配音")
        create_dubbed_audio(
            paths.translated_srt,
            paths.dubbed_audio,
            provider_name=options.dub_provider,
            voice=options.dub_voice,
            overwrite=options.overwrite,
        )
        report(92, "dub", "AI 中文配音音轨已生成")
    if options.burn:
        report(88, "burn", "正在烧录硬字幕视频")
        if options.subtitle_background:
            burn_subtitle_with_image_overlays(
                input_path,
                paths.translated_srt,
                paths.burned_video,
                overwrite=options.overwrite,
                position=options.subtitle_position,
                font_size=options.subtitle_font_size,
                background_opacity=options.subtitle_background_opacity,
            )
        else:
            burn_subtitle(
                input_path,
                paths.translated_srt,
                paths.burned_video,
                overwrite=options.overwrite,
                position=options.subtitle_position,
                font_size=options.subtitle_font_size,
                background=False,
            )
        report(96, "burn", "硬字幕视频已生成")
    if options.dub:
        source_video = paths.burned_video if options.burn else input_path
        target_video = paths.dubbed_burned_video if options.burn else paths.dubbed_video
        report(96, "dub_video", "正在合成 AI 配音视频")
        mix_dubbed_audio(
            source_video,
            paths.dubbed_audio,
            target_video,
            mode="replace",
            original_volume=options.original_volume,
            dub_volume=options.dub_volume,
            background_audio=None,
            background_volume=options.background_volume,
            overwrite=options.overwrite,
        )
        report(98, "dub_video", "AI 配音视频已生成")
        if options.burn and target_video.exists() and paths.burned_video != target_video:
            paths.burned_video.unlink(missing_ok=True)
    report(100, "completed", "完成，可以下载结果")
    return paths
