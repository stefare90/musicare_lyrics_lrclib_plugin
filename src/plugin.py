"""The LRCLIB plugin: wiring only, one client per provider policy."""

from musicare_lyrics_plugin_sdk import BaseLyricsPlugin, ILyrics
from musicare_plugin_http import HttpClient

from .segments.lyrics import LrclibLyrics
from .service.lrclib import LRCLIB_RATE_LIMITS, LrclibService
from .service.translator import TRANSLATE_RATE_LIMITS, Translator

PLUGIN_ID = "org.musicare.lyrics.lrclib"
PLUGIN_NAME = "LRCLIB Lyrics"
PLUGIN_VERSION = "1.0.0"
USER_AGENT = (
    f"MusicAreLyricsLRCLIB/{PLUGIN_VERSION} "
    "( https://github.com/stefare90/musicare_lyrics_lrclib_plugin )"
)


class LrclibPlugin(BaseLyricsPlugin):
    def __init__(self) -> None:
        lrclib_client = HttpClient(USER_AGENT, rate_limits=LRCLIB_RATE_LIMITS)
        translator_client = HttpClient(
            USER_AGENT, rate_limits=TRANSLATE_RATE_LIMITS, retry_attempts=2
        )
        self._lyrics = LrclibLyrics(
            LrclibService(lrclib_client), Translator(translator_client)
        )

    @property
    def id(self) -> str:
        return PLUGIN_ID

    @property
    def name(self) -> str:
        return PLUGIN_NAME

    @property
    def version(self) -> str:
        return PLUGIN_VERSION

    @property
    def lyrics(self) -> ILyrics:
        return self._lyrics
