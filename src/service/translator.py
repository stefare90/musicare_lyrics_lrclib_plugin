"""On-demand translation through Google's **unofficial** translate endpoint.

The whole song travels as plain text without LRC markers, in one request, and the answer
must keep the same line structure before it is realigned 1:1 to the original timestamps;
if it does not, the fallback translates line by line. Timestamps are deliberately not
sent: the endpoint detects one language per request (measured 15/12/2026), and a mixed
language LRC document with markers makes it detect the target language and return the
whole block unchanged.

Two provider facts are load-bearing and measured (11/12/2026):
- the frontend is ``clients5.google.com/translate_a/t`` (``client=dict-chrome-ex``), not
  ``translate_a/single``: the latter answers **429** to this client from a Python TLS
  stack (curl gets 200 with the same headers), while this host serves the same engine and
  returns ``[[translated, detected]]`` with newlines intact;
- ``tl`` is required (a 400 without it), and when the detected language equals the target
  the returned text is already unchanged.
"""

from collections import OrderedDict
from typing import List, Optional, Sequence, Tuple

from musicare_lyrics_plugin_sdk import (
    InternalError,
    InvalidArgumentError,
    Lyrics,
    LyricsLine,
    TransportError,
)
from musicare_plugin_http import HttpClient

ENDPOINT = "https://clients5.google.com/translate_a/t"
# The unofficial endpoint has no published budget: one request per second stays polite
# for one request per song, and it is what a burst gets throttled for.
TRANSLATE_RATE_LIMITS = {"clients5.google.com": 1.0}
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
        texts = [line.text for line in lines]
        translated = self._translate_block(texts, target)
        if translated is None:
            translated = [
                self._translate_line(text, target) if text.strip() else text
                for text in texts
            ]
        return [
            LyricsLine(line.time_ms, text)
            for line, text in zip(lines, translated)
        ]

    def _translate_line(self, text: str, target: str) -> str:
        translated = self._translate_text(text, target).strip()
        if not translated:
            raise InternalError("the translator answered an empty line")
        return " ".join(translated.splitlines())

    def _translate_plain(self, text: str, target: str) -> str:
        original = text.split("\n")
        translated = self._translate_block(original, target)
        if translated is None:
            translated = [
                self._translate_line(line.strip(), target) if line.strip() else line
                for line in original
            ]
        return "\n".join(translated)

    def _translate_block(
        self, texts: Sequence[str], target: str
    ) -> Optional[List[str]]:
        leading = 0
        while leading < len(texts) and not texts[leading].strip():
            leading += 1
        if leading == len(texts):
            return list(texts)
        trailing = len(texts)
        while trailing > leading and not texts[trailing - 1].strip():
            trailing -= 1

        core = texts[leading:trailing]
        # The endpoint truncates leading and trailing newlines while keeping internal
        # blank lines, so only the non-blank core travels; edge blanks are restored here.
        answer = self._translate_text("\n".join(core), target)
        lines = answer.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        # The whole song is one request: line count and blank positions must survive,
        # otherwise realigning 1:1 would put lyrics on the wrong timestamps.
        if len(lines) != len(core):
            return None
        aligned: List[str] = []
        for original, translated in zip(core, lines):
            if bool(original.strip()) != bool(translated.strip()):
                return None
            aligned.append(translated.strip() if original.strip() else original)
        return [*texts[:leading], *aligned, *texts[trailing:]]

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
