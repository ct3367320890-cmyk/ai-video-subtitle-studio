import re
from dataclasses import replace
from pathlib import Path
from typing import List, Sequence

from .srt import SrtBlock


TITLE_WORLD_WITHOUT_RE = re.compile(
    r"^\s*a\s+world\s+without(?:\s*\.\.\.\s*|\s+)(?P<object>.+?)\s*$",
    re.IGNORECASE,
)
LINE_WORLD_WITHOUT_RE = re.compile(
    r"^\s*a\s+world\s+without\s+(?P<object>.+?)(?P<punctuation>[.!?])?\s*$",
    re.IGNORECASE,
)


def apply_title_based_corrections(
    blocks: Sequence[SrtBlock],
    media_path: Path,
) -> List[SrtBlock]:
    corrected = list(blocks)
    if not corrected:
        return corrected

    title_object = _world_without_title_object(media_path.stem)
    if not title_object:
        return corrected

    first = corrected[0]
    line_match = LINE_WORLD_WITHOUT_RE.match(first.text.replace("\n", " ").strip())
    if not line_match:
        return corrected

    punctuation = line_match.group("punctuation") or "."
    replacement = f"A world without {_format_object_for_sentence(title_object)}{punctuation}"
    corrected[0] = replace(first, text=replacement)
    return corrected


def _world_without_title_object(title: str) -> str:
    normalized = title.replace("_", " ").replace("-", " ")
    match = TITLE_WORLD_WITHOUT_RE.match(normalized)
    if not match:
        return ""
    value = match.group("object")
    value = re.sub(r"\s*\[[^\]]+\]\s*$", "", value)
    value = re.sub(r"\s*\([^)]*\)\s*$", "", value)
    value = value.strip(" .-_")
    return value


def _format_object_for_sentence(value: str) -> str:
    words = value.strip().split()
    if not words:
        return value.strip()
    if len(words) == 1:
        return words[0].lower()
    return " ".join(word.lower() if word.isupper() else word for word in words)
