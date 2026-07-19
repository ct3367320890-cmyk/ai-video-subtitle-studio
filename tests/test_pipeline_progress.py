import tempfile
import unittest
from pathlib import Path

from subtitle_pipeline.pipeline import PipelineOptions, process_file_with_translator


class FakeTranslator:
    def translate_batch(self, texts, target_language):
        return [f"zh:{text}" for text in texts]


class PipelineProgressTests(unittest.TestCase):
    def test_pipeline_reports_progress_for_existing_subtitle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / "clip.mp4"
            subtitle = root / "clip.en.srt"
            video.touch()
            subtitle.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\nhello\n",
                encoding="utf-8",
            )
            events = []

            process_file_with_translator(
                video,
                PipelineOptions(
                    output_dir=root / "out",
                    external_subtitle=subtitle,
                    overwrite=True,
                ),
                FakeTranslator(),
                progress_callback=lambda progress, stage, message: events.append(
                    (progress, stage, message)
                ),
            )

            stages = [event[1] for event in events]
            self.assertIn("source", stages)
            self.assertIn("translate", stages)
            self.assertEqual(events[-1][0], 100)
            self.assertEqual(events[-1][1], "completed")


if __name__ == "__main__":
    unittest.main()
