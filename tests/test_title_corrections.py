import unittest
from pathlib import Path

from subtitle_pipeline.srt import SrtBlock
from subtitle_pipeline.title_corrections import apply_title_based_corrections


class TitleCorrectionTests(unittest.TestCase):
    def test_corrects_world_without_intro_when_title_has_different_object(self):
        blocks = [
            SrtBlock(1, "00:00:00,000", "00:00:05,108", "A world without the end.")
        ]

        corrected = apply_title_based_corrections(
            blocks,
            Path("A World Without... Sound.mp4"),
        )

        self.assertEqual(corrected[0].text, "A world without sound.")

    def test_leaves_unrelated_intro_unchanged(self):
        blocks = [
            SrtBlock(1, "00:00:00,000", "00:00:05,108", "Welcome to the story.")
        ]

        corrected = apply_title_based_corrections(
            blocks,
            Path("A World Without... Sound.mp4"),
        )

        self.assertEqual(corrected[0].text, "Welcome to the story.")

    def test_leaves_different_title_pattern_unchanged(self):
        blocks = [
            SrtBlock(1, "00:00:00,000", "00:00:05,108", "A world without the end.")
        ]

        corrected = apply_title_based_corrections(
            blocks,
            Path("How Sound Works.mp4"),
        )

        self.assertEqual(corrected[0].text, "A world without the end.")


if __name__ == "__main__":
    unittest.main()
