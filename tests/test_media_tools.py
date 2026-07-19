import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subtitle_pipeline.media import (
    build_subtitle_filter,
    burn_subtitle_with_image_overlays,
    estimate_subtitle_width,
    extract_audio,
    mix_dubbed_audio,
    render_subtitle_overlay_images,
    separate_background_audio,
    prepare_filter_subtitle,
    prepare_wrapped_ass_subtitle,
    resolve_tool,
    subtitle_font_size,
    wrap_subtitle_text,
    _overlay_y_expression,
)


class MediaToolTests(unittest.TestCase):
    def test_extract_audio_reports_missing_audio_stream_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "silent.mp4"
            output = Path(tmp) / "silent.wav"
            source.write_bytes(b"video-only")

            def fake_run(command, text=True, capture_output=True, check=False):
                return subprocess.CompletedProcess(
                    command,
                    234,
                    stdout="",
                    stderr="[out#0/wav] Output file does not contain any stream",
                )

            with patch("subtitle_pipeline.media.resolve_tool", return_value="ffmpeg"), patch(
                "subtitle_pipeline.media.subprocess.run", side_effect=fake_run
            ):
                with self.assertRaisesRegex(RuntimeError, "没有可识别的音频流"):
                    extract_audio(source, output)

    def test_resolve_tool_finds_workspace_bundled_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tool = root / ".tools" / "ffmpeg-bin" / "ffmpeg"
            tool.parent.mkdir(parents=True)
            tool.write_text("#!/bin/sh\n", encoding="utf-8")
            tool.chmod(0o755)

            resolved = resolve_tool("ffmpeg", workspace_root=root, env={})

            self.assertEqual(resolved, str(tool))

    def test_resolve_tool_uses_explicit_env_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / "custom-ffmpeg"
            tool.write_text("#!/bin/sh\n", encoding="utf-8")
            tool.chmod(0o755)

            resolved = resolve_tool("ffmpeg", env={"FFMPEG_PATH": str(tool)})

            self.assertEqual(resolved, str(tool))

    def test_build_subtitle_filter_sets_default_font_size(self):
        value = build_subtitle_filter(Path("/tmp/subtitle.ass"))

        self.assertIn("subtitles=", value)
        self.assertNotIn("force_style", value)

    def test_subtitle_font_size_is_slightly_larger_but_capped(self):
        self.assertEqual(subtitle_font_size(720), 60)
        self.assertEqual(subtitle_font_size(1080), 60)
        self.assertEqual(subtitle_font_size(2160), 60)

    def test_prepare_wrapped_ass_subtitle_uses_selected_font_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "sample.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n测试字幕\n",
                encoding="utf-8",
            )

            ass = prepare_wrapped_ass_subtitle(
                subtitle,
                Path(tmp) / "filter",
                video_width=1280,
                video_height=720,
                font_size=80,
            )

            self.assertIn("Style: Default,Arial Unicode MS,80,", ass.read_text(encoding="utf-8"))

    def test_prepare_wrapped_ass_subtitle_can_use_translucent_background(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "sample.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n测试字幕\n",
                encoding="utf-8",
            )

            ass = prepare_wrapped_ass_subtitle(
                subtitle,
                Path(tmp) / "filter",
                video_width=1280,
                video_height=720,
                font_size=80,
                background=True,
            )

            content = ass.read_text(encoding="utf-8")
            self.assertIn("Style: Background", content)
            self.assertIn("&H80000000", content)
            self.assertIn("Dialogue: 0,0:00:00.00,0:00:02.00,Background", content)
            self.assertIn("Dialogue: 1,0:00:00.00,0:00:02.00,Default", content)
            self.assertIn(r"{\an5\pos(640,637)", content)

    def test_subtitle_background_uses_same_layout_as_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "sample.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n短字幕\n",
                encoding="utf-8",
            )

            ass = prepare_wrapped_ass_subtitle(
                subtitle,
                Path(tmp) / "filter",
                video_width=1280,
                video_height=720,
                font_size=80,
                background=True,
            )

            lines = ass.read_text(encoding="utf-8").splitlines()
            background = next(line for line in lines if ",Background," in line)
            text = next(line for line in lines if ",Default," in line and line.startswith("Dialogue"))
            self.assertIn(r"{\an5\pos(640,637)", background)
            self.assertIn(r"{\an5\pos(640,637)", text)
            self.assertIn("m -172 -72 l 172 -72 l 172 72 l -172 72", background)

    def test_subtitle_background_width_tracks_text_width(self):
        with tempfile.TemporaryDirectory() as tmp:
            short = Path(tmp) / "short.srt"
            long = Path(tmp) / "long.srt"
            short.write_text("1\n00:00:00,000 --> 00:00:02,000\n短字幕\n", encoding="utf-8")
            long.write_text("1\n00:00:00,000 --> 00:00:02,000\n这是一条明显更长的中文字幕\n", encoding="utf-8")

            short_ass = prepare_wrapped_ass_subtitle(short, Path(tmp) / "short-filter", 1280, 720, 80, background=True)
            long_ass = prepare_wrapped_ass_subtitle(long, Path(tmp) / "long-filter", 1280, 720, 80, background=True)

            short_bg = next(line for line in short_ass.read_text(encoding="utf-8").splitlines() if ",Background," in line)
            long_bg = next(line for line in long_ass.read_text(encoding="utf-8").splitlines() if ",Background," in line)
            self.assertIn("m -172 -72 l 172 -72", short_bg)
            self.assertIn("m -532 ", long_bg)
            self.assertIn(" l 532 ", long_bg)

    def test_render_subtitle_overlay_images_combines_background_and_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "sample.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n短字幕\n",
                encoding="utf-8",
            )

            overlays = render_subtitle_overlay_images(
                subtitle,
                Path(tmp) / "overlays",
                video_width=1280,
                video_height=720,
                font_size=80,
            )

            self.assertEqual(len(overlays), 1)
            overlay = overlays[0]
            self.assertEqual(overlay.start, 0.0)
            self.assertEqual(overlay.end, 2.0)
            self.assertTrue(overlay.path.exists())
            self.assertLess(overlay.width, 500)
            self.assertGreater(overlay.width, 250)
            self.assertGreater(overlay.height, 100)


    def test_render_subtitle_overlay_images_uses_selected_background_opacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "sample.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n短字幕\n",
                encoding="utf-8",
            )

            overlays = render_subtitle_overlay_images(
                subtitle,
                Path(tmp) / "overlays",
                video_width=1280,
                video_height=720,
                font_size=80,
                background_opacity=80,
            )

            from PIL import Image

            image = Image.open(overlays[0].path)
            self.assertEqual(image.getpixel((image.width // 2, 2)), (0, 0, 0, 204))

    def test_render_subtitle_overlay_images_uses_rounded_background_corners(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "sample.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n短字幕\n",
                encoding="utf-8",
            )

            overlays = render_subtitle_overlay_images(
                subtitle,
                Path(tmp) / "overlays",
                video_width=1280,
                video_height=720,
                font_size=80,
                background_opacity=80,
            )

            from PIL import Image

            image = Image.open(overlays[0].path)
            self.assertEqual(image.getpixel((0, 0)), (0, 0, 0, 0))
            self.assertEqual(image.getpixel((image.width - 1, 0)), (0, 0, 0, 0))
            self.assertEqual(image.getpixel((0, image.height - 1)), (0, 0, 0, 0))
            self.assertEqual(image.getpixel((image.width - 1, image.height - 1)), (0, 0, 0, 0))
            self.assertEqual(image.getpixel((image.width // 2, 2)), (0, 0, 0, 204))

    def test_render_subtitle_overlay_images_balances_vertical_text_padding(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "sample.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n我还收集小绿火外星人\n",
                encoding="utf-8",
            )

            overlays = render_subtitle_overlay_images(
                subtitle,
                Path(tmp) / "overlays",
                video_width=1280,
                video_height=720,
                font_size=80,
            )

            from PIL import Image

            image = Image.open(overlays[0].path).convert("RGBA")
            rows_with_text = []
            for y in range(image.height):
                row_has_text = False
                for x in range(image.width):
                    red, green, blue, alpha = image.getpixel((x, y))
                    if alpha > 220 and red > 180 and green > 180 and blue > 180:
                        row_has_text = True
                        break
                if row_has_text:
                    rows_with_text.append(y)

            top_padding = min(rows_with_text)
            bottom_padding = image.height - 1 - max(rows_with_text)
            self.assertLessEqual(abs(top_padding - bottom_padding), 4)

    def test_burn_subtitle_with_image_overlays_uses_overlay_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "clip.mp4"
            subtitle = root / "clip.srt"
            output = root / "out.mp4"
            video.write_bytes(b"video")
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n短字幕\n",
                encoding="utf-8",
            )

            with patch("subtitle_pipeline.media.resolve_tool", return_value="ffmpeg"), patch(
                "subtitle_pipeline.media.probe_video_size", return_value=(1280, 720)
            ), patch("subtitle_pipeline.media._run") as run:
                burn_subtitle_with_image_overlays(video, subtitle, output, font_size=80)

            command = run.call_args.args[0]
            self.assertIn("-filter_complex", command)
            self.assertIn("overlay=x=(W-w)/2", " ".join(command))
            self.assertIn("between(t\\,0.000\\,2.000)", " ".join(command))
            self.assertIn("-map", command)


    def test_overlay_lowest_position_is_below_bottom_position(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "sample.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n短字幕\n",
                encoding="utf-8",
            )

            bottom = render_subtitle_overlay_images(
                subtitle,
                Path(tmp) / "bottom",
                video_width=1280,
                video_height=720,
                font_size=80,
                position="bottom",
            )[0]
            lowest = render_subtitle_overlay_images(
                subtitle,
                Path(tmp) / "lowest",
                video_width=1280,
                video_height=720,
                font_size=80,
                position="lowest",
            )[0]

            self.assertEqual(_overlay_y_expression("lowest", 720, lowest.height), "H-h-11")
            self.assertEqual(_overlay_y_expression("bottom", 720, bottom.height), "H-h-43")

    def test_prepare_filter_subtitle_uses_safe_ascii_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = Path(tmp) / "Meet WW2's Villains.zh-CN.srt"
            original.write_text("1\n00:00:01,000 --> 00:00:02,000\nhello\n", encoding="utf-8")

            safe = prepare_filter_subtitle(original, Path(tmp) / "filter")

            self.assertEqual(safe.name, "subtitle.srt")
            self.assertEqual(safe.read_text(encoding="utf-8"), original.read_text(encoding="utf-8"))

    def test_wrap_subtitle_text_limits_lines_to_three_quarters_width(self):
        lines = wrap_subtitle_text(
            "亚马逊Prime。两天送达？无限量？无最低消费。对应的是会员飞轮增长。",
            max_width=300,
            font_size=50,
        )

        self.assertGreater(len(lines), 1)
        self.assertLessEqual(len(lines), 2)
        for line in lines:
            self.assertLessEqual(estimate_subtitle_width(line, 50), 300)

    def test_prepare_wrapped_ass_subtitle_uses_centered_three_quarter_safe_area(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = Path(tmp) / "long.zh-CN.srt"
            original.write_text(
                "1\n"
                "00:00:01,000 --> 00:00:04,000\n"
                "亚马逊Prime。两天送达？无限量？无最低消费。对应的是会员飞轮增长。\n",
                encoding="utf-8",
            )

            ass_path = prepare_wrapped_ass_subtitle(
                original,
                Path(tmp) / "filter",
                video_width=400,
                video_height=300,
                font_size=50,
            )
            content = ass_path.read_text(encoding="utf-8")

            self.assertEqual(ass_path.name, "subtitle.ass")
            self.assertIn("PlayResX: 400", content)
        self.assertIn("PlayResY: 300", content)
        self.assertIn(",2,50,50,24,1", content)
        self.assertIn("\\N", content)

    def test_prepare_wrapped_ass_subtitle_can_place_subtitles_by_position(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "position.zh-CN.srt"
            subtitle.write_text(
                "1\n"
                "00:00:01,000 --> 00:00:02,000\n"
                "中文字幕\n",
                encoding="utf-8",
            )

            top = prepare_wrapped_ass_subtitle(
                subtitle,
                Path(tmp) / "top",
                video_width=1280,
                video_height=720,
                position="top",
            ).read_text(encoding="utf-8")
            middle = prepare_wrapped_ass_subtitle(
                subtitle,
                Path(tmp) / "middle",
                video_width=1280,
                video_height=720,
                position="middle",
            ).read_text(encoding="utf-8")
            three_quarter = prepare_wrapped_ass_subtitle(
                subtitle,
                Path(tmp) / "three-quarter",
                video_width=1280,
                video_height=720,
                position="three_quarter",
            ).read_text(encoding="utf-8")

        self.assertIn(r"{\an5\pos(640,180)}中文字幕", top)
        self.assertIn(r"{\an5\pos(640,360)}中文字幕", middle)
        self.assertIn(r"{\an5\pos(640,540)}中文字幕", three_quarter)

    def test_prepare_wrapped_ass_subtitle_keeps_bottom_position_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "bottom.zh-CN.srt"
            subtitle.write_text(
                "1\n"
                "00:00:01,000 --> 00:00:02,000\n"
                "中文字幕\n",
                encoding="utf-8",
            )

            ass = prepare_wrapped_ass_subtitle(
                subtitle,
                Path(tmp) / "bottom",
                video_width=1280,
                video_height=720,
            ).read_text(encoding="utf-8")

        self.assertNotIn(r"\pos(", ass)


    def test_mix_dubbed_audio_mix_mode_keeps_only_ai_dub(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            video = Path(tmpdir) / "video.mp4"
            dub = Path(tmpdir) / "dub.wav"
            output = Path(tmpdir) / "out.mp4"
            video.write_bytes(b"video")
            dub.write_bytes(b"dub")

            with patch("subtitle_pipeline.media.resolve_tool", return_value="ffmpeg"), patch(
                "subtitle_pipeline.media._run"
            ) as run:
                mix_dubbed_audio(
                    video,
                    dub,
                    output,
                    mode="mix",
                    original_volume=0.2,
                    dub_volume=1.7,
                    overwrite=True,
                )

            command = run.call_args.args[0]
            filter_complex = command[command.index("-filter_complex") + 1]
            self.assertIn("[1:a]volume=1.7[dub]", filter_complex)
            self.assertNotIn("[0:a]", filter_complex)
            self.assertNotIn("amix", filter_complex)
            self.assertIn("[dub]loudnorm=I=-16:TP=-1.5:LRA=11[a]", filter_complex)

    def test_mix_dubbed_audio_background_mode_keeps_only_ai_dub(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            video = Path(tmpdir) / "video.mp4"
            dub = Path(tmpdir) / "dub.wav"
            background = Path(tmpdir) / "no_vocals.wav"
            output = Path(tmpdir) / "out.mp4"
            for path in (video, dub, background):
                path.write_bytes(path.name.encode("utf-8"))

            with patch("subtitle_pipeline.media.resolve_tool", return_value="ffmpeg"), patch(
                "subtitle_pipeline.media._run"
            ) as run:
                mix_dubbed_audio(
                    video,
                    dub,
                    output,
                    mode="background",
                    background_audio=background,
                    background_volume=0.85,
                    dub_volume=1.6,
                    overwrite=True,
                )

            command = run.call_args.args[0]
            filter_complex = command[command.index("-filter_complex") + 1]
            self.assertEqual(command.count("-i"), 2)
            self.assertNotIn(str(background), command)
            self.assertNotIn("background", filter_complex)
            self.assertIn("[1:a]volume=1.6[dub]", filter_complex)
            self.assertNotIn("amix", filter_complex)
            self.assertIn("[dub]loudnorm=I=-16:TP=-1.5:LRA=11[a]", filter_complex)

    def test_separate_background_audio_adds_ffmpeg_to_demucs_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            ffmpeg_dir = root / ".tools" / "ffmpeg-bin"
            ffprobe_dir = root / ".tools" / "ffprobe-bin"
            ffmpeg_dir.mkdir(parents=True)
            ffprobe_dir.mkdir(parents=True)
            ffmpeg = ffmpeg_dir / "ffmpeg"
            ffprobe = ffprobe_dir / "ffprobe"
            ffmpeg.write_text("#!/bin/sh\n", encoding="utf-8")
            ffprobe.write_text("#!/bin/sh\n", encoding="utf-8")
            ffmpeg.chmod(0o755)
            ffprobe.chmod(0o755)
            source = root / "audio.wav"
            source.write_bytes(b"audio")
            output = root / "background" / "audio.no-vocals.wav"
            separated = output.parent / ".demucs" / "htdemucs" / source.stem / "no_vocals.wav"

            def fake_run(command, check=True, env=None):
                path_entries = env["PATH"].split(":")
                self.assertIn(str(ffmpeg_dir), path_entries)
                self.assertIn(str(ffprobe_dir), path_entries)
                separated.parent.mkdir(parents=True)
                separated.write_bytes(b"background")

            with patch("subtitle_pipeline.media.importlib.util.find_spec", return_value=object()), patch(
                "subtitle_pipeline.media.resolve_tool", side_effect=[str(ffmpeg), str(ffprobe)]
            ), patch("subtitle_pipeline.media.subprocess.run", side_effect=fake_run):
                separate_background_audio(source, output, overwrite=True)

            self.assertEqual(output.read_bytes(), b"background")


if __name__ == "__main__":
    unittest.main()
