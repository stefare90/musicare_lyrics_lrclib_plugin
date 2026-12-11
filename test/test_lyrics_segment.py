"""The capability as the runtime sees it: mapping, the two representations, languages."""

from musicare_lyrics_plugin_sdk import Lyrics, LyricsLine, LyricsQuery, NotFoundError

from src.segments.lyrics import LrclibLyrics
from src.service.lrclib import LrclibService
from src.service.translator import Translator
from test._stubs import StubClient, google_client


def _words(text):
    return text.replace("Hello", "Ciao")


def _lyrics(handler):
    return LrclibLyrics(LrclibService(StubClient(handler)), Translator(google_client(_words)))


def _query(**overrides):
    values = {"track_name": "Song", "artist_name": "Artist"}
    values.update(overrides)
    return LyricsQuery(**values)


def test_maps_the_record_into_the_contract_shape():
    payload = {
        "syncedLyrics": "[00:01.00] Hello\n[00:02.00]",
        "plainLyrics": "Hello\n\nsecond",
        "instrumental": False,
    }

    result = _lyrics(lambda url, params: payload).get_lyrics(_query())

    assert result.synced_lines == [LyricsLine(1000, "Hello"), LyricsLine(2000, "")]
    assert result.plain_text == "Hello\n\nsecond"
    assert result.instrumental is False


def test_no_lyrics_is_data_not_an_error():
    def handler(url, params):
        raise NotFoundError("no such track")

    result = _lyrics(handler).get_lyrics(_query())

    assert result == Lyrics()


def test_instrumental_is_reported_as_such():
    payload = {
        "syncedLyrics": None,
        "plainLyrics": None,
        "instrumental": True,
    }

    result = _lyrics(lambda url, params: payload).get_lyrics(_query())

    assert result == Lyrics(instrumental=True)


def test_a_plain_only_record_keeps_its_text():
    payload = {
        "syncedLyrics": None,
        "plainLyrics": "only plain",
        "instrumental": False,
    }

    result = _lyrics(lambda url, params: payload).get_lyrics(_query())

    assert result.synced_lines == []
    assert result.plain_text == "only plain"


def test_translation_picks_the_representation_the_host_shows():
    lyrics = Lyrics(
        synced_lines=[LyricsLine(0, "Hello")],
        plain_text="Hello plain",
    )

    result = _lyrics(lambda url, params: {}).translate(lyrics, "it")

    assert result.synced_lines == [LyricsLine(0, "Ciao")]
    assert result.plain_text == "Hello plain"


def test_translation_of_a_plain_only_lyrics_keeps_the_lines_empty():
    result = _lyrics(lambda url, params: {}).translate(Lyrics(plain_text="Hello"), "it")

    assert result.synced_lines == []
    assert result.plain_text == "Ciao"


def test_the_supported_languages_are_bcp47_tags():
    languages = _lyrics(lambda url, params: {}).languages()

    assert "it" in languages and "en" in languages
    assert all(language == language.lower() and " " not in language for language in languages)
