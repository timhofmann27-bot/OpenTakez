"""Pure matching of Spotify metadata to recordings found on YouTube Music.

Slice 2 of docs/plans/spotify.md. No I/O: every function takes plain values, so the scoring
is fully unit-testable and Spotify changes to inputs can never break it.
"""

import difflib
import re
import unicodedata
from collections.abc import Iterable
from typing import Any

# Weights for title similarity, artist match and duration; they sum to 1. Missing Spotify
# artists renormalize the score onto the other two signals.
_WEIGHTS = {"title": 0.5, "artist": 0.2, "duration": 0.3}
# A wrong, barely fitting match is worse than a failure, so scores under this are no match.
THRESHOLD = 0.75
# A matching take is at most this many seconds off the Spotify duration: 5, plus 1 because search
# results can round the length up by a second.
DURATION_TOLERANCE = 6.0

_BRACKETS_RE = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
_NONWORD_RE = re.compile(r"[^a-z0-9]+")


def normalize(text: str) -> str:
    """Fold a title or artist string: no version tags, accents, punctuation or case."""
    if not text:
        return ""
    text = _BRACKETS_RE.sub(" ", text.casefold())
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return _NONWORD_RE.sub(" ", text).strip()


def title_score(spotify: str, candidate: str) -> float:
    return difflib.SequenceMatcher(None, normalize(spotify), normalize(candidate)).ratio()


def artist_score(spotify: str, candidate: str) -> float:
    """Share of Spotify artist name tokens that appear in the candidate's channel or title."""
    tokens = normalize(spotify).split()
    if not tokens:
        return 0.0
    haystack = normalize(candidate)
    found = sum(1 for token in tokens if token and token in haystack)
    return found / len(tokens)


def duration_score(spotify: float | None, candidate: float | None) -> float:
    """1.0 inside the tolerance window, 0.0 when either duration is unknown or too far off."""
    if spotify is None or candidate is None:
        return 0.0
    delta = abs(float(spotify) - float(candidate))
    return 1.0 if delta <= DURATION_TOLERANCE else 0.0


def score(
    title: str,
    artists: str,
    duration: float | None,
    candidate_title: str | None,
    candidate_artists: str,
    candidate_duration: float | None,
) -> float:
    """Weighted 0-1 score of how well a candidate recording fits the Spotify metadata."""
    values = {
        "title": title_score(title, candidate_title or ""),
        "artist": artist_score(artists, candidate_artists),
        "duration": duration_score(duration, candidate_duration),
    }
    total, result = 0.0, 0.0
    for name, weight in _WEIGHTS.items():
        if name == "artist" and not normalize(artists):
            continue
        total += weight
        result += weight * values[name]
    return result / total if total else 0.0


def best_match(
    candidates: Iterable[dict[str, Any]],
    title: str,
    artists: list[str],
    duration: float | None,
) -> dict[str, Any] | None:
    """The best candidate or None if none clears the threshold (a failure for the user)."""
    joined = ", ".join(name for name in artists if name)
    required = bool(joined)
    best, best_value = None, 0.0
    for entry in candidates:
        if not isinstance(entry, dict):
            continue
        channel = entry.get("channel") or entry.get("uploader") or ""
        artist_value = artist_score(joined, channel)
        # The search was for "artists title": a recording with no trace of the artist at all
        # is never the one, so no amount of title or duration similarity may rescue it.
        if required and not artist_value:
            continue
        value = score(title, joined, duration, entry.get("title"), channel, entry.get("duration"))
        if value > best_value:
            best, best_value = entry, value
    return best if best_value >= THRESHOLD else None
