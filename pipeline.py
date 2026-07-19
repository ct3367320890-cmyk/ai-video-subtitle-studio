#!/usr/bin/env python3
import argparse
from pathlib import Path

from subtitle_pipeline.media import iter_media_files
from subtitle_pipeline.pipeline import PipelineOptions, process_file


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate and translate video subtitles to Chinese.")
    parser.add_argument("input", type=Path, help="Media file or directory")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--target", default="zh-CN", help="Target subtitle language")
    parser.add_argument("--translator", choices=["deepseek", "openai", "noop"], default="deepseek")
    parser.add_argument("--model-size", default="medium", help="faster-whisper model size")
    parser.add_argument("--source-language", default="", help="Optional source speech language, e.g. en")
    parser.add_argument("--subtitle", type=Path, help="Existing source subtitle file to translate")
    parser.add_argument("--batch", action="store_true", help="Treat input as a directory")
    parser.add_argument("--mux", action="store_true", help="Mux translated subtitle into an MKV")
    parser.add_argument("--burn", action="store_true", help="Burn translated subtitle into an MP4")
    parser.add_argument("--dub", action="store_true", help="Generate AI Chinese dubbing and add it to the video")
    parser.add_argument("--dub-provider", choices=["edge"], default="edge")
    parser.add_argument("--dub-voice", default="zh-CN-XiaoxiaoNeural")
    parser.add_argument("--dub-mode", choices=["mix", "replace", "background"], default="mix")
    parser.add_argument("--original-volume", type=float, default=0.25)
    parser.add_argument("--dub-volume", type=float, default=1.6)
    parser.add_argument("--background-volume", type=float, default=0.2)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    if args.subtitle and args.batch:
        parser.error("--subtitle can only be used with a single input file")

    input_paths = list(iter_media_files(args.input)) if args.batch or args.input.is_dir() else [args.input]
    if not input_paths:
        parser.error(f"No media files found: {args.input}")

    for input_path in input_paths:
        print(f"Processing: {input_path}")
        paths = process_file(
            input_path,
            PipelineOptions(
                output_dir=args.output_dir,
                target_language=args.target,
                translator=args.translator,
                model_size=args.model_size,
                source_language=args.source_language,
                external_subtitle=args.subtitle,
                mux=args.mux,
                burn=args.burn,
                dub=args.dub,
                dub_provider=args.dub_provider,
                dub_voice=args.dub_voice,
                dub_mode=args.dub_mode,
                original_volume=args.original_volume,
                dub_volume=args.dub_volume,
                background_volume=args.background_volume,
                overwrite=args.overwrite,
            ),
        )
        print(f"  source: {paths.source_srt}")
        print(f"  translated: {paths.translated_srt}")
        if args.mux:
            print(f"  muxed: {paths.muxed_video}")
        if args.burn:
            print(f"  burned: {paths.burned_video}")
        if args.dub:
            print(f"  dubbed audio: {paths.dubbed_audio}")
            print(f"  dubbed video: {paths.dubbed_burned_video if args.burn else paths.dubbed_video}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
