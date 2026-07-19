from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class OutputPaths:
    audio: Path
    source_srt: Path
    translated_srt: Path
    muxed_video: Path
    burned_video: Path
    dubbed_audio: Path
    dubbed_video: Path
    dubbed_burned_video: Path

    @classmethod
    def for_input(
        cls,
        input_path: Path,
        output_dir: Path,
        target_language: str,
        subtitle_font_size: Optional[int] = None,
        subtitle_background: bool = False,
        subtitle_background_opacity: int = 50,
    ) -> "OutputPaths":
        stem = input_path.stem
        burned_suffix = f"{target_language}.burned"
        dubbed_burned_suffix = f"{target_language}.dubbed.burned"
        if subtitle_font_size:
            burned_suffix = f"{target_language}.font{subtitle_font_size}.burned"
            dubbed_burned_suffix = f"{target_language}.font{subtitle_font_size}.dubbed.burned"
        if subtitle_background:
            bg_suffix = f".bg{subtitle_background_opacity}"
            burned_suffix = burned_suffix.replace(".burned", f"{bg_suffix}.burned")
            dubbed_burned_suffix = dubbed_burned_suffix.replace(".dubbed.burned", f"{bg_suffix}.dubbed.burned")
        return cls(
            audio=output_dir / "audio" / f"{stem}.wav",
            source_srt=output_dir / "source_srt" / f"{stem}.source.srt",
            translated_srt=output_dir / "zh_srt" / f"{stem}.{target_language}.srt",
            muxed_video=output_dir / "videos" / f"{stem}.{target_language}.mkv",
            burned_video=output_dir / "videos" / f"{stem}.{burned_suffix}.mp4",
            dubbed_audio=output_dir / "dubbed_audio" / f"{stem}.{target_language}.dub.wav",
            dubbed_video=output_dir / "videos" / f"{stem}.{target_language}.dubbed.mp4",
            dubbed_burned_video=output_dir / "videos" / f"{stem}.{dubbed_burned_suffix}.mp4",
        )

    def ensure_dirs(self) -> None:
        for path in [
            self.audio,
            self.source_srt,
            self.translated_srt,
            self.muxed_video,
            self.burned_video,
            self.dubbed_audio,
            self.dubbed_video,
            self.dubbed_burned_video,
        ]:
            path.parent.mkdir(parents=True, exist_ok=True)
