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
- Note (outdated once slice 4 lands): the Android app routes links itself
  (`core/Platforms.kt`); until Spotify is added there, it answers "not supported" for Spotify
  links even after this lands. The PWA and server mode work immediately.

## Slice 4: Android routing — DONE

- `android/app/.../core/Platforms.kt` learns the sixth platform `spotify`
  (`spotify.com`, thumbnails on `spotifycdn.com`). `PlatformChip` names it "Spotify" already.
- `RoutingPolicy.needsServer(url)` covers photo posts **and** Spotify links: with a configured
  server Spotify goes to `Engine.SERVER` (device matching would need the whole match engine
  on the phone); without a server the resolve reports `EngineError.NeedsServer`.
- The NeedsServer wording becomes "Photos, carousels, and Spotify links need your own server"
  (en + de). Tests: `PlatformsTest`, `RoutingPolicyTest`, `MessagesTest` follow along.

## Risks

## Slice 2: matching (find the recording on YouTube Music) — DONE

- Pure module `backend/app/providers/match.py`: normalized weighted scoring — title 0.5,
  artist 0.2, duration 0.3 (±5 s window) — with a 0.75 threshold: a wrong, barely
  fitting match is worse than a failure. Artists are checked against channel name and
  title tokens.
- `SpotifyProvider.resolve()` searches yt-dlp `ytsearch` restricted to the YouTube
  extractors, then picks the best candidate. `MediaInfo.url` becomes the video URL;
  platform, title and uploader stay Spotify so the apps keep showing "Spotify".
- `download()` delegates to an internal `YtDlpProvider` (audio options), forwarding
  progress and cancellation. Collections match per item; `max_playlist_items` applies;
  one failed entry raises the job's `skipped` count, all-or-nothing stays otherwise.
- Matched video IDs are cached per Spotify ID (300 s TTL, 32 entries) so resolve and
  download search only once.
- Fixture tests `test_match.py` + `test_spotify.py` with the frozen embed-page structures
  (a fake `fake_youtube` double), slow live tests for track, album, playlist.

## Slice 3: tagging and cover — DONE

- New module `backend/app/providers/tagging.py` on **mutagen** (no ffmpeg re-encode):
  mp3 gets ID3 (v2.3, the playable-everywhere version; headerless files get a fresh tag),
  m4a gets MP4 tags. Title and artists replaced, album written only when known, track
  number only for albums (`3/17`), cover embedded as JPEG/PNG by magic-byte detection.
- Track embed pages carry no album name, so none is invented; playlists are not albums,
  so their title stays out of the tags (only the `skipped` check distinguishes them).
- The cover URL is fetched once per link (bounded 4 MB read, host already limited to
  `spotifycdn.com` by `trusted_thumbnail`-guaranteed URLs); failures and unknown format
  skip the artwork instead of failing the download.
- Every finished file is renamed after its Spotify entry: `01 | Firestarter.mp3` for
  collections, `Firestarter.mp3` for single tracks. Windows-forbidden characters are
  stripped, reserved device names prefixed, duplicate names numbered instead of merged.
- history, ZIP and both apps need no changes (same API contract, different file names).
- Tests: `test_tagging.py` scales real one-second sine mp3/m4a via ffmpeg; provider
  tests assert names and ID3 content on the fake doubles; the live slow test now reads
  the tag back from a real download.

## Risks

- Embed page JSON may change: freeze a real fixture, fail closed otherwise.
- Matcher quality on compilations and remasters: strict threshold, explainable errors.
- Embed fetches need a socket timeout; follow the same pattern ytdlp uses.

## Optional later

- Instance owners may supply their own Spotify API credentials for more reliable metadata
  (long playlists). Explicitly optional.
