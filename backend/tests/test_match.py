import pytest

from app.providers.match import (
    artist_score,
    best_match,
    duration_score,
    normalize,
    score,
    title_score,
)


def entry(title, duration, uploader=None, channel=None, views=None, id="x"):
    return {
        "title": title,
        "duration": duration,
        "uploader": uploader,
        "channel": channel,
        "view_count": views,
        "id": id,
    }


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Never Gonna Give You Up", "never gonna give you up"),
        ("Song (feat. Other Artist)", "song"),
        ("Song (feat. Other Artist) - Remastered", "song remastered"),
        ("BÖHSE ONKELZ", "bohse onkelz"),
        ("Beyoncé - Halo [Live]", "beyonce halo"),
        ("AC/DC: Highway to Hell", "ac dc highway to hell"),
        # Version tags inside brackets disappear on both sides for a fair title comparison.
        (
            "Rick Astley - Never Gonna Give You Up (Official Video) (4K Remaster)",
            "rick astley never gonna give you up",
        ),
        ("Imagine - John Lennon (Official Video 1971)", "imagine john lennon"),
        ("", ""),
    ],
)
def test_normalize(raw, expected):
    assert normalize(raw) == expected


def test_accented_titles_fold():
    assert normalize("Müller") == normalize("muller")


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("Song X", "Song X (Official Video)", True),
        ("Song X", "Totally Different Song", False),
    ],
)
def test_title_score_bounds(a, b, expected):
    assert (title_score(a, b) > 0.4) if expected else (title_score(a, b) < 0.45)


def test_artist_score_counts_all_tokens():
    assert artist_score("Rick Astley", "Rick Astley - Topic") == 1.0
    assert artist_score("Rick Astley", "Random Chan") == 0.0
    # Half the tokens found counts as half a signal.
    assert artist_score("Foo Bar", "Foo Covers") == 0.5


def test_artist_score_with_no_artist_is_zero():
    assert artist_score("", "Anything") == 0.0


def test_duration_score_window_and_unknown():
    assert duration_score(200.0, 200.9) == 1.0
    assert duration_score(200.0, 205.0) == 1.0
    assert duration_score(200.0, 205.1) == 0.0
    assert duration_score(None, 200.0) == 0.0
    assert duration_score(200.0, None) == 0.0


def test_exact_fit_scores_one():
    value = score("Song X", "Muse", 200.3, "Song X (Official Video)", "Muse - Topic", 200.0)
    assert value == pytest.approx(1.0)


def test_score_renormalizes_without_artists():
    value = score("Song X", "", None, "song x", "No Clue", None)
    assert 0.6 <= value <= 0.7


def test_no_artist_traces_is_never_a_match():
    candidates = [entry("Song X (Official Video)", 201, "Nobody")]
    assert best_match(candidates, "Song X", ["Muse"], 200) is None


def test_exact_title_artist_duration_within_window():
    candidates = [entry("Song X (Official Video)", 201, "Muse - Topic")]

    assert best_match(candidates, "Song X", ["Muse"], 200.3) == candidates[0]


def test_duration_out_of_window_is_rejected():
    assert best_match([entry("Song X", 999, "Muse")], "Song X", ["Muse"], 200) is None


def test_unknown_spotify_duration_is_rejected():
    assert (
        best_match([entry("Song X (Official Video)", 229, "Muse")], "Song X", ["Muse"], None)
        is None
    )


def test_best_wins_even_when_other_fits():
    candidates = [
        entry("Song X (Official Video)", 201, "Muse"),
        entry("Song X (Remix by Other)", 200.2, "Other Guy"),
    ]
    assert best_match(candidates, "Song X", ["Muse"], 200) == candidates[0]


def test_official_channel_wins_over_reupload():
    reupload = entry("Song X", 214, "Amazing Lyrics", views=1_000_000)
    channel = entry("Song X (Official Video)", 213, "Muse", views=900_000)

    assert best_match([reupload, channel], "Song X", ["Muse"], 213.5) == channel


def test_below_threshold_is_no_match():
    no = entry("Ever So Long - Live 2023", 239, "Choir")

    assert best_match([no], "Ever So Long", ["Muse"], 290) is None
