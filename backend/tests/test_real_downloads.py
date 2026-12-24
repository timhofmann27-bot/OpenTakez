"""Downloads from the real platforms. Run with: uv run pytest -m slow"""

import json
import subprocess

import pytest
from mutagen.id3 import ID3

from app.providers import default_providers
from app.providers.base import DownloadOption, MediaKind, ProviderError

pytestmark = pytest.mark.slow

# "Me at the zoo", the first YouTube video (19 s); unlikely to disappear.
YOUTUBE_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
SPOTIFY_TRACK = "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"
SPOTIFY_ALBUM = "https://open.spotify.com/album/0ETFjACtuP2ADo6LFhL6HN"


def streams(path) -> set[tuple[str, str]]:
    """(codec_type, codec_name) of every stream in a media file."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "json",
         str(path)],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return {(st["codec_type"], st["codec_name"]) for st in json.loads(out)["streams"]}


def test_youtube_resolve():
    info = default_providers().for_url(YOUTUBE_URL).resolve(YOUTUBE_URL)

    assert info.kind == MediaKind.VIDEO
    assert info.title == "Me at the zoo"


def test_spotify_track_metadata():
    info = default_providers().for_url(SPOTIFY_TRACK).resolve(SPOTIFY_TRACK)

    assert info.kind == MediaKind.AUDIO
    assert info.title == "Never Gonna Give You Up"
    assert info.uploader == "Rick Astley"
    assert info.duration == pytest.approx(213.573, abs=5)
    assert info.thumbnail and "spotifycdn.com" in info.thumbnail
    assert info.url.startswith("https://www.youtube.com/watch?v=")


def test_spotify_track_download(tmp_path):
    provider = default_providers().for_url(SPOTIFY_TRACK)
    progress = []

    [file] = provider.download(SPOTIFY_TRACK, DownloadOption.AUDIO_MP3, tmp_path, progress.append)

    assert file.name == "Never Gonna Give You Up.mp3"
    tags = ID3(file)
    assert tags["TIT2"].text[0] == "Never Gonna Give You Up"
    assert tags["TPE1"].text[0] == "Rick Astley"
    assert tags.getall("APIC")  # The Spotify cover is embedded.


def test_spotify_album_metadata():
    info = default_providers().for_url(SPOTIFY_ALBUM).resolve(SPOTIFY_ALBUM)

    assert info.uploader == "The Beatles"
    assert info.total_items == 17 and info.item_count == 17


def test_youtube_video_720(tmp_path):
    provider = default_providers().for_url(YOUTUBE_URL)
    progress = []

    [file] = provider.download(YOUTUBE_URL, DownloadOption.VIDEO_720, tmp_path, progress.append)

    assert file.suffix == ".mp4"
    assert {kind for kind, _ in streams(file)} == {"video", "audio"}
    assert any(p.fraction for p in progress)


def test_youtube_audio_mp3_with_cover(tmp_path):
    provider = default_providers().for_url(YOUTUBE_URL)

    [file] = provider.download(YOUTUBE_URL, DownloadOption.AUDIO_MP3, tmp_path, lambda p: None)

    assert file.suffix == ".mp3"
    assert streams(file) == {("audio", "mp3"), ("video", "mjpeg")}  # mjpeg = embedded cover


def test_soundcloud_track_is_audio(tmp_path):
    # Used by yt-dlp's own SoundCloud extractor tests.
    url = "https://soundcloud.com/garyvee/sideways-prod-mad-real"
    provider = default_providers().for_url(url)

    info = provider.resolve(url)
    [file] = provider.download(url, DownloadOption.AUDIO_M4A, tmp_path, lambda p: None)

    assert info.kind == MediaKind.AUDIO
    assert file.suffix == ".m4a"


def test_tiktok_video(tmp_path):
    url = "https://www.tiktok.com/@pokemonlife22/video/7059698374567611694"
    provider = default_providers().for_url(url)

    info = provider.resolve(url)
    [file] = provider.download(url, DownloadOption.VIDEO_BEST, tmp_path, lambda p: None)

    assert info.kind == MediaKind.VIDEO
    assert {kind for kind, _ in streams(file)} >= {"video"}


def test_instagram_reel(tmp_path):
    url = "https://www.instagram.com/reel/Chunk8-jurw/"
    provider = default_providers().for_url(url)

    info = provider.resolve(url)
    [file] = provider.download(url, DownloadOption.VIDEO_BEST, tmp_path, lambda p: None)

    assert info.kind == MediaKind.VIDEO
    assert file.suffix == ".mp4"


def test_instagram_carousel_has_three_items(tmp_path):
    url = "https://www.instagram.com/p/BQ0eAlwhDrw/"
    provider = default_providers().for_url(url)

    info = provider.resolve(url)
    files = provider.download(url, DownloadOption.VIDEO_BEST, tmp_path, lambda p: None)

    assert (info.item_count, info.total_items) == (3, 3)
    assert len(files) == 3
    assert [f.name[:2] for f in files] == ["01", "02", "03"]


@pytest.mark.parametrize(
    "url",
    ["https://www.youtube.com/@jawed/videos", "https://www.youtube.com/@jawed"],
)
def test_youtube_channels_are_rejected(url, tmp_path):
    provider = default_providers().for_url(url)

    with pytest.raises(ProviderError, match="Channels and profiles"):
        provider.resolve(url)
    with pytest.raises(ProviderError, match="Channels and profiles"):
        provider.download(url, DownloadOption.VIDEO_BEST, tmp_path, lambda p: None)
    assert not list(tmp_path.iterdir())


def test_youtube_playlist_resolves_capped():
    url = "https://www.youtube.com/playlist?list=UU-lHJZR3Gqxm24_Vd_AJ5Yw"

    info = default_providers().for_url(url).resolve(url)

    assert info.kind == MediaKind.VIDEO and info.item_count
    assert info.thumbnail is None or "ytimg.com" in info.thumbnail


def test_soundcloud_profile_is_rejected_but_set_resolves():
    provider = default_providers().for_url("https://soundcloud.com/garyvee")

    with pytest.raises(ProviderError, match="Channels and profiles"):
        provider.resolve("https://soundcloud.com/garyvee")
    set_url = "https://soundcloud.com/the-concept-band/sets/the-royal-concept-ep"
    assert provider.resolve(set_url).kind == MediaKind.AUDIO


def test_x_video_download(tmp_path):
    url = "https://x.com/captainamerica/status/719944021058060289"
    provider = default_providers().for_url(url)

    info = provider.resolve(url)
    [file] = provider.download(url, DownloadOption.VIDEO_BEST, tmp_path, lambda _: None)

    assert (info.platform, info.kind) == ("x", MediaKind.VIDEO)
    assert "video" in {kind for kind, _ in streams(file)}


def test_x_photo_download(tmp_path):
    url = "https://x.com/perrypumas/status/894001459754180609"
    provider = default_providers().for_url(url)

    info = provider.resolve(url)
    files = provider.download(url, DownloadOption.IMAGE_ORIGINAL, tmp_path, lambda _: None)

    assert (info.platform, info.kind, info.item_count) == ("x", MediaKind.IMAGE, 4)
    assert info.uploader == "perrypumas"
    assert [f.name for f in files] == [f"00{n}_894001459754180609.jpg" for n in range(1, 5)]
