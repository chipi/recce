"""One plan from the findings: each action once, in the rule's order, with the number that should
change for each finding it answers."""

import pytest

from recon.coach.plan import plan
from recon.coach.report import readable

pytestmark = pytest.mark.unit


def _finding(fid, severity, actions, now=1):
    check = {"what": f"the number of {fid}", "now": now, "should": "fall", "unit": ""}
    return {"id": fid, "severity": severity, "plan": actions, "check": check}


def test_blocks_first_then_how_many_it_answers_then_capture_before_processing():
    found = [
        _finding("lost", "blocks", ["retake-stretch", "thorough-features"], 6),
        _finding("thin", "weakens", ["dense-full-size", "two-heights"], 0.6),
        _finding("few", "weakens", ["two-heights", "smaller-steps"], 0.2),
        _finding("flat", "note", ["two-heights", "dense-full-size", "set-distance"], 0.03),
        _finding("size", "limit", ["set-distance"]),
    ]
    got = plan(found)
    assert [a["id"] for a in got] == [
        "retake-stretch",  # answers a blocks finding; capture before processing
        "thorough-features",
        "two-heights",  # three findings
        "dense-full-size",  # two, processing before reference
        "set-distance",
        "smaller-steps",  # one
    ]
    heights = got[2]
    assert [(a["finding"], a["check"]["now"]) for a in heights["answers"]] == [
        ("thin", 0.6),
        ("few", 0.2),
        ("flat", 0.03),
    ]
    assert len({a["id"] for a in got}) == len(got)


def test_the_readable_form_leads_with_three_lines_of_the_plan():
    found = [
        _finding("a", "weakens", ["two-heights", "smaller-steps", "set-distance", "hold-still"])
    ]
    document = {
        "coach_version": "0.2",
        "reconstruction": "rec-a",
        "plan": plan(found),
        "findings": [],
        "state": {},
        "not_assessed": [],
    }
    lines = readable(document).splitlines()
    assert lines[2] == "Plan"
    assert [line[:4] for line in lines[3:9:2]] == ["  1.", "  2.", "  3."]
    assert "should fall" in lines[4]
    assert lines[9] == "  Also: set-distance"
