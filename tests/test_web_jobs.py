import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from web_app.server import (
    JobStore,
    create_batch_id,
    create_job,
    export_chinese_video,
    format_job_error,
    media_fingerprint,
    write_chinese_subtitle_text,
)


class WebJobTests(unittest.TestCase):
    def test_format_job_error_labels_translation_network_failures(self):
        job = Mock(stage="translate")

        message = format_job_error(job, RuntimeError("<urlopen error [Errno 60] Operation timed out>"))

        self.assertIn("DeepSeek 翻译网络失败", message)
        self.assertIn("Operation timed out", message)

    def test_format_job_error_labels_tts_network_failures(self):
        job = Mock(stage="dub")

        message = format_job_error(
            job,
            RuntimeError("Cannot connect to host speech.platform.bing.com:443"),
        )

        self.assertIn("Edge TTS 配音网络失败", message)
        self.assertIn("speech.platform.bing.com", message)

    def test_create_job_records_deepseek_configuration_without_api_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media_path=media,
                subtitle_path=None,
                form={
                    "api_key": "secret",
                    "base_url": "https://api.deepseek.com",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                },
            )

            self.assertEqual(job.model, "deepseek-v4-flash")
            self.assertEqual(job.base_url, "https://api.deepseek.com")
            self.assertNotIn("secret", job.to_public_dict().values())
            self.assertEqual(job.to_public_dict()["progress"], 0)
            self.assertEqual(job.to_public_dict()["stage"], "queued")
            self.assertFalse(job.to_public_dict()["dub"])

    def test_create_job_records_optional_dubbing_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media_path=media,
                subtitle_path=None,
                form={
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "dub": "on",
                    "dub_provider": "edge",
                    "dub_voice": "zh-CN-YunxiNeural",
                    "dub_mode": "background",
                    "original_volume": "0.15",
                    "dub_volume": "1.8",
                    "background_volume": "0.75",
                },
            )

            public = job.to_public_dict()

            self.assertTrue(public["dub"])
            self.assertEqual(public["dub_provider"], "edge")
            self.assertEqual(public["dub_voice"], "zh-CN-YunxiNeural")
            self.assertEqual(public["dub_mode"], "replace")
            self.assertEqual(public["original_volume"], 0.15)
        self.assertEqual(public["dub_volume"], 1.8)
        self.assertEqual(public["background_volume"], 0.75)

    def test_create_job_accepts_selected_mandarin_dubbing_voices(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")

            for voice in ("zh-CN-YunxiaNeural", "zh-CN-YunyangNeural"):
                job = create_job(
                    store,
                    media_path=media,
                    subtitle_path=None,
                    form={
                        "api_key": "secret",
                        "model": "deepseek-v4-flash",
                        "dub": "on",
                        "dub_voice": voice,
                    },
                )

                self.assertEqual(job.dub_voice, voice)

    def test_create_job_falls_back_to_default_for_unknown_dubbing_voice(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")

            job = create_job(
                store,
                media_path=media,
                subtitle_path=None,
                form={
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "dub": "on",
                    "dub_voice": "not-a-real-voice",
                },
            )

            self.assertEqual(job.dub_voice, "zh-CN-YunyangNeural")

    def test_export_chinese_video_copies_to_named_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "outputs" / "job" / "videos" / "clip.zh-CN.mkv"
            source.parent.mkdir(parents=True)
            source.write_text("video", encoding="utf-8")

            exported = export_chinese_video(source, root / "中文字幕视频")

            self.assertEqual(exported, root / "中文字幕视频" / "clip.zh-CN.mkv")
            self.assertEqual(exported.read_text(encoding="utf-8"), "video")

    def test_run_job_exports_same_batch_videos_to_one_batch_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            from web_app.server import run_job

            root = Path(tmp)
            store = JobStore(root)
            batch_id = "20260718-180000-test00"
            batch_dir = store.batch_dir(batch_id)
            media_paths = []
            for name in ["first.mp4", "second.mp4"]:
                media = batch_dir / "uploads" / name
                media.parent.mkdir(parents=True, exist_ok=True)
                media.write_bytes(name.encode("utf-8"))
                media_paths.append(media)

            jobs = [
                create_job(
                    store,
                    media_path=media,
                    subtitle_path=None,
                    form={
                        "api_key": "secret",
                        "model": "deepseek-v4-flash",
                        "target_language": "zh-CN",
                        "whisper_model": "medium",
                        "burn": "on",
                    },
                    batch_id=batch_id,
                    batch_dir=batch_dir,
                    position=index,
                    total=len(media_paths),
                )
                for index, media in enumerate(media_paths, start=1)
            ]

            expected_export_dir = root / "中文字幕视频" / f"批次 {batch_id}"

            def fake_process(input_path, options, translator, progress_callback):
                burned = options.output_dir / "videos" / f"{input_path.stem}.zh-CN.burned.mp4"
                translated = options.output_dir / "zh_srt" / f"{input_path.stem}.zh-CN.srt"
                source = options.output_dir / "source_srt" / f"{input_path.stem}.source.srt"
                burned.parent.mkdir(parents=True, exist_ok=True)
                translated.parent.mkdir(parents=True, exist_ok=True)
                source.parent.mkdir(parents=True, exist_ok=True)
                burned.write_text("video", encoding="utf-8")
                translated.write_text("1\n00:00:00,000 --> 00:00:01,000\n你好\n", encoding="utf-8")
                source.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
                result = Mock()
                result.source_srt = source
                result.translated_srt = translated
                result.burned_video = burned
                return result

            with patch("web_app.server.CHINESE_VIDEO_DIR", root / "中文字幕视频"), patch(
                "web_app.server.ChatCompletionsTranslator"
            ), patch("web_app.server.process_file_with_translator", side_effect=fake_process), patch(
                "web_app.server.export_chinese_video",
                side_effect=lambda video, export_dir: export_dir / video.name,
            ) as export_video:
                for job in jobs:
                    run_job(job)

            export_dirs = [call.args[1] for call in export_video.call_args_list]
            self.assertEqual(export_dirs, [expected_export_dir, expected_export_dir])

    def test_write_chinese_subtitle_text_from_translated_srt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            translated_srt = root / "clip.zh-CN.srt"
            translated_srt.write_text(
                "1\n"
                "00:00:00,000 --> 00:00:01,200\n"
                "第一句中文字幕\n"
                "\n"
                "2\n"
                "00:00:02,000 --> 00:00:03,500\n"
                "第二句中文字幕\n"
                "还有一行\n",
                encoding="utf-8",
            )

            text_path = write_chinese_subtitle_text(translated_srt)

            self.assertEqual(text_path, root / "clip.zh-CN.txt")
            self.assertEqual(
                text_path.read_text(encoding="utf-8"),
                "第一句中文字幕\n第二句中文字幕\n还有一行\n",
            )

    def test_public_job_outputs_include_existing_chinese_txt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = JobStore(root)
            media = root / "clip.mp4"
            media.write_bytes(b"video")
            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                },
            )
            translated_srt = job.output_dir / "zh_srt" / "clip.zh-CN.srt"
            translated_srt.parent.mkdir(parents=True, exist_ok=True)
            translated_srt.write_text(
                "1\n00:00:00,000 --> 00:00:01,000\n中文字幕\n",
                encoding="utf-8",
            )

            outputs = job.to_public_dict()["outputs"]

            self.assertEqual(outputs["translated"], str(translated_srt))
            self.assertEqual(outputs["translated_txt"], str(translated_srt.with_suffix(".txt")))
            self.assertEqual(translated_srt.with_suffix(".txt").read_text(encoding="utf-8"), "中文字幕\n")


    def test_create_job_without_dubbing_uses_original_non_dub_flow(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = JobStore(Path(tmpdir))
            media = Path(tmpdir) / "video.mp4"
            media.write_bytes(b"")

            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "base_url": "https://api.deepseek.com",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "burn": "on",
                    "subtitle_position": "top",
                },
            )

            self.assertFalse(job.dub)
            self.assertTrue(job.burn)
            self.assertEqual(job.subtitle_position, "top")


    def test_create_job_accepts_lowest_subtitle_position(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")

            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "subtitle_position": "lowest",
                },
            )

            self.assertEqual(job.subtitle_position, "lowest")

    def test_create_job_records_selected_subtitle_font_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")

            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "subtitle_font_size": "70",
                },
            )

            self.assertEqual(job.subtitle_font_size, 70)
            self.assertEqual(job.to_public_dict()["subtitle_font_size"], 70)

    def test_create_job_records_subtitle_background_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")

            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "subtitle_background": "on",
                },
            )

            self.assertTrue(job.subtitle_background)
            self.assertTrue(job.to_public_dict()["subtitle_background"])

    def test_create_job_falls_back_to_default_for_unknown_subtitle_font_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")

            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "subtitle_font_size": "999",
                },
            )

            self.assertEqual(job.subtitle_font_size, 60)

    def test_same_media_and_settings_reuse_same_cache_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"same video")
            form = {
                "api_key": "secret",
                "base_url": "https://api.deepseek.com",
                "model": "deepseek-v4-flash",
                "target_language": "zh-CN",
                "whisper_model": "medium",
                "dub": "on",
                "dub_voice": "zh-CN-XiaoxiaoNeural",
                "dub_mode": "background",
                "dub_volume": "1.6",
                "background_volume": "0.8",
            }

            first = create_job(store, media, None, form)
            second = create_job(store, media, None, form)

            self.assertEqual(first.output_dir, second.output_dir)
            self.assertIn("cache", first.output_dir.parts)

    def test_same_filename_with_different_content_uses_different_cache_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            left_dir = Path(tmp) / "left"
            right_dir = Path(tmp) / "right"
            left_dir.mkdir()
            right_dir.mkdir()
            first_media = left_dir / "sample.mp4"
            second_media = right_dir / "sample.mp4"
            first_media.write_bytes(b"first video")
            second_media.write_bytes(b"second video")
            form = {
                "api_key": "secret",
                "model": "deepseek-v4-flash",
                "target_language": "zh-CN",
                "whisper_model": "medium",
            }

            first = create_job(store, first_media, None, form)
            second = create_job(store, second_media, None, form)

            self.assertNotEqual(media_fingerprint(first_media), media_fingerprint(second_media))
            self.assertNotEqual(first.output_dir, second.output_dir)

    def test_same_media_with_different_subtitle_font_size_uses_different_cache_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"same video")
            base_form = {
                "api_key": "secret",
                "model": "deepseek-v4-flash",
                "target_language": "zh-CN",
                "whisper_model": "medium",
                "burn": "on",
            }

            small = create_job(store, media, None, {**base_form, "subtitle_font_size": "60"})
            large = create_job(store, media, None, {**base_form, "subtitle_font_size": "80"})

            self.assertNotEqual(small.output_dir, large.output_dir)


    def test_create_job_records_selected_subtitle_background_opacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")

            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "subtitle_background": "on",
                    "subtitle_background_opacity": "70",
                },
            )

            self.assertEqual(job.subtitle_background_opacity, 70)
            self.assertEqual(job.to_public_dict()["subtitle_background_opacity"], 70)

    def test_create_job_falls_back_to_default_for_unknown_subtitle_background_opacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")

            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "subtitle_background_opacity": "99",
                },
            )

            self.assertEqual(job.subtitle_background_opacity, 50)

    def test_same_media_with_different_subtitle_background_uses_different_cache_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"same video")
            base_form = {
                "api_key": "secret",
                "model": "deepseek-v4-flash",
                "target_language": "zh-CN",
                "whisper_model": "medium",
                "burn": "on",
            }

            plain = create_job(store, media, None, base_form)
            backed = create_job(store, media, None, {**base_form, "subtitle_background": "on"})

            self.assertNotEqual(plain.output_dir, backed.output_dir)

    def test_create_job_can_use_batch_cache_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            batch_id = create_batch_id()
            batch_dir = store.batch_dir(batch_id)

            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                },
                batch_id=batch_id,
                batch_dir=batch_dir,
                position=2,
                total=3,
            )

            public = job.to_public_dict()
            self.assertEqual(job.batch_id, batch_id)
            self.assertEqual(job.position, 2)
            self.assertEqual(job.total, 3)
            self.assertEqual(public["batch_id"], batch_id)
            self.assertEqual(public["position"], 2)
            self.assertEqual(public["total"], 3)
            self.assertIn("batches", job.output_dir.parts)
            self.assertIn(batch_id, job.output_dir.parts)
            self.assertIn("cache", job.output_dir.parts)

    def test_job_store_runs_enqueued_jobs_one_at_a_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            jobs = []
            for index in range(3):
                media = Path(tmp) / f"sample-{index}.mp4"
                media.write_bytes(f"sample {index}".encode("utf-8"))
                jobs.append(
                    create_job(
                        store,
                        media,
                        None,
                        {
                            "api_key": "secret",
                            "model": "deepseek-v4-flash",
                            "target_language": "zh-CN",
                            "whisper_model": "medium",
                        },
                    )
                )
            running = 0
            max_running = 0
            completed = threading.Event()
            seen = []

            def runner(job):
                nonlocal running, max_running
                running += 1
                max_running = max(max_running, running)
                seen.append(job.id)
                time.sleep(0.01)
                running -= 1
                if len(seen) == len(jobs):
                    completed.set()

            for job in jobs:
                store.enqueue(job, runner)

            self.assertTrue(completed.wait(2))
            self.assertEqual(seen, [job.id for job in jobs])
            self.assertEqual(max_running, 1)

    def test_run_job_uses_cache_without_overwriting_existing_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                },
            )

            from web_app.server import run_job

            with patch("web_app.server.ChatCompletionsTranslator") as translator, patch.dict(
                run_job.__globals__,
                {
                    "process_file_with_translator": Mock(),
                },
            ):
                process = run_job.__globals__["process_file_with_translator"]

                process.return_value.source_srt = job.output_dir / "source.srt"
                process.return_value.translated_srt = job.output_dir / "translated.srt"
                process.return_value.translated_srt.parent.mkdir(parents=True, exist_ok=True)
                process.return_value.translated_srt.write_text(
                    "1\n00:00:00,000 --> 00:00:01,000\n中文字幕\n",
                    encoding="utf-8",
                )
                process.return_value.burned_video = job.output_dir / "videos" / "sample.zh-CN.burned.mp4"
                process.return_value.burned_video.parent.mkdir(parents=True, exist_ok=True)
                process.return_value.burned_video.write_text("video", encoding="utf-8")
                run_job(job)

            options = process.call_args.args[1]
            self.assertFalse(options.overwrite)
            self.assertEqual(options.output_dir, job.output_dir)


    def test_same_media_with_different_subtitle_background_opacity_uses_different_cache_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"same video")
            base_form = {
                "api_key": "secret",
                "model": "deepseek-v4-flash",
                "target_language": "zh-CN",
                "whisper_model": "medium",
                "burn": "on",
                "subtitle_background": "on",
            }

            light = create_job(store, media, None, {**base_form, "subtitle_background_opacity": "50"})
            dark = create_job(store, media, None, {**base_form, "subtitle_background_opacity": "80"})

            self.assertNotEqual(light.output_dir, dark.output_dir)

    def test_run_job_passes_subtitle_font_size_to_pipeline_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "subtitle_font_size": "80",
                    "burn": "on",
                },
            )

            with patch("web_app.server.ChatCompletionsTranslator"), patch(
                "web_app.server.process_file_with_translator"
            ) as process:
                from web_app.server import run_job

                process.return_value.source_srt = job.output_dir / "source.srt"
                process.return_value.translated_srt = job.output_dir / "translated.srt"
                process.return_value.translated_srt.parent.mkdir(parents=True, exist_ok=True)
                process.return_value.translated_srt.write_text(
                    "1\n00:00:00,000 --> 00:00:01,000\n中文字幕\n",
                    encoding="utf-8",
                )
                process.return_value.burned_video = job.output_dir / "videos" / "sample.zh-CN.burned.mp4"
                process.return_value.burned_video.parent.mkdir(parents=True, exist_ok=True)
                process.return_value.burned_video.write_text("video", encoding="utf-8")
                run_job(job)

            options = process.call_args.args[1]
            self.assertEqual(options.subtitle_font_size, 80)
            self.assertEqual(job.status, "completed")
            self.assertIn("translated_txt", job.outputs)

    def test_run_job_passes_subtitle_background_to_pipeline_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "subtitle_background": "on",
                },
            )

            with patch("web_app.server.ChatCompletionsTranslator"), patch(
                "web_app.server.process_file_with_translator"
            ) as process:
                from web_app.server import run_job

                process.return_value.source_srt = job.output_dir / "source.srt"
                process.return_value.translated_srt = job.output_dir / "translated.srt"
                process.return_value.translated_srt.parent.mkdir(parents=True, exist_ok=True)
                process.return_value.translated_srt.write_text(
                    "1\n00:00:00,000 --> 00:00:01,000\n中文字幕\n",
                    encoding="utf-8",
                )
                run_job(job)

            options = process.call_args.args[1]
            self.assertTrue(options.subtitle_background)


    def test_run_job_passes_subtitle_background_opacity_to_pipeline_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "subtitle_background": "on",
                    "subtitle_background_opacity": "80",
                },
            )

            with patch("web_app.server.ChatCompletionsTranslator"), patch(
                "web_app.server.process_file_with_translator"
            ) as process:
                from web_app.server import run_job

                process.return_value.source_srt = job.output_dir / "source.srt"
                process.return_value.translated_srt = job.output_dir / "translated.srt"
                process.return_value.translated_srt.parent.mkdir(parents=True, exist_ok=True)
                process.return_value.translated_srt.write_text(
                    "1\n00:00:00,000 --> 00:00:01,000\n中文字幕\n",
                    encoding="utf-8",
                )
                run_job(job)

            options = process.call_args.args[1]
            self.assertEqual(options.subtitle_background_opacity, 80)

    def test_run_job_exports_only_dubbed_video_when_dubbing_is_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                    "burn": "on",
                    "dub": "on",
                },
            )

            from web_app.server import run_job

            with patch("web_app.server.ChatCompletionsTranslator"), patch.dict(
                run_job.__globals__,
                {
                    "process_file_with_translator": Mock(),
                "export_chinese_video": Mock(side_effect=lambda path, export_dir: path),
                },
            ):
                process = run_job.__globals__["process_file_with_translator"]
                process.return_value.source_srt = job.output_dir / "source.srt"
                process.return_value.translated_srt = job.output_dir / "translated.srt"
                process.return_value.burned_video = job.output_dir / "videos" / "sample.zh-CN.burned.mp4"
                process.return_value.dubbed_audio = job.output_dir / "dubbed_audio" / "sample.zh-CN.dub.wav"
                process.return_value.dubbed_burned_video = (
                    job.output_dir / "videos" / "sample.zh-CN.dubbed.burned.mp4"
                )
                process.return_value.translated_srt.parent.mkdir(parents=True, exist_ok=True)
                process.return_value.translated_srt.write_text(
                    "1\n00:00:00,000 --> 00:00:01,000\n中文字幕\n",
                    encoding="utf-8",
                )

                run_job(job)

                self.assertNotIn("burned", job.outputs)
                self.assertEqual(job.outputs["dubbed"], str(process.return_value.dubbed_burned_video))

    def test_job_can_be_cancelled_and_removed_from_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                },
            )

            job.request_cancel()
            removed = store.remove(job.id)

            self.assertTrue(job.cancel_requested)
            self.assertEqual(job.status, "cancelled")
            self.assertEqual(removed, job)
            self.assertIsNone(store.get(job.id))

    def test_queued_job_can_be_paused_and_resumed(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                },
            )

            job.request_pause()
            self.assertEqual(job.status, "paused")
            self.assertEqual(job.stage, "paused")
            self.assertFalse(job.cancel_requested)

            job.request_resume()
            self.assertEqual(job.status, "queued")
            self.assertEqual(job.stage, "queued")
            self.assertFalse(job.cancel_requested)

    def test_cancelled_job_can_be_resumed(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                },
            )

            job.request_cancel()
            self.assertTrue(job.cancel_requested)

            job.request_resume()
            self.assertEqual(job.status, "queued")
            self.assertFalse(job.cancel_requested)

    def test_job_store_skips_paused_jobs_until_resumed(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JobStore(Path(tmp))
            media = Path(tmp) / "sample.mp4"
            media.write_bytes(b"sample video")
            job = create_job(
                store,
                media,
                None,
                {
                    "api_key": "secret",
                    "model": "deepseek-v4-flash",
                    "target_language": "zh-CN",
                    "whisper_model": "medium",
                },
            )
            job.request_pause()
            seen = []

            store.enqueue(job, lambda queued_job: seen.append(queued_job.id))
            store.job_queue.join()
            self.assertEqual(seen, [])

            job.request_resume()
            store.enqueue(job, lambda queued_job: seen.append(queued_job.id))
            store.job_queue.join()
            self.assertEqual(seen, [job.id])


if __name__ == "__main__":
    unittest.main()
