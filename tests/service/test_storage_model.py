"""Storage moves against random sequences of what can happen to them (ADR-0004, ADR-0006).

Two reviews in a row found sequences nobody had thought of. Here a seeded state machine starts
moves, kills them at random steps, takes disks away and puts them back, restarts the Studio,
presses whatever the Studio offers and makes files meanwhile. After every action:

1. every file ever made is whole at a place the catalog's pointer names, or at one the Studio
   has recorded and shows (an open move's ends, old copies, strays, kept files);
2. nothing made meanwhile is overwritten or deleted (each file's bytes are its own);
3. no catalog is left with a move that no offered action can close;
4. what the Studio offers, it accepts; what it does not offer, it refuses with 409;
5. nothing is written where a disk that is away should be.

A failure prints its seed and its actions. RECCE_MODEL_SEEDS=2000 runs more of them.
"""

import gc
import hashlib
import json
import logging
import os
import random
import shutil
from pathlib import Path

import pytest
from svc_helpers import png_bytes
from test_storage import API, captured, start
from test_storage_recovery import Crash

from recon.project import Project, layout, mounts, moves
from recon.service import app as app_mod
from recon.service import pending

SEEDS = int(os.environ.get("RECCE_MODEL_SEEDS", "200"))
BLOCK = 25
STEPS = 9
DISKS = ("d0", "d1", "d2")


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    """A catalog's folder holding one capture, a file set aside, a result and a thumbnail."""
    base = tmp_path_factory.mktemp("model-template")
    app, client = start(base)
    with client as c:
        pid, run = captured(c, count=1)
        app.state.drain(pid)
        shutil.rmtree(base / "projects" / "Room" / "recce" / "reconstructions")
        project = Project(base / "projects" / "Room")
        staged = base / "broken.jpg"
        staged.write_bytes(b"no photograph, and the only copy")
        pending.set_aside(project, run, staged, "broken.jpg", "not a photograph", None)
        result = project.recce_dir / "reconstructions" / "rec-1" / "products" / "mesh.ply"
        result.parent.mkdir(parents=True)
        result.write_bytes(b"a result")
        assert c.get(f"{API}/projects/{pid}/thumbs/{run}/000001.png").status_code == 200
    return base / "projects", pid, run


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class World:
    current: Path | None = None  # whose disks the mount table lists

    def __init__(self, base: Path, template, seed: int) -> None:
        self.base, self.seed = base, seed
        World.current = base
        self.random = random.Random(seed)  # noqa: S311 - a replayable sequence
        folder, self.pid, self.run = template
        for disk in (*DISKS, "away"):
            (base / disk).mkdir(parents=True)
        shutil.copytree(folder, base / "d0" / "projects")
        self.tracked = {
            digest(p): p.name
            for p in (base / "d0" / "projects").rglob("*")
            if p.is_file()
            and {"images", "depth", "confidence", "unreadable", "products"} & set(p.parts)
        }
        self.away: set[str] = set()
        self.done: list[str] = []
        self.count = 0
        self.kill_in: int | None = None
        self.off_the_list = False  # the person removed it: its files are theirs to keep
        self.app = self.client = None
        self.restart(log=False)

    # the Studio

    def _checkpoint(self, phase: str, detail: str) -> None:
        if self.kill_in is None:
            return
        self.kill_in -= 1
        if self.kill_in < 0:
            self.kill_in = None
            self.killed = f"{phase}: {detail}"
            raise Crash(self.killed)

    def restart(self, log: bool = True) -> None:
        if self.client is not None:
            self.client.__exit__(None, None, None)
        self.kill_in = None
        app = app_mod.create_app(
            projects_dir=self.base / "d0" / "projects",
            home=self.base / "home",
            launch_token="launch-token-for-tests",  # noqa: S106
            source_roots=[],
            import_from=[self.base],
            move_checkpoint=self._checkpoint,
            preview_factory=_preview,
        )
        self.app = app
        self.client = _client(app)
        self.client.__enter__()
        app.state.moves.wait(60)
        if log:
            self.done.append("restart")

    def close(self) -> None:
        self.client.__exit__(None, None, None)

    def phys(self, path: Path | str) -> Path:
        """Where a path's files really are: on a disk that is away, aside."""
        path = Path(path)
        if not path.is_relative_to(self.base):
            return path
        parts = path.relative_to(self.base).parts
        if parts and parts[0] in self.away:
            return self.base / "away" / Path(*parts)
        return path

    def catalogs(self) -> list[dict]:
        return json.loads((self.base / "home" / "catalogs.json").read_text())["catalogs"]

    def journals(self) -> list[dict]:
        found = (self.base / "home" / "moves").glob("*.json")
        return sorted((json.loads(p.read_text()) for p in found), key=lambda j: j["started"])

    def open_move(self) -> dict | None:
        row = self.client.get(f"{API}/catalogs").json()["catalogs"][0]
        return row["move"]

    def config(self) -> tuple[Path, layout.Config]:
        catalog = Path(self.catalogs()[0]["path"])
        return catalog, layout.read_config(self.phys(catalog))

    # actions

    def left(self) -> list[dict]:
        """What the Storage page lists of closed moves."""
        cat = self.client.get(f"{API}/catalogs").json()["catalogs"][0]["id"]
        return self.client.get(f"{API}/catalogs/{cat}/old-copies").json()["items"]

    def act(self) -> None:
        move = self.open_move()
        choices = ["away", "back", "restart", "late", "late"]
        if move is None:
            choices += ["move"] * 6 + ["delete"]
        else:
            choices += [a for a in move["actions"] if a != "cancel"] * 4 + ["refused"]
        if self.left():
            choices += ["old"] * 8
        if not self.away:
            choices = [c for c in choices if c != "back"]
        getattr(self, f"do_{self.random.choice(choices)}")()

    def do_away(self) -> None:
        here = [d for d in DISKS if d not in self.away]
        if not here:
            return
        disk = self.random.choice(here)
        shutil.move(self.base / disk, self.base / "away" / disk)
        self.away.add(disk)
        empty = self.random.random() < 0.3
        if empty:  # as a mount point that stays behind
            (self.base / disk).mkdir()
        self.done.append(f"away {disk}{' leaving an empty folder' if empty else ''}")
        self.restart(log=False)

    def do_back(self) -> None:
        disk = self.random.choice(sorted(self.away))
        self.back(disk)

    def back(self, disk: str) -> None:
        placeholder = self.base / disk
        if placeholder.exists():
            written = [str(p) for p in placeholder.rglob("*") if p.is_file()]
            assert not written, f"written where an away disk should be: {written}"
            shutil.rmtree(placeholder)
        shutil.move(self.base / "away" / disk, placeholder)
        self.away.discard(disk)
        self.done.append(f"back {disk}")

    def do_restart(self) -> None:
        self.restart()

    def _kill_maybe(self) -> str:
        self.killed = None
        if self.random.random() < 0.65:
            self.kill_in = self.random.randrange(40)
            return f" killed after {self.kill_in} steps"
        return ""

    def _settle(self) -> str:
        """After a move was started or resumed: wait, and if it died, start the Studio anew."""
        self.app.state.moves.wait(60)
        self.kill_in = None
        if self.killed:
            said = f" (died at {self.killed})"
            self.restart(log=False)
            return said
        return ""

    def do_move(self) -> None:
        kind = self.random.choice(["originals", "results", "caches", "catalog"])
        places = self.client.get(f"{API}/import/places").json()["places"]
        root = next(p["root"] for p in places if p["label"] == self.base.name)
        self.count += 1
        disk = self.random.choice([d for d in DISKS if d not in self.away] or ["d0"])
        to = {"root": root, "rel": disk, "new_folder": f"m{self.count}"}
        if kind != "catalog" and self.random.random() < 0.2:
            to = None
        cat = self.client.get(f"{API}/catalogs").json()["catalogs"][0]["id"]
        url = f"{API}/catalogs/{cat}" + ("" if kind == "catalog" else f"/locations/{kind}")
        verb = self.client.patch if kind == "catalog" else self.client.put
        checked = verb(url, json={"to": to, "check": True})
        if checked.status_code != 200 or checked.json()["refused"]:
            return
        kill = self._kill_maybe()
        where = "back inside the projects" if to is None else f"to {disk}/m{self.count}"
        resp = verb(url, json={"to": to})
        assert resp.status_code in (202, 409, 422, 507), resp.text
        self.done.append(f"move {kind} {where}{kill} -> {resp.status_code}")
        self.done[-1] += self._settle()

    def do_resume(self) -> None:
        move = self.open_move()
        kill = self._kill_maybe()
        resp = self.client.post(f"{API}/moves/{move['id']}/resume")
        self.done.append(f"resume{kill}")
        assert resp.status_code == 202, f"offered and refused: resume: {resp.text}"
        self.done[-1] += self._settle()

    def do_discard(self) -> None:
        move = self.open_move()
        resp = self.client.post(f"{API}/moves/{move['id']}/discard")
        self.done.append("discard")
        assert resp.status_code == 200, f"offered and refused: discard: {resp.text}"

    def do_abandon(self) -> None:
        move = self.open_move()
        name = self.catalogs()[0]["name"]
        body = {"confirm": name, "disk": move["missing"][0]}
        resp = self.client.post(f"{API}/moves/{move['id']}/abandon", json=body)
        self.done.append(f"give up on {Path(move['missing'][0]).name}")
        assert resp.status_code == 200, f"offered and refused: give up: {resp.text}"

    def do_refused(self) -> None:
        """What is not offered is refused, plainly."""
        move = self.open_move()
        for action in ("discard", "abandon"):
            if action not in move["actions"]:
                body = {"confirm": self.catalogs()[0]["name"], "disk": "nowhere"}
                resp = self.client.post(f"{API}/moves/{move['id']}/{action}", json=body)
                self.done.append(f"try {action}, not offered")
                assert resp.status_code == 409, f"{action}: {resp.status_code} {resp.text}"

    def do_old(self) -> None:
        items = self.left()
        if not items:
            return
        item = self.random.choice(items)
        url = f"{API}/moves/{item['move']}/old-copies"
        if item["removable"] and self.random.random() < 0.7:
            body = {"confirm": self.catalogs()[0]["name"]}
            resp = self.client.post(f"{url}/remove", json=body)
            self.done.append(f"remove {item['cause']} copies")
        else:
            resp = self.client.post(f"{url}/keep")
            self.done.append(f"keep {item['cause']} files")
        assert resp.status_code == 200, f"offered and refused: {resp.text}"

    def _make(self, path: Path) -> None:
        self.count += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"made {self.count} of seed {self.seed}".encode())
        self.tracked[digest(path)] = f"late {path.name}"

    def do_late(self) -> None:
        """A file appears where the Studio would write it now."""
        catalog, config = self.config()
        folder = self.phys(catalog) / "Room"
        if self.phys(catalog) != catalog or not (folder / "recce" / "project.json").is_file():
            return
        n = self.count + 1
        relative = self.random.choice(
            [
                f"runs/late{n}/images/{n}.jpg",
                f"runs/late{n}/unreadable/{n}.jpg",
                f".trash/photos/b{n}/{self.run}/images/{n}.jpg",
                f"recce/reconstructions/late{n}/{n}.ply",
                f"recce/thumbs/late{n}/{n}.jpg",
            ]
        )
        location = config.locations.get(layout.kind_of(relative))
        if location is None:
            self._make(folder / relative)
        elif (location / config.uid / layout.MARKER).is_file():
            self._make(location / config.uid / self.pid / relative)
        else:
            return
        self.done.append(f"make {relative}")

    def do_delete(self) -> None:
        resp = self.client.post(f"{API}/projects", json={"name": f"Later {self.count}"})
        if resp.status_code != 200:
            return
        pid = resp.json()["id"]
        files = {"file": ("a.png", png_bytes(), "image/png")}
        started = self.client.post(f"{API}/projects/{pid}/uploads", json={"device": "d"})
        if started.status_code == 200:
            upload = started.json()["run_id"]
            self.client.post(f"{API}/projects/{pid}/uploads/{upload}/files", files=files)
            self.client.delete(f"{API}/projects/{pid}/uploads/{upload}")
        name = f"Later {self.count}"
        self.count += 1
        gone = self.client.delete(f"{API}/projects/{pid}", params={"confirm": name})
        assert gone.status_code in (200, 409, 503), gone.text
        self.done.append(f"make and delete a project -> {gone.status_code}")

    # the invariants

    def named(self) -> set[Path]:  # noqa: C901 - one walk of every named place
        """Every file at a place the Studio names."""
        out: set[Path] = set()

        def whole(folder: Path) -> None:
            out.update(p for p in self.phys(folder).rglob("*") if p.is_file())

        for row in self.catalogs():
            catalog = Path(row["path"])
            real = self.phys(catalog)
            config = layout.read_config(real)
            for parent in (real, real / ".trash"):
                for record in parent.glob("*/recce/project.json"):
                    folder = record.parent.parent
                    pid = json.loads(record.read_text())["id"]
                    roots = {None: folder} | {
                        at: self.phys(at) / config.uid / pid for at in config.locations.values()
                    }
                    for at, root in roots.items():
                        out.update(
                            p
                            for p in root.rglob("*")
                            if p.is_file()
                            and config.locations.get(layout.kind_of(p.relative_to(root).as_posix()))
                            == at
                        )
        for journal in self.journals():
            over = journal["phase"] in ("done", "cancelled", "abandoned") or (
                journal["phase"] == "failed" and journal["rolled_back"]
            )
            pairs = journal["pairs"]
            if not over:
                for pair in pairs:
                    whole(Path(pair["source"]))
                    whole(Path(pair["target"]))
                continue
            named = [k["path"] for k in journal.get("kept", [])] + journal.get("strays", [])
            report = journal.get("abandoned") or {}
            named += report.get("not_taken", {}).get("files", [])
            out.update(self.phys(p) for p in named if self.phys(p).is_file())
            if journal["phase"] == "abandoned" or journal.get("stranded"):
                end = "source" if journal["phase"] == "abandoned" else "target"
                lines = (self.base / "home/moves" / f"{journal['id']}.manifest.jsonl").read_text()
                for line in lines.splitlines():
                    record = json.loads(line)
                    if record["t"] in ("file", "claim"):
                        path = Path(pairs[record["pair"]][end]) / record["rel"]
                        if self.phys(path).is_file():
                            out.add(self.phys(path))
        return out

    def check(self) -> None:
        held = {digest(p) for p in self.named()}
        lost = [name for sha, name in self.tracked.items() if sha not in held]
        if lost:
            anywhere = {digest(p): str(p) for p in self.base.rglob("*") if p.is_file()}
            where = [anywhere.get(s, "GONE") for s, n in self.tracked.items() if s not in held]
            raise AssertionError(f"not at any place the Studio names: {lost}; found: {where}")
        for disk in self.away:
            written = [str(p) for p in (self.base / disk).rglob("*") if p.is_file()]
            assert not written, f"written where an away disk should be: {written}"

    # no wedge

    def close_the_move(self) -> None:
        """With some disk perhaps gone for good, the offered actions reach "no move open"."""
        gone = set(self.random.sample(DISKS, 1)) if self.random.random() < 0.5 else set()
        for disk in sorted(self.away - gone):
            self.back(disk)
        for disk in sorted(gone - self.away):
            shutil.move(self.base / disk, self.base / "away" / disk)
            self.away.add(disk)
            self.done.append(f"{disk} is gone for good")
        self.restart()
        for _ in range(4):
            move = self.open_move()
            self.check()
            if move is None:
                return
            for action in ("discard", "abandon", "resume"):
                move = self.open_move()
                if move is not None and action in move["actions"]:
                    self.killed = None
                    getattr(self, f"do_{action}")()
                    self.check()
        move = self.open_move()
        if move is None:
            return
        catalog = Path(self.catalogs()[0]["path"])
        assert not catalog.joinpath("catalog.json").is_file(), (
            f"wedged: {move['phase']}, offered {move['actions']}, missing {move['missing']},"
            f" {move['error']}"
        )
        # The catalog's own disk is gone: it can be taken off the list.
        made = self.client.post(
            f"{API}/catalogs", json={"name": "Spare", "path": str(self.base / "spare")}
        )
        assert made.status_code == 200, made.text
        first, spare = (c["id"] for c in made.json()["catalogs"][:2])
        assert self.client.post(f"{API}/catalogs/{spare}/open").status_code == 200
        before = self.tracked.keys() & {digest(p) for p in self.base.rglob("*") if p.is_file()}
        removed = self.client.delete(f"{API}/catalogs/{first}")
        assert removed.status_code == 200, f"wedged: cannot be removed: {removed.text}"
        self.done.append("take the catalog off the list")
        self.off_the_list = True
        assert before <= {digest(p) for p in self.base.rglob("*") if p.is_file()}, "deleted"


def _preview(workdir):
    from svc_helpers import FakePreview

    return FakePreview(workdir)


def _client(app):
    from fastapi.testclient import TestClient
    from svc_helpers import AUTH

    return TestClient(app, headers=AUTH)


@pytest.fixture
def cheap(monkeypatch):
    """As in the crash sweeps: no flush, no collector; and the world's folders d0, d1 and d2 are
    disks, mounted while they are there, so that a move renames within one, copies across two,
    and sees a disk taken out as it would see a real one go."""
    machine = mounts.mount_table()

    def table() -> list[dict]:
        base = World.current
        disks = [] if base is None else [d for d in DISKS if not (base / "away" / d).exists()]
        entry = {"fs_type": "apfs", "source": "model", "local": True}
        return machine + [{"mount_point": os.path.realpath(base / d), **entry} for d in disks]

    monkeypatch.setattr(os, "fsync", lambda fd: None)
    monkeypatch.setattr(moves, "_flush_drive", lambda path: None)
    monkeypatch.setattr(mounts, "mount_table", table)
    monkeypatch.setattr(gc, "collect", lambda *a: 0)

    def disk_of(path) -> str:
        parts = Path(path).parts
        return next((p for p in reversed(parts) if p in DISKS), "d0")

    monkeypatch.setattr(mounts, "same_device", lambda a, b: disk_of(a) == disk_of(b))


class _Failures(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.said: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage().startswith("the move"):
            self.said.append(f"{record.getMessage()}: {record.exc_info and record.exc_info[1]!r}")


def run(base: Path, template, seed: int) -> None:
    failures = _Failures()
    logging.getLogger("recon.service").addHandler(failures)
    world = None
    try:
        world = World(base, template, seed)
        for _ in range(STEPS):
            world.act()
            world.check()
            assert not failures.said, failures.said
        world.close_the_move()
        if not world.off_the_list:
            world.check()
            # Disks come back, and the person goes through what was left.
            for disk in sorted(world.away):
                world.back(disk)
            world.restart()
            for _ in range(3):
                world.do_old()
                world.check()
        assert not failures.said, failures.said
    except BaseException as exc:
        actions = "\n  ".join(world.done if world else [])
        raise AssertionError(f"seed {seed}: {exc}\nactions:\n  {actions}") from exc
    finally:
        logging.getLogger("recon.service").removeHandler(failures)
        if world is not None:
            world.close()


@pytest.mark.parametrize("first", range(0, SEEDS, BLOCK))
def test_random_sequences(tmp_path, template, cheap, first):
    found = []
    for seed in range(first, min(first + BLOCK, SEEDS)):
        base = tmp_path / f"seed{seed}"
        try:
            run(base, template, seed)
        except AssertionError as exc:
            found.append(str(exc))
        shutil.rmtree(base, ignore_errors=True)
    assert not found, f"{len(found)} sequences failed\n\n" + "\n\n".join(found[:6])
