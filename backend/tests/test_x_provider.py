import pytest
from yt_dlp.utils import DownloadError

from app.cookies import CookieStore
from app.providers import default_providers
from app.providers.base import DownloadOption, ProviderError
from app.providers.x import XProvider

POST = "https://x.com/someone/status/123"


class Fake:
    platform = "x"
    options = []

    def __init__(self, result, supported=True):
        self.result, self.supported, self.calls = result, supported, []

    def supports(self, url):
        return self.supported

    def resolve(self, url):
        self.calls.append(url)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def download(self, url, option, out_dir, on_progress, cancel=None):
        self.calls.append(option)
        return self.result


def no_video():
    return Fake(ProviderError("[twitter] 123: No video could be found in this tweet"))


def test_video_post_stays_on_yt_dlp():
    videos, photos = Fake("video"), Fake("photos")

    assert XProvider(videos, photos).resolve(POST) == "video"
    assert photos.calls == []


def test_post_without_video_falls_back_to_photos():
    assert XProvider(no_video(), Fake("photos")).resolve(POST) == "photos"


def test_other_errors_and_other_pages_do_not_fall_back():
    photos = Fake("photos")
    with pytest.raises(ProviderError, match="suspended"):
        XProvider(Fake(ProviderError("Account suspended")), photos).resolve(POST)
    with pytest.raises(ProviderError, match="No video"):
        XProvider(no_video(), photos).resolve("https://x.com/someone")
    assert photos.calls == []


def test_download_follows_the_option(tmp_path):
    videos, photos = Fake(["v"]), Fake(["p"])
    provider = XProvider(videos, photos)

    assert provider.download(POST, DownloadOption.VIDEO_720, tmp_path, print) == ["v"]
    assert provider.download(POST, DownloadOption.IMAGE_ORIGINAL, tmp_path, print) == ["p"]


def test_photos_are_refused_for_other_pages(tmp_path):
    provider = XProvider(Fake([]), Fake([], supported=False))

    with pytest.raises(ProviderError):
        provider.download("https://x.com/a", DownloadOption.IMAGE_ORIGINAL, tmp_path, print)


@pytest.mark.parametrize(
    "message",
    [
        "[twitter] 1: NSFW tweet requires authentication. Use --cookies",
        "[twitter] 1: You are not authorized to view this protected tweet. Use --cookies",
    ],
)
def test_restricted_posts_ask_for_a_login(message):
    videos = default_providers().for_url(POST)._videos

    error = videos._error(DownloadError(message))

    assert error.code == "login_required"


def test_uploaded_cookies_reach_both_tools(tmp_path):
    store = CookieStore(tmp_path, 1000)
    provider = default_providers(store).for_url(POST)

    assert provider._videos._cookies is store
    assert provider._photos._cookies is store
