import pytest

from notepilot.evaluation.wer import NORMALISATION_ID, compute_wer, load_text, normalise


def test_identical_is_zero():
    r = compute_wer("the quick brown fox", "the quick brown fox")
    assert r.wer == 0 and r.cer == 0 and r.hits == 4


def test_known_error_counts():
    # ref: a b c d ; hyp: a x c e f  -> 2 substitutions, 1 insertion -> 3/4
    r = compute_wer("a b c d", "a x c e f")
    assert (r.substitutions, r.deletions, r.insertions, r.hits) == (2, 0, 1, 2)
    assert r.wer == pytest.approx(0.75)
    assert r.normalisation == NORMALISATION_ID


def test_deletions():
    r = compute_wer("one two three four", "one four")
    assert r.deletions == 2 and r.wer == pytest.approx(0.5)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Hello, World!", "hello world"),
        ("follow-up on the API/SDK", "follow up on the api sdk"),
        ("It’s the team's job.", "it's the team's job"),
        ("  'quoted'   words ", "quoted words"),
        ("Deadline: 5 PM", "deadline 5 pm"),
    ],
)
def test_normalisation(raw, expected):
    assert normalise(raw) == expected


def test_case_and_punctuation_do_not_count():
    assert compute_wer("Ship it on Friday.", "ship it on friday").wer == 0


def test_numbers_are_not_normalised():
    assert compute_wer("five people", "5 people").wer == pytest.approx(0.5)


def test_empty_hypothesis_is_full_error():
    r = compute_wer("one two", "")
    assert r.wer == 1.0 and r.deletions == 2


def test_empty_reference_rejected():
    with pytest.raises(ValueError):
        compute_wer("  ...  ", "anything")


def test_load_text_plain_and_bad_json(tmp_path):
    p = tmp_path / "r.txt"
    p.write_text("hello there", encoding="utf-8")
    assert load_text(p) == "hello there"
    bad = tmp_path / "x.json"
    bad.write_text('{"foo": 1}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_text(bad)
