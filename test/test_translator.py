"""Translation: whole-song block alignment, structure verification and fallback."""

import re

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
        "q": "Hello",
    }


def test_the_timestamped_lrc_document_is_no_longer_sent():
    client = google_client(_words)
    translator = Translator(client)

    result = translator.translate_lyrics(
        Lyrics(synced_lines=[LyricsLine(0, "Hello"), LyricsLine(1000, "Goodbye")]), "it"
    )

    query = client.calls[0][1]["q"]
    assert query == "Hello\nGoodbye"
    assert not re.search(r"\[\d{1,3}:\d{2}", query)
    assert [line.text for line in result.synced_lines] == ["Ciao", "Addio"]


HOLA_LINES = [
    "I say hola, hola",
    "Ciao, come stai?",
    "I say goodbye",
    "",
    "Non so dove andare",
    "Hold me tonight",
]
HOLA_ITALIAN = [
    "Dico hola, hola",
    "Ciao, come stai?",
    "Dico addio",
    "",
    "Non so dove andare",
    "Stringimi stanotte",
]


def test_hola_bilingual_song_is_translated_as_a_whole_block():
    def answer(url, params):
        query = params["q"]
        if re.search(r"\[\d{1,3}:\d{2}", query):
            # Measured provider behaviour (15/12): one detection per request; the
            # timestamped mixed-language document is detected as the target and returned
            # unchanged. The old LRC payload therefore left the English lines English.
            return [[query, "it"]]
        return [["\n".join(HOLA_ITALIAN), "en"]]

    client = StubClient(answer)
    translator = Translator(client)
    lines = [LyricsLine(index * 1000, text) for index, text in enumerate(HOLA_LINES)]

    result = translator.translate_lyrics(Lyrics(synced_lines=lines), "it")

    assert [line.time_ms for line in result.synced_lines] == [
        index * 1000 for index in range(len(HOLA_LINES))
    ]
    assert [line.text for line in result.synced_lines] == HOLA_ITALIAN
    assert len(client.calls) == 1
    assert client.calls[0][1]["q"] == "\n".join(HOLA_LINES)
    assert not re.search(r"\[\d{1,3}:\d{2}", client.calls[0][1]["q"])


def test_a_merged_line_falls_back_to_line_by_line():
    def merged(query):
        return "Ciao Addio" if "\n" in query else _words(query)

    translator = Translator(google_client(merged))

    result = translator.translate_lyrics(
        Lyrics(synced_lines=[LyricsLine(0, "Hello"), LyricsLine(1000, "Goodbye")]), "it"
    )

    assert [line.time_ms for line in result.synced_lines] == [0, 1000]
    assert [line.text for line in result.synced_lines] == ["Ciao", "Addio"]


def test_a_changed_blank_line_structure_falls_back_to_line_by_line():
    def collapsed(query):
        return "Ciao\nAddio" if "\n\n" in query else _words(query)

    translator = Translator(google_client(collapsed))

    result = translator.translate_lyrics(
        Lyrics(
            synced_lines=[
                LyricsLine(0, "Hello"),
                LyricsLine(1000, ""),
                LyricsLine(2000, "Goodbye"),
            ]
        ),
        "it",
    )

    assert [line.time_ms for line in result.synced_lines] == [0, 1000, 2000]
    assert [line.text for line in result.synced_lines] == ["Ciao", "", "Addio"]


def _trimming_endpoint(responder=_words):
    def answer(url, params):
        # Measured provider behaviour: leading/trailing newlines are truncated, internal
        # blank lines survive.
        return [[responder(params["q"].strip("\n")), "en"]]

    return StubClient(answer)


def test_a_trailing_blank_line_is_stripped_and_restored_in_one_request():
    client = _trimming_endpoint()
    texts = ["Hello", "Goodbye", ""]
    lines = [LyricsLine(index * 1000, text) for index, text in enumerate(texts)]

    result = Translator(client).translate_lyrics(Lyrics(synced_lines=lines), "it")

    assert len(client.calls) == 1
    assert client.calls[0][1]["q"] == "Hello\nGoodbye"
    assert [line.text for line in result.synced_lines] == ["Ciao", "Addio", ""]
    assert [line.time_ms for line in result.synced_lines] == [0, 1000, 2000]


def test_leading_blank_lines_are_stripped_and_restored_in_one_request():
    client = _trimming_endpoint()
    texts = ["", "", "Hello", "Goodbye"]
    lines = [LyricsLine(index * 1000, text) for index, text in enumerate(texts)]

    result = Translator(client).translate_lyrics(Lyrics(synced_lines=lines), "it")

    assert len(client.calls) == 1
    assert client.calls[0][1]["q"] == "Hello\nGoodbye"
    assert [line.text for line in result.synced_lines] == ["", "", "Ciao", "Addio"]


def test_internal_blank_lines_survive_the_block_request():
    client = _trimming_endpoint()
    texts = ["Hello", "", "Goodbye"]
    lines = [LyricsLine(index * 1000, text) for index, text in enumerate(texts)]

    result = Translator(client).translate_lyrics(Lyrics(synced_lines=lines), "it")

    assert len(client.calls) == 1
    assert client.calls[0][1]["q"] == "Hello\n\nGoodbye"
    assert [line.text for line in result.synced_lines] == ["Ciao", "", "Addio"]


def test_a_broken_core_with_edge_blanks_falls_back_to_line_by_line():
    def endpoint(url, params):
        query = params["q"]
        return [["Ciao Addio" if "\n" in query else _words(query), "en"]]

    client = StubClient(endpoint)
    texts = ["", "Hello", "Goodbye", ""]
    lines = [LyricsLine(index * 1000, text) for index, text in enumerate(texts)]

    result = Translator(client).translate_lyrics(Lyrics(synced_lines=lines), "it")

    assert [line.text for line in result.synced_lines] == ["", "Ciao", "Addio", ""]
    assert [line.time_ms for line in result.synced_lines] == [0, 1000, 2000, 3000]
    assert len(client.calls) == 3


def test_plain_text_with_internal_blanks_is_one_request():
    client = google_client(_words)

    result = Translator(client).translate_lyrics(
        Lyrics(plain_text="Hello\n\nGoodbye"), "it"
    )

    assert result.plain_text == "Ciao\n\nAddio"
    assert len(client.calls) == 1
    assert client.calls[0][1]["q"] == "Hello\n\nGoodbye"


def test_the_whole_song_is_translated_in_one_request():
    lines = [LyricsLine(index * 1000, f"line {index}") for index in range(31)]
    client = google_client(lambda query: query)
    translator = Translator(client)

    translator.translate_lyrics(Lyrics(synced_lines=lines), "it")

    assert len(client.calls) == 1
    assert client.calls[0][1]["q"] == "\n".join(line.text for line in lines)


def test_the_detected_language_equal_to_the_target_leaves_the_text_alone():
    translator = Translator(google_client(lambda query: "TRADOTTO", detected="it"))

    result = translator.translate_lyrics(
        Lyrics(synced_lines=[LyricsLine(0, "Hello")]), "it-IT"
    )

    assert result.synced_lines == [LyricsLine(0, "Hello")]


def test_duplicate_timestamps_keep_their_positions():
    client = google_client(_words)
    translator = Translator(client)

    result = translator.translate_lyrics(
        Lyrics(synced_lines=[LyricsLine(0, "Hello"), LyricsLine(0, "Goodbye")]), "it"
    )

    assert [line.text for line in result.synced_lines] == ["Ciao", "Addio"]
    assert [line.time_ms for line in result.synced_lines] == [0, 0]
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
