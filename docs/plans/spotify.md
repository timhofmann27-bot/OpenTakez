# Plan: Spotify support

Three vertical slices, one PR each. The web app and the Android app already know the
"spotify" platform name and brand color, so all the work is in the backend.

**Spike results (slice 1).** The embed pages for all three link types are real Next.js
pages whose `<script id="__NEXT_DATA__">` carries the entity as JSON:

- `open.spotify.com/embed/track/<id>`: title, artists, `duration` in **milliseconds**,
  cover in `visualIdentity.image[]` (several sizes, on `image-cdn-*.spotifycdn.com`).
- `/embed/album/<id>` and `/embed/playlist/<id>`: same shell plus `trackList[]`
  (`title`, `subtitle` = artists, `duration` ms). Deleted content serves an empty shell
  that reads "Page not found".
- Playlists work through the embed page too (RapCaviar: 50 tracks). The old
  `spotify.link` shortener follows no 3xx redirect, so it stays unsupported for now.

## Slice 1: metadata provider (resolve only) — DONE in this PR

- `backend/app/providers/spotify.py`: a `SpotifyProvider` implementing the provider
  protocol. `supports()` accepts https URLs on `spotify.com` whose path names
  `/track|album|playlist/<22-char id>` (intl prefix, trailing share part and query okay).
  `resolve()` fetches the embed page and parses the JSON above; unknown structures and
  deleted links fail with a clear `ProviderError`.
  `MediaInfo`: platform "spotify", kind AUDIO, uploader = artists (albums: `subtitle`),
  largest cover limited to `spotifycdn.com` via `trusted_thumbnail`, duration in seconds,
  `item_count`/`total_items` for collections. `download()` raises a clear
  `ProviderError`; the PWA already displays these as job errors.
- Registered **first** in `default_providers`, so Spotify links never reach yt-dlp's
  generic extractor (`allowed_extractors` also blocks it; defense in depth).
- New setting `spotify_embed_timeout` (default 15 s), like `gallery_dl_timeout`.
- Tests: fixture-based units in `backend/tests/test_spotify.py` plus two `slow` live
  tests in `test_real_downloads.py`.
- Note: the Android app routes links itself (`core/Platforms.kt`); until Spotify is
  added there (a later slice), it answers "not supported" for Spotify links even after
  this lands. The PWA and server mode work immediately.

## Slice 2: matching (find the recording on YouTube Music)

- New pure module `backend/app/providers/match.py`: title normalization, candidate
  scoring by title similarity + artist match + duration delta (about ±5 s), threshold
  gate on top. A wrong, barely fitting match is worse than a failure.
- `SpotifyProvider.resolve()` searches YouTube Music with yt-dlp (`ytsearch`, extractor
  `youtube`) through an internal `YtDlpProvider`, then picks the best candidate from
  Spotify's metadata. `MediaInfo.url` becomes the video URL; platform, title and uploader
  stay Spotify so the apps keep showing "Spotify".
- `download()` delegates to the internal `YtDlpProvider` (audio options), forwarding
  progress and cancellation. Playlists match per item; `max_playlist_items` applies.
- Matched-video IDs are cached per Spotify ID to avoid re-searching downloads that
  resolve right after.

## Slice 3: tagging and cover

- After a successful download, rewrite tags from Spotify metadata: title, artists, album,
  track number, and embed the Spotify cover. Prefer `mutagen` over raw ffmpeg invocations
  (new dependency, but safe tag rewriting without re-encoding).
- Rename the file to the Spotify title after tagging. History, ZIP and both apps need no
  changes (same API contract).

## Risks

- Embed page JSON may change: freeze a real fixture, fail closed otherwise.
- Matcher quality on compilations and remasters: strict threshold, explainable errors.
- Embed fetches need a socket timeout; follow the same pattern ytdlp uses.

## Optional later

- Instance owners may supply their own Spotify API credentials for more reliable metadata
  (long playlists). Explicitly optional.
