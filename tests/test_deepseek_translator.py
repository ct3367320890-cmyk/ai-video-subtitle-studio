import json
import unittest

from subtitle_pipeline.translate import (
    ChatCompletionsTranslator,
    _extract_chat_content,
    _parse_chat_translations,
)


class ChatCompletionsTranslatorTests(unittest.TestCase):
    def test_endpoint_appends_chat_completions_to_base_url(self):
        translator = ChatCompletionsTranslator(
            api_key="key",
            model="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
        )

        self.assertEqual(translator.api_url, "https://api.deepseek.com/chat/completions")

    def test_builds_json_translation_payload(self):
        translator = ChatCompletionsTranslator(
            api_key="key",
            model="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
        )

        payload = translator.build_payload(["hello"], "zh-CN")

        self.assertEqual(payload["model"], "deepseek-v4-flash")
        self.assertEqual(payload["stream"], False)
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        user_payload = json.loads(payload["messages"][1]["content"])
        self.assertEqual(user_payload["lines"], ["hello"])

    def test_extract_chat_content(self):
        content = _extract_chat_content(
            {"choices": [{"message": {"content": '{"translations": ["你好"]}'}}]}
        )

        self.assertEqual(content, '{"translations": ["你好"]}')

    def test_parse_chat_translations_accepts_array_or_object(self):
        self.assertEqual(_parse_chat_translations('["你好"]', 1), ["你好"])
        self.assertEqual(_parse_chat_translations('{"translations":["你好"]}', 1), ["你好"])

    def test_parse_chat_translations_accepts_single_translation(self):
        self.assertEqual(_parse_chat_translations('{"translation":"你好"}', 1), ["你好"])

    def test_incomplete_batch_is_split_and_retried(self):
        class SplittingTranslator(ChatCompletionsTranslator):
            def __init__(self):
                super().__init__("key", "deepseek-v4-flash", "https://api.deepseek.com", batch_size=3)
                self.calls = []

            def _request_chunk(self, texts, target_language):
                self.calls.append(list(texts))
                if len(texts) > 1:
                    return ["只返回一个"]
                return [f"zh:{texts[0]}"]

        translator = SplittingTranslator()

        result = translator.translate_batch(["a", "b", "c"], "zh-CN")

        self.assertEqual(result, ["zh:a", "zh:b", "zh:c"])
        self.assertIn(["a", "b", "c"], translator.calls)

    def test_progress_callback_reports_translated_count(self):
        class ProgressTranslator(ChatCompletionsTranslator):
            def _request_chunk(self, texts, target_language):
                return [f"zh:{text}" for text in texts]

        events = []
        translator = ProgressTranslator(
            "key",
            "deepseek-v4-flash",
            "https://api.deepseek.com",
            batch_size=2,
            progress_callback=lambda done, total: events.append((done, total)),
        )

        translator.translate_batch(["a", "b", "c"], "zh-CN")

        self.assertEqual(events, [(2, 3), (3, 3)])



    def test_rejects_non_ascii_api_key_before_http_request(self):
        with self.assertRaisesRegex(ValueError, "API key must contain only ASCII characters"):
            ChatCompletionsTranslator(
                api_key="sk-test中文",
                model="deepseek-v4-flash",
                base_url="https://api.deepseek.com",
            )

    def test_extracts_api_key_from_pasted_label_text(self):
        translator = ChatCompletionsTranslator(
            api_key="DeepSeek API Key: sk-test_123 中文备注",
            model="deepseek-v4-flash",
            base_url="https://api.deepseek.com",
        )

        self.assertEqual(translator.api_key, "sk-test_123")

if __name__ == "__main__":
    unittest.main()
