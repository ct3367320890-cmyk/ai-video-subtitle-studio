import unittest
from types import SimpleNamespace

from subtitle_pipeline.media import segments_to_srt_blocks


class TranscribeSegmentTests(unittest.TestCase):
    def test_segment_uses_word_timestamps_when_available(self):
        segment = SimpleNamespace(
            start=16.78,
            end=26.82,
            text="barbed wire is not that effective",
            words=[
                SimpleNamespace(start=22.58, end=23.22, word=" barbed"),
                SimpleNamespace(start=25.0, end=25.4, word=" wire"),
                SimpleNamespace(start=26.34, end=26.66, word=" that"),
            ],
        )

        blocks = segments_to_srt_blocks([segment])

        self.assertEqual(blocks[0].start, "00:00:22,580")
        self.assertEqual(blocks[0].end, "00:00:26,660")


if __name__ == "__main__":
    unittest.main()
