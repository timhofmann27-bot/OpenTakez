import json
import threading
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from mutagen.id3 import ID3

from app.config import settings
from app.providers import default_providers
from app.providers.base import (
    Cancelled,
    DownloadOption,
    MediaInfo,
    MediaKind,
    Progress,
    ProviderError,
)
from app.providers.spotify import _PATH_RE, SpotifyProvider, search_youtube
from app.providers.ytdlp import YtDlpProvider

# Real embed pages, entity JSON frozen from the live pages (metadata only, no session data).
# Fails loudly when Spotify changes the embed structure (docs/plans/spotify.md).
FIXTURES = Path(__file__).parent / "fixtures"


def embed_html(entity) -> str:
    data = {"props": {"pageProps": {"state": {"data": {"entity": entity}}}}}
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'


def search_entry(id="yt123", title="Song X", uploader="Rick Astley - Topic", duration=213) -> dict:
    """A flat ytsearch result that best_match accepts for the entities in this file."""
    return {
        "id": id,
        "title": title,
        "uploader": uploader,
        "channel": uploader,
        "duration": duration,
    }


def make_provider(
    html: str,
    search=None,
    youtube=None,
) -> SpotifyProvider:
    kwargs: dict = {"fetch": lambda url: html}
    if search is not None:
        kwargs["search"] = search
    if youtube is not None:
        kwargs["youtube"] = youtube
    return SpotifyProvider(**kwargs)


def perfect_search(query: str) -> list[dict]:
    """A search returning one candidate that best_match accepts for these entities."""
    return [search_entry(title="Never Gonna Give You Up")]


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
        "trackList": [
            {"title": f"Track {n}", "subtitle": "The Beatles", "duration": 213000}
            for n in range(17)
        ],
        # fmt: off
        "visualIdentity": {
            "image": [{"url": "https://image-cdn-ak.spotifycdn.com/i", "maxWidth": 1}]
        },
        # fmt: on
    }


def fake_playlist() -> dict:
    """A tiny collection: two downloadable entries with distinct subtitles."""
    return {
        "type": "playlist",
        "title": "Mix",
        "subtitle": "Various",
        "isPlayable": True,
        "trackList": [
            {"title": "Song X", "subtitle": "A", "duration": 213000, "isPlayable": True},
            {"title": "Song Y", "subtitle": "B", "duration": 214000, "isPlayable": True},
        ],
        "visualIdentity": {"image": []},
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
    provider = make_provider(embed_html(track_entity()), search=perfect_search)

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

    provider = make_provider(embed_html(entity), search=perfect_search)

    info = provider.resolve(TRACK_URLS[0])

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

    provider = SpotifyProvider(fetch=fetch, search=perfect_search)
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


def fake_youtube(files=()) -> tuple[YtDlpProvider, object]:
    from tests.test_ytdlp_provider import FakeYoutubeDL

    fake = FakeYoutubeDL(info={"id": "yt123", "title": "Never Gonna Give You Up"}, files=files)
    return (
        YtDlpProvider("youtube", ["youtube.com"], ["youtube(:.*)?"], ydl_factory=fake),
        fake,
    )


def test_download_track(tmp_path):
    youtube, _ = fake_youtube(files=("song.mp3",))
    provider = make_provider(embed_html(track_entity()), search=perfect_search, youtube=youtube)
    progress: list[Progress] = []

    files = provider.download(TRACK_URLS[0], DownloadOption.AUDIO_MP3, tmp_path, progress.append)

    assert files == [tmp_path / "Never Gonna Give You Up.mp3"]
    assert any(p.phase == "downloading" for p in progress)
    assert any(p.phase == "processing" for p in progress)


def test_download_track_writes_spotify_tags(tmp_path):
    youtube, _ = fake_youtube(files=("song.mp3",))
    provider = make_provider(embed_html(track_entity()), search=perfect_search, youtube=youtube)

    provider.download(TRACK_URLS[0], DownloadOption.AUDIO_MP3, tmp_path, lambda p: None)

    tags = ID3(tmp_path / "Never Gonna Give You Up.mp3")
    assert tags["TIT2"].text[0] == "Never Gonna Give You Up"
    assert tags["TPE1"].text[0] == "Rick Astley"
    # Track embeds carry no album name, so none may be invented.
    assert "TALB" not in tags


def test_download_collection_persists_items_in_order(tmp_path):
    def keyed_search(query: str) -> list[dict]:
        if "Song X" in query:
            return [search_entry(id="x1", title="Song X", uploader="A - Topic")]
        return [search_entry(id="y1", title="Song Y", uploader="B - Topic", duration=214)]

    youtube, fake = fake_youtube(files=("a.mp3",))
    provider = make_provider(embed_html(fake_playlist()), search=keyed_search, youtube=youtube)

    files = provider.download(
        COLLECTION_URLS[1], DownloadOption.AUDIO_MP3, tmp_path, lambda p: None
    )

    assert [f.name for f in files] == ["01 | Song X.mp3", "02 | Song Y.mp3"]
    assert files.skipped == 0
    for name in ("01 | Song X.mp3", "02 | Song Y.mp3"):
        assert (tmp_path / name).read_bytes()
    assert ID3(tmp_path / "01 | Song X.mp3")["TIT2"].text[0] == "Song X"
    # A playlist is not an album: its title stays out of the tags.
    assert "TALB" not in ID3(tmp_path / "01 | Song X.mp3")


def test_download_collection_skips_failed_matches(tmp_path):
    def partial_search(query: str) -> list[dict]:
        if "Song X" in query:
            return [search_entry(id="x1", title="Song X", uploader="A - Topic")]
        return []

    youtube, _ = fake_youtube(files=("a.mp3",))
    provider = make_provider(embed_html(fake_playlist()), search=partial_search, youtube=youtube)

    files = provider.download(
        COLLECTION_URLS[1], DownloadOption.AUDIO_MP3, tmp_path, lambda p: None
    )

    assert [f.name for f in files] == ["01 | Song X.mp3"]
    assert files.skipped == 1


def test_download_album_carries_album_and_number_tags(tmp_path):
    def keyed_search(query: str) -> list[dict]:
        if query == "Track 1 The Beatles":
            return [search_entry(id="t1", title="Track 1", uploader="The Beatles - Topic")]
        return []  # every other entry is skipped

    youtube, _ = fake_youtube(files=("a.mp3",))
    provider = make_provider(embed_html(collection_entity()), search=keyed_search, youtube=youtube)

    files = provider.download(
        COLLECTION_URLS[0], DownloadOption.AUDIO_MP3, tmp_path, lambda p: None
    )

    assert [f.name for f in files] == ["02 | Track 1.mp3"]
    assert files.skipped == 16
    tags = ID3(tmp_path / "02 | Track 1.mp3")
    assert tags["TALB"].text[0] == "Abbey Road (Remastered 2009)"
    assert tags["TRCK"].text[0] == "2/17"


def test_download_cancelled(tmp_path):
    youtube, _ = fake_youtube(files=("song.mp3",))
    provider = make_provider(embed_html(track_entity()), search=perfect_search, youtube=youtube)
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(Cancelled):
        provider.download(
            TRACK_URLS[0], DownloadOption.AUDIO_MP3, tmp_path, lambda p: None, cancel=cancel
        )

    assert not list(tmp_path.iterdir())


def test_registered_and_first_in_line(monkeypatch):
    providers = default_providers()

    resolved = providers.for_url(TRACK_URLS[1])

    assert resolved.platform == "spotify"
    assert providers.platforms[0] == "spotify"


def test_resolve_in_media_info_shape():
    info = make_provider(embed_html(track_entity()), search=perfect_search).resolve(TRACK_URLS[0])
    assert isinstance(info, MediaInfo)


def fixture_page(name: str) -> str:
    payload = json.loads((FIXTURES / f"spotify_{name}.json").read_text())
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script>'


def test_frozen_live_track_page():
    info = make_provider(fixture_page("track"), search=perfect_search).resolve(TRACK_URLS[0])

    assert (info.title, info.uploader) == ("Never Gonna Give You Up", "Rick Astley")
    assert info.duration == pytest.approx(213.573)
    assert (
        info.thumbnail
        == "https://image-cdn-fa.spotifycdn.com/image/ab67616d0000b273255e131abc1410833be95673"
    )


def test_frozen_live_album_page():
    info = make_provider(fixture_page("album")).resolve(COLLECTION_URLS[0])

    assert (info.title, info.uploader, info.duration) == (
        "Abbey Road (Remastered 2009)",
        "The Beatles",
        None,
    )
    assert (info.item_count, info.total_items) == (17, 17)


def test_frozen_live_playlist_page():
    info = make_provider(fixture_page("playlist")).resolve(COLLECTION_URLS[1])

    assert info.title == "Today’s Top Hits"
    assert (info.item_count, info.total_items) == (50, 50)


def test_playlist_items_are_capped_by_settings(monkeypatch):
    monkeypatch.setattr(settings, "max_playlist_items", 10, raising=False)

    info = make_provider(fixture_page("playlist")).resolve(COLLECTION_URLS[1])

    assert (info.item_count, info.total_items) == (10, 50)


def test_fetch_errors_become_provider_errors():
    def failing(url):
        raise OSError("network down")

    with pytest.raises(ProviderError, match="couldn't be reached"):
        SpotifyProvider(fetch=failing).resolve(TRACK_URLS[0])


def test_search_does_not_fetch_every_hit(monkeypatch):
    seen = {}

    class FakeYdl:
        def __init__(self, options):
            seen.update(options)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def extract_info(self, query, download):
            return {"entries": [search_entry(), None]}

    monkeypatch.setattr("app.providers.spotify.YoutubeDL", FakeYdl)

    assert search_youtube("a") == [search_entry()]
    assert seen["extract_flat"] is True
