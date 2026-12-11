"""LRC parsing and formatting for LRCLIB's synchronized lyrics.

LRC is LRCLIB's wire format, not the contract's: ``LyricsLine`` is typed, so the
conversion belongs to this plugin (the platform deliberately ships no parser).

Rules the contract relies on: ``time_ms`` is never negative, lines are ordered by start
(ties keep the provider's order), a timed line may have empty text (a pause or a stanza
break), and a line without a timestamp is not representable, so it is dropped.
"""

import re
from typing import Iterable, List, Tuple

from musicare_lyrics_plugin_sdk import LyricsLine

_TIMESTAMP = re.compile(r"\[(\d{1,3}):([0-5]\d)(?:[.:](\d{1,3}))?\]")
_OFFSET = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.IGNORECASE)


def parse_lrc(text: str) -> List[LyricsLine]:
    """Convert an LRC document into ordered lines; untimed and malformed ones are dropped."""
    if not text:
        return []

    entries: List[Tuple[int, str]] = []
    offset = 0
    for raw_line in text.splitlines():
        line = raw_line.strip().lstrip("\ufeff").strip()
        if not line:
            continue
        offset_tag = _OFFSET.match(line)
        if offset_tag:
            # A global shift, wherever the provider put the tag: applied once, at the end.
            offset = int(offset_tag.group(1))
            continue

        position = 0
        starts: List[int] = []
        while True:
            match = _TIMESTAMP.match(line, position)
            if match is None:
                break
            starts.append(_to_milliseconds(match))
            position = match.end()
        if not starts:
            # A metadata tag, untimed prose, or a broken marker: none can be placed in time.
            continue

        content = line[position:].strip()
        entries.extend((start, content) for start in starts)

    lines = [
        LyricsLine(adjusted, content)
        for start, content in entries
        for adjusted in (start + offset,)
        if adjusted >= 0
    ]
    return sorted(lines, key=lambda line: line.time_ms)


def format_lrc(lines: Iterable[LyricsLine]) -> str:
    """Render lines back to LRC with millisecond precision, so a round trip is lossless."""
    rendered = []
    for line in lines:
        minutes, remainder = divmod(line.time_ms, 60_000)
        seconds, millis = divmod(remainder, 1_000)
        marker = f"[{minutes:02d}:{seconds:02d}.{millis:03d}]"
        rendered.append(f"{marker} {line.text}".rstrip())
    return "\n".join(rendered)


def _to_milliseconds(match: "re.Match[str]") -> int:
    minutes = int(match.group(1))
    seconds = int(match.group(2))
    fraction = match.group(3) or ""
    millis = int(fraction.ljust(3, "0")) if fraction else 0
    return minutes * 60_000 + seconds * 1_000 + millis
