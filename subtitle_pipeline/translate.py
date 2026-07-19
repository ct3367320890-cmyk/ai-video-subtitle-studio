import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import replace
from typing import Callable, List, Optional, Protocol, Sequence

from .srt import SrtBlock


def _clean_api_key(api_key: str) -> str:
    cleaned = api_key.strip()
    token_match = re.search(r"(sk-[A-Za-z0-9_-]+)(?=$|[\s\"',;，；])", cleaned)
    if token_match:
        return token_match.group(1)
    try:
        cleaned.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("API key must contain only ASCII characters.") from exc
    return cleaned


class Translator(Protocol):
    def translate_batch(self, texts: Sequence[str], target_language: str) -> List[str]:
        ...


class NoopTranslator:
    def translate_batch(self, texts: Sequence[str], target_language: str) -> List[str]:
        return list(texts)


class OpenAITranslator:
    def __init__(
        self,
        api_key: str,
        model: str = "gpt-5.6-luna",
        api_url: str = "https://api.openai.com/v1/responses",
        batch_size: int = 30,
    ) -> None:
        self.api_key = _clean_api_key(api_key)
        self.model = model
        self.api_url = api_url
        self.batch_size = batch_size

    @classmethod
    def from_env(cls) -> "OpenAITranslator":
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is required when --translator openai is used.")
        return cls(
            api_key=api_key,
            model=os.environ.get("OPENAI_TRANSLATION_MODEL", "gpt-5.6-luna"),
        )

    def translate_batch(self, texts: Sequence[str], target_language: str) -> List[str]:
        translated: List[str] = []
        for start in range(0, len(texts), self.batch_size):
            translated.extend(self._translate_chunk(texts[start : start + self.batch_size], target_language))
        return translated

    def _translate_chunk(self, texts: Sequence[str], target_language: str) -> List[str]:
        payload = {
            "model": self.model,
            "input": [
                {
                    "role": "system",
                    "content": (
                        "Translate subtitle lines into natural Simplified Chinese. "
                        "Return JSON only: an array of strings with the same length and order. "
                        "Preserve names, numbers, and line breaks when possible."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {"target_language": target_language, "lines": list(texts)},
                        ensure_ascii=False,
                    ),
                },
            ],
        }
        request = urllib.request.Request(
            self.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = json.load(response)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"OpenAI translation failed: HTTP {exc.code}: {detail}") from exc

        text = _extract_response_text(body)
        try:
            values = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"OpenAI response was not JSON: {text}") from exc

        if not isinstance(values, list) or len(values) != len(texts):
            raise RuntimeError("OpenAI response must be a JSON array matching the input length.")
        return [str(value) for value in values]


def _extract_response_text(body: dict) -> str:
    if isinstance(body.get("output_text"), str):
        return body["output_text"]

    parts = []
    for item in body.get("output", []):
        for content in item.get("content", []):
            if content.get("type") in {"output_text", "text"} and isinstance(content.get("text"), str):
                parts.append(content["text"])
    if parts:
        return "".join(parts)
    raise RuntimeError("Could not find text in OpenAI response.")


class ChatCompletionsTranslator:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        batch_size: int = 10,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> None:
        self.api_key = _clean_api_key(api_key)
        self.model = model
        self.api_url = _chat_completions_url(base_url)
        self.batch_size = batch_size
        self.progress_callback = progress_callback

    @classmethod
    def deepseek_from_env(cls) -> "ChatCompletionsTranslator":
        api_key = os.environ.get("DEEPSEEK_API_KEY")
        if not api_key:
            raise RuntimeError("DEEPSEEK_API_KEY is required when --translator deepseek is used.")
        return cls(
            api_key=api_key,
            model=os.environ.get("DEEPSEEK_MODEL", "deepseek-v4-flash"),
            base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        )

    def build_payload(self, texts: Sequence[str], target_language: str) -> dict:
        return {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You translate subtitle blocks into natural Simplified Chinese. "
                        "Return JSON only with this shape: {\"translations\": [\"...\"]}. "
                        "The translations array must have exactly the same length and order as the input. "
                        "Do not merge, omit, summarize, split, or renumber subtitle blocks."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {"target_language": target_language, "lines": list(texts)},
                        ensure_ascii=False,
                    ),
                },
            ],
            "response_format": {"type": "json_object"},
            "stream": False,
        }

    def translate_batch(self, texts: Sequence[str], target_language: str) -> List[str]:
        translated: List[str] = []
        for start in range(0, len(texts), self.batch_size):
            translated.extend(self._translate_chunk(texts[start : start + self.batch_size], target_language))
            if self.progress_callback:
                self.progress_callback(len(translated), len(texts))
        return translated

    def _translate_chunk(self, texts: Sequence[str], target_language: str) -> List[str]:
        translations = self._request_chunk(texts, target_language)
        if len(translations) == len(texts):
            return translations
        if len(texts) == 1:
            raise RuntimeError(
                "Chat completion response must contain translations matching the input length "
                f"(expected 1, got {len(translations)})."
            )

        midpoint = len(texts) // 2
        return self._translate_chunk(texts[:midpoint], target_language) + self._translate_chunk(
            texts[midpoint:], target_language
        )

    def _request_chunk(self, texts: Sequence[str], target_language: str) -> List[str]:
        request = urllib.request.Request(
            self.api_url,
            data=json.dumps(self.build_payload(texts, target_language)).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = json.load(response)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Chat completion translation failed: HTTP {exc.code}: {detail}") from exc

        content = _extract_chat_content(body)
        return _parse_chat_translations(content, len(texts))


def _chat_completions_url(base_url: str) -> str:
    normalized = base_url.rstrip("/")
    if normalized.endswith("/chat/completions"):
        return normalized
    return f"{normalized}/chat/completions"


def _extract_chat_content(body: dict) -> str:
    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Could not find chat completion content in response.") from exc
    if not isinstance(content, str):
        raise RuntimeError("Chat completion content must be a string.")
    return content


def _parse_chat_translations(content: str, expected_count: int) -> List[str]:
    text = _strip_json_fence(content)
    try:
        values = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Chat completion response was not JSON: {content}") from exc

    if isinstance(values, list):
        translations = values
    elif isinstance(values, dict):
        translations = values.get("translations")
        if translations is None and expected_count == 1 and isinstance(values.get("translation"), str):
            translations = [values["translation"]]
    else:
        translations = None

    if not isinstance(translations, list):
        raise RuntimeError("Chat completion response must contain a translations array.")
    return [str(value) for value in translations]


def _strip_json_fence(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def translate_srt_blocks(
    blocks: Sequence[SrtBlock],
    translator: Translator,
    target_language: str,
) -> List[SrtBlock]:
    translated_texts = translator.translate_batch([block.text for block in blocks], target_language)
    if len(translated_texts) != len(blocks):
        raise RuntimeError("Translator returned a different number of subtitle lines.")
    return [replace(block, text=text) for block, text in zip(blocks, translated_texts)]


def build_translator(name: str) -> Translator:
    if name == "deepseek":
        return ChatCompletionsTranslator.deepseek_from_env()
    if name == "openai":
        return OpenAITranslator.from_env()
    if name == "noop":
        return NoopTranslator()
    raise ValueError(f"Unsupported translator: {name}")
