"""Videos among the files an import is given: the frames taken, what is stored, and what is
left out."""

import struct
import threading
from datetime import UTC, datetime

import cv2
import numpy as np
import pytest
from PIL import ExifTags, Image
from svc_helpers import png_bytes
from test_import import jpeg_bytes, settle

from recon import limits, video
from recon.project import inventory
from recon.service import videos
from recon.stages import camera_meta, external

API = "/api/v1"
# At 10 frames a second and the default 2 kept, a window is five frames: every third of them sharp.
FPS = 10
SHARP_AT = 2
MOVING, STILL = 40, 20


def _scene(seed: int) -> np.ndarray:
    blocks = np.random.default_rng(seed).integers(0, 255, (23, 90, 3), np.uint8)
    return cv2.resize(blocks, None, fx=16, fy=16, interpolation=cv2.INTER_NEAREST)


def write_video(path, moving=MOVING, still=STILL, fourcc="mp4v", seed=1):
    """A pan across a scene, four frames of each five blurred, then a camera that stands still."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*fourcc), FPS, (640, 360))
    if not writer.isOpened():
        pytest.skip(f"this OpenCV cannot write {fourcc}")
    wide = _scene(seed)
    for i in range(moving + still):
        x = 16 * min(i, moving)
        frame = wide[:360, x : x + 640].copy()
        if i < moving and i % 5 != SHARP_AT:
            frame = cv2.GaussianBlur(frame, (0, 0), 5)
        writer.write(frame)
    writer.release()
    return path


def dated(path, when: datetime):
    """Writes the movie header's creation time, which OpenCV leaves empty."""
    data = bytearray(path.read_bytes())
    at = data.index(b"mvhd") + 8
    seconds = int((when - datetime(1904, 1, 1, tzinfo=UTC)).total_seconds())
    data[at : at + 4] = struct.pack(">I", seconds)
    path.write_bytes(data)
    return path


def params(**more) -> dict:
    return {
        "frames_per_second": 2,
        "max_frames": 1500,
        "stem": "walk",
        "tag": "abc",
        "max_seconds": 3600,
        "max_pixels": 10**8,
        "reserve_bytes": 0,
        **more,
    }


def extract(tmp_path, source, name="out", **more):
    out = tmp_path / name
    out.mkdir()
    return out, video.extract(source, out, params(**more), tmp_path / "progress.json")


@pytest.fixture
def card(tmp_path):
    folder = tmp_path / "card"
    folder.mkdir()
    return folder


def add(client, project, folder, **more):
    return client.post(f"{API}/projects/{project}/import", json={"folder": str(folder), **more})


def taken(client, project, folder, **more):
    """An import that made runs, waited for: (the answer, the runs)."""
    answer = add(client, project, folder, **more)
    assert answer.status_code == 200, answer.text
    runs = [settle(client, project, r["run_id"], timeout=60) for r in answer.json()["runs"]]
    return answer.json(), runs


def action(client) -> str:
    made = {"name": "Dive", "workflow": {"id": "action"}}
    return client.post(f"{API}/projects", json=made).json()["id"]


# the frames


def test_the_sharp_frames_are_kept_and_neither_blurred_nor_repeated_ones(tmp_path):
    source = write_video(tmp_path / "walk.mp4")
    out, made = extract(tmp_path, source)
    kept = [f["index"] for f in made["frames"]]
    # The sharp one of each moving window, and one of the still end.
    assert kept[:8] == [SHARP_AT + 5 * n for n in range(8)]
    assert len(kept) == 9 and MOVING <= kept[8] < MOVING + 5
    assert made["looked"] == MOVING + STILL and made["duration_s"] == 6.0
    assert sorted(p.name for p in out.iterdir())[0] == "walk_f000002.jpg"
    again_out, again = extract(tmp_path, source, "again")
    assert again == made
    assert all((again_out / p.name).read_bytes() == p.read_bytes() for p in out.iterdir())


def test_the_rate_and_the_cap_thin_the_whole_video(tmp_path):
    source = write_video(tmp_path / "walk.mp4", moving=60, still=0)
    _, one = extract(tmp_path, source, "one", frames_per_second=1)
    assert len(one["frames"]) == 6
    _, few = extract(tmp_path, source, "few", max_frames=3)
    assert len(few["frames"]) == 3 and few["frames"][-1]["index"] >= 40


def test_frames_carry_their_time_and_name_their_video_as_the_camera(tmp_path):
    source = dated(write_video(tmp_path / "walk.mp4"), datetime(2026, 5, 1, 10, 0, tzinfo=UTC))
    out, made = extract(tmp_path, source)
    with Image.open(out / "walk_f000007.jpg") as im:
        detail = im.getexif().get_ifd(ExifTags.IFD.Exif)
    assert detail[ExifTags.Base.DateTimeOriginal] == "2026:05:01 10:00:00"
    assert detail[ExifTags.Base.SubsecTimeOriginal] == "700"
    metas = [camera_meta.read(out / f["file"]) for f in made["frames"]]
    # One camera of unknown focal length to the reconstruction (recon.sfm._camera_groups).
    keys = {tuple(m.get(k) for k in ("make", "model", "lens", "focal_mm", "f35")) for m in metas}
    assert keys == {(None, None, "video abc", None, None)}
    assert camera_meta.focal_pixels(metas[0], (640, 360)) is None


def _box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(body), kind) + body


def test_the_container_says_who_filmed_and_when(tmp_path):
    names = ["make", "model", "creationdate"]
    keys = b"".join(_box(b"mdta", f"com.apple.quicktime.{n}".encode()) for n in names)
    values = ["Apple", "iPhone 17", "2026-05-01T12:30:00+0200"]
    ilst = b"".join(
        _box(struct.pack(">I", i), _box(b"data", bytes(8) + v.encode()))
        for i, v in enumerate(values, 1)
    )
    meta = _box(b"hdlr", bytes(24)) + _box(b"keys", bytes(8) + keys) + _box(b"ilst", ilst)
    phone = tmp_path / "phone.mov"
    phone.write_bytes(_box(b"ftyp", b"qt  ") + _box(b"moov", _box(b"meta", meta)))
    said = video.container(phone)
    assert said["make"] == "Apple" and said["model"] == "iPhone 17"
    assert said["created"] == datetime(2026, 5, 1, 12, 30)
    gopro = tmp_path / "gopro.mp4"
    head = bytes(4) + struct.pack(">IIII", 0, 0, 1000, 90_000)
    udta = _box(b"udta", _box(b"FIRM", b"HD9.01.01.60.00"))
    gopro.write_bytes(_box(b"moov", _box(b"mvhd", head) + udta))
    assert video.container(gopro) == {"duration_s": 90.0, "make": "GoPro"}
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(_box(b"moov", b"\xff" * 40))
    assert video.container(broken) == {}


@pytest.mark.parametrize(("name", "fourcc"), [("a.mp4", "avc1"), ("h.mov", "hvc1")])
def test_h264_and_hevc_are_read(tmp_path, name, fourcc):
    source = write_video(tmp_path / name, moving=10, still=0, fourcc=fourcc)
    _, made = extract(tmp_path, source)
    assert len(made["frames"]) == 2


# the import


def test_a_video_becomes_a_run_of_photographs_beside_the_stills(client, app, card):
    project = action(client)
    write_video(card / "walk.mp4")
    (card / "a.jpg").write_bytes(jpeg_bytes())
    answer, (stills, run) = taken(client, project, card)
    assert answer["found"] == 1 and answer["runs"][1]["video"] == "walk.mp4"
    assert stills["photos"] == 1 and stills["device"] == "import"
    assert run["device"] == "video: walk.mp4" and run["photos"] == 9
    said = run["import"]["video"]
    assert (said["state"], said["kept"], said["looked"]) == ("done", 9, 60)
    assert said["settings"] == {"frames_per_second": 2, "max_frames": 1500}
    assert said["defaults"] is False and run["import"]["stored"] == 9

    store = app.state.store.get(project)
    kept = store.run_dir(run["run_id"]) / "video" / "walk.mp4"
    assert kept.read_bytes() == (card / "walk.mp4").read_bytes()
    sha = inventory.sha256_file(kept)
    with store.db() as conn:
        rows = inventory.items(conn, ("import",), run["run_id"])
    original = next(r for r in rows if r["role"] == "video")
    assert (original["id"], original["sha256"]) == ("video/walk.mp4", sha)
    assert "source_sha256" not in original
    frames = [r for r in rows if r["role"] == "image"]
    assert {r["source_sha256"] for r in frames} == {sha}
    assert sorted(r["source_frame"] for r in frames)[:3] == [2, 7, 12]
    photo = store.photos(run["run_id"])[0]
    assert photo["record"]["source_name"] == "walk_f000002.jpg"
    assert photo["record"]["video"] == {"sha256": sha, "frame": 2}
    assert not any((app.state.store.root / ".uploads").glob("video-*"))


def test_the_check_of_the_files_covers_the_video(client, app, card):
    project = action(client)
    write_video(card / "walk.mp4")
    _, (run,) = taken(client, project, card)
    check = client.post(f"{API}/projects/{project}/verify").json()
    assert (check["checked"], check["ok"]) == (10, 10)
    store = app.state.store.get(project)
    with (store.run_dir(run["run_id"]) / "video" / "walk.mp4").open("ab") as f:
        f.write(b"x")
    check = client.post(f"{API}/projects/{project}/verify").json()
    assert [(m["id"], m["role"]) for m in check["mismatch"]] == [("video/walk.mp4", "video")]


@pytest.fixture
def no_decoding(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("the video was read again")

    return lambda: monkeypatch.setattr(videos.child, "run", refuse)


def test_the_same_video_again_is_not_read(client, card, no_decoding):
    project = action(client)
    write_video(card / "walk.mp4")
    taken(client, project, card)
    no_decoding()
    again = add(client, project, card).json()
    assert (again["found"], again["runs"], again["already"]) == (0, [], 1)
    # Under another name it is known by its bytes.
    (card / "walk.mp4").rename(card / "copy.mp4")
    again = add(client, project, card).json()
    assert (again["runs"], again["already"]) == ([], 1)


def test_a_deleted_frame_stays_out_until_it_is_asked_for(client, app, card):
    project = action(client)
    write_video(card / "walk.mp4")
    _, (run,) = taken(client, project, card)
    store = app.state.store.get(project)
    gone = store.photos(run["run_id"])[0]
    body = {"photos": [{"run_id": run["run_id"], "photo_id": gone["id"]}], "flag": "rejected"}
    assert client.patch(f"{API}/projects/{project}/photos", json=body).status_code == 200
    client.post(f"{API}/projects/{project}/photos/delete-rejected", json={})
    again = add(client, project, card).json()
    assert (again["runs"], again["deleted"], again["already"]) == ([], 1, 0)
    _, (back,) = taken(client, project, card, include_deleted=True)
    assert (back["photos"], back["import"]["duplicates"]) == (1, 8)
    assert store.photos(back["run_id"])[0]["sha256"] == gone["sha256"]
    # The video is kept once, under the run that first read it.
    assert len(list(store.runs_dir.glob("*/video/*"))) == 1
    assert add(client, project, card).json()["already"] == 1


def test_a_deleted_video_run_stays_out(client, card):
    project = action(client)
    write_video(card / "walk.mp4")
    _, (run,) = taken(client, project, card)
    assert client.delete(f"{API}/projects/{project}/runs/{run['run_id']}").status_code == 200
    again = add(client, project, card).json()
    assert (again["runs"], again["deleted"]) == ([], 1)
    _, (back,) = taken(client, project, card, include_deleted=True)
    assert back["photos"] == 9


def test_a_workflow_without_the_step_still_takes_the_video_and_says_so(client, project, card):
    write_video(card / "walk.mp4")
    _, (run,) = taken(client, project, card, workflow={"id": "camera"})
    said = run["import"]["video"]
    assert said["defaults"] is True and said["state"] == "done"
    assert said["settings"] == {"frames_per_second": 2, "max_frames": 1500}


def test_the_workflow_says_how_frames_are_chosen(client, card):
    made = client.post(f"{API}/workflows", json={"name": "Slow", "from": {"id": "action"}}).json()
    steps = {k: {"on": v["on"], "settings": v["settings"]} for k, v in made["steps"].items()}
    steps["frames"]["settings"] = {"frames_per_second": 0.5, "max_frames": 100}
    saved = client.put(f"{API}/workflows/{made['id']}", json={"steps": steps})
    assert saved.status_code == 200, saved.text
    for wrong in (0.1, 11, "2"):
        steps["frames"]["settings"]["frames_per_second"] = wrong
        assert client.put(f"{API}/workflows/{made['id']}", json={"steps": steps}).status_code == 422
    project = action(client)
    write_video(card / "walk.mp4")
    _, (run,) = taken(client, project, card, workflow={"id": made["id"]})
    assert run["photos"] == 3


# what is not a video, or too much of one


def test_a_file_that_is_no_video_makes_no_run(client, project, card):
    (card / "notes.mp4").write_text("not a video at all")
    # A playlist under a video's name must not reach a decoder that would follow it.
    (card / "list.mov").write_text("#EXTM3U\n#EXTINF:1,\n/etc/passwd\n")
    got = add(client, project, card).json()
    assert got["runs"] == [] and got["unreadable"] == 2
    assert {f["reason"] for f in got["not_imported_files"]} == {"not a video that can be read"}


def refused(client, project, folder) -> dict:
    _, (run,) = taken(client, project, folder)
    assert run["photos"] == 0
    assert client.get(f"{API}/projects/{project}").status_code == 200
    return run["import"]["video"]


def test_a_broken_video_is_refused_and_not_kept(client, app, project, card):
    whole = write_video(card / "walk.mp4").read_bytes()
    (card / "walk.mp4").write_bytes(whole[:2000])
    said = refused(client, project, card)
    assert said["state"] == "refused" and "video" in said["reason"]
    assert not list(app.state.store.get(project).runs_dir.glob("*/video/*"))


@pytest.mark.parametrize(
    ("limit", "value", "says"),
    [("VIDEO_SECONDS", 2, "longer than"), ("IMAGE_PIXELS", 1000, "megapixels")],
)
def test_a_video_over_a_limit_is_refused(client, project, card, monkeypatch, limit, value, says):
    write_video(card / "walk.mp4")
    monkeypatch.setattr(limits, limit, value)
    said = refused(client, project, card)
    assert said["state"] == "refused" and says in said["reason"]


def test_a_video_over_the_size_limit_makes_no_run(client, project, card, monkeypatch):
    write_video(card / "walk.mp4")
    monkeypatch.setattr(limits, "VIDEO_BYTES", 1000)
    got = add(client, project, card).json()
    assert got["runs"] == [] and "larger than" in got["not_imported_files"][0]["reason"]


def test_reading_past_its_time_is_stopped(client, app, project, card, monkeypatch):
    write_video(card / "walk.mp4")
    monkeypatch.setattr(limits, "VIDEO_DECODE_S", 0)
    said = refused(client, project, card)
    assert said["state"] == "failed" and "limit of 0 s" in said["reason"]
    assert not list(app.state.store.get(project).runs_dir.glob("*/video/*"))
    # Not remembered: the next import tries again.
    monkeypatch.setattr(limits, "VIDEO_DECODE_S", 600)
    _, (run,) = taken(client, project, card)
    assert run["photos"] == 9


def test_cancel_stops_the_reading(client, app, project, card, monkeypatch):
    write_video(card / "walk.mp4")
    reading = threading.Event()

    def slow(*a, stop, **k):
        reading.set()
        assert stop.wait(30)
        raise external.StoppedError

    monkeypatch.setattr(videos.child, "run", slow)
    url = f"{API}/projects/{project}/import/cancel"
    assert client.post(url).json() == {"cancelling": False}
    answer = add(client, project, card).json()
    assert reading.wait(30)
    assert client.post(url).json() == {"cancelling": True}
    run = settle(client, project, answer["run_id"], timeout=30)
    assert run["photos"] == 0 and run["import"]["video"]["state"] == "cancelled"
    assert not list(app.state.store.get(project).runs_dir.glob("*/video/*"))


# sent by a browser


def send(client, project, files: dict[str, bytes], only_new=True) -> dict:
    base = f"{API}/projects/{project}/uploads"
    upload = client.post(base, json={"count": len(files)}).json()["run_id"]
    for index, (name, data) in enumerate(files.items(), 1):
        route = "videos" if video.is_video(name) else "files"
        got = client.post(
            f"{base}/{upload}/{route}", files={"file": (name, data)}, data={"index": index}
        )
        assert got.status_code == 200, got.text
    return client.post(f"{base}/{upload}/finish?only_new={str(only_new).lower()}").json()


def test_a_video_sent_by_a_browser_is_taken_like_a_folders(client, app, tmp_path):
    project = action(client)
    data = write_video(tmp_path / "walk.mp4").read_bytes()
    done = send(client, project, {"walk.mp4": data, "a.png": png_bytes()})
    runs = [settle(client, project, r["run_id"], timeout=60) for r in done["runs"]]
    assert [r["photos"] for r in runs] == [1, 9]
    store = app.state.store.get(project)
    assert (store.run_dir(runs[1]["run_id"]) / "video" / "walk.mp4").read_bytes() == data
    assert not any((app.state.store.root / ".uploads").glob("upl-*"))
    again = send(client, project, {"walk.mp4": data})
    assert (again["runs"], again["already"], again["already_indices"]) == ([], 1, [1])


def test_each_route_takes_only_its_own_kind(client, project):
    base = f"{API}/projects/{project}/uploads"
    upload = client.post(base, json={}).json()["run_id"]
    for route, name in (("files", "walk.mp4"), ("videos", "a.jpg")):
        got = client.post(f"{base}/{upload}/{route}", files={"file": (name, b"x")})
        assert got.status_code == 422, got.text


def test_a_folder_says_its_videos_and_how_long_each_is(client, card):
    write_video(card / "walk.mp4")
    (card / "a.jpg").write_bytes(jpeg_bytes())
    got = client.post(f"{API}/import/permissions", json={"skip": True})
    assert got.status_code == 200
    root = next(
        p for p in client.get(f"{API}/import/places").json()["places"] if p["root"] != "home"
    )
    found = client.get(f"{API}/import/browse", params={"root": root["root"], "rel": "card"}).json()
    assert found["here"] == {"photographs": 1, "raw": 0, "videos": 1}
    assert found["videos"] == [{"name": "walk.mp4", "duration_s": 6.0}]
    assert found["samples"] == ["a.jpg"]


def test_an_unexpected_failure_on_one_video_does_not_end_the_import(
    client, project, card, monkeypatch
):
    write_video(card / "a.mp4")
    write_video(card / "b.mp4", seed=2)
    real = videos.child.run

    def breaks_once(*a, **k):
        monkeypatch.setattr(videos.child, "run", real)
        raise RuntimeError("something else")

    monkeypatch.setattr(videos.child, "run", breaks_once)
    _, (first, second) = taken(client, project, card)
    assert (first["import"]["video"]["state"], first["photos"]) == ("failed", 0)
    assert (second["import"]["video"]["state"], second["photos"]) == ("done", 9)
