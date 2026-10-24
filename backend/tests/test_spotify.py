import json
from urllib.parse import urlsplit

import pytest

from app.providers import default_providers
from app.providers.base import DownloadOption, MediaInfo, MediaKind, ProviderError
from app.providers.spotify import _PATH_RE, SpotifyProvider


def embed_html(entity) -> str:
    data = {"props": {"pageProps": {"state": {"data": {"entity": entity}}}}}
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'


def make_provider(html: str) -> SpotifyProvider:
    return SpotifyProvider(fetch=lambda url: html)


def track_entity() -> dict:
    return {
        "type": "track",
        "title": "Never Gonna Give You Up",
        "artists": [{"name": "Rick Astley"}],
        "duration": 213573,
        "isPlayable": True,
        "visualIdentity": {
            "image": [
                {"url": "https://image-cdn-fa.spotifycdn.com/image/a300", "maxWidth": 300},
                {"url": "https://image-cdn-fa.spotifycdn.com/image/a640", "maxWidth": 640},
            ]
        },
    }


def collection_entity() -> dict:
    return {
        "type": "album",
        "title": "Abbey Road (Remastered 2009)",
        "subtitle": "The Beatles",
        "isPlayable": True,
        "trackList": [{"title": f"Track {n}"} for n in range(17)],
        # fmt: off
        "visualIdentity": {
            "image": [{"url": "https://image-cdn-ak.spotifycdn.com/i", "maxWidth": 1}]
        },
        # fmt: on
    }


TRACK_URLS = [
    "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT",
    "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT?si=abc123",
    "https://open.spotify.com/intl-de/track/4cOdK2wGLETKBW3PvgPWqT",
    "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT/abc123XYZdef456GHIjkl789",
    "https://www.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT",
]
COLLECTION_URLS = [
    "https://open.spotify.com/album/0ETFjACtuP2ADo6LFhL6HN",
    "https://open.spotify.com/playlist/37i9dQZF1DX0XUsuxWHRQd",
]


@pytest.mark.parametrize("url", TRACK_URLS)
def test_supports_track_urls(url):
    provider = make_provider("")
    assert provider.supports(url)
    assert _PATH_RE.match(urlsplit(url).path).group(1) == "track"


@pytest.mark.parametrize("url", COLLECTION_URLS)
def test_supports_collection_urls(url):
    assert make_provider("").supports(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://open.spotify.com/",
        "https://open.spotify.com/album/short",
        "https://open.spotify.com/track/XXXXXXXXXXXXXXXXX",  # 21 chars
        "https://open.spotify.com/artist/0gxyHStUsqpMadRV0Di1Qt",
        "https://open.spotify.com/user/x/playlist/4cOdK2wGLETKBW3PvgPWqT",
        "https://spotify.link/dR4xK9abcde",  # share shortener; needs redirect expansion
        "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT:8443",
    ],
)
def test_rejects_other_links(url):
    assert not make_provider("").supports(url)


def test_resolve_track():
    provider = make_provider(embed_html(track_entity()))

    info = provider.resolve(TRACK_URLS[0])

    assert info.platform == "spotify"
    assert info.kind == MediaKind.AUDIO
    assert info.title == "Never Gonna Give You Up"
    assert info.uploader == "Rick Astley"
    assert info.duration == pytest.approx(213.573)
    assert info.thumbnail == "https://image-cdn-fa.spotifycdn.com/image/a640"
    assert info.item_count is None and info.total_items is None


def test_resolve_track_filters_other_thumbnail_hosts():
    entity = track_entity()
    entity["visualIdentity"]["image"].append(
        {"url": "https://evil.example.com/cover.jpg", "maxWidth": 999}
    )

    info = make_provider(embed_html(entity)).resolve(TRACK_URLS[0])

    assert info.thumbnail == "https://image-cdn-fa.spotifycdn.com/image/a640"


def test_resolve_album_counts_items():
    url = COLLECTION_URLS[0]

    info = make_provider(embed_html(collection_entity())).resolve(url)

    assert info.title == "Abbey Road (Remastered 2009)"
    assert info.uploader == "The Beatles"
    assert (info.item_count, info.total_items) == (17, 17)
    assert info.duration is None


def test_resolve_requests_the_embed_page():
    requested = []

    def fetch(url: str) -> str:
        requested.append(url)
        return embed_html(track_entity())

    provider = SpotifyProvider(fetch=fetch)
    provider.resolve(TRACK_URLS[0])

    assert requested == ["https://open.spotify.com/embed/track/4cOdK2wGLETKBW3PvgPWqT"]


def test_resolve_rejects_unplayable():
    entity = track_entity()
    entity["isPlayable"] = False

    with pytest.raises(ProviderError, match="isn't playable"):
        make_provider(embed_html(entity)).resolve(TRACK_URLS[0])


@pytest.mark.parametrize(
    "html",
    [
        "<html><body>broken</body></html>",
        "<script id='__NEXT_DATA__' type='application/json'>{\"props\": {}}</script>",
        embed_html(None),  # the embed shell that deleted links serve
    ],
)
def test_resolve_rejects_broken_pages(html):
    with pytest.raises(ProviderError, match="metadata"):
        make_provider(html).resolve(TRACK_URLS[0])


def test_download_reports_not_supported(tmp_path):
    with pytest.raises(ProviderError, match="isn't supported yet"):
        make_provider(embed_html(track_entity())).download(
            TRACK_URLS[0], DownloadOption.AUDIO_MP3, tmp_path, lambda p: None
        )
    assert not list(tmp_path.iterdir())


def test_registered_and_first_in_line(monkeypatch):
    providers = default_providers()

    resolved = providers.for_url(TRACK_URLS[1])

    assert resolved.platform == "spotify"
    assert providers.platforms[0] == "spotify"


def test_resolve_in_media_info_shape():
    info = make_provider(embed_html(track_entity())).resolve(TRACK_URLS[0])
    assert isinstance(info, MediaInfo)
