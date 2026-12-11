"""Translation: alignment by timestamp, the line-by-line fallback, and batching."""

import pytest

from musicare_lyrics_plugin_sdk import (
    InternalError,
    InvalidArgumentError,
    Lyrics,
    LyricsLine,
    TransportError,
)

from src.service.translator import Translator
from test._stubs import StubClient, google_client


def _words(text):
    return text.replace("Hello", "Ciao").replace("Goodbye", "Addio")


def _document(responder):
    """Answer documents with ``responder`` and single lines with a plain word swap."""

    def answer(query):
        return responder(query) if "[" in query else _words(query)

    return answer


def test_translates_the_lines_and_keeps_their_timestamps():
    lines = [LyricsLine(0, "Hello"), LyricsLine(1000, ""), LyricsLine(2000, "Goodbye")]
    translator = Translator(google_client(_words))

    result = translator.translate_lyrics(
        Lyrics(synced_lines=lines, plain_text="ignored"), "it"
    )

    assert [line.time_ms for line in result.synced_lines] == [0, 1000, 2000]
    assert [line.text for line in result.synced_lines] == ["Ciao", "", "Addio"]
    # The representation the host does not show is left untouched.
    assert result.plain_text == "ignored"


def test_sends_the_target_language_and_the_unofficial_client_parameters():
    client = google_client(_words)
    translator = Translator(client)

    translator.translate_lyrics(Lyrics(synced_lines=[LyricsLine(0, "Hello")]), "it")

    assert client.calls[0][1] == {
        "client": "dict-chrome-ex",
        "sl": "auto",
        "tl": "it",
        "q": "[00:00.000] Hello",
    }


def test_a_duplicated_marker_falls_back_to_line_by_line():
    def duplicated(query):
        # The second line's text is placed under a copy of the first marker: accepting the
        # answer by position would hand "Addio" to the first line.
        return "[00:00.000] Ciao\n[00:00.000] Addio\n[00:01.000] Addio"

    translator = Translator(google_client(_document(duplicated)))

    result = translator.translate_lyrics(
        Lyrics(synced_lines=[LyricsLine(0, "Hello"), LyricsLine(1000, "Goodbye")]), "it"
    )

    assert [line.text for line in result.synced_lines] == ["Ciao", "Addio"]


def test_a_missing_marker_falls_back_to_line_by_line():
    def dropped(query):
        return "[00:00.000] Ciao\nAddio"

    translator = Translator(google_client(_document(dropped)))

    result = translator.translate_lyrics(
        Lyrics(synced_lines=[LyricsLine(0, "Hello"), LyricsLine(1000, "Goodbye")]), "it"
    )

    assert [line.text for line in result.synced_lines] == ["Ciao", "Addio"]


def test_a_marker_moved_to_the_end_is_realigned_line_by_line():
    def moved(query):
        return "Ciao [00:00.000]\nAddio [00:01.000]"

    translator = Translator(google_client(_document(moved)))

    result = translator.translate_lyrics(
        Lyrics(synced_lines=[LyricsLine(0, "Hello"), LyricsLine(1000, "Goodbye")]), "it"
    )

    assert [line.time_ms for line in result.synced_lines] == [0, 1000]
    assert [line.text for line in result.synced_lines] == ["Ciao", "Addio"]


def test_documents_are_batched_by_fifteen_lines():
    lines = [LyricsLine(index * 1000, f"line {index}") for index in range(31)]
    client = google_client(lambda query: query)
    translator = Translator(client)

    translator.translate_lyrics(Lyrics(synced_lines=lines), "it")

    assert len(client.calls) == 3
    assert [call[1]["q"].count("\n") + 1 for call in client.calls] == [15, 15, 1]


def test_the_detected_language_equal_to_the_target_leaves_the_text_alone():
    translator = Translator(google_client(lambda query: "TRADOTTO", detected="it"))

    result = translator.translate_lyrics(
        Lyrics(synced_lines=[LyricsLine(0, "Hello")]), "it-IT"
    )

    assert result.synced_lines == [LyricsLine(0, "Hello")]


def test_duplicate_timestamps_skip_the_document_mode():
    client = google_client(_words)
    translator = Translator(client)

    result = translator.translate_lyrics(
        Lyrics(synced_lines=[LyricsLine(0, "Hello"), LyricsLine(0, "Goodbye")]), "it"
    )

    assert [line.text for line in result.synced_lines] == ["Ciao", "Addio"]
    assert all("[" not in call[1]["q"] for call in client.calls)


def test_a_translation_is_cached_per_text_and_language():
    client = google_client(_words)
    translator = Translator(client)
    lyrics = Lyrics(synced_lines=[LyricsLine(0, "Hello")])

    translator.translate_lyrics(lyrics, "it")
    translator.translate_lyrics(lyrics, "it")

    assert len(client.calls) == 1


def test_an_empty_translation_is_an_error():
    translator = Translator(google_client(lambda query: ""))

    with pytest.raises(InternalError):
        translator.translate_lyrics(
            Lyrics(synced_lines=[LyricsLine(0, "Hello")]), "it"
        )


def test_plain_text_keeps_its_blank_lines():
    translator = Translator(google_client(_words))

    result = translator.translate_lyrics(Lyrics(plain_text="Hello\n\nGoodbye"), "it")

    assert result.plain_text == "Ciao\n\nAddio"
    assert result.synced_lines == []


def test_plain_text_with_a_lost_line_falls_back_to_line_by_line():
    def merged(query):
        return "Ciao Addio" if "\n" in query else _words(query)

    translator = Translator(google_client(merged))

    result = translator.translate_lyrics(Lyrics(plain_text="Hello\nGoodbye"), "it")

    assert result.plain_text == "Ciao\nAddio"


def test_a_malformed_answer_is_a_transport_error():
    translator = Translator(StubClient(lambda url, params: [None, None, "auto"]))

    with pytest.raises(TransportError):
        translator.translate_lyrics(
            Lyrics(synced_lines=[LyricsLine(0, "Hello")]), "it"
        )


def test_nothing_to_translate_makes_no_call():
    client = google_client(_words)
    translator = Translator(client)

    assert translator.translate_lyrics(Lyrics(instrumental=True), "it") == Lyrics(
        instrumental=True
    )
    assert client.calls == []


def test_a_target_language_is_required():
    translator = Translator(google_client(_words))

    with pytest.raises(InvalidArgumentError):
        translator.translate_lyrics(Lyrics(synced_lines=[LyricsLine(0, "Hello")]), " ")
