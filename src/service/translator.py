"""On-demand translation through Google's **unofficial** translate endpoint.

The timestamps of the LRC document double as separators and as fingerprints: the whole
block travels with its markers, and the answer is accepted only if the marker sequence
comes back identical (count, values, order). Then the text is reassociated **by
timestamp**, never by position; otherwise that block is translated line by line. A
translation that cannot preserve the sequence is an error, never a realigned result.

Two provider facts are load-bearing and measured (11/12/2026):
- the frontend is ``clients5.google.com/translate_a/t`` (``client=dict-chrome-ex``), not
  ``translate_a/single``: the latter answers **429** to this client from a Python TLS
  stack (curl gets 200 with the same headers), while this host serves the same engine and
  returns ``[[translated, detected]]`` with the markers and newlines intact;
- ``tl`` is required (a 400 without it), and when the detected language equals the target
  the returned text is already unchanged.
"""

from collections import OrderedDict
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from musicare_lyrics_plugin_sdk import (
    InternalError,
    InvalidArgumentError,
    Lyrics,
    LyricsLine,
    TransportError,
)
from musicare_plugin_http import HttpClient

from ..shared.lrc import format_lrc, parse_lrc

ENDPOINT = "https://clients5.google.com/translate_a/t"
# The unofficial endpoint has no published budget: one request per second stays polite
# when a song needs several batches, and it is what a burst gets throttled for.
TRANSLATE_RATE_LIMITS = {"clients5.google.com": 1.0}
# GET with the whole document in the query string: ~15 lines keeps the URL small.
BATCH_LINES = 15
CACHE_SIZE = 64
LANGUAGES = [
    "ar", "cs", "da", "de", "el", "en", "es", "fi", "fr", "hi", "hu", "id", "it",
    "ja", "ko", "nb", "nl", "pl", "pt", "ro", "ru", "sv", "th", "tr", "uk", "vi", "zh",
]


class Translator:
    def __init__(self, client: HttpClient) -> None:
        self._client = client
        self._cache: "OrderedDict[Tuple[str, str], str]" = OrderedDict()

    def languages(self) -> List[str]:
        return list(LANGUAGES)

    def translate_lyrics(self, lyrics: Lyrics, target_language: str) -> Lyrics:
        target = (target_language or "").strip()
        if not target:
            raise InvalidArgumentError("target_language is required")

        if lyrics.synced_lines:
            return Lyrics(
                synced_lines=self._translate_lines(lyrics.synced_lines, target),
                plain_text=lyrics.plain_text,
                instrumental=lyrics.instrumental,
            )
        if not lyrics.plain_text.strip():
            return lyrics
        return Lyrics(
            synced_lines=[],
            plain_text=self._translate_plain(lyrics.plain_text, target),
            instrumental=lyrics.instrumental,
        )

    def _translate_lines(
        self, lines: Sequence[LyricsLine], target: str
    ) -> List[LyricsLine]:
        starts = [line.time_ms for line in lines]
        if len(set(starts)) != len(starts):
            # Two lines share a start: "by timestamp" would merge them, so do not try.
            return self._translate_lines_individually(lines, target)

        translated: Dict[int, str] = {}
        pending = [line for line in lines if line.text]
        for batch in _batches(pending, BATCH_LINES):
            aligned = self._translate_document(batch, target)
            if aligned is None:
                for line in batch:
                    translated[line.time_ms] = self._translate_line(line.text, target)
            else:
                translated.update(aligned)

        return [
            LyricsLine(line.time_ms, translated[line.time_ms] if line.text else "")
            for line in lines
        ]

    def _translate_lines_individually(
        self, lines: Sequence[LyricsLine], target: str
    ) -> List[LyricsLine]:
        return [
            LyricsLine(
                line.time_ms,
                self._translate_line(line.text, target) if line.text else "",
            )
            for line in lines
        ]

    def _translate_document(
        self, batch: Sequence[LyricsLine], target: str
    ) -> Optional[Dict[int, str]]:
        answer = self._translate_text(format_lrc(batch), target)
        parsed = parse_lrc(answer)
        expected = [line.time_ms for line in batch]
        if [line.time_ms for line in parsed] != expected:
            return None

        translated: Dict[int, str] = {}
        for line in parsed:
            text = line.text.strip()
            if not text:
                return None
            translated[line.time_ms] = text
        return translated

    def _translate_line(self, text: str, target: str) -> str:
        translated = self._translate_text(text, target).strip()
        if not translated:
            raise InternalError("the translator answered an empty line")
        return " ".join(translated.splitlines())

    def _translate_plain(self, text: str, target: str) -> str:
        original = text.split("\n")
        positions = [index for index, line in enumerate(original) if line.strip()]
        payload = [original[index].strip() for index in positions]

        translated: List[str] = []
        for batch in _batches(payload, BATCH_LINES):
            aligned = self._translate_block(batch, target)
            if aligned is None:
                aligned = [self._translate_line(line, target) for line in batch]
            translated.extend(aligned)

        output = list(original)
        for index, value in zip(positions, translated):
            output[index] = value
        return "\n".join(output)

    def _translate_block(
        self, batch: Sequence[str], target: str
    ) -> Optional[List[str]]:
        answer = self._translate_text("\n".join(batch), target)
        lines = [line.strip() for line in answer.split("\n") if line.strip()]
        # A merged or split line changes the count: the block cannot be reassembled safely.
        if len(lines) != len(batch):
            return None
        return lines

    def _translate_text(self, text: str, target: str) -> str:
        key = (target, text)
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached

        payload = self._client.get_json(
            ENDPOINT,
            params={
                "client": "dict-chrome-ex",
                "sl": "auto",
                "tl": target,
                "q": text,
            },
        )
        translated, detected = _parse(payload)
        if _primary(detected) == _primary(target):
            translated = text
        if not translated.strip() and text.strip():
            raise InternalError(f"the translator answered nothing for {target!r}")

        self._cache[key] = translated
        self._cache.move_to_end(key)
        while len(self._cache) > CACHE_SIZE:
            self._cache.popitem(last=False)
        return translated


def _batches(items: Sequence[str], size: int) -> Iterable[Sequence[str]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _parse(payload: object) -> Tuple[str, str]:
    if not isinstance(payload, list) or not payload:
        raise TransportError("the translator answered an unexpected body")
    first = payload[0]
    if isinstance(first, str):
        # Some client modes answer the text alone, without the detected language.
        return first, ""
    if (
        not isinstance(first, list)
        or len(first) < 2
        or not isinstance(first[0], str)
        or not isinstance(first[1], str)
    ):
        raise TransportError("the translator answered a malformed translation")
    return first[0], first[1]


def _primary(tag: str) -> str:
    return tag.split("-")[0].lower()
