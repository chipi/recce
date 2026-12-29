"""The document as a whole: the same bytes for the same input, what cannot be judged, the order
and the command."""

import json

import pytest
from coach_rig import analyse, write

from recon import cli
from recon.coach import report
from recon.coach.actions import ACTIONS
from recon.ruler import complete

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(complete, "LONG_SIDE", 64)


def _unsized(sheet):
    sheet["scale"] = {"state": "arbitrary"}
    sheet["registration"]["pieces"] = 2


def test_the_same_input_gives_the_same_bytes_and_the_worst_comes_first(tmp_path):
    rec = write(tmp_path / "rec-a", change=_unsized)
    first = report.encode(analyse(rec))
    assert first == report.encode(analyse(rec))
    document = json.loads(first)
    assert document["coach_version"] == "0.6"
    assert document["made_at"] == "2026-01-01T00:00:00Z"
    assert [f["severity"] for f in document["findings"]][:2] == ["blocks", "limit"]
    assert str(tmp_path) not in first


def test_missing_inputs_are_listed_and_nothing_fails(tmp_path):
    rec = tmp_path / "rec-bare"
    rec.mkdir()
    (rec / "datasheet.json").write_text("{}")
    document = analyse(rec)
    assert document["findings"] == []
    unjudged = {n["what"] for n in document["not_assessed"]}
    assert {
        "where the cameras stood",
        "coverage",
        "surface agreement",
        "blur and exposure",
        "the gap list",
        "the model's size",
        "the strength of the matching",
        "repeatability",
        "cost",
    } <= unjudged


def test_every_action_says_how_or_that_recce_cannot(tmp_path):
    for action in ACTIONS.values():
        assert action["kind"] in ("capture", "processing", "reference")
        assert action["do"] and action["why"] and action["cost"]
        assert action["recce_can"] is (action["how"] is not None)


def test_the_thresholds_say_where_they_come_from(tmp_path):
    listed = analyse(write(tmp_path / "rec-a"))["thresholds"]
    assert listed["covered_fair"]["from"].startswith("a first guess")
    assert listed["blurred_of_median"]["value"] == 0.35


def test_the_command_writes_the_analysis_and_prints_it(tmp_path, capsys):
    rec = write(tmp_path / "rec-a", change=_unsized)
    out = tmp_path / "out" / "analysis.json"
    assert cli.main(["coach", "analyse", "--reconstruction", str(rec), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["reconstruction"] == "rec-a"
    said = capsys.readouterr().out
    assert "[blocks]" in said and "Not assessed:" in said
    assert said.splitlines()[2].startswith("Plan (most harm first") and said.index(
        "Plan"
    ) < said.index("Why (the findings)")
    inside = ["--reconstruction", str(rec), "--out", str(rec / "x.json")]
    assert cli.main(["coach", "analyse", *inside]) == 2
    assert cli.main(["coach", "analyse", "--reconstruction", str(tmp_path / "none")]) == 2
