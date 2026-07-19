from dataclasses import dataclass
from typing import Iterable, List, Sequence

from .srt import SrtBlock


@dataclass(frozen=True)
class SilenceInterval:
    start: float
    end: float


def adjust_blocks_for_silence(
    blocks: Sequence[SrtBlock],
    silences: Iterable[SilenceInterval],
    lead_in_seconds: float = 0.2,
    tail_seconds: float = 0.2,
    min_display_seconds: float = 0.4,
) -> List[SrtBlock]:
    silence_list = list(silences)
    adjusted: List[SrtBlock] = []
    for block in blocks:
        start = srt_timestamp_to_seconds(block.start)
        end = srt_timestamp_to_seconds(block.end)

        for silence in silence_list:
            if silence.start <= start < silence.end:
                start = max(start, silence.end - lead_in_seconds)
            if start < silence.start < end:
                end = min(end, silence.start + tail_seconds)

        if end < start + min_display_seconds:
            end = start + min_display_seconds

        adjusted.append(
            SrtBlock(
                number=block.number,
                start=seconds_to_srt_timestamp(start),
                end=seconds_to_srt_timestamp(end),
                text=block.text,
            )
        )

    return _prevent_overlaps(adjusted)


def srt_timestamp_to_seconds(timestamp: str) -> float:
    hours_text, minutes_text, rest = timestamp.split(":")
    seconds_text, millis_text = rest.split(",")
    return (
        int(hours_text) * 3600
        + int(minutes_text) * 60
        + int(seconds_text)
        + int(millis_text) / 1000
    )


def seconds_to_srt_timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours = milliseconds // 3_600_000
    milliseconds %= 3_600_000
    minutes = milliseconds // 60_000
    milliseconds %= 60_000
    secs = milliseconds // 1000
    millis = milliseconds % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _prevent_overlaps(blocks: Sequence[SrtBlock]) -> List[SrtBlock]:
    if not blocks:
        return []
    result = list(blocks)
    for index in range(len(result) - 1):
        current = result[index]
        next_block = result[index + 1]
        current_end = srt_timestamp_to_seconds(current.end)
        next_start = srt_timestamp_to_seconds(next_block.start)
        if current_end >= next_start:
            result[index] = SrtBlock(
                number=current.number,
                start=current.start,
                end=seconds_to_srt_timestamp(max(srt_timestamp_to_seconds(current.start), next_start - 0.1)),
                text=current.text,
            )
    return result
