"""Every sentence the gap list and the advice say, in every kind and capture mode."""

import itertools
import json
import re
from pathlib import Path

import pytest

from recon import advice
from recon.gaps import words
from recon.gaps.mode import mode_of
from recon.gaps.reword import reworded
from recon.service.runtime import ProjectRuntime

# Words for the model and the solver, not for a person holding a camera.
BANNED = re.compile(
    r"surface stops|saw past|device's position|thin angle|\bheld\b|registered|triangulat|reproject",
    re.IGNORECASE,
)


def _balanced(sentence: str) -> bool:
    open_ = []
    for ch in sentence:
        if ch in "([{":
            open_.append({"(": ")", "[": "]", "{": "}"}[ch])
        elif ch in ")]}" and (not open_ or open_.pop() != ch):
            return False
    return not open_ and sentence.count('"') % 2 == 0


def _no_repeats(text: dict):
    """No clause of four words or more stands twice on a card."""
    seen: dict[tuple, str] = {}
    for field in ("title", "instruction", "why", "where"):
        said = re.findall(r"[\w']+", text.get(field, "").lower())
        for i in range(len(said) - 3):
            clause = tuple(said[i : i + 4])
            assert seen.setdefault(clause, field) == field, (clause, text)


def _check(text: dict):
    assert 0 < len(text["short"]) <= words.SHORT_MAX, text["short"]
    for field, sentence in text.items():
        assert not BANNED.search(sentence), (field, sentence)
        assert _balanced(sentence), (field, sentence)
        assert sentence == sentence.strip() and "  " not in sentence, (field, sentence)
        assert sentence[0].isupper() or sentence[0].isdigit(), (field, sentence)
        if field in ("instruction", "why", "do"):
            assert sentence.endswith("."), (field, sentence)
        else:
            assert sentence[-1].isalnum(), (field, sentence)


ANCHOR = {"photo_id": "000019.heic", "run_id": "r", "distance_m": 0.4}


@pytest.mark.parametrize("variant", words.VARIANTS)
@pytest.mark.parametrize(
    "anchor, photo_id, reason, count",
    [
        (None, "000019.heic", "no_pairs_matched", 1),
        (ANCHOR, "DSC_6602.JPG", "too_few_matches", 7),
        (ANCHOR, "a long name from somebody's camera roll.jpg", "pose_not_solved", 2),
    ],
)
def test_every_gap_says_what_to_do_in_plain_words(variant, anchor, photo_id, reason, count):
    place = {"height_m": 1.0, "length_m": 1.6, "from": anchor}
    where = words.photo_list([photo_id]) if variant == "misplaced" else ""
    text = words.words(
        variant, place=place, photo_id=photo_id, reason=reason, count=count, where=where
    )
    _check(text)
    _no_repeats(text)
    # A card names a photograph once; `short` is the strip's, not the card's.
    card = " ".join(v for k, v in text.items() if k != "short")
    if variant != "misplaced":
        name = words.photo_name(photo_id if variant == "not_used" else "000019.heic")
        assert card.count(name) <= 1, text


def test_every_gap_kind_has_a_tag_and_the_studio_carries_the_same_ones():
    assert set(words.VARIANTS.values()) == set(words.LABELS)
    ts = (Path(__file__).parents[1] / "apps/studio/src/lib/model.ts").read_text()
    block = ts[ts.index("GAP_KINDS") : ts.index("gapLabel")]
    assert dict(re.findall(r"(\w+): '([^']+)'", block)) == words.LABELS


def test_where_names_the_photograph_to_start_from_only_when_it_is_near():
    place = {"height_m": 1.0, "length_m": 1.6, "from": ANCHOR}
    near = words.words("seen_once", place=place)
    assert near["instruction"] == (
        "2 more photos, one from a step to the left and one from a step to the right of where"
        " photo 19 was taken."
    )
    assert near["where"] == "1.6 m long, 1.0 m above the floor, 0.4 m from there"
    far = words.words("seen_once", place={**place, "from": {**ANCHOR, "distance_m": 4.0}})
    assert "photo 19" not in far["instruction"]
    assert far["where"].endswith("4.0 m from where photo 19 was taken")
    assert words.words("far", place=place)["where"].endswith("from where photo 19 was taken")


# The shapes `gaps.json` held before `text.short` (commit 44e550d).
_OLD_WHERE = "1.0 m above the floor, 0.4 m from where 000019.heic was taken"


def _old(kind, evidence, title="Old title", where=None, scope="region"):
    text = {"title": title, "instruction": "Old instruction.", "why": "Old why."}
    if where:
        text["where"] = where
    return {"id": f"gap-{kind}", "kind": kind, "scope": scope, "evidence": evidence, "text": text}


def test_a_stored_gap_list_is_worded_again_when_it_is_read():
    old = {
        "left_out": {"far": 2},
        "gaps": [
            _old(
                "not_seen",
                {"extent_m": 1.6, "edge_verdicts": {"seen_once": 9, "frontier": 1}, "runs": ["r"]},
                where=_OLD_WHERE,
            ),
            _old("far", {"samples": 50}, where="at floor level"),
            _old("few_photos", {"observations_per_point": {"median": 2}}),
            _old("few_photos", {"registered": 1}, scope="reconstruction"),
            _old("thin_angle", {}),
            _old(
                "photo_not_joined",
                {"photo": {"id": "000007.heic"}, "solver": {"reason_code": "too_few_matches"}},
                scope="photo",
            ),
            _old("pose_disagreement", {"photos": ["000012.heic", "000013.heic"]}),
        ],
    }
    before = json.dumps(old)
    new = reworded(old)
    assert json.dumps(old) == before and new["left_out"] == {"far": 2}
    for gap in new["gaps"]:
        _check(gap["text"])
        _no_repeats(gap["text"])
    edge = new["gaps"][0]
    assert edge["text"]["short"] == "Shoot it again from two sides"
    assert edge["text"]["where"] == "1.6 m long, 1.0 m above the floor, 0.4 m from there"
    assert edge["place"]["from"] == {"photo_id": "000019.heic", "distance_m": 0.4, "run_id": "r"}
    assert new["gaps"][1]["text"]["where"] == "At floor level"
    assert new["gaps"][5]["text"]["title"] == "Retake photo 7"
    assert new["gaps"][6]["text"]["where"] == "Photos 12 and 13"
    assert reworded(new) == new


def test_a_stored_gap_that_cannot_be_read_keeps_its_words():
    kept = [
        _old("no_scale", {}),
        _old("not_seen", {}),
        _old("photo_not_joined", {}),
        _old("far", {}, where="somewhere over there"),
    ]
    assert reworded({"gaps": kept})["gaps"] == kept


def test_the_studio_serves_a_stored_list_in_todays_words(tmp_path):
    old = {"gaps": [_old("thin_angle", {})], "left_out": {}}
    (tmp_path / "gaps.json").write_text(json.dumps(old))
    runtime = object.__new__(ProjectRuntime)
    runtime._mode = lambda: "phone"
    runtime._read = lambda live, name: json.loads((tmp_path / name).read_text())
    assert runtime.gaps()["gaps"][0]["text"]["short"] == "Move to the side, shoot again"
    assert json.loads((tmp_path / "gaps.json").read_text()) == old


def _snapshot(n=40):
    cams = [{"photo_id": f"{i:06d}.heic", "position": {"x": i, "y": 0, "z": 1.2}} for i in range(n)]
    held = [{"photo_id": f"{i:06d}.heic", "reason": "no_pairs_matched"} for i in (10, 11, 12)]
    held += [{"photo_id": f"{i:06d}.heic", "reason": "too_few_tracks"} for i in range(13, 22)]
    held += [{"photo_id": f"{i:06d}.heic", "reason": "disagrees_with_device"} for i in (30, 31)]
    return {"cameras": cams, "held": held}


@pytest.mark.parametrize("kind", advice.KINDS)
def test_every_piece_of_advice_says_what_to_do_in_plain_words(kind):
    gaps = {"gaps": [], "left_out": {"not_seen": 87, "far": 13, "few_photos": 9}}
    out = advice.advise(_snapshot(), gaps, kind)
    want = {"unmatched", "overlap", "height", "edges", "far", "few"}
    if kind in ("phone", "drone"):
        want.add("tracking")
    assert {i["id"] for i in out["items"]} == want
    assert _balanced(out["summary"]) and out["summary"].endswith(".")
    assert not BANNED.search(out["summary"])
    for item in out["items"]:
        _check({f: item[f] for f in ("short", "title", "do", "why")})


def test_one_of_a_thing_reads_as_one():
    held = [{"photo_id": "000001.heic", "reason": "disagrees_with_device"}]
    cams = [{"photo_id": "000001.heic"}]
    measured = {"cameras": cams, "held": held, "surface": {"version": 1}}
    out = advice.advise(measured, {"gaps": []}, "phone")
    assert out["items"][0]["title"] == "Move steadily: 1 photo may be misplaced"
    assert out["summary"].startswith("1 thing to do differently on your next walk.")


@pytest.mark.parametrize("key, kind", list(itertools.product(advice._WORDS, advice.KINDS)))
def test_no_advice_line_is_too_long_for_the_strip(key, kind):
    if kind in advice._WORDS[key]:
        assert len(advice._WORDS[key][kind][0]) <= words.SHORT_MAX


# Each mode speaks of its own ground and its own way of moving.
_NOT_SAID = {
    "diver": r"\b(walk|step|floor|drone|fly)",
    "drone": r"\b(walk|step|floor|swim|fin)",
    "camera": r"within 2 m|full pass|\b(swim|fly|fin)\b",
    "phone": r"\b(swim|fly|fin)\b",
}


@pytest.mark.parametrize("mode, variant", list(itertools.product(advice.KINDS, words.VARIANTS)))
def test_every_gap_in_every_mode_speaks_that_modes_language(mode, variant):
    place = {"height_m": 1.0, "length_m": 1.6, "from": ANCHOR}
    where = words.photo_list(["000019.heic"]) if variant == "misplaced" else ""
    text = words.words(
        variant, place=place, photo_id="000019.heic", count=3, where=where, mode=mode
    )
    _check(text)
    _no_repeats(text)
    said = " ".join(v for k, v in text.items() if k != "label").lower()
    assert not re.search(_NOT_SAID[mode], said), said
    if variant in ("seen_once", "seen_by_one"):
        way = {"diver": "fin kick", "drone": "further left", "phone": "step", "camera": "step"}
        assert way[mode] in said, said


def test_the_ground_has_each_modes_name():
    for mode, ground in {"phone": "floor", "diver": "bottom", "drone": "ground"}.items():
        assert ground in words.place_line(1.0, None, None, mode=mode)
        assert words.place_line(0.0, None, None, mode=mode) == f"At {ground} level"


@pytest.mark.parametrize(
    "workflow, mode",
    [("iphone", "phone"), ("camera", "camera"), ("dslr", "camera"), ("action", "camera"),
     ("uw-dslr", "diver"), ("uw-action", "diver"), ("drone", "drone"), ("gone", None),
     ("my-reef", "diver")],
)  # fmt: skip
def test_the_mode_comes_from_the_workflow_or_the_one_it_was_copied_from(workflow, mode):
    records = {"my-reef": {"based_on": {"id": "my-first", "version": 1}},
               "my-first": {"based_on": {"id": "uw-dslr", "version": 1}}}  # fmt: skip
    assert mode_of(workflow, records.get) == mode


def test_an_old_list_of_a_project_with_several_runs_names_the_run_where_it_can():
    def edge(name, evidence):
        return _old("not_seen", {"extent_m": 1.6, "edge_verdicts": {}, **evidence},
                    where=_OLD_WHERE) | {"id": name}  # fmt: skip

    both = {"runs": ["r1", "r2"], "photos": ["000019.heic"]}
    doc = {
        "runs": ["r1", "r2"],
        "gaps": [
            edge("one", {"runs": ["r2"], "photos": ["000019.heic", "000020.heic"]}),
            edge("two", both),
            edge("three", {"runs": ["r2"], "photos": ["000004.heic"]}),
        ],
    }
    one, two, three = reworded(doc)["gaps"]
    assert one["place"]["from"]["run_id"] == "r2"
    assert "run_id" not in two["place"]["from"] and "run_id" not in three["place"]["from"]


def test_an_old_list_is_worded_for_the_mode():
    doc = {"gaps": [_old("few_photos", {"views_median": 1}, where=_OLD_WHERE)]}
    text = reworded(doc, "diver")["gaps"][0]["text"]
    assert "fin kick" in text["instruction"] and "bottom" in text["where"]
