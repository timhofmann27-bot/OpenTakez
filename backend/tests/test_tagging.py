"""The tag rewriting works on both audio layouts and embeds real image bytes."""

import subprocess
from pathlib import Path

import pytest
from mutagen.id3 import ID3
from mutagen.mp4 import MP4, MP4Cover

from app.providers.base import ProviderError
from app.providers.tagging import image_mime, tag_audio

_JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 20
_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20

TAGS = dict(
    title="Firestarter",
    artists=["The Prodigy", "Keith Flint"],
    album="The Fat of the Land",
    track=3,
    total=10,
    cover=_JPEG_BYTES,
)


@pytest.fixture(scope="module")
def real_audio(tmp_path_factory) -> dict[str, Path]:
    """One-second sine tones: the smallest real mp3 and m4a files ffmpeg writes."""
    out = tmp_path_factory.mktemp("audio")
    audio: dict[str, Path] = {}
    for name, codec in (("mp3", "libmp3lame"), ("m4a", "aac")):
        path = out / f"sine.{name}"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=1",
                "-b:a",
                "32k",
                "-codec:a",
                codec,
                str(path),
            ],
            check=True,
            capture_output=True,
        )
        audio[name] = path
    return audio


def tagged_copy(audio: dict[str, Path], kind: str, tmp_path: Path) -> Path:
    path = tmp_path / f"copy.{kind}"
    path.write_bytes(audio[kind].read_bytes())
    return path


def test_image_mime():
    assert image_mime(_JPEG_BYTES) == "image/jpeg"
    assert image_mime(_PNG_BYTES) == "image/png"
    assert image_mime(b"not an image") is None


def test_mp3_receives_every_tag(real_audio, tmp_path):
    path = tagged_copy(real_audio, "mp3", tmp_path)

    tag_audio(path, **TAGS)

    tags = ID3(path)
    assert tags["TIT2"].text[0] == "Firestarter"
    assert tags["TPE1"].text[0] == "The Prodigy, Keith Flint"
    assert tags["TALB"].text[0] == "The Fat of the Land"
    assert tags["TRCK"].text[0] == "3/10"
    apic = tags.getall("APIC")  # Cover frames are keyed by their (type, description).
    assert len(apic) == 1
    assert apic[0].mime == "image/jpeg"
    assert apic[0].data.startswith(b"\xff\xd8\xff")


def test_m4a_receives_every_tag(real_audio, tmp_path):
    path = tagged_copy(real_audio, "m4a", tmp_path)

    tag_audio(path, **TAGS)

    tags = MP4(path)
    assert tags["\xa9nam"] == ["Firestarter"]
    assert tags["\xa9ART"] == ["The Prodigy, Keith Flint"]
    assert tags["\xa9alb"] == ["The Fat of the Land"]
    assert tags["trkn"] == [(3, 10)]
    assert tags["covr"][0].imageformat == MP4Cover.FORMAT_JPEG
    assert bytes(tags["covr"][0]).startswith(_JPEG_BYTES[:2])


def test_m4a_embeds_png_when_cover_is_png(real_audio, tmp_path):
    path = tagged_copy(real_audio, "m4a", tmp_path)

    tag_audio(path, title="T", artists=["A"], album=None, track=None, total=None, cover=_PNG_BYTES)

    assert MP4(path)["covr"][0].imageformat == MP4Cover.FORMAT_PNG


def test_mp3_without_optional_tags(real_audio, tmp_path):
    path = tagged_copy(real_audio, "mp3", tmp_path)

    tag_audio(path, title="Solo", artists=["One"], album=None, track=None, total=None, cover=None)

    tags = ID3(path)
    assert tags["TIT2"].text[0] == "Solo"
    assert "TALB" not in tags
    assert "TRCK" not in tags
    assert "APIC" not in tags


def test_unknown_cover_format_is_ignored(real_audio, tmp_path):
    path = tagged_copy(real_audio, "mp3", tmp_path)

    tag_audio(path, title="T", artists=["A"], album=None, track=None, total=None, cover=b"jpeg? no")

    assert "APIC" not in ID3(path)


def test_unsupported_suffix_raises(real_audio, tmp_path):
    path = tmp_path / "copy.ogg"
    path.write_bytes(real_audio["mp3"].read_bytes())  # An ogg container with mp3 bytes.

    with pytest.raises(ProviderError, match="ogg"):
        tag_audio(path, title="T", artists=["A"], album=None, track=None, total=None, cover=None)


def test_corrupt_m4a_raises_proper_error(tmp_path):
    path = tmp_path / "corrupt.m4a"
    path.write_bytes(b"this is not an mp4 container at all")

    with pytest.raises(ProviderError, match="metadata"):
        tag_audio(path, title="T", artists=["A"], album=None, track=None, total=None, cover=None)
