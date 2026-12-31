"""The seen scene (seen_scene) with its targets to mark by hand, and the calls that mark them."""

import seen_scene as scene
from svc_helpers import AUTH, HEADER, make_app  # noqa: F401 - the tests take both from here

API = scene.API
LABELS = [f"P{i + 1}" for i in range(len(scene.TARGETS))]


def new_run(client, pid):
    body = {"kind": "capture_set", "device": "test", "manifest": HEADER}
    return client.post(f"{API}/projects/{pid}/runs", json=body).json()["run_id"]


def run_of(client, pid):
    """The first run of a project that `start` made."""
    return client.app.state.store.get(pid).run_ids()[0]


def made(tmp_path):
    return make_app(tmp_path)


def start(client, observations=None, points=None):
    """A project with the scene's photographs, a full pass and the surveyed points."""
    pid = client.post(f"{API}/projects", json={"name": "Summit"}).json()["id"]
    scene.build(client.app, client, pid, new_run(client, pid))
    give(client, pid, observations, points)
    return pid


def give(client, pid, observations=None, points=None):
    body = {"unit": "m", "points": points or scene.points_csv()}
    if observations is not None:
        body["observations"] = observations
    got = client.put(f"{API}/projects/{pid}/check-points", json=body)
    assert got.status_code == 200, got.text
    return got.json()


def at(index, label):
    """Where the photograph `index` sees the point, in pixels of its full size."""
    return [float(v) for v in scene.observed(index, scene.TARGETS[int(label[1:]) - 1])]


def photo_id(index):
    return f"{index:06d}.png"


def inside(index, label):
    x, y = at(index, label)
    return 0 < x < scene.FULL_W and 0 < y < scene.FULL_H


def body(label, index, run, photo=None, pixel=None):
    x, y = pixel or at(index, label)
    return {"label": label, "run_id": run, "photo_id": photo or photo_id(index), "x": x, "y": y}


def mark(client, pid, label, index, run=None, **more):
    said = body(label, index, run or run_of(client, pid), **more)
    got = client.put(f"{API}/projects/{pid}/check-points/marks", json=said)
    assert got.status_code == 200, got.text
    return got.json()


def mark_all(client, pid, labels=LABELS, indices=range(scene.CAMERAS), **more):
    for label in labels:
        for index in indices:
            if inside(index, label):
                mark(client, pid, label, index, **more)


def unmark(client, pid, label, index):
    params = {"label": label, "run_id": run_of(client, pid), "photo_id": photo_id(index)}
    return client.delete(f"{API}/projects/{pid}/check-points/marks", params=params)


def overview(client, pid):
    got = client.get(f"{API}/projects/{pid}/check-points/marks")
    assert got.status_code == 200, got.text
    return got.json()


def point(client, pid, label):
    got = client.get(f"{API}/projects/{pid}/check-points/marks/point", params={"label": label})
    assert got.status_code == 200, got.text
    return got.json()


def report(client, pid):
    got = client.get(f"{API}/projects/{pid}/check-points")
    assert got.status_code == 200, got.text
    return got.json()


def csv_of(marked):
    """An observations file of the same marks, to every digit."""
    lines = ["photo,label,x,y\n"]
    for label, index in marked:
        x, y = at(index, label)
        lines.append(f"DSC{index:05d}.JPG,{label},{x!r},{y!r}\n")
    return "".join(lines)
