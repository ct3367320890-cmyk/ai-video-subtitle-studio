import unittest

from subtitle_pipeline.srt import SrtBlock, dumps_srt, parse_srt, remove_sentence_periods


class SrtTests(unittest.TestCase):
    def test_parse_and_dump_preserves_number_and_timing(self):
        text = """1
00:00:01,000 --> 00:00:03,500
Hello world.

2
00:00:04,000 --> 00:00:06,000
Second line.
Still second block.
"""

        blocks = parse_srt(text)

        self.assertEqual(
            blocks,
            [
                SrtBlock(1, "00:00:01,000", "00:00:03,500", "Hello world."),
                SrtBlock(
                    2,
                    "00:00:04,000",
                    "00:00:06,000",
                    "Second line.\nStill second block.",
                ),
            ],
        )
        self.assertEqual(dumps_srt(blocks), text.rstrip() + "\n")

    def test_parse_rejects_bad_timing(self):
        with self.assertRaises(ValueError):
            parse_srt("1\nnot timing\nhello\n")

    def test_remove_sentence_periods_keeps_commas(self):
        self.assertEqual(
            remove_sentence_periods("你好，世界。Keep, comma. 版本 1.2 不变。"),
            "你好，世界Keep, comma 版本 12 不变",
        )


if __name__ == "__main__":
    unittest.main()
