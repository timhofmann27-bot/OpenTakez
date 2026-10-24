"""Rewriting the tags of finished audio files from Spotify metadata.

The downloaded recording carries YouTube's tags; mutagen replaces title and artists in
place — no re-encode, no ffmpeg — and embeds the Spotify cover. Cover bytes come from
the caller, so this module is fully unit-testable.
"""

from pathlib import Path

from mutagen import MutagenError
from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1, TRCK
from mutagen.id3._util import ID3NoHeaderError
from mutagen.mp4 import MP4, MP4Cover

from app.providers.base import ProviderError

_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG"


def image_mime(data: bytes) -> str | None:
    """The MIME type of raw JPEG or PNG bytes; None for anything else."""
    if data.startswith(_JPEG_MAGIC):
        return "image/jpeg"
    if data.startswith(_PNG_MAGIC):
        return "image/png"
    return None


def tag_audio(
    path: Path,
    title: str,
    artists: list[str],
    album: str | None,
    track: int | None,
    total: int | None,
    cover: bytes | None,
) -> None:
    """Set the tags of an mp3 or m4a download in place; `track`/`total` number of items.

    The cover is embedded only for real JPEG or PNG bytes: a cosmetic extra must never
    break the download, and neither must a failed fit on an exotic file layout.
    """
    try:
        if path.suffix.lower() == ".mp3":
            _tag_mp3(path, title, artists, album, track, total, cover)
        elif path.suffix.lower() == ".m4a":
            _tag_m4a(path, title, artists, album, track, total, cover)
        else:
            raise ProviderError(f"{path.suffix} files can't carry Spotify metadata.")
    except (MutagenError, OSError) as e:
        raise ProviderError(f"The file metadata couldn't be written: {e}") from e


def _tag_mp3(
    path: Path,
    title: str,
    artists: list[str],
    album: str | None,
    track: int | None,
    total: int | None,
    cover: bytes | None,
) -> None:
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    # Frames are matched by ID, so YouTube's old title and artists are replaced, not
    # duplicated beside.
    tags.add(TIT2(text=[title]))
    tags.add(TPE1(text=[", ".join(artists)]))
    if album:
        tags.add(TALB(text=[album]))
    if track:
        tags.add(TRCK(text=[f"{track}/{total}" if total else f"{track}"]))
    if cover and (mime := image_mime(cover)):
        tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=cover))
    # v2.3 plays with the most players.
    tags.save(path, v2_version=3)


def _tag_m4a(
    path: Path,
    title: str,
    artists: list[str],
    album: str | None,
    track: int | None,
    total: int | None,
    cover: bytes | None,
) -> None:
    audio = MP4(path)
    if audio.tags is None:
        audio.add_tags()
    audio["\xa9nam"] = [title]
    audio["\xa9ART"] = [", ".join(artists)]
    if album:
        audio["\xa9alb"] = [album]
    if track:
        audio["trkn"] = [(track, total or 0)]
    if cover and image_mime(cover) == "image/png":
        audio["covr"] = [MP4Cover(cover, imageformat=MP4Cover.FORMAT_PNG)]
    elif cover:
        audio["covr"] = [MP4Cover(cover, imageformat=MP4Cover.FORMAT_JPEG)]
    audio.save()
