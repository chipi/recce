"""The full pass's findings in the Studio: the coach's analysis, what is shown as measured and
what only as a possible cause."""

import json
import re
import threading
from pathlib import Path

import pytest
from test_agent_view import VIEW, agent_of, app, passed, studio, upload

from recon.coach import COACH_VERSION
from recon.service import agent_view, findings_view, measure_api
from recon.service.auth import AGENT_ROUTES, ROUTES

__all__ = ["app", "passed", "studio"]  # fixtures

API = "/api/v1"


def _finding(fid: str, kind: str, plan: list[str], **more) -> dict:
    return {
        "id": fid,
        "kind": kind,
        "severity": "weakens",
        "title": f"Title of {fid}.",
        "because": "Because.",
        "evidence": [{"what": "photographs", "value": 2, "unit": "of 5", "source": "s"}],
        "photographs": [{"run_id": "run-a", "photo_id": "1.jpg"}],
        "more": 0,
        "plan": plan,
    } | more


DOCUMENT = {
    "coach_version": COACH_VERSION,
    "findings": [
        _finding("shutter-too-slow", "estimate", ["move-slower"]),
        _finding(
            "blurred-photographs",
            "measured",
            ["move-slower"],
            said={"move-slower": "Turn no faster than 9 degrees a second."},
        ),
        _finding("grey-dark-parts", "hypothesis", []),
        _finding("size-unknown", "measured", ["set-distance"]),
    ],
    "not_assessed": [{"what": "coverage", "why": "no mesh in products"}],
}


def _made(monkeypatch, document=DOCUMENT) -> None:
    monkeypatch.setattr(agent_view.Coaching, "_analyse", staticmethod(lambda *_: document))


def get(client, pid: str) -> dict:
    answer = client.get(f"{API}/projects/{pid}/findings")
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_only_what_is_measured_is_shown_as_measured(studio, passed, monkeypatch):
    _made(monkeypatch)
    found = get(studio, passed[0])
    assert found["state"] == "ready"
    assert [f["id"] for f in found["measured"]] == ["size-unknown"]
    assert [f["id"] for f in found["unchecked"]] == ["blurred-photographs"]
    assert [f["id"] for f in found["possible"]] == ["shutter-too-slow", "grey-dark-parts"]
    assert found["not_computed"] == [
        {"what": "How much of each photograph has surface", "why": "This pass has no mesh."}
    ]
    assert found["rerun"] is None
    blurred, unsized = found["unchecked"][0], found["measured"][0]
    assert blurred["instruction"] is None, "what to photograph is Before the next pass's"
    assert blurred["weak"] == "Looks soft or blurred"
    assert unsized["instruction"].startswith("Measure one distance") and unsized["weak"] is None
    assert found["possible"][1]["instruction"] is None


def test_an_instruction_is_said_in_this_sets_numbers_where_the_coach_has_them():
    said = {"fewer-products": "Switch off the splat."}
    document = {
        "findings": [_finding("cost", "measured", ["fewer-products"], said=said)],
        "not_assessed": [],
    }
    [shown] = findings_view.view(document)["unchecked"]
    assert shown["instruction"] == "Switch off the splat."


def test_a_size_given_since_the_pass_takes_back_what_said_there_is_none(
    studio, passed, monkeypatch
):
    _made(monkeypatch)
    monkeypatch.setattr(
        measure_api.Scales, "effective", lambda self, rec, serve=True: {"state": "from-reference"}
    )
    found = get(studio, passed[0])
    assert found["measured"] == []
    assert [f["id"] for f in found["unchecked"]] == ["blurred-photographs"]


def test_a_real_pass_is_analysed_once_and_an_agent_reads_the_same(app, studio, passed, monkeypatch):
    # What is found, not how soon: the analysis starts a process of its own.
    monkeypatch.setattr(agent_view, "COACH_WAIT_S", 60.0)
    pid = passed[0]
    found = get(studio, pid)
    assert found["state"] == "ready" and found["not_computed"]
    rec = found["reconstruction"]
    folder = studio.app.state.store.get(pid).layout.where(f"recce/reconstructions/{rec}")
    assert len(list(folder.glob(f"coach-{COACH_VERSION}-*.json"))) == 1
    coach = agent_of(app, studio).get(f"{VIEW}/projects/{pid}/coach").json()
    measured = [f["id"] for f in coach["findings"] if f["kind"] == "measured"]
    shown = findings_view.SHOWN_BY_DEFAULT
    assert [f["id"] for f in found["measured"]] == [i for i in measured if i in shown]
    assert [f["id"] for f in found["unchecked"]] == [i for i in measured if i not in shown]
    others = [f["id"] for f in coach["findings"] if f["kind"] != "measured"]
    assert [f["id"] for f in found["possible"]] == others


def test_a_long_analysis_says_it_is_computing(studio, passed, monkeypatch):
    release = threading.Event()

    def slow(*_):
        release.wait(30)
        return DOCUMENT

    monkeypatch.setattr(agent_view, "COACH_WAIT_S", 0.05)
    monkeypatch.setattr(agent_view.Coaching, "_analyse", staticmethod(slow))
    first = get(studio, passed[0])
    assert first["state"] == "computing" and first["retry_after_s"] > 0
    release.set()
    monkeypatch.setattr(agent_view, "COACH_WAIT_S", 30.0)
    assert get(studio, passed[0])["state"] == "ready"


def test_a_project_without_a_full_pass_has_none(studio):
    pid = studio.post(f"{API}/projects", json={"name": "Bare"}).json()["id"]
    assert studio.get(f"{API}/projects/{pid}/findings").status_code == 404


def test_the_route_is_the_studios_alone():
    route = ("GET", "/api/v1/projects/{project_id}/findings")
    assert ROUTES[route] == "owner" and route not in AGENT_ROUTES


def test_the_findings_shown_by_default_are_a_named_list():
    assert findings_view.SHOWN_BY_DEFAULT == {
        "photographs-not-placed",
        "photographs-left-out",
        "model-in-pieces",
        "too-few-photographs",
        "size-unknown",
        "size-not-checked",
        "mesh-misses-points",
        "several-lenses",
    }


def test_only_the_named_findings_are_shown_by_default():
    ids = [*sorted(findings_view.SHOWN_BY_DEFAULT), "cameras-at-one-height"]
    document = DOCUMENT | {"findings": [_finding(i, "measured", []) for i in ids]}
    found = findings_view.view(document)
    assert [f["id"] for f in found["measured"]] == ids[:-1]
    assert [f["id"] for f in found["unchecked"]] == ["cameras-at-one-height"]
    guessed = DOCUMENT | {"findings": [_finding("model-in-pieces", "estimate", [])]}
    assert findings_view.view(guessed)["measured"] == []


def test_a_guessed_cause_of_a_photograph_is_not_repeated_in_the_studio():
    measured = {"what": "photographs under the rule", "value": 2, "unit": "", "source": "s"}
    guessed = {"what": "most likely movement", "value": "1.jpg", "unit": "", "source": "s"}
    document = DOCUMENT | {
        "findings": [
            _finding(
                "blurred-photographs",
                "measured",
                [],
                evidence=[measured, guessed | {"guessed_cause": True}],
            )
        ]
    }
    (shown,) = findings_view.view(document)["unchecked"]
    assert shown["evidence"] == [measured]
    assert shown["photographs"] == [{"run_id": "run-a", "photo_id": "1.jpg"}]


FOCAL = DOCUMENT | {
    "findings": [
        _finding("focal-length-undetermined", "measured", []),
        _finding("focal-length-off-prior", "measured", []),
        _finding("size-unknown", "measured", []),
    ]
}
RERUN = (
    "This pass was made with an older camera solve: run it again to see whether its focal"
    " length is determined."
)


def _folder(studio, pid: str) -> Path:
    project = studio.app.state.store.get(pid)
    return project.latest_reconstruction("full", status="done")


@pytest.mark.parametrize(
    ("made_with", "trusted"),
    [
        (None, False),
        ({}, False),
        ({"versions": {"sfm/colmap": "9"}}, False),
        ({"versions": {"sfm/colmap": "18"}}, False),
        ({"versions": {"sfm/colmap": "19"}}, True),
        ({"versions": {"sfm/colmap": "20"}}, True),
    ],
)
def test_a_focal_finding_of_an_older_camera_solve_is_not_repeated(
    studio, passed, monkeypatch, made_with, trusted
):
    _made(monkeypatch, FOCAL)
    kept = _folder(studio, passed[0]) / "made_with.json"
    kept.unlink(missing_ok=True)
    if made_with is not None:
        kept.write_text(json.dumps(made_with))
    found = get(studio, passed[0])
    unchecked = [f["id"] for f in found["unchecked"]]
    focal = ["focal-length-undetermined", "focal-length-off-prior"]
    assert unchecked == (focal if trusted else [])
    assert found["rerun"] == (None if trusted else RERUN)
    assert [f["id"] for f in found["measured"]] == ["size-unknown"]
    assert found["possible"] == []


def test_an_older_pass_with_nothing_of_the_focal_length_is_not_asked_to_run_again():
    assert findings_view.view(DOCUMENT, solve=None)["rerun"] is None


def test_a_new_pass_or_changed_photographs_give_a_new_analysis(studio, passed, monkeypatch):
    pid, run = passed[:2]
    calls = []
    monkeypatch.setattr(
        agent_view.Coaching, "_analyse", staticmethod(lambda *_: calls.append(1) or DOCUMENT)
    )
    folder = _folder(studio, pid)
    for old in folder.glob("coach-*.json"):
        old.unlink()
    stale = folder / f"coach-{COACH_VERSION}.json"
    stale.write_text(json.dumps(DOCUMENT | {"findings": []}))

    assert get(studio, pid)["measured"] and get(studio, pid)["measured"]
    assert len(calls) == 1

    sheet = folder / "datasheet.json"
    sheet.write_text(json.dumps(json.loads(sheet.read_text()) | {"made_at": "2027-01-01"}))
    get(studio, pid)
    assert len(calls) == 2

    assert upload(studio, pid, run, 6).status_code == 202
    get(studio, pid)
    assert len(calls) == 3
    assert stale.is_file() and len(list(folder.glob(f"coach-{COACH_VERSION}-*.json"))) == 3


def test_every_thing_the_coach_can_fail_to_assess_has_plain_words():
    source = "".join(
        (Path(findings_view.__file__).parents[1] / "coach" / name).read_text()
        for name in ("facts.py", "findings.py")
    )
    named = set(re.findall(r'cannot\(\s*"([^"]+)"', source))
    named |= {
        "a covered or veiled lens, and movement blur",
        "why the dark parts of some photographs are grey",
        "blank or glossy surfaces as a cause of holes",
    }
    assert named - set(findings_view.NOT_ASSESSED) == set()


@pytest.mark.parametrize(
    ("what", "why", "said"),
    [
        ("cost", "no scorecard with cost figures: the Studio's files hold no times",
         "The Studio does not keep how long each step takes."),
        ("surface agreement", "the reconstruction keeps no sparse points (a phone-pose pass)",
         "A pass made from a phone's positions has no points to hold the mesh against."),
        ("blur and exposure of some photographs", "3 could not be read",
         "3 of the photographs could not be read."),
        ("why the dark parts of some photographs are grey",
         "not separable from dim light on this pass",
         "This pass cannot tell it apart from dim light."),
        ("the places the live preview marked to shoot again",
         "the live preview marked 3 places; 2 could be checked against this pass's mesh and 1"
         " has surface now. A full pass keeps no gap list of its own.",
         "The preview marked 3 places; of the 2 this pass can check, 1 now has surface."),
        ("something a later coach adds", "in its own words", "This pass cannot tell."),
    ],
)  # fmt: skip
def test_what_was_not_assessed_is_said_in_plain_words(what, why, said):
    document = DOCUMENT | {"not_assessed": [{"what": what, "why": why}]}
    (line,) = findings_view.view(document)["not_computed"]
    assert line["why"] == said
    assert "scorecard" not in line["what"] + line["why"]
