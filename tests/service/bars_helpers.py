"""The seen scene (seen_scene) with scale bars between its targets, and the calls that give and
mark them. The scene's model is in metres; a bar said `TIMES` as long as it is sizes it `TIMES`."""

import json
import math

import marks_helpers as m
import seen_scene as scene

from recon.service import check_points  # noqa: F401 - the tests wait for records by it

API = scene.API
# Each bar runs from one target to another.
ENDS = {"Red": (0, 1), "Blue": (2, 3), "Green": (4, 5)}
TIMES = 2.0
INDICES = (0, 1, 2, 3)


def true_length(name):
    a, b = ENDS[name]
    return math.dist(scene.TARGETS[a], scene.TARGETS[b])


def said(name, times=TIMES):
    return f"{true_length(name) * times:.6f}"


def sheet_of(client, pid):
    project = client.app.state.store.get(pid)
    return project.latest_reconstruction("full", status="done") / "datasheet.json"


def one_frame(client, pid, scale=None):
    """The scene's pass with its cameras and its fused surface in one frame, and with `scale` as
    what its datasheet says of its size."""
    path = sheet_of(client, pid)
    sheet = json.loads(path.read_text())
    sheet["sfm"].pop("upright", None)
    if scale is not None:
        sheet["scale"] = scale
    path.write_text(json.dumps(sheet))


def start(client, scale=None, frames=1):
    """A project with the scene's photographs and a full pass whose size nothing says."""
    pid = client.post(f"{API}/projects", json={"name": "Reef"}).json()["id"]
    scene.build(client.app, client, pid, m.new_run(client, pid), sheet_said=False)
    if frames == 1:
        one_frame(client, pid, scale)
    return pid


def add(client, pid, name="Red", length=None, unit="m", **more):
    body = {"name": name, "length": length or said(name), "unit": unit} | more
    got = client.post(f"{API}/projects/{pid}/bars", json=body)
    assert got.status_code == 201, got.text
    return next(b["id"] for b in got.json()["bars"] if b["name"] == name)


def url(pid, bar, end):
    return f"{API}/projects/{pid}/bars/{bar}/ends/{end}"


def target(name, end):
    return ENDS[name]["ab".index(end)]


def at(name, end, index):
    return m.at(index, f"P{target(name, end) + 1}")


def mark(client, pid, bar, name, end, index, pixel=None, photo=None):
    x, y = pixel or at(name, end, index)
    body = {"run_id": m.run_of(client, pid), "photo_id": photo or m.photo_id(index), "x": x, "y": y}
    got = client.put(url(pid, bar, end), json=body)
    assert got.status_code == 200, got.text
    return got.json()


def mark_end(client, pid, bar, name, end, indices=INDICES):
    for index in indices:
        if m.inside(index, f"P{target(name, end) + 1}"):
            mark(client, pid, bar, name, end, index)


def give(client, pid, name="Red", indices=INDICES, **more):
    """A bar with both its ends marked exactly."""
    bar = add(client, pid, name, **more)
    for end in "ab":
        mark_end(client, pid, bar, name, end, indices)
    return bar


def scale(client, pid, **params):
    got = client.get(f"{API}/projects/{pid}/scale", params=params)
    assert got.status_code == 200, got.text
    return got.json()


def listing(client, pid):
    got = client.get(f"{API}/projects/{pid}/bars")
    assert got.status_code == 200, got.text
    return got.json()


def change(client, pid, bar, **body):
    got = client.patch(f"{API}/projects/{pid}/bars/{bar}", json=body)
    assert got.status_code == 200, got.text
    return got.json()


def remove(client, pid, bar):
    got = client.delete(f"{API}/projects/{pid}/bars/{bar}")
    assert got.status_code == 200, got.text
    return got.json()
