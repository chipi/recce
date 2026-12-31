"""A new project takes its workflow from the first photographs that arrive."""

import json
import threading

from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, record, upload
from test_agent_view import agent_of
from test_develop_routes import raw, shots  # noqa: F401
from test_import import jpeg_bytes, settle
from test_videos import write_video
from test_workflows_routes import meta_file, mine, new_project, project_workflow

from recon import limits
from recon import workflows as wf
from recon.project.store import Project, workflow_ref
from recon.service import home, products

API = "/api/v1"
NO_POSES = {k: v for k, v in HEADER.items() if k != "pose_convention"}
UNPOSED = {k: v for k, v in record(1).items() if k != "pose"}


def recorded(app, pid) -> dict | None:
    return json.loads(meta_file(app, pid).read_text())["workflow"]


def folder(tmp_path, files: dict[str, bytes], name="card"):
    made = tmp_path / name
    made.mkdir()
    for file, data in files.items():
        (made / file).write_bytes(data)
    return made


def add(client, pid, where, **more) -> dict:
    resp = client.post(f"{API}/projects/{pid}/import", json={"folder": str(where), **more})
    assert resp.status_code == 200, resp.text
    for run in resp.json()["runs"]:
        settle(client, pid, run["run_id"])
    return resp.json()


def photos(tmp_path, name="card", shade=10):
    return folder(tmp_path, {"a.jpg": jpeg_bytes((shade, 2, 3))}, name)


def start_run(client, pid, manifest) -> str:
    resp = client.post(f"{API}/projects/{pid}/runs", json={"manifest": manifest})
    assert resp.status_code == 200, resp.text
    return resp.json()["run_id"]


def test_a_new_project_has_no_workflow_until_photographs_arrive(client, app):
    pid = new_project(client)
    assert recorded(app, pid) is None
    assert project_workflow(client, pid) is None
    assert client.get(f"{API}/projects").json()[0]["workflow"] is None
    # An older Recce reads the null as the default and opens the project.
    assert workflow_ref(recorded(app, pid))["id"] == "iphone"


def test_nothing_reads_a_project_without_a_workflow_as_the_phones(client, app):
    pid = new_project(client)
    used = {w["id"]: w["used_by"] for w in client.get(f"{API}/workflows").json()["workflows"]}
    assert not any(used.values())
    assert home.recorded_workflows(app.state.store.root) == []
    for path in ("", "/advice", "/next-pass", "/develop", "/jobs", "/findings"):
        assert client.get(f"{API}/projects/{pid}{path}").status_code < 500, path
    refused = client.post(f"{API}/projects/{pid}/full-pass", json={})
    assert refused.status_code == 409 and "no photographs" in refused.json()["detail"]
    with agent_of(app, client) as agent:
        [row] = agent.get(f"{API}/agent-view/projects").json()["projects"]
        assert row["workflow"] is None


def test_photographs_from_a_folder_choose_camera_and_say_so(client, app, tmp_path):
    pid = new_project(client)
    answer = add(client, pid, photos(tmp_path))
    assert answer["workflow_chosen"] == {
        "id": "camera",
        "name": "Camera photographs",
        "why": "they are photographs from a camera",
    }
    assert recorded(app, pid) == {"id": "camera", "version": 1}
    history = [h["what"] for h in client.get(f"{API}/projects/{pid}").json()["history"]]
    assert (
        "workflow: camera version 1, chosen because they are photographs from a camera" in history
    )
    later = add(client, pid, folder(tmp_path, {"b.mp4": b"not a video"}, "later"))
    assert "workflow_chosen" not in later
    assert recorded(app, pid)["id"] == "camera"


def test_only_raw_files_choose_dslr_and_develop_by_it(raw, client, app, tmp_path):  # noqa: F811
    pid = new_project(client)
    assert add(client, pid, shots(tmp_path))["workflow_chosen"]["id"] == "dslr"
    [group] = client.get(f"{API}/projects/{pid}/develop").json()["groups"]
    assert group["preset"] == "neutral" and group["matching"]["wb"] == [2.0, 1.0, 1.5]


def test_only_videos_choose_action_and_read_frames_by_it(client, app, tmp_path):
    pid = new_project(client)
    card = folder(tmp_path, {})
    write_video(card / "walk.mp4")
    answer = add(client, pid, card)
    assert answer["workflow_chosen"]["id"] == "action"
    [run] = client.get(f"{API}/projects/{pid}").json()["runs"]
    assert run["import"]["video"]["defaults"] is False


def test_a_mixture_chooses_camera(client, tmp_path):
    pid = new_project(client)
    card = folder(tmp_path, {"a.jpg": jpeg_bytes()})
    write_video(card / "walk.mp4")
    told = add(client, pid, card)["workflow_chosen"]
    assert (told["id"], told["why"]) == ("camera", "they are a mixture of files")


def test_an_import_that_brings_nothing_chooses_nothing(client, app, tmp_path):
    pid = new_project(client)
    answer = add(client, pid, folder(tmp_path, {"broken.jpg": b"not a photograph"}))
    assert answer["found"] == 0 and "workflow_chosen" not in answer
    assert recorded(app, pid) is None


def test_a_persons_choice_is_theirs(client, app, tmp_path):
    made = mine(client, "Mine")
    at_creation = new_project(client, "A", {"id": made["id"]})
    later = new_project(client, "B")
    assert client.patch(f"{API}/projects/{later}", json={"workflow": {"id": "drone"}}).is_success
    for n, (pid, chosen) in enumerate([(at_creation, made["id"]), (later, "drone")]):
        assert "workflow_chosen" not in add(client, pid, photos(tmp_path, f"c{n}", n))
        assert recorded(app, pid)["id"] == chosen


def test_an_imports_own_workflow_settles_an_unchosen_project_only(client, app, tmp_path):
    pid = new_project(client)
    first = add(client, pid, photos(tmp_path, "one"), workflow={"id": "uw-dslr"})
    assert "workflow_chosen" not in first
    assert recorded(app, pid)["id"] == "uw-dslr"
    add(client, pid, photos(tmp_path, "two", 99), workflow={"id": "drone"})
    assert recorded(app, pid)["id"] == "uw-dslr"


def send(client, pid, files: dict[str, bytes], **start) -> str:
    base = f"{API}/projects/{pid}/uploads"
    made = client.post(base, json=start)
    assert made.status_code == 200, made.text
    url = f"{base}/{made.json()['run_id']}"
    for name, data in files.items():
        assert client.post(f"{url}/files", files={"file": (name, data)}).status_code == 200
    return url


def test_an_upload_chooses_from_the_files_own_names(client, app):
    pid = new_project(client)
    url = send(client, pid, {"a.jpg": jpeg_bytes()})
    assert recorded(app, pid) is None, "files on their way are not yet in the project"
    answer = client.post(f"{url}/finish").json()
    assert answer["workflow_chosen"]["id"] == "camera"
    for run in answer["runs"]:
        settle(client, pid, run["run_id"])
    assert client.post(f"{url}/finish").json()["workflow_chosen"]["id"] == "camera"
    assert recorded(app, pid)["id"] == "camera"


def test_an_upload_that_names_a_workflow_settles_it(client, app):
    pid = new_project(client)
    url = send(client, pid, {"a.jpg": jpeg_bytes()}, workflow={"id": "action"})
    answer = client.post(f"{url}/finish").json()
    assert "workflow_chosen" not in answer
    for run in answer["runs"]:
        settle(client, pid, run["run_id"])
    assert recorded(app, pid)["id"] == "action"


def test_a_capture_of_the_phone_chooses_iphone(client, app):
    pid = new_project(client)
    run = start_run(client, pid, HEADER)
    assert recorded(app, pid) is None, "no photograph has arrived"
    assert upload(client, pid, run, 1).status_code == 202
    assert recorded(app, pid) == {"id": "iphone", "version": 1}


def test_a_capture_that_brought_nothing_chooses_nothing(client, app):
    pid = new_project(client)
    run = start_run(client, pid, HEADER)
    assert client.post(f"{API}/projects/{pid}/runs/{run}/end").json()["removed"] is True
    assert recorded(app, pid) is None


def test_poses_without_depth_are_the_phones_too(client, app):
    pid = new_project(client)
    run = start_run(client, pid, HEADER)
    assert upload(client, pid, run, 1, depth=False).status_code == 202
    assert recorded(app, pid)["id"] == "iphone"


def test_depth_without_poses_is_the_phones_too(client, app):
    pid = new_project(client)
    run = start_run(client, pid, NO_POSES)
    assert upload(client, pid, run, 1, meta=UNPOSED).status_code == 202
    assert recorded(app, pid)["id"] == "iphone"


def test_a_run_with_neither_chooses_from_its_first_file(client, app):
    pid = new_project(client)
    run = start_run(client, pid, NO_POSES)
    assert upload(client, pid, run, 1, depth=False, meta=UNPOSED).status_code == 202
    assert recorded(app, pid)["id"] == "camera"
    app.state.drain(pid)
    rt = app.state.runtime(app.state.store.get(pid))
    rt.placer.submit(lambda: None).result()
    assert rt._session.capture_mode == "camera"


def test_a_project_opened_between_the_photograph_and_the_choice_does_not_take_the_default(
    client, app, monkeypatch
):
    """A photograph is stored before its project's workflow is chosen. Anything that opens the
    project in between (a listing, a background job) saw photographs and no workflow, and settled
    it on the default of projects from before workflows."""
    pid = new_project(client)
    run = start_run(client, pid, NO_POSES)
    path = app.state.store.get(pid).path
    choose = wf.choose_first

    def opened_in_between(project, *args, **kwargs):
        Project(path)
        return choose(project, *args, **kwargs)

    monkeypatch.setattr(wf, "choose_first", opened_in_between)
    assert upload(client, pid, run, 1, depth=False, meta=UNPOSED).status_code == 202
    assert recorded(app, pid)["id"] == "camera"


def test_a_project_with_photographs_and_no_workflow_still_takes_the_default(client, app):
    pid = new_project(client)
    run = start_run(client, pid, NO_POSES)
    assert upload(client, pid, run, 1, depth=False, meta=UNPOSED).status_code == 202
    file = meta_file(app, pid)
    meta = json.loads(file.read_text())
    meta["workflow"] = None
    file.write_text(json.dumps(meta))
    assert Project(app.state.store.get(pid).path).workflow["id"] == "iphone"


def test_a_refused_photograph_chooses_nothing(client, app):
    pid = new_project(client)
    run = start_run(client, pid, HEADER)
    assert upload(client, pid, run, 1, meta={"index": "x"}).status_code >= 400
    assert recorded(app, pid) is None


def test_deleting_the_photographs_does_not_reopen_the_choice(client, app, tmp_path):
    pid = new_project(client)
    [run] = add(client, pid, photos(tmp_path))["runs"]
    assert client.delete(f"{API}/projects/{pid}/runs/{run['run_id']}").status_code == 200
    assert recorded(app, pid)["id"] == "camera"


def test_two_at_once_decide_once(client, app):
    pid = new_project(client)
    path = app.state.store.get(pid).path
    said = []
    together = threading.Barrier(8)

    def decide(wid):
        project = Project(path)
        together.wait()
        said.append((project.choose_workflow({"id": wid, "version": 1}), project.workflow["id"]))

    threads = [threading.Thread(target=decide, args=(w,)) for w in ["camera", "dslr"] * 4]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [made for made, _ in said].count(True) == 1
    assert len({wid for _, wid in said}) == 1


def test_photographs_an_older_recce_stored_keep_the_default(client, app, tmp_path):
    pid = new_project(client)
    add(client, pid, photos(tmp_path))
    path = meta_file(app, pid)
    path.write_text(json.dumps(json.loads(path.read_text()) | {"workflow": None}))
    assert project_workflow(client, pid)["id"] == "iphone"
    assert recorded(app, pid) == {"id": "iphone", "version": 1}


def test_an_export_keeps_the_choice_open(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as c:
        pid = new_project(c)
        archive = tmp_path / "out.zip"
        app.state.store.current.export(pid, archive)
        with archive.open("rb") as held:
            made = c.post(f"{API}/projects/import-archive", files={"file": ("p.zip", held)})
        assert made.status_code == 200, made.text
        assert made.json()["workflow"] is None and recorded(app, made.json()["id"]) is None


def test_a_dslr_pass_goes_without_the_splat_where_no_node_can_train_one():
    resolved = wf.resolve(next(w for w in wf.SYSTEM_WORKFLOWS if w["id"] == "dslr"))
    wanted, targets = wf.products_and_targets(resolved)
    node = {"name": "cpu", "state": "idle", "stages": ["sfm/colmap", "mesh/openmvs"]}
    kept, _, said = products.leave_out(wanted, {"targets": targets}, {"nodes": [node]})
    assert kept == ["mesh_dense"]
    assert said == ["No splat: no render node here can train one"]


def test_a_first_photograph_that_is_refused_settles_no_workflow(client, app, monkeypatch):
    pid = new_project(client)
    run = start_run(client, pid, HEADER)
    monkeypatch.setattr(limits, "PHOTOGRAPHS", 0)
    assert upload(client, pid, run, 1).status_code == 422
    assert recorded(app, pid) is None
    monkeypatch.undo()
    assert upload(client, pid, run, 1).status_code == 202
    assert recorded(app, pid)["id"] == "iphone"
