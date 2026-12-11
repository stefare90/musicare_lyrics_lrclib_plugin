"""LRCLIB lookups: the exact match first, one bounded search as the fallback.

What the provider says and what is not an error are two separate things here: a 404 from
``/api/get`` only means "no exact match", so one ``/api/search`` pass is tried; finding
nothing is data (``None``), while a failure after the client's own retries is raised.
"""

from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, Optional

from musicare_lyrics_plugin_sdk import LyricsQuery, NotFoundError, TransportError
from musicare_plugin_http import HttpClient

API_BASE = "https://lrclib.net/api"
# LRCLIB matches the duration within ±2 s and rejects values outside 1..3600 s.
DURATION_TOLERANCE_S = 2.0
SEARCH_LIMIT = 20
CACHE_SIZE = 32
# One request per second per host: far below LRCLIB's ~45/min, and it never bursts.
LRCLIB_RATE_LIMITS = {"lrclib.net": 1.0}


@dataclass(frozen=True)
class LrclibRecord:
    """The three facts a record carries; both texts may be empty (instrumental)."""

    synced: str
    plain: str
    instrumental: bool

    @classmethod
    def from_payload(cls, payload: Any) -> "LrclibRecord":
        if not isinstance(payload, dict):
            raise TransportError("LRCLIB answered a non-object record")
        instrumental = payload.get("instrumental")
        if instrumental is None:
            instrumental = False
        elif not isinstance(instrumental, bool):
            raise TransportError("LRCLIB answered a non-boolean 'instrumental'")
        return cls(
            synced=_text(payload, "syncedLyrics"),
            plain=_text(payload, "plainLyrics"),
            instrumental=instrumental,
        )


class LrclibService:
    def __init__(self, client: HttpClient) -> None:
        self._client = client
        self._cache: "OrderedDict[tuple, Optional[LrclibRecord]]" = OrderedDict()

    def get(self, query: LyricsQuery) -> Optional[LrclibRecord]:
        key = (query.track_name, query.artist_name, query.album_name, query.duration_ms)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]

        record = self._fetch(query)
        self._cache[key] = record
        while len(self._cache) > CACHE_SIZE:
            self._cache.popitem(last=False)
        return record

    def _fetch(self, query: LyricsQuery) -> Optional[LrclibRecord]:
        try:
            payload = self._client.get_json(f"{API_BASE}/get", params=_params(query))
        except NotFoundError:
            return self._search(query)
        return LrclibRecord.from_payload(payload)

    def _search(self, query: LyricsQuery) -> Optional[LrclibRecord]:
        try:
            payload = self._client.get_json(
                f"{API_BASE}/search",
                params={
                    "track_name": query.track_name,
                    "artist_name": query.artist_name,
                },
            )
        except NotFoundError:
            return None
        if not isinstance(payload, list):
            raise TransportError("LRCLIB search answered a non-list body")

        # One page, no pagination: the provider already ranks by relevance.
        for entry in payload[:SEARCH_LIMIT]:
            if not isinstance(entry, dict) or not _within_tolerance(entry, query.duration_ms):
                continue
            record = LrclibRecord.from_payload(entry)
            if record.instrumental or record.synced or record.plain:
                return record
        return None


def _text(payload: Dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TransportError(f"LRCLIB answered a non-string '{key}'")
    return value


def _within_tolerance(entry: Dict[str, Any], duration_ms: int) -> bool:
    if duration_ms <= 0:
        # The host does not know the duration: accept the provider's best-ranked match.
        return True
    value = entry.get("duration")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return abs(float(value) - duration_ms / 1000.0) <= DURATION_TOLERANCE_S


def _params(query: LyricsQuery) -> Dict[str, Any]:
    params: Dict[str, Any] = {
        "track_name": query.track_name,
        "artist_name": query.artist_name,
    }
    if query.album_name:
        params["album_name"] = query.album_name
    # Half-up: a track 354.6 s long is asked for as 355, never silently floored.
    seconds = (query.duration_ms + 500) // 1000
    if 1 <= seconds <= 3600:
        params["duration"] = seconds
    return params
