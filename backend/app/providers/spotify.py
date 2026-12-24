"""Spotify: matches a track, album, or playlist link to downloadable recordings.

Metadata comes from the public embed pages (`open.spotify.com/embed/...`, no account
or API key). The provider then searches YouTube for the matching recording, lets a
yt-dlp provider download it, rewrites the tags with the Spotify title, artists,
album, and cover via mutagen, and names each file after its Spotify entry
(docs/plans/spotify.md).
"""

import json
import re
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from yt_dlp import YoutubeDL

from app.config import settings
from app.providers import match
from app.providers.base import (
    AUDIO_OPTIONS,
    Cancelled,
    DownloadedFiles,
    DownloadOption,
    MediaInfo,
    MediaKind,
    ProgressCallback,
    ProviderError,
)
from app.providers.tagging import image_mime, tag_audio
from app.providers.ytdlp import CACHE_DIR, YtDlpProvider
from app.urls import host_matches, trusted_thumbnail

DOMAINS = ["spotify.com"]
# Covers hold the artwork in all embed variants (image-cdn-fa, image-cdn-ak, ...).
_THUMBNAIL_HOSTS = ["spotifycdn.com"]
# Track IDs are 22 base62 chars. Share links may carry an intl prefix, a trailing part,
# and/or a query.
_PATH_RE = re.compile(
    r"^/(?:intl-[a-z]+(?:-[A-Z]{2})?/)?(track|album|playlist)/([A-Za-z0-9]{22})(?:/.*)?$"
)
_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S
)
_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/129.0.0.0 Safari/537.36"
)
_SEARCH_RESULTS = 10
# A link is resolved and downloaded right after, so the matched video URL is reused.
_MATCHED_TTL_SECONDS = 300
_MATCHED_CACHE_MAX = 32
_NO_MATCH = "No matching recording was found on YouTube Music."
# Bounded cover reads keep a hostile or oversized image from stalling a download.
_MAX_COVER_BYTES = 4_000_000

EntityFetcher = Callable[[str], str]  # embed URL -> page HTML
Searcher = Callable[[str], list[dict]]  # query -> yt-dlp search entries


def fetch_embed(url: str) -> str:
    """GET an embed page as text. `urllib` follows redirects, but only for 3xx."""
    request = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT, "Accept-Language": "en"}
    )
    try:
        with urllib.request.urlopen(request, timeout=settings.spotify_embed_timeout) as response:
            return response.read().decode()
    except (OSError, TimeoutError) as e:
        raise ProviderError("Spotify couldn't be reached. Try again later.") from e


def search_youtube(query: str, wanted: int = _SEARCH_RESULTS) -> list[dict[str, Any]]:
    """A YouTube search as yt-dlp entries. Deprecation warnings for JS runtimes aside,
    flat entries carry everything the matcher needs."""
    options = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "allowed_extractors": ["youtube(:.*)?"],
        # Without this every hit is fetched in full, and one blocked video fails the search.
        "extract_flat": True,
        "socket_timeout": 20,
        "retries": 3,
        "extractor_retries": 2,
        "cachedir": str(CACHE_DIR),
    }
    try:
        with YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"ytsearch{wanted}:{query}", download=False)
    except Exception as e:
        raise ProviderError(f"The YouTube search failed: {e}") from e
    return [entry for entry in info.get("entries") or [] if entry]


class SpotifyProvider:
    platform = "spotify"
    options = AUDIO_OPTIONS

    def __init__(
        self,
        fetch: EntityFetcher = fetch_embed,
        search: Searcher = search_youtube,
        youtube: YtDlpProvider | None = None,
    ):
        self._fetch = fetch
        self._search = search
        # Downloads run against YouTube, but the job keeps showing "spotify".
        self._youtube = youtube or YtDlpProvider(
            platform=self.platform,
            domains=["youtube.com", "youtu.be", "youtube-nocookie.com"],
            # Not only "youtube": the search URL needs the search extractor too.
            extractors=["youtube(:.*)?"],
            max_filesize=settings.max_file_mb * 1024 * 1024,
            leaf_extractors={"Youtube"},
        )
        self._matched: dict[str, tuple[float, str]] = {}

    def supports(self, url: str) -> bool:
        return host_matches(url, DOMAINS) and self._link(url) is not None

    def _link(self, url: str) -> tuple[str, str] | None:
        """(type, id) of the link, or None when the path isn't a track, album or playlist."""
        match_ = _PATH_RE.match(urlsplit(url).path)
        return (match_.group(1), match_.group(2)) if match_ else None

    def _load(self, kind: str, item_id: str) -> dict[str, Any]:
        try:
            html = self._fetch(_embed_url(kind, item_id))
        except (OSError, TimeoutError) as e:
            raise ProviderError("Spotify couldn't be reached. Try again later.") from e
        return _entity(html)

    def resolve(self, url: str) -> MediaInfo:
        link = self._link(url)
        if link is None:
            raise ProviderError("Only Spotify links to a track, album, or playlist are supported.")
        kind, item_id = link
        entity = self._load(kind, item_id)
        title, artists, duration = _track(entity)
        raw = [item for item in (entity.get("trackList") or []) if item]
        items = _items(entity)
        if items is not None:
            # Collections match and download one recording per entry.
            return MediaInfo(
                url=f"https://open.spotify.com/{kind}/{item_id}",
                platform=self.platform,
                kind=MediaKind.AUDIO,
                title=title,
                uploader=entity.get("subtitle") or None,
                thumbnail=trusted_thumbnail(_cover(entity), _THUMBNAIL_HOSTS),
                options=self.options,
                item_count=min(len(raw), settings.max_playlist_items),
                total_items=len(raw),
            )
        video = self._matched_video(item_id, title, artists, duration)
        return MediaInfo(
            url=video,
            platform=self.platform,
            kind=MediaKind.AUDIO,
            title=title,
            uploader=", ".join(artists) or None,
            thumbnail=trusted_thumbnail(_cover(entity), _THUMBNAIL_HOSTS),
            duration=duration,
            options=self.options,
        )

    def download(
        self,
        url: str,
        option: DownloadOption,
        out_dir: Path,
        on_progress: ProgressCallback,
        cancel: threading.Event | None = None,
    ) -> list[Path]:
        if option not in self.options:
            raise ProviderError("This download option isn't available for this link.")
        link = self._link(url)
        if link is None:
            raise ProviderError("Only Spotify links to a track, album, or playlist are supported.")
        kind, item_id = link
        entity = self._load(kind, item_id)
        if entity.get("isPlayable") is False:
            raise ProviderError("This Spotify content isn't playable.")
        # The cover is fetched once; a failed or hostile fetch only removes the artwork.
        cover = self._cover_bytes(entity)
        items = _items(entity)
        if items is None:
            title, artists, duration = _track(entity)
            video = self._matched_video(item_id, title, artists, duration)
            fresh = self._youtube.download(video, option, out_dir, on_progress, cancel)
            return self._finalize(
                fresh,
                out_dir,
                title=title,
                artists=artists,
                album=None,
                index=None,
                total=None,
                cover=cover,
            )
        files: list[Path] = []
        skipped = 0
        # A playlist carries its own title, but only genuine albums are the album.
        album = entity.get("title") if kind == "album" else None
        for index, item in enumerate(items, start=1):
            _check_cancel(cancel)
            try:
                title, artists, duration = _track(item)
                video = self._matched_video(
                    item.get("uri", ""),
                    title,
                    artists,
                    duration,
                )
                # yt-dlp returns everything in the directory, including files that earlier
                # entries have already renamed; only the fresh ones belong to this entry.
                existing = {path.name for path in out_dir.iterdir()}
                fresh = self._youtube.download(video, option, out_dir, on_progress, cancel)
                fresh = [path for path in fresh if path.name not in existing]
                files.extend(
                    self._finalize(
                        fresh,
                        out_dir,
                        title=title,
                        artists=artists,
                        album=album,
                        index=index,
                        total=len(items),
                        cover=cover,
                    )
                )
            except ProviderError as e:
                if e.code == "cancelled":
                    raise
                skipped += 1  # One failed entry must not abort the rest.
        if not files:
            if not skipped:
                raise ProviderError("No file was downloaded.")
            raise ProviderError(
                f"{skipped} of {len(items)} {kind}s had no matching recording on YouTube Music."
            )
        return DownloadedFiles(files, skipped=skipped)

    def _finalize(
        self,
        files: list[Path],
        out_dir: Path,
        title: str,
        artists: list[str],
        album: str | None,
        index: int | None,
        total: int | None,
        cover: bytes | None,
    ) -> list[Path]:
        """Write the Spotify metadata onto each fresh recording and name it after the
        entry, like `01 | Firestarter.mp3`; duplicate names are numbered, never merged."""
        taken = {other.name for other in out_dir.iterdir()}
        prefix = "" if index is None else f"{index:02d} | "
        renamed = []
        for path in files:
            taken.discard(path.name)  # The old name must be free for a new file.
            tag_audio(
                path,
                title=title,
                artists=artists,
                album=album,
                track=index,
                total=total,
                cover=cover,
            )
            stem = _safe_stem(title)
            name = f"{prefix}{stem}{path.suffix}"
            counter = 2
            while name in taken:
                name = f"{prefix}{stem} ({counter}){path.suffix}"
                counter += 1
            taken.add(name)
            renamed.append(path.rename(out_dir / name))
        return renamed

    def _cover_bytes(self, entity: dict[str, Any]) -> bytes | None:
        """The cover of the link as image bytes for embedding. Cosmetic only: a failed
        fetch or an unknown format returns None instead of failing the download."""
        url = _cover(entity)
        if not url:
            return None
        request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        try:
            with urllib.request.urlopen(
                request, timeout=settings.spotify_embed_timeout
            ) as response:
                data = response.read(_MAX_COVER_BYTES + 1)
        except (OSError, TimeoutError):
            return None
        return data if image_mime(data) and len(data) <= _MAX_COVER_BYTES else None

    def _matched_video(
        self,
        item_id: str,
        title: str,
        artists: list[str],
        duration: float | None,
    ) -> str:
        """The YouTube recording for a track, cached across resolve and download."""
        now = time.monotonic()
        cached = self._matched.get(item_id) if item_id else None
        if cached and now - cached[0] < _MATCHED_TTL_SECONDS:
            return cached[1]
        candidates = self._search(_query(title, artists))
        best = match.best_match(candidates, title, artists, duration)
        if best is None:
            raise ProviderError(_NO_MATCH)
        video = f"https://www.youtube.com/watch?v={best.get('id')}" if best.get("id") else None
        if not video:
            raise ProviderError(_NO_MATCH)
        self._matched = {
            key: value
            for key, value in self._matched.items()
            if now - value[0] < _MATCHED_TTL_SECONDS
        }
        if len(self._matched) >= _MATCHED_CACHE_MAX:
            self._matched.pop(next(iter(self._matched)))
        if item_id:
            self._matched[item_id] = (now, video)
        return video


def _embed_url(kind: str, item_id: str) -> str:
    return f"https://open.spotify.com/embed/{kind}/{item_id}"


def _track(entity: dict[str, Any]) -> tuple[str, list[str], float | None]:
    """(title, artists, duration seconds) of a track or a collection entry."""
    if entity.get("isPlayable") is False:
        raise ProviderError("This Spotify content isn't playable.")
    title = entity.get("title") or entity.get("name") or ""
    artists = [
        name
        for name in ((artist or {}).get("name") for artist in entity.get("artists") or ())
        if name
    ] or [name for name in (entity.get("subtitle") or "").split(", ") if name]
    duration_ms = entity.get("duration")
    return title, artists, duration_ms / 1000 if duration_ms else None


def _items(entity: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The entries of an album or playlist, capped like a yt-dlp playlist; None for a track."""
    items = entity.get("trackList") or []
    return [item for item in items if item][: settings.max_playlist_items] or None


def _query(title: str, artists: list[str]) -> str:
    return " ".join([title, *artists]).strip()


# Characters Windows denies in names stay denied here, so ZIP files unpack cleanly.
_UNSAFE_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"{kind}{number}" for kind in ("COM", "LPT") for number in range(1, 10)}
)


def _safe_stem(title: str) -> str:
    """A file-name stem out of a Spotify title: no forbidden characters or dots, and a
    length that no filesystem treats as a path overflow."""
    stem = _UNSAFE_NAME_RE.sub("", title).strip().rstrip(". ")[:150] or "download"
    if stem.upper() in _WINDOWS_RESERVED:
        stem = f"OpenTakez-{stem}"
    return stem


def _check_cancel(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def _entity(html: str) -> dict[str, Any]:
    match_ = _NEXT_DATA_RE.search(html)
    if not match_:
        raise ProviderError("Spotify's embed page returned no metadata.")
    entity: Any = None
    try:
        entity = json.loads(match_.group(1))["props"]["pageProps"]["state"]["data"]["entity"]
    except (KeyError, TypeError, json.JSONDecodeError):
        pass
    if not isinstance(entity, dict) or not entity:
        # Also hits the embed shell for deleted content, which reads "Page not found".
        raise ProviderError("Spotify publishes no metadata for this link.")
    return entity


def _cover(entity: dict[str, Any]) -> str | None:
    """The largest cover URL the browser may load; hostile URLs still get re-checked."""
    images = (entity.get("visualIdentity") or {}).get("image") or []
    for image in sorted(images, key=lambda image: image.get("maxWidth") or 0, reverse=True):
        url = image.get("url")
        if url and url.startswith("https://") and host_matches(url, _THUMBNAIL_HOSTS):
            return url
    return None
