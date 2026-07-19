from dataclasses import dataclass
import re
from typing import Iterable, List


TIMING_RE = re.compile(
    r"^(?P<start>\d{2}:\d{2}:\d{2},\d{3})\s+-->\s+(?P<end>\d{2}:\d{2}:\d{2},\d{3})"
)


@dataclass(frozen=True)
class SrtBlock:
    number: int
    start: str
    end: str
    text: str


def remove_sentence_periods(text: str) -> str:
    return text.replace("。", "").replace(".", "")


def remove_sentence_periods_from_blocks(blocks: Iterable[SrtBlock]) -> List[SrtBlock]:
    return [
        SrtBlock(
            number=block.number,
            start=block.start,
            end=block.end,
            text=remove_sentence_periods(block.text),
        )
        for block in blocks
    ]


def parse_srt(content: str) -> List[SrtBlock]:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    blocks: List[SrtBlock] = []
    for raw_block in re.split(r"\n{2,}", normalized):
        lines = raw_block.split("\n")
        if len(lines) < 3:
            raise ValueError(f"Invalid SRT block: {raw_block!r}")

        try:
            number = int(lines[0].strip())
        except ValueError as exc:
            raise ValueError(f"Invalid SRT number: {lines[0]!r}") from exc

        timing = TIMING_RE.match(lines[1].strip())
        if timing is None:
            raise ValueError(f"Invalid SRT timing: {lines[1]!r}")

        blocks.append(
            SrtBlock(
                number=number,
                start=timing.group("start"),
                end=timing.group("end"),
                text="\n".join(lines[2:]).strip(),
            )
        )
    return blocks


def dumps_srt(blocks: Iterable[SrtBlock]) -> str:
    chunks = []
    for block in blocks:
        chunks.append(f"{block.number}\n{block.start} --> {block.end}\n{block.text}")
    return "\n\n".join(chunks).rstrip() + "\n"
