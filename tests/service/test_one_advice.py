"""What to photograph next is said once. A pass of each kind is built, a preview with open gaps
beside it, and every surface's words are held against the block "Before the next pass"."""

import json
import math
import re

import pytest
from test_agent_view import API, VIEW, agent_of, app, start, studio, upload, wait_for
from test_fullpass import HEADER, link
from test_next_pass_route import folder_of, wall
from test_roles import phone

from recon import next_pass, rough
from recon.coach import COACH_VERSION
from recon.coach.actions import ACTIONS
from recon.coach.plan import plan as planned
from recon.service import agent_view
from recon.service import share as share_mod
from recon.stages.datasheet import _focal_limits

__all__ = ["app", "studio"]  # fixtures

# The start of a sentence that tells a person how to photograph.
TASK = re.compile(
    r"(?:^|[.:;] )((?:Add (?:light|photographs)|Take|Shoot|Go round|Photograph|Walk|Carry the walk"
    r"|Move|Tilt|Stop for|Lay|Wipe|Keep|Lock|Use a wider|Use one lens|Light the|Get closer"
    r"|Hold still|Fly|Print|Join the parts|Where the camera allows it, use)\b[^.]*)"
)
NOTHING_SAID = ("Nothing more is needed", "Nothing to shoot again", "Nothing to change")


def _finding(fid: str, actions: list[str], kind: str = "measured", evidence=(), **more) -> dict:
    return {
        "id": fid,
        "kind": kind,
        "severity": "weakens",
        "title": f"Title of {fid}.",
        "because": "Because.",
        "check": {"what": "a count", "now": 3, "should": "fall", "unit": ""},
        "evidence": [
            {"what": what, "value": value, "unit": "", "source": "s"} for what, value in evidence
        ],
        "photographs": [],
        "more": 0,
        "plan": actions,
        "rests_on_guess": [],
        "share": 0.5,
    } | more


def document(*findings: dict) -> dict:
    """The coach's analysis holding these, with the plan it would make of them."""
    return {
        "coach_version": COACH_VERSION,
        "made_at": "2026-01-01T00:00:00Z",
        "plan": planned(list(findings)),
        "findings": list(findings),
        "not_assessed": [],
        "state": {},
        "thresholds": {},
    }


# Every finding that asks for photographs, in the words the coach gives it.
ASKING = (
    _finding("photographs-not-placed", ["retake-stretch", "from-scratch"]),
    _finding("photographs-left-out", ["from-scratch"]),
    _finding("blurred-photographs", ["move-slower", "leave-out-bad"]),
    _finding("shutter-too-slow", ["faster-shutter"], "estimate"),
    _finding("one-height", ["two-heights"]),
    _finding("size-unknown", ["set-distance", "print-markers"]),
    _finding(
        "focal-length-undetermined",
        ["tilt-round"],
        evidence=[("the product's advice", ACTIONS["tilt-round"]["do"])],
    ),
)
TOO_FEW = _finding(
    "too-few-photographs",
    ["smaller-steps", "two-heights"],
    evidence=[("photographs to add, at least", 17)],
)


@pytest.fixture
def analysed(monkeypatch):
    held = {"now": document()}
    monkeypatch.setattr(agent_view.Coaching, "_analyse", staticmethod(lambda *_: held["now"]))
    return held


def made(studio, photographs: int) -> tuple[str, str]:
    pid = studio.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    run = studio.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    for i in range(1, photographs + 1):
        assert upload(studio, pid, run, i).status_code == 202
    link(studio)
    job = wait_for(studio, pid, start(studio, pid))
    assert job["state"] == "done", job
    return pid, run


def stored(folder, pid, run, studio, unplaced=0, round_to=None, limits=(), focal=None) -> None:
    """The stored pass as one of photographs alone with a mesh; `round_to` stands the cameras on
    a circle from 0 to that many degrees."""
    names = [p["photo_id"] for p in studio.get(f"{API}/projects/{pid}/photos").json()["photos"]]
    sheet = json.loads((folder / "datasheet.json").read_text())
    sheet["inputs"] = {"photos": [{"run_id": run, "photo_id": n} for n in names]}
    sheet["frame"] = {"up": "+z"}
    sheet["mesh"] = {"triangles": 1000}
    sheet["limits"] = list(limits)
    if focal:
        sheet["focal"] = focal
    sheet["registration"] = {"photos": len(names), "registered": len(names) - unplaced}
    sheet["sfm"] = {
        "unplaced": [{"photo": f"{run}/{n}", "why": "too few matches"} for n in names[:unplaced]]
    }
    (folder / "datasheet.json").write_text(json.dumps(sheet))
    lens = {"width": 100, "height": 100, "fx": 80, "fy": 80, "cx": 50, "cy": 50, "model": "PINHOLE"}
    cameras, points = [], []
    for i, name in enumerate(names[unplaced:]):
        at, turn = [0, 0, 0], [[1, 0, 0], [0, 0, 1], [0, -1, 0]]
        if round_to:
            a = math.radians(round_to * i / (len(names) - 1))
            at = [4 * math.cos(a), 4 * math.sin(a), 1.5]
            turn = [
                [-math.sin(a), 0, -math.cos(a)],
                [math.cos(a), 0, -math.sin(a)],
                [0, -1, 0],
            ]
        cameras.append({"run_id": run, "photo_id": name, "position": at, "rotation": turn} | lens)
    if round_to:
        points = [
            [(n % 10) * 0.1 - 0.45, (n % 7) * 0.1 - 0.3, 1.0 + (n % 5) * 0.1, 1, 2, 3]
            for n in range(200)
        ]
    (folder / "cameras.json").write_text(json.dumps({"cameras": cameras, "points": points}))


def block(client, pid: str) -> dict:
    """The block once the coach has been read."""
    for _ in range(600):
        answer = client.get(f"{API}/projects/{pid}/next-pass")
        assert answer.status_code == 200, answer.text
        said = answer.json()
        if "more" not in said:
            return said
    raise AssertionError("the coach never finished")


def texts(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in texts(v)]
    if isinstance(value, list):
        return [s for v in value for s in texts(v)]
    return []


def words(value: object) -> object:
    """A string as an agent gets it, marked or the program's own."""
    return value["untrusted_text"] if isinstance(value, dict) else value


def surfaces(app, studio, tmp_path, pid: str, analysed) -> dict[str, object]:
    """What every surface beside the block says, the Studio's own token and an agent's."""
    agent = agent_of(app, studio)

    def got(client, path: str):
        answer = client.get(path)
        assert answer.status_code == 200, f"{path}: {answer.text}"
        return answer.json()

    folder = folder_of(tmp_path, studio, pid)
    sheet = json.loads((folder / "datasheet.json").read_text())
    for _ in range(600):
        findings = got(studio, f"{API}/projects/{pid}/findings")
        if findings["state"] == "ready":
            break
    return {
        "the findings in the Studio": findings,
        "the report's datasheet": got(studio, f"{API}/projects/{pid}/datasheet"),
        "the share page": share_mod.about_card(sheet, {}),
        "an agent's coach": got(agent, f"{VIEW}/projects/{pid}/coach"),
        "an agent's report": got(agent, f"{VIEW}/projects/{pid}/quality"),
        "an agent's gap list": got(agent, f"{VIEW}/projects/{pid}/gaps"),
    }


def good(folder, pid, run, studio, analysed):
    stored(folder, pid, run, studio)


def thin(folder, pid, run, studio, analysed):
    stored(folder, pid, run, studio)
    (folder / "products").mkdir(exist_ok=True)
    rough.write(folder / "products" / "rough.ply", wall())
    analysed["now"] = document(*ASKING, TOO_FEW)


def side(folder, pid, run, studio, analysed):
    stored(folder, pid, run, studio, round_to=240)
    analysed["now"] = document(*ASKING)


def unplaced(folder, pid, run, studio, analysed):
    stored(folder, pid, run, studio, unplaced=3)
    analysed["now"] = document(*ASKING)


def no_rough(folder, pid, run, studio, analysed):
    stored(folder, pid, run, studio)
    where = {"frame": "model", "positions": [[0.0, 4.0, 0.0]]}
    analysed["now"] = document(*ASKING, TOO_FEW | {"where": where})


def too_few_nowhere(folder, pid, run, studio, analysed):
    stored(folder, pid, run, studio)
    analysed["now"] = document(*ASKING, TOO_FEW)


def stray(folder, pid, run, studio, analysed):
    stored(folder, pid, run, studio, unplaced=1)
    analysed["now"] = document(*ASKING)


def tilt(folder, pid, run, studio, analysed):
    focal = {"state": "undetermined", "parallel_views": True}
    stored(folder, pid, run, studio, limits=_focal_limits(focal), focal=focal)
    analysed["now"] = document(*ASKING)


def older(folder, pid, run, studio, analysed):
    stored(folder, pid, run, studio)
    analysed["now"] = document(*ASKING)
    assert upload(studio, pid, run, 40).status_code == 202


# Kind of pass -> (how many photographs, the kinds of task the block then holds).
PASSES = {
    good: (5, []),
    thin: (5, ["thin"]),
    side: (21, ["side"]),
    unplaced: (5, ["missed"]),
    no_rough: (5, ["thin"]),
    too_few_nowhere: (5, ["too-few"]),
    stray: (5, []),
    tilt: (5, ["tilt"]),
    older: (5, []),
}


@pytest.mark.parametrize("built", PASSES, ids=lambda f: f.__name__)
def test_every_surface_says_the_blocks_tasks_and_no_other(app, studio, tmp_path, analysed, built):
    photographs, kinds = PASSES[built]
    pid, run = made(studio, photographs)
    built(folder_of(tmp_path, studio, pid), pid, run, studio, analysed)
    said = block(studio, pid)
    assert [t["id"].split(":")[0] for t in said["things"]] == kinds
    assert block(phone(studio), pid) == said

    advice = agent_of(app, studio).get(f"{VIEW}/projects/{pid}/advice").json()
    assert "advice" not in advice, "the preview's list beside the pass's"
    theirs = advice["before_the_next_pass"]
    assert [
        (t["number"], words(t["do"]), words(t["why"]), words(t["where"])) for t in theirs["things"]
    ] == [(t["number"], t["do"], t["why"], t["where"]) for t in said["things"]]
    for key in ("headline", "added", "change", "note"):
        assert words(theirs[key]) == said[key], key

    tasks = [t["do"] for t in said["things"]]
    others = surfaces(app, studio, tmp_path, pid, analysed)
    for name, answer in others.items():
        for text in texts(answer):
            for sentence in TASK.findall(text):
                assert any(sentence in task for task in tasks), f"{name} says: {sentence}"
        assert "photographs to add" not in json.dumps(answer), name

    nothing = [s for s in texts([said, advice, *others.values()]) if s.startswith(NOTHING_SAID)]
    if tasks or said["added"]:
        assert nothing == []
    previews = studio.get(f"{API}/projects/{pid}/advice").json()
    assert not previews["summary"].startswith(NOTHING_SAID)


def test_an_agent_reads_the_previews_advice_where_no_pass_stands(app, studio):
    pid = studio.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    got = agent_of(app, studio).get(f"{VIEW}/projects/{pid}/advice").json()
    assert "advice" in got and "before_the_next_pass" not in got


def test_the_gap_list_keeps_its_instructions_for_photographs_the_pass_has_not_seen(
    app, studio, tmp_path, analysed
):
    pid, run = made(studio, 5)
    agent = agent_of(app, studio)

    def gaps() -> dict:
        return agent.get(f"{VIEW}/projects/{pid}/gaps").json()

    stored(folder_of(tmp_path, studio, pid), pid, run, studio)
    beside = gaps()
    assert beside["total"] == 3 and all(g["instruction"] is None for g in beside["gaps"])
    assert "Before the next pass" in beside["not_tasks"]
    assert upload(studio, pid, run, 40).status_code == 202
    later = gaps()
    assert "not_tasks" not in later and any(g["instruction"] for g in later["gaps"])


def test_the_comparison_would_see_a_task():
    """The pattern the test above leans on finds the coach's and the plan's own sentences."""
    asking = {a: ACTIONS[a]["do"] for a in ("retake-stretch", "smaller-steps", "two-heights")}
    assert all(TASK.findall(do) for do in asking.values())
    assert all(TASK.findall(a["do"]) for a in ACTIONS.values() if a["kind"] == "capture")
    assert TASK.findall(next_pass.NOTHING) == []
