"""One plan from the findings: each action once, in the rule's order, with the number that should
change for each finding it answers."""

import pytest

from recon.coach.plan import plan
from recon.coach.report import readable

pytestmark = pytest.mark.unit


def _finding(fid, severity, actions, share=0.5, now=1):
    check = {"what": f"the number of {fid}", "now": now, "should": "fall", "unit": ""}
    return {
        "id": fid,
        "severity": severity,
        "plan": actions,
        "check": check,
        "share": share,
    }


def test_the_worst_class_first_then_the_share_it_concerns():
    found = [
        _finding("lost", "blocks", ["retake-stretch"], 0.05),
        _finding("thin", "weakens", ["dense-full-size", "two-heights"], 0.3, 0.6),
        _finding("finger", "weakens", ["clear-lens"], 0.4),
        _finding("flat", "note", ["two-heights", "add-texture"], 1.0, 0.03),
        _finding("size", "limit", ["set-distance"], 1.0),
    ]
    got = plan(found)
    assert [a["id"] for a in got] == [
        "retake-stretch",  # answers a blocks finding, however small its share
        "clear-lens",  # weakens, 0.4
        "two-heights",  # weakens, 0.3, and a note besides
        "dense-full-size",  # weakens, 0.3
        "set-distance",  # a limit on everything stays under any damage
        "add-texture",  # a note on everything stays under a limit
    ]
    heights = got[2]
    assert heights["harm"] == {"weakens": 0.3, "note": 1.0}
    assert [(a["finding"], a["check"]["now"]) for a in heights["answers"]] == [
        ("thin", 0.6),
        ("flat", 0.03),
    ]


def test_a_findings_own_numbers_word_its_action():
    found = [_finding("slow", "weakens", ["move-slower"])]
    found[0]["said"] = {"move-slower": "Turn no faster than 8 degrees per second."}
    assert plan(found)[0]["do"] == "Turn no faster than 8 degrees per second."


def test_the_readable_form_leads_with_three_lines_of_the_plan():
    found = [
        _finding("a", "weakens", ["two-heights", "smaller-steps", "set-distance", "move-slower"])
    ]
    document = {
        "coach_version": "0.3",
        "reconstruction": "rec-a",
        "plan": plan(found),
        "findings": [],
        "state": {},
        "not_assessed": [],
    }
    lines = readable(document).splitlines()
    assert lines[2].startswith("Plan (most harm first")
    assert [line[:4] for line in lines[3:9:2]] == ["  1.", "  2.", "  3."]
    assert "should fall" in lines[4] and "weakens 0.50" in lines[3]
    assert lines[9] == "  Also: set-distance"
