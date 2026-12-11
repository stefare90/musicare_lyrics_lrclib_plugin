"""LRC parsing: the provider's format, with its dirty edges."""

from musicare_lyrics_plugin_sdk import LyricsLine

from src.shared.lrc import format_lrc, parse_lrc


def _pairs(text):
    return [(line.time_ms, line.text) for line in parse_lrc(text)]


def test_parses_centiseconds():
    assert _pairs("[00:01.20]Hello\n[00:03.50]World") == [
        (1200, "Hello"),
        (3500, "World"),
    ]


def test_parses_milliseconds_without_losing_precision():
    assert _pairs("[01:02.345]x") == [(62345, "x")]


def test_expands_several_timestamps_on_one_line():
    assert _pairs("[00:01.00][00:02.50]Again") == [(1000, "Again"), (2500, "Again")]


def test_applies_an_offset_wherever_it_appears():
    # The tag is global: it also shifts the lines that came before it.
    assert _pairs("[00:01.00]a\n[00:02.00]b\n[offset:+500]") == [
        (1500, "a"),
        (2500, "b"),
    ]


def test_ignores_metadata_tags():
    assert _pairs("[ar:Queen]\n[ti:Song]\n[by:me]\n[length:03:00]\n[00:01.00]Hi") == [
        (1000, "Hi")
    ]


def test_drops_lines_without_a_timestamp():
    assert _pairs("Intro\n\n[00:01.00]Hi") == [(1000, "Hi")]


def test_keeps_a_timed_line_with_empty_text():
    # LRCLIB writes pauses and stanza breaks as a marker with no text: it is structure.
    assert _pairs("[00:01.00]\n[00:02.00]Hi") == [(1000, ""), (2000, "Hi")]


def test_sorts_by_time_and_keeps_input_order_on_ties():
    assert _pairs("[00:03.00]c\n[00:01.00]a\n[00:01.00]b") == [
        (1000, "a"),
        (1000, "b"),
        (3000, "c"),
    ]


def test_handles_dirty_input():
    text = "\ufeff[00:01.00]   Hi there  \r\n   [00:02.00]Second   \r\n"
    assert _pairs(text) == [(1000, "Hi there"), (2000, "Second")]


def test_skips_prose_that_cannot_be_placed_in_time():
    assert _pairs("some untimed remark\n[00:01.00]Hi") == [(1000, "Hi")]


def test_skips_malformed_markers_but_keeps_the_rest():
    text = "[00:60.00]bad seconds\n[aa:bb.cc]bad marker\n[00:01.00]ok"
    assert _pairs(text) == [(1000, "ok")]


def test_bracketed_words_inside_the_text_are_not_markers():
    assert _pairs("[00:01.00][Chorus] sing") == [(1000, "[Chorus] sing")]


def test_drops_lines_that_a_negative_offset_would_place_before_zero():
    text = "[offset:-5000]\n[00:01.00]gone\n[00:10.00]kept"
    assert _pairs(text) == [(5000, "kept")]


def test_empty_input_has_no_lines():
    assert parse_lrc("") == []
    assert parse_lrc(None) == []


def test_duplicate_markers_are_data_not_deduplicated():
    assert _pairs("[00:05.00]a\n[00:05.00]b") == [(5000, "a"), (5000, "b")]


def test_formatting_round_trips_exactly():
    lines = [
        LyricsLine(0, "first"),
        LyricsLine(62345, "with [brackets] inside"),
        LyricsLine(90000, ""),
    ]
    assert parse_lrc(format_lrc(lines)) == lines
