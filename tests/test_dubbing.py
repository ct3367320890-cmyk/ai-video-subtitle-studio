import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subtitle_pipeline.dubbing import (
    DEFAULT_EDGE_TTS_RATE,
    DEFAULT_EDGE_TTS_VOICE,
    EDGE_TTS_VOICES,
    EdgeTtsProvider,
    _mix_segments_on_timeline,
    srt_timestamp_to_seconds,
    synthesize_with_retries,
)
from subtitle_pipeline.srt import SrtBlock


class FlakyProvider:
    def __init__(self, failures_before_success):
        self.failures_before_success = failures_before_success
        self.calls = 0

    def synthesize(self, text, output_path, voice):
        self.calls += 1
        if self.calls <= self.failures_before_success:
            output_path.write_text("partial", encoding="utf-8")
            raise RuntimeError("temporary tts failure")
        output_path.write_text(text, encoding="utf-8")


class DubbingTests(unittest.TestCase):
    def test_srt_timestamp_to_seconds_handles_milliseconds(self):
        self.assertEqual(srt_timestamp_to_seconds("00:01:02,345"), 62.345)

    def test_edge_tts_voice_catalog_includes_selected_mandarin_voices(self):
        voices = {voice["value"]: voice["label"] for voice in EDGE_TTS_VOICES}

        self.assertEqual(voices["zh-CN-XiaoxiaoNeural"], "普通女声")
        self.assertEqual(voices["zh-CN-YunxiNeural"], "普通男声")
        self.assertEqual(voices["zh-CN-YunjianNeural"], "新闻男声")
        self.assertEqual(voices["zh-CN-XiaoyiNeural"], "温柔女声")
        self.assertEqual(voices["zh-CN-YunxiaNeural"], "可爱活泼男声")
        self.assertEqual(voices["zh-CN-YunyangNeural"], "专业新闻男声")

    def test_default_edge_tts_voice_is_fast_yunyang_news_voice(self):
        self.assertEqual(DEFAULT_EDGE_TTS_VOICE, "zh-CN-YunyangNeural")
        self.assertEqual(DEFAULT_EDGE_TTS_RATE, "+20%")

    def test_edge_tts_provider_uses_default_fast_rate(self):
        communicate_instances = []

        class FakeCommunicate:
            def __init__(self, text, voice, rate):
                self.text = text
                self.voice = voice
                self.rate = rate
                communicate_instances.append(self)

            async def save(self, path):
                Path(path).write_text("audio", encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmpdir, patch.dict(
            "sys.modules",
            {"edge_tts": type("FakeEdgeTts", (), {"Communicate": FakeCommunicate})},
        ):
            output = Path(tmpdir) / "voice.mp3"

            EdgeTtsProvider().synthesize("你好", output, "zh-CN-YunyangNeural")

            self.assertEqual(output.read_text(encoding="utf-8"), "audio")
            self.assertEqual(communicate_instances[0].voice, "zh-CN-YunyangNeural")
            self.assertEqual(communicate_instances[0].rate, "+20%")

    def test_synthesize_with_retries_recovers_from_temporary_tts_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "segment.mp3"
            provider = FlakyProvider(failures_before_success=2)

            with patch("subtitle_pipeline.dubbing.time.sleep") as sleep:
                synthesize_with_retries(provider, "关键一波", output_path, "voice", max_attempts=3)

            self.assertEqual(provider.calls, 3)
            self.assertEqual(output_path.read_text(encoding="utf-8"), "关键一波")
            self.assertEqual(sleep.call_count, 2)

    def test_synthesize_with_retries_removes_partial_file_after_final_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "segment.mp3"
            provider = FlakyProvider(failures_before_success=3)

            with patch("subtitle_pipeline.dubbing.time.sleep"):
                with self.assertRaises(RuntimeError):
                    synthesize_with_retries(provider, "关键一波", output_path, "voice", max_attempts=2)

            self.assertFalse(output_path.exists())

    def test_mix_segments_keeps_dub_volume_and_normalizes_final_track(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            segments = [root / "0001.mp3", root / "0002.mp3"]
            for segment in segments:
                segment.write_text("audio", encoding="utf-8")
            blocks = [
                SrtBlock(1, "00:00:00,000", "00:00:01,000", "第一句"),
                SrtBlock(2, "00:00:01,000", "00:00:02,000", "第二句"),
            ]

            with (
                patch("subtitle_pipeline.dubbing.resolve_tool", return_value="ffmpeg"),
                patch("subtitle_pipeline.dubbing._run") as run,
            ):
                _mix_segments_on_timeline(blocks, segments, root / "dub.wav", overwrite=True)

            command = run.call_args.args[0]
            filter_complex = command[command.index("-filter_complex") + 1]
            self.assertIn("amix=inputs=3:duration=first:dropout_transition=0:normalize=0[mixed]", filter_complex)
            self.assertIn("[mixed]loudnorm=I=-16:TP=-1.5:LRA=11[out]", filter_complex)


if __name__ == "__main__":
    unittest.main()
