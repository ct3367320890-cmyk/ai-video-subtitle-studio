import unittest

from subtitle_pipeline.srt import parse_srt
from subtitle_pipeline.translate import translate_srt_blocks


class FakeTranslator:
    def translate_batch(self, texts, target_language):
        return [f"{target_language}:{text.upper()}" for text in texts]


class TranslateTests(unittest.TestCase):
    def test_translate_keeps_srt_numbering_and_timing(self):
        blocks = parse_srt(
            """1
00:00:01,000 --> 00:00:03,000
hello

2
00:00:04,000 --> 00:00:05,000
world
"""
        )

        translated = translate_srt_blocks(blocks, FakeTranslator(), "zh-CN")

        self.assertEqual(translated[0].number, 1)
        self.assertEqual(translated[0].start, "00:00:01,000")
        self.assertEqual(translated[0].text, "zh-CN:HELLO")
        self.assertEqual(translated[1].text, "zh-CN:WORLD")


if __name__ == "__main__":
    unittest.main()
