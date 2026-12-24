"""X (Twitter): videos via yt-dlp, photo posts via gallery-dl.

The link doesn't say which one a post is, so photos are the fallback when yt-dlp finds no video.
"""

import re
import threading
from pathlib import Path
from urllib.parse import urlsplit

from app.providers.base import (
    IMAGE_OPTIONS,
    VIDEO_OPTIONS,
    DownloadOption,
    MediaInfo,
    ProgressCallback,
    Provider,
    ProviderError,
)

DOMAINS = ["x.com", "twitter.com"]
POST_PATH = re.compile(r"^/(?:i/web|[^/]+)/status/\d+")
_NO_VIDEO = "no video could be found"


class XProvider:
    platform = "x"
    options = [*VIDEO_OPTIONS, *IMAGE_OPTIONS]

    def __init__(self, videos: Provider, photos: Provider):
        self._videos = videos
        self._photos = photos

    def supports(self, url: str) -> bool:
        return self._videos.supports(url)

    def resolve(self, url: str) -> MediaInfo:
        try:
            return self._videos.resolve(url)
        except ProviderError as e:
            if _NO_VIDEO not in str(e).lower() or not POST_PATH.match(urlsplit(url).path):
                raise
        return self._photos.resolve(url)

    def download(
        self,
        url: str,
        option: DownloadOption,
        out_dir: Path,
        on_progress: ProgressCallback,
        cancel: threading.Event | None = None,
    ) -> list[Path]:
        if option not in IMAGE_OPTIONS:
            return self._videos.download(url, option, out_dir, on_progress, cancel)
        if not self._photos.supports(url):
            raise ProviderError("This download option isn't available for this link.")
        return self._photos.download(url, option, out_dir, on_progress, cancel)
