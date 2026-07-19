import unittest
from pathlib import Path

from subtitle_pipeline.paths import OutputPaths


class PathTests(unittest.TestCase):
    def test_output_paths_use_video_stem_and_language(self):
        paths = OutputPaths.for_input(Path("/tmp/My Video.mp4"), Path("/work/out"), "zh-CN")

        self.assertEqual(paths.audio, Path("/work/out/audio/My Video.wav"))
        self.assertEqual(paths.source_srt, Path("/work/out/source_srt/My Video.source.srt"))
        self.assertEqual(paths.translated_srt, Path("/work/out/zh_srt/My Video.zh-CN.srt"))
        self.assertEqual(paths.muxed_video, Path("/work/out/videos/My Video.zh-CN.mkv"))
        self.assertEqual(paths.burned_video, Path("/work/out/videos/My Video.zh-CN.burned.mp4"))
        self.assertEqual(paths.dubbed_audio, Path("/work/out/dubbed_audio/My Video.zh-CN.dub.wav"))
        self.assertEqual(paths.dubbed_video, Path("/work/out/videos/My Video.zh-CN.dubbed.mp4"))
        self.assertEqual(
            paths.dubbed_burned_video,
            Path("/work/out/videos/My Video.zh-CN.dubbed.burned.mp4"),
        )


    def test_output_paths_include_font_size_for_burned_videos(self):
        paths = OutputPaths.for_input(
            Path("/tmp/My Video.mp4"),
            Path("/work/out"),
            "zh-CN",
            subtitle_font_size=80,
        )

        self.assertEqual(paths.burned_video, Path("/work/out/videos/My Video.zh-CN.font80.burned.mp4"))
        self.assertEqual(
            paths.dubbed_burned_video,
            Path("/work/out/videos/My Video.zh-CN.font80.dubbed.burned.mp4"),
        )

    def test_output_paths_include_background_marker_for_burned_videos(self):
        paths = OutputPaths.for_input(
            Path("/tmp/My Video.mp4"),
            Path("/work/out"),
            "zh-CN",
            subtitle_font_size=80,
            subtitle_background=True,
        )

        self.assertEqual(paths.burned_video, Path("/work/out/videos/My Video.zh-CN.font80.bg50.burned.mp4"))
        self.assertEqual(
            paths.dubbed_burned_video,
            Path("/work/out/videos/My Video.zh-CN.font80.bg50.dubbed.burned.mp4"),
        )


    def test_output_paths_include_background_opacity_for_burned_videos(self):
        paths = OutputPaths.for_input(
            Path("/tmp/My Video.mp4"),
            Path("/work/out"),
            "zh-CN",
            subtitle_font_size=80,
            subtitle_background=True,
            subtitle_background_opacity=80,
        )

        self.assertEqual(paths.burned_video, Path("/work/out/videos/My Video.zh-CN.font80.bg80.burned.mp4"))


if __name__ == "__main__":
    unittest.main()
