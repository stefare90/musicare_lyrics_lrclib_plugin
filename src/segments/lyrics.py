"""The lyrics capability: the plugin's only domain module."""

from typing import List

from musicare_lyrics_plugin_sdk import ILyrics, Lyrics, LyricsQuery

from ..shared.lrc import parse_lrc
from ..service.lrclib import LrclibService
from ..service.translator import Translator


class LrclibLyrics(ILyrics):
    def __init__(self, lrclib: LrclibService, translator: Translator) -> None:
        self._lrclib = lrclib
        self._translator = translator

    def get_lyrics(self, query: LyricsQuery) -> Lyrics:
        record = self._lrclib.get(query)
        if record is None:
            # "This provider has no lyrics" is data: empty fields, not an error.
            return Lyrics()
        return Lyrics(
            synced_lines=parse_lrc(record.synced),
            plain_text=record.plain,
            instrumental=record.instrumental,
        )

    def translate(self, lyrics: Lyrics, target_language: str) -> Lyrics:
        return self._translator.translate_lyrics(lyrics, target_language)

    def languages(self) -> List[str]:
        return self._translator.languages()
