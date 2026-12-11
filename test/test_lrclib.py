"""LRCLIB lookups: exact match, bounded search, errors and the session cache."""

import json
from pathlib import Path

import pytest

from musicare_lyrics_plugin_sdk import (
    LyricsQuery,
    NotFoundError,
    RateLimitedError,
    TransportError,
)
from musicare_plugin_http import HttpStatusError

from src.service.lrclib import LrclibService
from test._stubs import StubClient

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _query(**overrides):
    values = {
        "track_name": "Bohemian Rhapsody",
        "artist_name": "Queen",
        "album_name": "",
        "duration_ms": 355_000,
    }
    values.update(overrides)
    return LyricsQuery(**values)


def _service(handler):
    client = StubClient(handler)
    return LrclibService(client), client


def test_returns_the_synced_and_plain_lyrics():
    payload = _fixture("lrclib_get_synced.json")
    service, _ = _service(lambda url, params: payload)

    record = service.get(_query())

    assert record.instrumental is False
    assert record.synced.startswith("[00:00.05] Is this the real life?")
    assert "Is this the real life?" in record.plain


def test_plain_only_record():
    service, _ = _service(
        lambda url, params: {"syncedLyrics": None, "plainLyrics": "just text"}
    )

    record = service.get(_query())

    assert record.synced == ""
    assert record.plain == "just text"


def test_instrumental_is_a_fact():
    service, _ = _service(lambda url, params: _fixture("lrclib_get_instrumental.json"))

    record = service.get(_query(track_name="YYZ", artist_name="Rush"))

    assert record.instrumental is True
    assert record.synced == "" and record.plain == ""


def test_a_404_falls_back_to_one_search_and_no_match_is_data():
    calls = []

    def handler(url, params):
        calls.append(url)
        if url.endswith("/get"):
            raise NotFoundError("no exact match")
        return []

    service, _ = _service(handler)

    assert service.get(_query()) is None
    assert len(calls) == 2 and calls[1].endswith("/search")


def test_duration_is_rounded_half_up_and_sent_in_seconds():
    _, client = _service(lambda url, params: _fixture("lrclib_get_synced.json"))

    LrclibService(client).get(_query(duration_ms=354_600))

    assert client.calls[0][1]["duration"] == 355


def test_duration_is_omitted_when_unknown():
    _, client = _service(lambda url, params: _fixture("lrclib_get_synced.json"))

    LrclibService(client).get(_query(duration_ms=0))

    assert "duration" not in client.calls[0][1]


def test_album_is_sent_only_when_present():
    _, client = _service(lambda url, params: _fixture("lrclib_get_synced.json"))

    LrclibService(client).get(_query())
    LrclibService(client).get(_query(album_name="A Night At The Opera"))

    assert "album_name" not in client.calls[0][1]
    assert client.calls[1][1]["album_name"] == "A Night At The Opera"


def test_search_accepts_a_match_within_two_seconds():
    payload = _fixture("lrclib_search.json")

    def handler(url, params):
        if url.endswith("/get"):
            raise NotFoundError("no exact match")
        return payload

    service, _ = _service(handler)

    # The fixture's first two entries last 355 s; the requested track lasts 354 s.
    record = service.get(_query(duration_ms=354_000))

    assert record is not None
    assert "real life" in record.synced


def test_search_rejects_a_match_outside_the_tolerance():
    payload = [dict(entry, duration=362.0) for entry in _fixture("lrclib_search.json")]

    def handler(url, params):
        if url.endswith("/get"):
            raise NotFoundError("no exact match")
        return payload

    service, _ = _service(handler)

    assert service.get(_query(duration_ms=354_000)) is None


def test_search_skips_a_candidate_without_lyrics():
    entries = [
        {"duration": 354.0, "syncedLyrics": None, "plainLyrics": None, "instrumental": False},
        {"duration": 355.0, "syncedLyrics": "[00:01.00]found", "plainLyrics": None, "instrumental": False},
    ]

    def handler(url, params):
        if url.endswith("/get"):
            raise NotFoundError("no exact match")
        return entries

    service, _ = _service(handler)

    record = service.get(_query(duration_ms=354_000))

    assert record.synced == "[00:01.00]found"


def test_rate_limited_after_the_client_retries_is_not_swallowed():
    def handler(url, params):
        raise RateLimitedError("slow down", retryable=True)

    service, _ = _service(handler)

    with pytest.raises(RateLimitedError):
        service.get(_query())


def test_a_server_error_surfaces_as_a_transport_error():
    def handler(url, params):
        raise HttpStatusError(500, url, "boom")

    service, _ = _service(handler)

    with pytest.raises(TransportError):
        service.get(_query())


@pytest.mark.parametrize(
    "payload",
    [
        ["not", "a", "record"],
        {"syncedLyrics": 5},
        {"instrumental": "yes"},
    ],
)
def test_a_malformed_body_is_a_transport_error(payload):
    service, _ = _service(lambda url, params: payload)

    with pytest.raises(TransportError):
        service.get(_query())


def test_a_failure_is_not_cached():
    attempts = []

    def handler(url, params):
        attempts.append(url)
        if len(attempts) == 1:
            raise TransportError("temporary")
        return _fixture("lrclib_get_synced.json")

    service, _ = _service(handler)

    with pytest.raises(TransportError):
        service.get(_query())
    assert service.get(_query()) is not None
    assert len(attempts) == 2


def test_a_second_call_is_served_from_the_cache():
    service, client = _service(lambda url, params: _fixture("lrclib_get_synced.json"))

    service.get(_query())
    service.get(_query())

    assert len(client.calls) == 1
