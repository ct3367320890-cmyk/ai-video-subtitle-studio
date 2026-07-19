import unittest

from subtitle_pipeline.srt import SrtBlock
from subtitle_pipeline.timing import SilenceInterval, adjust_blocks_for_silence


class TimingTests(unittest.TestCase):
    def test_moves_subtitle_start_out_of_long_silence(self):
        blocks = [
            SrtBlock(1, "00:00:05,000", "00:00:23,000", "next sentence"),
        ]

        adjusted = adjust_blocks_for_silence(
            blocks,
            [SilenceInterval(5.0, 19.0)],
            lead_in_seconds=0.2,
        )

        self.assertEqual(adjusted[0].start, "00:00:18,800")
        self.assertEqual(adjusted[0].end, "00:00:23,000")

    def test_trims_previous_subtitle_when_it_runs_into_long_silence(self):
        blocks = [
            SrtBlock(1, "00:00:01,000", "00:00:10,000", "previous sentence"),
        ]

        adjusted = adjust_blocks_for_silence(
            blocks,
            [SilenceInterval(5.0, 19.0)],
            tail_seconds=0.2,
        )

        self.assertEqual(adjusted[0].end, "00:00:05,200")


if __name__ == "__main__":
    unittest.main()
