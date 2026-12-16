# LRCLIB Lyrics Plugin

Official MusicAre **lyrics** plugin, written in **100% Pure-Python**. It implements the
`musicare_lyrics_plugin_sdk` contract (`pluginSdkVersion 1.0.0`) and is loaded by the
MusicAre lyrics runtime (`musicare_plugin_sdk`).

Providers: **LRCLIB** (`https://lrclib.net/api`, no key, no account) for synchronized and
plain lyrics, and **Google's unofficial translate endpoint** for on-demand translation.

Lyrics is its own plugin type, not a metadata domain: LRCLIB and the translator are not
MusicBrainz, the metadata contract stays at `8.0.0`, and the slot is **optional** in the
app (an app with no lyrics plugin keeps working and answers `unsupported`).

## License

**GPL-3.0-only** (see [`LICENSE`](LICENSE)): free and open source, commercial use is
allowed, and anyone distributing the plugin or modified versions must publish the source
under the same license.

## Requirements

- **100% Pure-Python**: no native extension (`.so`, `.pyd`, `.dylib`, `.dll`) and no
  dependency with compiled parts. The only runtime dependency is **`certifi`** — pure
  Python, vendored into `plugin.zip`: the CPython embedded in the Android app ships no CA
  store, so without it HTTPS fails with `CERTIFICATE_VERIFY_FAILED`.
- `pluginSdkVersion: 1.0.0`, the lyrics contract version. The manifest and the installed
  SDK must agree; the offline suite fails on any drift.
- No authentication: the slot has no account, so the runtime answers `unsupported` on
  `auth.*`. That is the expected behaviour, not a defect.

## Layout

```text
plugin.json          # manifest (id, packageId, type: "lyrics", version, pluginSdkVersion)
src/
├── main.py          # get_plugin() factory, called by the runtime
├── plugin.py        # wiring: one HTTP client per provider policy
├── shared/
│   └── lrc.py       # parse/format LRC (the provider's format, not the contract's)
├── service/
│   ├── lrclib.py    # /api/get, one bounded /api/search fallback, session cache
│   └── translator.py# unofficial Google endpoint, whole-song block + structure check
└── segments/
    └── lyrics.py    # ILyrics: get_lyrics, translate, languages
test/                # pytest suite (offline by default, live tests behind -m live)
```

## Contract coverage

| Method | Status |
| --- | --- |
| `lyrics.get_lyrics(query)` | implemented against LRCLIB (exact match, then one search) |
| `lyrics.translate(lyrics, target_language)` | implemented (stateless, same shape, timestamps preserved) |
| `lyrics.languages()` | implemented (curated BCP-47 list, see below) |
| `auth.*` | not implemented: answers `unsupported` |

### Semantics the implementation relies on

- `Lyrics` carries **three independent facts and no invariant**: `syncedLyrics` becomes
  `synced_lines` through `parse_lrc`, `plainLyrics` becomes `plain_text`, `instrumental`
  is passed through. Both representations may be populated (LRCLIB returns both); the
  host chooses.
- A **404 from `/api/get` is data**, not a failure: the plugin tries one `/api/search`
  and, finding nothing acceptable, answers all empty with `instrumental: false`. A failure
  after the client's retries (429, 5xx, transport, malformed body) is a typed error and is
  **never** turned into "no lyrics".
- `instrumental: true` is the separate fact "no vocal lyrics"; LRCLIB sends `null` for
  both texts in that case.
- `synced_lines` are ordered by `time_ms` (stable ties), `time_ms` is never negative, and a
  timed line may have **empty text** — LRCLIB writes pauses and stanza breaks that way.
- A line without a timestamp is not representable and is dropped (non-empty prose
  included); metadata tags (`[ar:]`, `[ti:]`, `[offset:]`, …) are not lyrics.
- With several markers on one line, the text is repeated at each start.

### LRC parsing

`src/shared/lrc.py` accepts `[mm:ss.xx]` and `[mm:ss.xxx]` (and one-digit fractions, read as
tenths), several markers per line, a global `[offset:]` (applied wherever it appears) and
dirty input (BOM, CRLF, stray spaces). It drops malformed markers (`[00:60.00]`,
`[aa:bb.cc]`), untimed lines, and lines a negative offset would place before zero.
`format_lrc` renders back with millisecond precision, so a round trip is lossless.

## LRCLIB

- `GET /api/get?track_name&artist_name[&album_name][&duration]`: `album_name` only when the
  host knows it; `duration` is the rounded **seconds** value (half-up) and is omitted when
  the duration is unknown (LRCLIB wants 1–3600 s).
- On 404, **one** `GET /api/search?track_name&artist_name`: at most 20 results, no
  pagination. A candidate is accepted when its duration is within **±2 s** of the query and
  it actually carries lyrics (or is instrumental); when the host does not know the
  duration, the provider's best-ranked candidate with lyrics wins.
- Provider etiquette: one request per second per host and an identifying `User-Agent`
  (`MusicAreLyricsLRCLIB/<version> ( <repository> )`).
- A session cache (32 signatures) answers a repeated lookup without a request. Failures are
  never cached, so a retry really re-queries.

## Translation (unofficial, on request)

The endpoint is **Google's unofficial** `clients5.google.com/translate_a/t`
(`client=dict-chrome-ex`, `sl=auto`): it needs no key and it is the one that works from this
client. `translate_a/single` (`client=gtx`) answers **429** to the platform's Python TLS
stack (curl gets 200 with the same headers), so it is not used. Both are the same engine,
and neither is an API: **it can change, throttle or disappear at any time**. The plugin
surfaces a 429 as `rate_limited` (retryable) and a broken answer as `transport_error`; it
never invents a translation.

How alignment is kept:

1. only the representation the host shows is translated (the synchronized lines when there
   are any, otherwise the plain text); the other is returned untouched;
2. the **whole text travels as plain lines, without LRC markers or timestamps**, in **one
   request per song**. Leading and trailing blank lines are stripped before sending and
   restored afterwards, because the endpoint truncates edge newlines while preserving
   internal blank lines. Timestamps are never sent: the endpoint detects one language per
   request, and a timestamped mixed-language LRC document makes it detect the target
   language and return the block unchanged;
3. the answer must keep the **same line structure** as the non-blank core sent (line count
   and internal blank positions); only then is it realigned 1:1 to the original `time_ms`.
   A merged, split or shifted line degrades **that song** to the existing line-by-line
   translation; if a line still comes back empty, the call fails with `internal`. A
   shortened or realigned result is never returned;
4. when the detected language equals the target, the text is left unchanged;
5. results are cached in memory per `(text, target)`.

`languages()` currently advertises `ar, cs, da, de, el, en, es, fi, fr, hi, hu, id, it, ja,
ko, nb, nl, pl, pt, ro, ru, sv, th, tr, uk, vi, zh`.

## Error policy and provider etiquette

| Outcome | Wire result |
| --- | --- |
| no exact match and no acceptable search result | empty `Lyrics` (data) |
| instrumental track | `Lyrics(instrumental=True)` (data) |
| 429 after the client's retries | `rate_limited` |
| 5xx / transport / malformed body | `transport_error` |
| translation that cannot keep the timestamps | `transport_error` / `internal` |
| `auth.*` | `unsupported` |

One request per second per host, `Retry-After` honoured by the shared client, no parallel
requests on the same host, no extra retries in the plugin (the client retries 3 times for
LRCLIB and 2 for the translator).

## Limits and non-goals

- No disk cache: the session cache lives in memory and dies with the process.
- No translation offline and no separate `translator` plugin type (a future, additive
  contract if another provider is needed).
- No manual lyrics search or automatic-lyrics preference (host concerns).
- LRCLIB duration matching is the provider's ±2 s, not an exact match; the search fallback
  is one page of 20 with no pagination.
- Word-level synchronization and `end_ms` are deliberately absent from the contract.

## Testing

```bash
# 1. environment (Python 3.10+)
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt

# 2. offline suite: HTTP is mocked, no network
.venv/bin/python -m pytest -q

# 3. live suite: real LRCLIB and the real translate endpoint (opt-in)
.venv/bin/python -m pytest -q -m live
```

The offline fixtures are **real LRCLIB responses** (`test/fixtures/`). The live translation
test skips when the unofficial endpoint throttles the runner's IP: that is a retryable
provider answer, not a plugin failure. Lethal mutations checked by hand: mapping a 404 to an
error, reintroducing the timestamped LRC payload, skipping the line-count/structure check,
and dropping `time_ms` in the translation — each one turns the suite red.

## Packaging

```bash
# validates the manifest, audits Pure-Python, writes plugin.zip
.venv/bin/musicare-build

# the archive must carry the manifest at its root
unzip -p plugin.zip plugin.json
```

`plugin.zip` is git-ignored and published as a GitHub release asset. The SDK and the builder
are development dependencies: the SDK is provided by the host staging and is never vendored.
