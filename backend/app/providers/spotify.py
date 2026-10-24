"""Spotify: public track, album and playlist metadata from the embed pages.

`open.spotify.com/embed/...` serves the metadata as JSON (`__NEXT_DATA__`) and needs no
account or API key. This provider only reads metadata for now; finding a downloadable
recording and tagging comes in the following slices (docs/plans/spotify.md).
"""

import json
import re
import threading
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app.config import settings
from app.providers.base import (
    AUDIO_OPTIONS,
    DownloadOption,
    MediaInfo,
    MediaKind,
    ProgressCallback,
    ProviderError,
)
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

EntityFetcher = Callable[[str], str]  # embed URL -> page HTML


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


class SpotifyProvider:
    platform = "spotify"
    options = AUDIO_OPTIONS

    def __init__(self, fetch: EntityFetcher = fetch_embed):
        self._fetch = fetch

    def supports(self, url: str) -> bool:
        return host_matches(url, DOMAINS) and self._link(url) is not None

    def _link(self, url: str) -> tuple[str, str] | None:
        """(type, id) of the link, or None when the path isn't a track, album or playlist."""
        match = _PATH_RE.match(urlsplit(url).path)
        return (match.group(1), match.group(2)) if match else None

    def resolve(self, url: str) -> MediaInfo:
        link = self._link(url)
        if link is None:
            raise ProviderError("Only Spotify links to a track, album, or playlist are supported.")
        kind, item_id = link
        html = self._fetch(f"https://open.spotify.com/embed/{kind}/{item_id}")
        entity = _entity(html)
        if entity.get("isPlayable") is False:
            raise ProviderError("This Spotify content isn't playable.")
        duration_ms = entity.get("duration")
        # Album and playlist embeds carry their items; tracks don't.
        items = entity.get("trackList") or []
        artists = ", ".join(
            name for name in (a.get("name") for a in entity.get("artists") or ()) if name
        )
        return MediaInfo(
            url=f"https://open.spotify.com/{kind}/{item_id}",
            platform=self.platform,
            kind=MediaKind.AUDIO,
            title=entity.get("title") or entity.get("name") or item_id,
            uploader=artists or entity.get("subtitle") or None,
            thumbnail=trusted_thumbnail(_cover(entity), _THUMBNAIL_HOSTS),
            duration=duration_ms / 1000 if duration_ms else None,
            options=self.options,
            item_count=min(len(items), settings.max_playlist_items) if items else None,
            total_items=len(items) if items else None,
        )

    def download(
        self,
        url: str,
        option: DownloadOption,
        out_dir: Path,
        on_progress: ProgressCallback,
        cancel: threading.Event | None = None,
    ) -> list[Path]:
        raise ProviderError(
            "Downloading from Spotify isn't supported yet. It's on the roadmap (docs/roadmap.md)."
        )


def _entity(html: str) -> dict[str, Any]:
    match = _NEXT_DATA_RE.search(html)
    if not match:
        raise ProviderError("Spotify's embed page returned no metadata.")
    entity: Any = None
    try:
        entity = json.loads(match.group(1))["props"]["pageProps"]["state"]["data"]["entity"]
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
