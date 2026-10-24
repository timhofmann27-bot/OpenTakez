# Roadmap

What OpenTakez does today, what comes next, and what is planned. Plans change; issues and pull
requests are welcome.

## Done

| Milestone | Summary |
| --- | --- |
| M0 | Project skeleton: FastAPI backend serving a React + Vite PWA, one Docker image with ffmpeg and Deno, CI. |
| M1 | Backend core: YouTube and SoundCloud via yt-dlp, URL allowlist, in-memory jobs with progress events, token auth. |
| M2 | PWA: paste or share a link, format picker, live progress, history, settings, Android share target; security hardening (generated token, limits, CSP, log redaction). |
| M3 | TikTok, Instagram, Facebook; photo posts via gallery-dl; playlists and carousels with ZIP; cookie upload for logged-in content. |
| M5 | Release 1.0: download tickets instead of the token in URLs, rate limits and login lockout, allowed hosts, read-only container, multi-arch images on GHCR (amd64, arm64), Dependabot, self-hosting docs. |
| M6 | Release 1.1: native Android app (Kotlin, Jetpack Compose) that downloads on the phone with yt-dlp and ffmpeg, or sends the link to your own server; share target, queue, history, in-app yt-dlp updates; signed per-ABI APKs on GitHub Releases. See the [Android guide](android.md). |

See the [changelog](../CHANGELOG.md) for details.

## Later: F-Droid

An [F-Droid](https://f-droid.org) listing, once the app has settled. It needs a reproducible
build setup and a review of the bundled binaries (yt-dlp, Python, ffmpeg).

## Planned: Spotify on Android

Spotify support is implemented on the backend (unreleased; see the [changelog](../CHANGELOG.md)):
tracks, albums, and playlists download **without taking any audio from Spotify** — the metadata
comes from the public embed pages (no account or API key), the recording is matched on YouTube
Music and tagged with the Spotify metadata and cover. See the
[plan](plans/spotify.md) for the details.

The Android app answers "not supported" for Spotify links so far. It routes links itself
(`core/Platforms.kt`), and matching only runs on the server, so Spotify links will use the
server engine instead of downloading on the phone.

**Why not API-first.** Since February 2026, Spotify's Web API is much harder to use for a
self-hosted project
([Spotify's migration guide](https://developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide)):

- Apps in development mode require the app owner to have Spotify Premium.
- Development mode is limited to one client ID and five users.
- Several metadata endpoints were removed, and client-credentials access to metadata is being
  phased out.

Requiring every self-hoster to register an app, pay for Premium, and accept those limits would
make Spotify support useless for most people, so public embed metadata is the default.

**No DRM circumvention, ever.** OpenTakez will never decrypt or record Spotify streams or work
around any other technical protection measure. See the [DISCLAIMER](../DISCLAIMER.md).

## Other ideas

Not scheduled; contributions welcome.

- Per-user tokens (with names, so they can be revoked one by one) instead of one shared token.
- Notifications when a download finishes (Web Push).
- Persist jobs across restarts.
- More platforms that yt-dlp or gallery-dl already support (X/Twitter, Reddit, Vimeo, Bandcamp).
- Subtitles and chapter metadata.
