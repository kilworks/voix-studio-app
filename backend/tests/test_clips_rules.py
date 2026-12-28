"""The rules of « Make a voice from clips ». Voice prints are made-up vectors: nobody's voice."""

import numpy as np
import pytest

from backend.clips import rules, steps
from backend.clips.rules import Part, Try


def person(number, away=0.0, noise=1):
    """A print of person ``number``; ``away`` moves it towards nobody in particular."""
    v = np.zeros(192)
    v[number] = 1.0
    v[100 + noise] = away
    return v / np.linalg.norm(v)


def part(name, who=0, start=0.0, length=5.0, **more):
    clip, _, number = name.partition("/")
    more.setdefault("print", person(who, 0.3, int(number or 0) % 50))
    return Part(id=name, clip=clip, start=start, end=start + length, **more)


# --- who speaks


def test_the_person_of_the_most_clips_comes_first_even_when_somebody_talks_longer():
    guest = [part(f"a/{i}", 1, length=10) for i in range(6)]
    host = [part(f"{c}/{i}", 0, length=4) for c in "abc" for i in range(3)]
    found = rules.people(guest + host)
    assert [len(g) for g in found] == [9, 6]
    assert {p.person for p in host} == {0} and {p.person for p in guest} == {1}


def test_one_person_in_two_places_is_one_person():
    desk = [part(f"a/{i}", length=6, print=person(0, 0.6, 1)) for i in range(3)]
    street = [part(f"b/{i}", length=6, print=person(0, 0.6, 2)) for i in range(3)]
    odd = Part("c/0", "c", 0, 9, rules.middle([part("x", 0, print=person(0, 1.6, 1))]))
    assert len(rules.people(desk + street + [odd])) == 1


def test_groups_that_drifted_apart_are_joined_when_their_middles_agree(monkeypatch):
    monkeypatch.setattr(rules, "SAME_PERSON", 0.99)
    one = [part(f"a/{i}", length=6, print=person(0, 0.4, 1)) for i in range(2)]
    two = [part(f"b/{i}", length=6, print=person(0, 0.4, 2)) for i in range(2)]
    other = [part(f"c/{i}", 5, length=6, print=person(5)) for i in range(2)]
    assert [len(g) for g in rules.people(one + two + other)] == [4, 2]


def test_only_the_stretch_of_the_person_is_kept_when_somebody_cuts_in():
    me, other = person(0), person(1)
    cut = part("a/0", length=9.0, start=2.0, windows=[me, me, me, other, me, me])
    assert rules.own_stretch(cut, me) == (2.0, 6.5)
    assert rules.own_stretch(part("a/1", length=6.0, windows=[me, other, me, other]), me) is None
    whole = part("a/2", length=7.0, windows=[me] * 4)
    assert rules.own_stretch(whole, me) == (0.0, 7.0)


def test_a_clip_where_somebody_similar_speaks_is_named():
    mine = [part(f"{c}/{i}", print=person(0)) for c in "ab" for i in range(3)]
    similar = [part("c/0", print=person(0, 1.6))]
    assert rules.clips_with_somebody_else(mine + similar) == {"c"}
    assert rules.clips_with_somebody_else(mine) == set()


# --- good parts


@pytest.mark.parametrize("change, reason", [
    ({}, None),
    ({"print": person(1)}, "somebody_else"),
    ({"together": True}, "together"),
    ({"tags": {"laugh": 0.3}}, "laugh"),
    ({"tags": {"shout": 0.2}}, "shout"),
    ({"tags": {"music": 0.2}}, "music"),
    ({"tags": {"laugh": 0.29, "shout": 0.19, "music": 0.19}}, None),
    ({"clipped": True}, "clipped"),
    ({"background_db": 5.9}, "noise"),
    ({"floor_db": 14.9}, "noise"),
    ({"words": "  "}, "no_words"),
    ({"words": "one"}, "pace"),
    ({"words": "a " * 40}, "pace"),
    ({"words": "we took the long road home that night"}, None),
    ({"length": 2.9}, "short"),
])
def test_why_a_part_is_not_used(change, reason):
    assert rules.why_not(part("a/0", **change), person(0), others=[person(1)]) == reason


def test_a_part_too_close_to_somebody_else_is_not_used():
    between = part("a/0", print=(person(0) + 0.95 * person(1)) / np.linalg.norm(person(0) + 0.95 * person(1)))
    assert rules.why_not(between, person(0)) is None
    assert rules.why_not(between, person(0), others=[person(1)]) == "somebody_else"


def test_the_marks_follow_what_is_heard():
    good = part("a/0", length=6, background_db=30, floor_db=30, words="w " * 15, language="en")
    poor = part("a/1", length=3, background_db=8, floor_db=16, words="w " * 14, language="en", separated=True,
                print=person(0, 0.9))
    first, second = (rules.grades(p, person(0), 2.5) for p in (good, poor))
    assert all(first[k] > second[k] for k in first)
    assert 0 <= rules.note(second) < rules.note(first) <= 100


def test_recordings_last_between_10_and_30_seconds_and_differ():
    parts = [part(f"a/{i}", length=4.5, pitch=100 + i) for i in range(12)]
    found = rules.recordings(parts, person(0))
    assert {"long", "short", "steady"} <= set(found)
    assert all(10 <= rules.seconds(p) <= 30 for p in found.values())
    ids = [tuple(p.id for p in r) for r in found.values()]
    assert len(set(ids)) == len(ids)
    assert rules.seconds(found["short"]) < rules.seconds(found["long"])
    assert rules.recordings(parts[:2], person(0)) == {}
    assert list(rules.recordings([part(f"a/{i}", length=6) for i in range(2)], person(0))) == ["long"]


def test_what_judges_is_never_in_the_recording():
    parts = [part(f"{c}/{i}", length=5) for c in "ab" for i in range(8)]
    rest, choose, judge = rules.set_aside(parts)
    assert not {p.clip for p in rest} & {p.clip for p in choose + judge}
    assert not {p.id for p in rest} & {p.id for p in choose + judge} and not {p.id for p in choose} & {p.id for p in judge}
    one_clip = [part(f"a/{i}", length=4) for i in range(8)]
    rest, choose, judge = rules.set_aside(one_clip)
    assert rules.seconds(rest) >= 10 and len(choose + judge) >= 4


def test_too_little_speech_is_said_with_the_figure():
    with pytest.raises(rules.NotEnough) as error:
        rules.set_aside([part(f"a/{i}", length=4) for i in range(4)] + [part("a/9", length=2)])
    assert error.value.clean == 16 and "16 s" in str(error.value) and "20 s" in str(error.value)


# --- tones


def test_tones_follow_the_habit_of_the_person():
    say = {"words": "w " * 12, "language": "en"}
    parts = [part(f"a/{i}", pitch=120, energy=-20.0, **say) for i in range(9)]
    loud = part("a/20", pitch=170, energy=-14.0, **say)
    soft = part("a/21", pitch=108, energy=-26.0, **say)
    rules.set_tones([*parts, loud, soft])
    assert (loud.tone, soft.tone, parts[0].tone) == ("excited", "calm", "neutral")


def test_a_tone_is_offered_only_with_enough_of_it():
    calm = [part(f"a/{i}", length=2.4, tone="calm", pitch=100) for i in range(2)]
    assert rules.tone_recording(calm, "calm") == []
    assert len(rules.tone_recording([*calm, part("a/9", length=2.4, tone="calm", pitch=101)], "calm")) == 3


def test_a_tone_must_be_heard_in_the_voice_made():
    assert rules.tone_is_heard(150, 120, 140, 120)
    assert not rules.tone_is_heard(150, 120, 121, 120)  # nearly the same as neutral
    assert not rules.tone_is_heard(150, 120, 100, 120)  # the other way
    assert not rules.tone_is_heard(122, 120, 150, 120)  # the person does not do it either
    assert not rules.tone_is_heard(0, 120, 150, 120)


# --- is the voice good enough


def test_the_thresholds_are_the_ones_measured():
    assert (rules.WORDS_MIN, rules.PART_OF_REAL, rules.ABOVE_OTHERS) == (85.0, 0.8, 0.2)
    assert rules.verdict(0.52, real=0.65, others=0.2, words=85) == []
    assert rules.verdict(0.51, real=0.65, others=0.2, words=85) == ["likeness"]
    assert rules.verdict(0.52, real=0.6, others=0.35, words=100) == ["likeness"]
    assert rules.verdict(0.6, real=0.6, others=0.1, words=84.9, repeats=True, rivals=[0.6]) == [
        "sounds_like_another", "words", "repeats"]


def test_the_closest_wins_only_if_it_says_the_words_at_the_right_pitch():
    tries = [Try("long", 0.70, 60, 120), Try("short", 0.66, 100, 180), Try("other", 0.60, 100, 121),
             Try("varied", 0.75, 100, 120, repeats=True)]
    assert rules.best(tries, 120).name == "other"
    assert rules.best(tries, 0).name == "short"


def test_a_tie_gives_the_same_winner_twice():
    assert rules.best([Try("long", 0.61, 100), Try("short", 0.60, 100)], 0).name == "short"
    assert rules.best([Try("long", 0.63, 100), Try("short", 0.60, 100)], 0).name == "long"


def test_real_parts_give_the_ceiling():
    middle, real = rules.target([person(0, 0.3, i) for i in range(4)])
    assert middle @ person(0) > 0.95 and 0.9 < real < 1


def test_words_are_compared_as_they_are_said():
    assert rules.words_heard("It costs fifty dollars.", "it costs $50") == 100
    assert rules.words_heard("The train leaves at seven", "the train leaves at eleven") == 80
    assert rules.words_heard("one", "a much longer thing entirely") == 0


def test_the_end_of_the_recording_said_first_is_caught():
    recording = "We walked down to the old harbour gate"
    assert rules.repeats_recording("old harbour gate the train leaves", "The train leaves", recording)
    assert not rules.repeats_recording("the train leaves", "The train leaves", recording)
    assert not rules.repeats_recording("well so the train leaves", "The train leaves", recording)


# --- the shape of a step


def test_a_step_without_a_clear_licence_or_a_fixed_version_is_refused():
    class Good(steps.Separator):
        name, licence = "Good", "mit"
        repo, revision, files = "a/b", "0" * 40, {"model.onnx": (10, "a" * 64)}

    steps.check("voice_alone", Good)
    for change in ({"licence": ""}, {"revision": "main"}, {"files": {"../model.onnx": (10, "a" * 64)}},
                   {"files": {"model.onnx": (10, "")}}):
        with pytest.raises(ValueError):
            steps.check("voice_alone", type("Bad", (Good,), change))
    with pytest.raises(ValueError):
        steps.check("who", Good)
    assert Good.size() == 10


def test_the_steps_of_the_app_are_in_order():
    for kind, step in steps.STEPS.items():
        steps.check(kind, step)
