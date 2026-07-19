import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subtitle_pipeline.pipeline import PipelineOptions, process_file_with_translator


class FakeTranslator:
    def translate_batch(self, texts, target_language):
        return [f"中文:{text}" for text in texts]


class PipelineCustomTranslatorTests(unittest.TestCase):
    def test_process_file_accepts_configured_translator(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "clip.mp4"
            subtitle = root / "clip.en.srt"
            video.touch()
            subtitle.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\nhello\n",
                encoding="utf-8",
            )

            paths = process_file_with_translator(
                video,
                PipelineOptions(
                    output_dir=root / "out",
                    external_subtitle=subtitle,
                    translator="noop",
                ),
                FakeTranslator(),
            )

            self.assertIn("中文:hello", paths.translated_srt.read_text(encoding="utf-8"))

    def test_process_file_can_generate_dubbed_burned_video_when_requested(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "clip.mp4"
            subtitle = root / "clip.en.srt"
            video.touch()
            subtitle.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\nhello\n",
                encoding="utf-8",
            )

            progress_events = []
            with (
                patch("subtitle_pipeline.pipeline.create_dubbed_audio") as create_dubbed_audio,
                patch("subtitle_pipeline.pipeline.burn_subtitle") as burn_subtitle,
                patch("subtitle_pipeline.pipeline.mix_dubbed_audio") as mix_dubbed_audio,
            ):
                def write_burned(_video, _srt, output, **_kwargs):
                    output.write_text("burned", encoding="utf-8")

                def write_dubbed(_video, _audio, output, **_kwargs):
                    output.write_text("dubbed", encoding="utf-8")

                burn_subtitle.side_effect = write_burned
                mix_dubbed_audio.side_effect = write_dubbed
                paths = process_file_with_translator(
                    video,
                    PipelineOptions(
                        output_dir=root / "out",
                        external_subtitle=subtitle,
                    translator="noop",
                    burn=True,
                    subtitle_position="three_quarter",
                    dub=True,
                        dub_provider="edge",
                        dub_voice="zh-CN-YunxiNeural",
                    ),
                    FakeTranslator(),
                    progress_callback=lambda progress, stage, message: progress_events.append(stage),
                )

            create_dubbed_audio.assert_called_once_with(
                paths.translated_srt,
                paths.dubbed_audio,
                provider_name="edge",
                voice="zh-CN-YunxiNeural",
                overwrite=False,
            )
            burn_subtitle.assert_called_once_with(
                video,
                paths.translated_srt,
                paths.burned_video,
                overwrite=False,
                position="three_quarter",
                font_size=60,
                background=False,
            )
            mix_dubbed_audio.assert_called_once_with(
                paths.burned_video,
                paths.dubbed_audio,
                paths.dubbed_burned_video,
                mode="replace",
            original_volume=0.25,
            dub_volume=1.6,
            background_audio=None,
                background_volume=0.2,
                overwrite=False,
            )
            self.assertFalse(paths.burned_video.exists())
            self.assertTrue(paths.dubbed_burned_video.exists())
        self.assertIn("dub", progress_events)
        self.assertIn("dub_video", progress_events)


    def test_process_file_uses_image_overlay_burn_when_background_is_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "clip.mp4"
            subtitle = root / "clip.en.srt"
            video.touch()
            subtitle.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\nhello\n",
                encoding="utf-8",
            )

            with patch("subtitle_pipeline.pipeline.burn_subtitle") as burn_subtitle, patch(
                "subtitle_pipeline.pipeline.burn_subtitle_with_image_overlays"
            ) as burn_subtitle_with_image_overlays:
                paths = process_file_with_translator(
                    video,
                    PipelineOptions(
                        output_dir=root / "out",
                        external_subtitle=subtitle,
                        translator="noop",
                        burn=True,
                        subtitle_font_size=80,
                        subtitle_background=True,
                    ),
                    FakeTranslator(),
                )

                burn_subtitle.assert_not_called()
                burn_subtitle_with_image_overlays.assert_called_once_with(
                    video,
                    paths.translated_srt,
                    paths.burned_video,
                    overwrite=False,
                    position="bottom",
                    font_size=80,
                    background_opacity=50,
                )

    def test_background_dub_mode_replaces_all_audio_without_background(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "clip.mp4"
            subtitle = root / "clip.en.srt"
            video.touch()
            subtitle.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\nhello\n",
                encoding="utf-8",
            )
            with patch("subtitle_pipeline.pipeline.create_dubbed_audio") as create_dubbed_audio, patch(
                "subtitle_pipeline.pipeline.mix_dubbed_audio"
            ) as mix_dubbed_audio:
                paths = process_file_with_translator(
                    video,
                    PipelineOptions(
                        output_dir=root / "out",
                        external_subtitle=subtitle,
                        translator="noop",
                        dub=True,
                        dub_mode="background",
                        dub_volume=1.8,
                        background_volume=0.75,
                    ),
                    FakeTranslator(),
                )

            create_dubbed_audio.assert_called_once()
            mix_dubbed_audio.assert_called_once_with(
                video,
                paths.dubbed_audio,
                paths.dubbed_video,
                mode="replace",
                original_volume=0.25,
                dub_volume=1.8,
                background_audio=None,
                background_volume=0.75,
                overwrite=False,
            )


if __name__ == "__main__":
    unittest.main()
