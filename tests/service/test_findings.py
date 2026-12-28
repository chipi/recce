"""The full pass's findings in the Studio: the coach's analysis, what is shown as measured and
what only as a possible cause."""

import threading

from test_agent_view import VIEW, agent_of, app, passed, studio

from recon.coach import COACH_VERSION
from recon.service import agent_view, measure_api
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
    assert [f["id"] for f in found["measured"]] == ["blurred-photographs", "size-unknown"]
    assert [f["id"] for f in found["possible"]] == ["shutter-too-slow", "grey-dark-parts"]
    assert found["not_computed"] == [{"what": "coverage", "why": "no mesh in products"}]
    blurred, unsized = found["measured"]
    assert blurred["instruction"] == "Turn no faster than 9 degrees a second."
    assert blurred["weak"] == "Looks soft or blurred"
    assert unsized["instruction"].startswith("Measure one distance") and unsized["weak"] is None
    assert found["possible"][1]["instruction"] is None


def test_a_size_given_since_the_pass_takes_back_what_said_there_is_none(
    studio, passed, monkeypatch
):
    _made(monkeypatch)
    monkeypatch.setattr(
        measure_api.Scales, "effective", lambda self, rec: {"state": "from-reference"}
    )
    found = get(studio, passed[0])
    assert [f["id"] for f in found["measured"]] == ["blurred-photographs"]


def test_a_real_pass_is_analysed_once_and_an_agent_reads_the_same(app, studio, passed):
    pid = passed[0]
    found = get(studio, pid)
    assert found["state"] == "ready" and found["not_computed"]
    rec = found["reconstruction"]
    folder = studio.app.state.store.get(pid).layout.where(f"recce/reconstructions/{rec}")
    assert (folder / f"coach-{COACH_VERSION}.json").is_file()
    coach = agent_of(app, studio).get(f"{VIEW}/projects/{pid}/coach").json()
    for part, measured in (("measured", True), ("possible", False)):
        theirs = [f["id"] for f in coach["findings"] if (f["kind"] == "measured") is measured]
        assert [f["id"] for f in found[part]] == theirs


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
