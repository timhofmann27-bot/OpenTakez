# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Any site: links beyond the built-in platforms (YouTube, TikTok, Instagram, Facebook,
  SoundCloud, Spotify) are downloaded with yt-dlp's full extractor set, including its generic
  extractor — on the server and on the device. On the server, internal addresses (localhost,
  LAN, IP ranges) and ports are still refused, and photo posts and Spotify links still need
  the server.
- X (Twitter): videos and photo posts from public posts. Photo posts need the server.
  Protected and age-restricted posts work with a login (Settings → Logins).
- Spotify links: a link to a Spotify track, album, or playlist downloads **without taking any
  audio from Spotify**. The server reads the public embed-page metadata (no account or API
  key), matches the recording on YouTube Music by title, artists, and duration, and tags the
  file with the Spotify metadata and cover. Collections download entry by entry with a
  `skipped` count for entries that find no recording, and every file is renamed after its
  entry (`01 | Firestarter.mp3`). The Android app sends Spotify links to your own server,
  because matching only runs there; the PWA and server mode work directly.
- Cancel a download: `DELETE /api/jobs/{id}` on a queued or running job now answers `202`
  instead of `409`. The job stops, its files are deleted, and it ends as an error with the code
  `cancelled`. A step that runs ffmpeg finishes first. Stopping the server also stops the
  downloads that are running. The PWA shows a Cancel button on queued and running downloads
  and removes the row once the server confirms.
- Logins (cookies): if a downloader renews the session while it runs, the server keeps the
  renewed cookies, so a login often lasts longer than the exported file.
- Logins (cookies): a platform that shows a warning sign (checkpoint, "suspicious activity",
  automated behaviour) is paused. Downloads that need it fail with the error code
  `account_flagged` instead of trying again, and Settings offers *Use anyway*
  (`DELETE /api/cookies/{platform}/flag`).
- PWA appearance (Settings and a toggle in the header): light, dark, or system theme, an
  optional pure-black background for OLED screens, and an accent colour (six presets or any
  colour, adjusted so focus rings and text stay readable).
- License text of the bundled Geist fonts (SIL Open Font License) next to the font files.

### Changed

- Logins (cookies): requests with a login are paced more gently (one second between requests,
  fewer retries), and the link check is reused for five minutes, so a warning from the platform
  is less likely.
- Logins (cookies): Settings shows the latest expiry of a login's cookies and calls the login
  expired only after that date, not when the first cookie runs out.

### Fixed

- PWA: the accent colour as text (active tab label, link to Settings) has the 4.5:1 contrast
  WCAG asks for in the dark theme (it was 3.5:1).

## [1.1.1] - Unreleased

A visual polish of the Android app. The server image is unchanged apart from the version number.

### Changed

- Android: brand colors from the app icon in light and dark mode, also on devices with
  wallpaper-based colors; bolder headings, rounder cards, and a home screen with the logo.
- Android: format choices wrap as chips instead of a cramped segmented row.
- Android: the tab bar hides while the keyboard is open, submitting a link closes the keyboard,
  and once a preview is shown only the Download button stays highlighted.

## [1.1.0] - 2026-10-22

Native Android app, and a visual redesign of the PWA.

### Added

- Android app (Kotlin, Jetpack Compose, Android 8.0+): share a link from any app, pick a format,
  and the file is saved to `Movies`, `Music`, `Pictures`, or `Download` in an `OpenTakez`
  folder through MediaStore.
- Device engine: yt-dlp and ffmpeg run on the phone ([youtubedl-android](https://github.com/yausername/youtubedl-android)),
  with an in-app yt-dlp update (before the first download, weekly, and from Settings).
- Server engine: send the link to your own OpenTakez server (HTTPS URL and token, with
  *Test connection*) and fetch the result. Photo posts, carousels, and content that needs a
  login use the server.
- Share target, download queue with progress notifications, history, and English and German
  translations.
- Signed APKs per CPU type (`arm64-v8a`, `armeabi-v7a`, `x86_64`) named
  `OpenTakez-<version>-<abi>.apk`, with `SHA256SUMS`, attached to each GitHub Release by the
  release workflow. Installable and updatable with [Obtainium](https://obtainium.imranr.dev).
- Android guide ([docs/android.md](docs/android.md)); CI builds, lints, and tests the app;
  Dependabot watches the Gradle dependencies.

### Security

- The server token is stored encrypted with a non-exportable Android Keystore key, is sent only
  in an `Authorization` header (never in a URL), and is kept out of logs and notifications.
- App backups are disabled, so the token and history can't leave the phone through a backup.
- The app talks to servers over HTTPS only.

### Changed

- PWA: Geist as the typeface, a deeper surface scale with card shadows, a hero on the empty home
  screen with platform chips, and an accent bar on the active tab. Reduced motion is respected.

## [1.0.0] - 2026-10-22

First stable release: one self-hosted Docker image with an installable PWA.

### Platforms and downloads

- YouTube and SoundCloud via [yt-dlp](https://github.com/yt-dlp/yt-dlp), with Deno as the
  JavaScript runtime YouTube needs.
- TikTok (including `vm.tiktok.com` short links), Instagram, and Facebook. TikTok uses yt-dlp's
  browser impersonation (`curl-cffi`).
- Photo posts and carousels (Instagram, TikTok) via [gallery-dl](https://github.com/mikf/gallery-dl),
  run as a separate command-line program from its own hash-pinned, root-owned environment.
- Formats: best video, 1080p, 720p, MP3, M4A, and original images.
- Playlists, sets, and carousels up to `OPENTAKEZ_MAX_PLAYLIST_ITEMS` items, with per-file
  downloads and a streaming ZIP of the whole job. Channels and profiles are refused.
- Login sessions per platform: upload a `cookies.txt` (filtered to the platform's domains,
  stored with mode 0600, never sent back or logged, copied per run).
- Limits for file size, job size, job duration, queued and concurrent jobs, and concurrent link
  checks. Downloads are deleted after `OPENTAKEZ_FILE_TTL_HOURS`.

### PWA

- Paste or share a link, preview it, pick a format, and download. Installable on Android, where
  it appears in the share sheet of other apps.
- Live progress over server-sent events with reconnects, history in IndexedDB, retry, and a
  file list with per-file save and ZIP.
- Settings for server URL, token, language (English, German), and cookie uploads.
- Accessible: contrast, focus handling, quiet progress announcements.

### Security

- Access token required by default; generated on first start and stored in the data volume.
- Download tickets: event streams and file links use short-lived, per-job tickets
  (`POST /api/jobs/{id}/ticket`, `?ticket=`) instead of the token. `?token=` is no longer
  accepted anywhere. Because a download link is now built on demand, the save controls are
  buttons rather than links, so the browser's "save link as" and "copy link address" no longer
  apply to them.
- Per-IP rate limits (`OPENTAKEZ_RATE_LIMIT_PER_MINUTE`) and a lockout after repeated failed
  logins (`OPENTAKEZ_AUTH_FAIL_LIMIT`). Responses are 429 with `Retry-After`.
- `OPENTAKEZ_ALLOWED_HOSTS` rejects unknown Host headers (DNS rebinding).
- URL allowlist against SSRF, thumbnails only from platform CDNs, CSP and security headers,
  token and ticket redaction in access logs, sanitized ZIP entry names.
- Container runs as a non-root user with a read-only root filesystem, a `/tmp` tmpfs, all
  capabilities dropped, and `no-new-privileges`.

### Operations

- Multi-architecture image (`linux/amd64`, `linux/arm64` for Raspberry Pi) published to
  `ghcr.io/timhofmann27-bot/opentakez` on every release tag.
- Dependabot keeps yt-dlp, gallery-dl, web dependencies, GitHub Actions, and base images current.
- Documentation for self-hosting (HTTPS with Caddy, Cloudflare Tunnel, backups, updating) and
  a roadmap.

[Unreleased]: https://github.com/timhofmann27-bot/OpenTakez/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/timhofmann27-bot/OpenTakez/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/timhofmann27-bot/OpenTakez/releases/tag/v1.0.0
