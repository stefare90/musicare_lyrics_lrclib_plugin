"""Live checks against the real providers; opt-in with ``-m live``."""

import pytest

from musicare_lyrics_plugin_sdk import Lyrics, LyricsQuery, RateLimitedError

from src.plugin import LrclibPlugin


@pytest.fixture(scope="module")
def lyrics():
    return LrclibPlugin().lyrics


@pytest.mark.live
def test_a_known_track_has_synced_and_plain_lyrics(lyrics):
    result = lyrics.get_lyrics(
        LyricsQuery("Bohemian Rhapsody", "Queen", duration_ms=355_000)
    )

    assert result.synced_lines
    assert result.synced_lines[0].time_ms >= 0
    assert result.plain_text
    assert result.instrumental is False


@pytest.mark.live
def test_an_unknown_track_is_data(lyrics):
    result = lyrics.get_lyrics(
        LyricsQuery("zzzz not a real song", "zzzz nobody", duration_ms=60_000)
    )

    assert result == Lyrics()


@pytest.mark.live
def test_translation_keeps_the_timestamps(lyrics):
    source = lyrics.get_lyrics(
        LyricsQuery("Bohemian Rhapsody", "Queen", duration_ms=355_000)
    )
    head = source.synced_lines[:3]

    try:
        translated = lyrics.translate(
            Lyrics(synced_lines=head, plain_text=source.plain_text), "it"
        )
    except RateLimitedError:
        # The unofficial endpoint throttles IPs it considers noisy: a retryable provider
        # answer, not a plugin defect, so the opt-in live check skips instead of failing.
        pytest.skip("translate.googleapis.com throttled this IP")

    assert [line.time_ms for line in translated.synced_lines] == [
        line.time_ms for line in head
    ]
    assert [line.text for line in translated.synced_lines] != [
        line.text for line in head
    ]
