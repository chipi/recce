"""Storage moves against random sequences of what can happen to them (ADR-0004, ADR-0006).

Reviews kept finding sequences nobody had thought of. Here a seeded state machine starts moves,
kills them at random steps (a discard, a give-up, a start and a removal of old copies too),
cancels them, takes disks away while the Studio runs, puts other disks in their place, makes
them read-only or full, edits files behind its back, writes into the old place of a move that
switched, forgets folders and presses whatever the Studio offers. After every action:

1. every file a person or a capture made is whole where the catalog's pointer looks, or at a
   place the Studio LISTS now (an open move's ends, old copies, stayed files, forgotten disks);
2. nothing made meanwhile is overwritten or deleted (each file's bytes are its own);
3. no catalog is left with a move that no offered action can close;
4. what the Studio offers, it accepts; what it does not offer, it refuses with 409;
5. nothing is written where a disk that is away should be, nor onto a disk that took its place;
6. a location whose disk is not there can be forgotten, the catalog takes captures again then,
   and until the person brings them back or leaves them, the files on that disk stay as they
   were;
7. the project's record, its database and catalog.json are where the pointer looks.

The last test is a census: every path is reached by some seed, or the model has stopped covering
it. A failure prints its seed and its actions. RECCE_MODEL_SEEDS=2000 runs more of them;
RECCE_MODEL_SEED=17 runs that one alone.
"""

import contextlib
import errno
import gc
import hashlib
import json
import logging
import os
import random
import shutil
import traceback
from collections import Counter
from concurrent.futures import CancelledError
from pathlib import Path

import pytest
from svc_helpers import HEADER, png_bytes, upload
from test_storage import API, captured, start
from test_storage_recovery import Crash

from recon.project import Project, forgotten, layout, mounts, moves
from recon.service import app as app_mod
from recon.service import moving, pending

ONE = os.environ.get("RECCE_MODEL_SEED")
SEEDS = int(os.environ.get("RECCE_MODEL_SEEDS", "200"))
BLOCK = 25
STEPS = 12
DISKS = ("d0", "d1", "d2")
CENSUS: Counter = Counter()
BLOCKS_RUN: set[int] = set()
# What the census asks of 200 seeds: each of these at least once.
REACHED = (
    "move",
    "resume",
    "discard",
    "abandon",
    "refused",
    "cancel",
    "remove copies",
    "keep files",
    "remove open catalog",
    "forget",
    "bring back",
    "leave",
    "capture",
    "straggle",
    "straggle conflict",
    "late files taken",
    "late conflict kept",
    "edit",
    "pulled while running",
    "substitute disk",
    "read-only",
    "disk full",
    "write after the move",
    "take in",
    "neighbour",
    "unwritable mount point",
    "died move",
    "died discard",
    "died abandon",
    "died start",
    "died remove",
    "same folder again",
    "two kinds one folder",
)


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    """A catalog's folder holding two captures' worth of everything a move takes: photographs,
    one in a trash batch, a file set aside, a result with a database, a thumbnail, an unfinished
    import and an export."""
    base = tmp_path_factory.mktemp("model-template")
    app, client = start(base)
    with client as c:
        pid, run = captured(c, count=2)
        app.state.drain(pid)
        chosen = {"photos": [{"run_id": run, "photo_id": "000002.png"}], "flag": "rejected"}
        assert c.patch(f"{API}/projects/{pid}/photos", json=chosen).status_code == 200
        assert c.post(f"{API}/projects/{pid}/photos/delete-rejected", json={}).status_code == 200
        shutil.rmtree(base / "projects" / "Room" / "recce" / "reconstructions")
        project = Project(base / "projects" / "Room")
        staged = base / "broken.jpg"
        staged.write_bytes(b"no photograph, and the only copy")
        pending.set_aside(project, run, staged, "broken.jpg", "not a photograph", None)
        result = project.recce_dir / "reconstructions" / "rec-1" / "products" / "mesh.ply"
        result.parent.mkdir(parents=True)
        result.write_bytes(b"a result")
        (result.parent.parent / "live.sqlite3-wal").write_bytes(b"")
        assert c.get(f"{API}/projects/{pid}/thumbs/{run}/000001.png").status_code == 200
    shared = base / "projects"
    for relative in (".uploads/upl-never/000001-a.jpg", ".exports/out.zip"):
        (shared / relative).parent.mkdir(parents=True, exist_ok=True)
        (shared / relative).write_bytes(relative.encode())
    record = {"id": "upl-half", "state": "failed", "staging": ".uploads/upl-half", "files": []}
    pending.save(Project(shared / "Room"), record)
    (shared / ".uploads" / "upl-half").mkdir()
    (shared / ".uploads" / "upl-half" / "000001-b.jpg").write_bytes(b"staged, the only copy")
    return base / "projects", pid, run


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def files_under(folder: Path) -> list[Path]:
    return [p for p in folder.rglob("*") if p.is_file()]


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
        kept = {"images", "depth", "confidence", "unreadable", "products", ".uploads", ".exports"}
        self.tracked = {
            digest(p): p.name
            for p in files_under(base / "d0" / "projects")
            if kept & set(p.parts) and p.name != "studio.lock" and p.stat().st_size
        }
        self.away: set[str] = set()
        self.substitutes: dict[str, dict[str, str]] = {}
        self.read_only: set[str] = set()
        self.done: list[str] = []
        self.census: Counter = Counter()
        self.count = 0
        self.order: list[str] = []  # moves by when they were first seen: a stable key
        self.used: list[str] = []  # target folders, to be chosen again
        self.kill: dict | None = None  # {"in": n} or {"phase": p}
        self.cancel_in = self.pull_in = None
        self.straggle = False
        self.killed: str | None = None
        self.off_the_list = False  # the person removed it: its files are theirs to keep
        self.on_forgotten: dict[str, dict[str, str]] = {}  # by entry: what was on its disk
        self.chosen: set[str] = set()  # files the person said to keep or leave where they are
        self.budget: dict[str, int] = {}  # by disk: the bytes a move may still write there
        self.neighbours: dict[str, dict[str, str]] = {}  # a second catalog's files, by disk
        self.unwritable: set[str] = set()
        self.calm = False  # set when the presses are no longer disturbed
        self.real_copy = moves._copy_bytes
        moves._copy_bytes = self._copy_within_budget
        self.app = self.client = None
        self.restart(log=False)

    def _copy_within_budget(self, source, part, progress):
        disk = next((d for d in DISKS if (self.base / d) in Path(part).parents), None)
        if disk in self.budget:
            size = os.lstat(source).st_size
            if size > self.budget[disk]:
                self.count_as("disk full")
                raise OSError(errno.ENOSPC, "No space left on device", str(part))
            self.budget[disk] -= size
        return self.real_copy(source, part, progress)

    def count_as(self, key: str, more: int = 1) -> None:
        self.census[key] += more

    # the Studio

    def _checkpoint(self, phase: str, detail: str) -> None:
        if self.cancel_in is not None:
            self.cancel_in -= 1
            if self.cancel_in < 0:
                self.cancel_in = None
                self._cancel()
        if self.pull_in is not None:
            self.pull_in -= 1
            if self.pull_in < 0:
                self.pull_in = None
                self._pull()
        if self.straggle and phase in ("switched", "removing"):
            self.straggle = False
            self.do_straggle()
        if self.kill is None:
            return
        if "phase" in self.kill:
            if phase != self.kill["phase"]:
                return
        else:
            self.kill["in"] -= 1
            if self.kill["in"] >= 0:
                return
        self.kill = None
        self.killed = f"{phase}: {detail}"
        raise Crash(self.killed)

    def _cancel(self) -> None:
        for move_id in list(self.app.state.moves._running):
            try:
                self.app.state.moves.cancel(move_id)
                self.count_as("cancel")
                self.done.append("  cancel")
            except moving.MoveError:
                pass

    def _pull(self) -> None:
        here = [d for d in ("d1", "d2") if d not in self.away and d not in self.read_only]
        if not here:
            return
        disk = self.random.choice(here)
        shutil.move(self.base / disk, self.base / "away" / disk)
        self.away.add(disk)
        self.count_as("pulled while running")
        self.done.append(f"  pulled {disk} while the move ran")

    def _shut(self) -> None:
        if self.client is not None:
            # A request the kill stopped leaves its client broken.
            with contextlib.suppress(RuntimeError, CancelledError, Crash):
                self.client.__exit__(None, None, None)

    def restart(self, log: bool = True) -> None:
        self._shut()
        app = None
        for _ in range(2):
            try:
                app = app_mod.create_app(
                    projects_dir=self.base / "d0" / "projects",
                    home=self.base / "home",
                    launch_token="launch-token-for-tests",  # noqa: S106
                    source_roots=[],
                    import_from=[self.base],
                    move_checkpoint=self._checkpoint,
                    preview_factory=_preview,
                )
                break
            except Crash:
                self.count_as("died start")
                self.done.append(f"  died at the start ({self.killed})")
        self.kill = None
        self.app = app
        self.client = _client(app)
        self.client.__enter__()
        app.state.moves.wait(60)
        if log:
            self.done.append("restart")

    def close(self) -> None:
        moves._copy_bytes = self.real_copy
        for disk in list(self.read_only):
            self._writable(disk)
        for disk in self.unwritable:
            if (self.base / disk).is_dir():
                os.chmod(self.base / disk, 0o755)  # noqa: S103
        self._shut()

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
        read = {p.stem: json.loads(p.read_text()) for p in found}
        for move_id in sorted(read, key=lambda i: (read[i]["started"], i)):
            if move_id not in self.order:
                self.order.append(move_id)
        return [read[i] for i in self.order if i in read]

    def open_move(self) -> dict | None:
        row = self.client.get(f"{API}/catalogs").json()["catalogs"][0]
        return row["move"]

    def config(self) -> tuple[Path, layout.Config]:
        catalog = Path(self.catalogs()[0]["path"])
        return catalog, layout.read_config(self.phys(catalog))

    def first(self) -> str:
        return self.catalogs()[0]["id"]

    def storage(self) -> dict:
        got = self.client.get(f"{API}/storage", params={"catalog": self.first()})
        assert got.status_code == 200, got.text
        return got.json()["catalog"]

    # actions

    def left(self) -> list[dict]:
        """What the Storage page lists of closed moves, in a stable order."""
        got = self.client.get(f"{API}/catalogs/{self.first()}/old-copies")
        assert got.status_code == 200, got.text
        self.journals()
        items = got.json()["items"]
        return sorted(items, key=lambda i: (self.order.index(i["move"]), i["cause"]))

    def missing(self) -> list[str]:
        if not Path(self.catalogs()[0]["path"]).joinpath("catalog.json").is_file():
            return []
        rows = self.storage()["locations"]
        return [k for k in layout.KINDS if rows[k]["state"] == "missing"]

    def returned(self) -> list[dict]:
        if not Path(self.catalogs()[0]["path"]).is_dir():
            return []
        return sorted(self.storage()["forgotten"], key=lambda i: (i["kind"], i["path"]))

    def _choices(self, move: dict | None, choices: list[str]) -> list[str]:  # noqa: C901
        """What may happen next, each as often as it is weighted."""
        choices += ["budget"]
        if len(self.neighbours) < 2 and self.random.random() < 0.3:
            choices += ["neighbour"]
        if move is None:
            choices += ["move"] * 8 + ["delete"]
            if any(j["phase"] in ("done", "abandoned") for j in self.journals()):
                choices += ["after"] * 4
            if self.missing():
                choices += ["forget"] * 30
            if self.returned():
                choices += ["bring"] * 30
        else:
            choices += [a for a in move["actions"] if a != "cancel"] * 4 + ["refused"]
            if move["phase"] in ("switched", "removing"):
                choices += ["straggle"] * 6
        if self.left():
            choices += ["old"] * 8
        if self.away and self.on_forgotten:
            choices += ["back"] * 20  # a forgotten disk that returns is what brings the offer
        if self.budget:
            choices += ["room"]
        if not self.away:
            choices = [c for c in choices if c != "back"]
        if self.read_only:
            choices += ["writable"] * 4
        return choices

    def act(self) -> None:
        move = self.open_move()
        choices = ["away", "back", "restart", "late", "late", "edit", "read_only", "remove_open"]
        getattr(self, f"do_{self.random.choice(self._choices(move, choices))}")()

    def do_away(self) -> None:
        here = [d for d in DISKS if d not in self.away and d not in self.read_only]
        if not here:
            return
        disk = self.random.choice(here)
        shutil.move(self.base / disk, self.base / "away" / disk)
        self.away.add(disk)
        what = self.random.random()
        said = ""
        if what >= 0.85 and disk != "d0":  # a mount point nothing may be written in
            (self.base / disk).mkdir()
            os.chmod(self.base / disk, 0o555)  # noqa: S103
            self.unwritable.add(disk)
            self.count_as("unwritable mount point")
            said = " leaving a mount point that cannot be written"
        elif what < 0.25:  # as a mount point that stays behind
            (self.base / disk).mkdir()
            said = " leaving an empty folder"
        elif what < 0.45 and disk != "d0":  # another disk at the same mount point
            (self.base / disk / "theirs").mkdir(parents=True)
            (self.base / disk / "theirs" / "a.bin").write_bytes(f"theirs {disk}".encode())
            self.substitutes[disk] = self._snapshot(self.base / disk)
            self.count_as("substitute disk")
            said = " and another disk took its place"
        self.done.append(f"away {disk}{said}")
        self.restart(log=False)

    @staticmethod
    def _snapshot(folder: Path) -> dict[str, str]:
        return {p.relative_to(folder).as_posix(): digest(p) for p in files_under(folder)}

    def do_back(self) -> None:
        self.back(self.random.choice(sorted(self.away)))

    def back(self, disk: str) -> None:
        placeholder = self.base / disk
        if disk in self.unwritable:
            os.chmod(placeholder, 0o755)  # noqa: S103
            self.unwritable.discard(disk)
        if placeholder.exists():
            expected = self.substitutes.pop(disk, {})
            found = self._snapshot(placeholder)
            assert found == expected, f"written where an away disk should be: {disk}: {found}"
            shutil.rmtree(placeholder)
        shutil.move(self.base / "away" / disk, placeholder)
        self.away.discard(disk)
        self.done.append(f"back {disk}")

    def do_restart(self) -> None:
        self.restart()

    def do_read_only(self) -> None:
        here = [d for d in ("d1", "d2") if d not in self.away and d not in self.read_only]
        if not here or self.random.random() < 0.6:
            return
        disk = self.random.choice(here)
        for folder, _, _ in os.walk(self.base / disk, topdown=False):
            os.chmod(folder, 0o555)  # noqa: S103 - a disk mounted read-only
        self.read_only.add(disk)
        self.count_as("read-only")
        self.done.append(f"{disk} is read-only")

    def _writable(self, disk: str) -> None:
        for folder, _, _ in os.walk(self.base / disk):
            os.chmod(folder, 0o755)  # noqa: S103
        self.read_only.discard(disk)

    def do_writable(self) -> None:
        disk = self.random.choice(sorted(self.read_only))
        self._writable(disk)
        self.done.append(f"{disk} is writable again")

    def _arm(self) -> str:
        """What happens to the move that is about to run."""
        self.killed = None
        said = []
        if self.calm:
            return ""
        what = self.random.random()
        if what < 0.35:
            self.kill = {"in": self.random.randrange(60)}
            said.append(f"killed after {self.kill['in']} steps")
        elif what < 0.6:
            self.kill = {"phase": self.random.choice(["switched", "removing", "switching"])}
            said.append(f"killed when {self.kill['phase']}")
        if self.random.random() < 0.1:
            self.cancel_in = self.random.randrange(15)
        if self.random.random() < 0.1:
            self.pull_in = self.random.randrange(20)
        self.straggle = self.random.random() < 0.6
        return " " + ", ".join(said) if said else ""

    def _settle(self) -> str:
        """After a move was started or resumed: wait, and if it died, start the Studio anew."""
        self.app.state.moves.wait(60)
        self.kill = self.cancel_in = self.pull_in = None
        self.straggle = False
        if self.killed:
            said = f" (died at {self.killed})"
            self.count_as("died move")
            # A start that finishes or undoes a half rename may die too.
            if self.killed.startswith("renaming") and self.random.random() < 0.6:
                self.kill = {"in": self.random.randrange(3)}
            self.restart(log=False)
            return said
        return ""

    def _running(self, start):
        answer = start()
        return answer, self._settle()

    def do_budget(self) -> None:
        disk = self.random.choice(["d1", "d2"])
        self.budget[disk] = self.random.randrange(600)
        self.done.append(f"{disk} has room for {self.budget[disk]} bytes")

    def do_room(self) -> None:
        self.budget.clear()
        self.done.append("room is made")

    def do_neighbour(self) -> None:
        """A second catalog beside the folders moved into, with a location of its own."""
        disk = "d1" if "d1" not in self.neighbours else "d2"
        if disk in self.neighbours or disk in self.away | self.read_only or disk in self.budget:
            return
        home = self.base / disk / "neighbour"
        made = self.client.post(f"{API}/catalogs", json={"name": f"N{disk}", "path": str(home)})
        if made.status_code != 200:
            return
        theirs = self.base / disk / "their-originals"
        theirs.mkdir()
        layout.configure(home, {"originals": theirs})
        uid = layout.read_config(home).uid
        (theirs / uid / "theirs.jpg").write_bytes(f"theirs {disk} {self.seed}".encode())
        self.neighbours[disk] = self._theirs(disk)
        self.count_as("neighbour")
        self.done.append(f"a second catalog on {disk}")

    def _theirs(self, disk: str) -> dict[str, str]:
        out = {}
        for folder in ("neighbour", "their-originals"):
            at = self.phys(self.base / disk / folder)
            out |= {f"{folder}/{p}": d for p, d in self._snapshot(at).items()}
        return {k: v for k, v in out.items() if "studio" not in k and ".uploads" not in k}

    def do_after(self) -> None:
        """A file written into an old place when its move is long over."""
        over = [j for j in self.journals() if j["phase"] in ("done", "abandoned")]
        if not over:
            return
        journal = self.random.choice(over)
        kind = journal["subject"]["kind"]
        n = self.count + 1
        relative = {
            "originals": f"runs/after{n}/images/{n}.jpg",
            "results": f"recce/reconstructions/after{n}/{n}.ply",
            "caches": f"recce/thumbs/after{n}/{n}.jpg",
            "catalog": f"Room/recce/after{n}/{n}.bin",
        }[kind]
        _, config = self.config()
        old = journal["subject"]["old"]
        if kind == "catalog":
            listed = [Path(c["path"]) for c in self.catalogs()]
            old = Path(journal["subject"]["catalog_path"])
            if any(old == c or old in c.parents for c in listed) or not (old / "Room").is_dir():
                return
        elif config.locations.get(kind) == (None if old is None else Path(old)):
            return  # in use again
        pairs = [
            p for p in journal["pairs"] if Path(p["source"]).is_dir() and self._in_project(p, kind)
        ]
        if not pairs:
            return
        source = Path(self.random.choice(pairs)["source"])
        if kind != "catalog" and old is not None and source.name != self.pid:
            return
        path = source / relative
        if any(self.base / d in path.parents for d in self.read_only | self.away):
            return
        self._make(path, "afterwards")
        self.count_as("write after the move")
        self.done.append(f"after the move, {kind}: {relative}")

    def do_move(self) -> None:
        kind = self.random.choice(["originals", "results", "caches", "catalog"])
        places = self.client.get(f"{API}/import/places").json()["places"]
        root = next(p["root"] for p in places if p["label"] == self.base.name)
        self.count += 1
        unfit = self.away | self.read_only
        disk = self.random.choice([d for d in DISKS if d not in unfit] or ["d0"])
        to = {"root": root, "rel": disk, "new_folder": f"m{self.count}"}
        again = self.used and self.random.random() < 0.3
        if again:  # a folder used before: by an earlier move, or by another kind
            disk, name = self.random.choice(self.used).split("/")
            if disk in unfit:
                return
            to = {"root": root, "rel": disk, "new_folder": name}
        if kind != "catalog" and self.random.random() < 0.2:
            to = None
        url = f"{API}/catalogs/{self.first()}" + ("" if kind == "catalog" else f"/locations/{kind}")
        verb = self.client.patch if kind == "catalog" else self.client.put
        checked = verb(url, json={"to": to, "check": True})
        if checked.status_code != 200 or checked.json()["refused"]:
            return
        target = None if to is None else f"{to['rel']}/{to['new_folder']}"
        if target is not None:
            rows = self.storage()["locations"]
            if str(self.base / target) in [rows[k]["path"] for k in layout.KINDS]:
                self.count_as("two kinds one folder")
            if target in self.used:
                self.count_as("same folder again")
            else:
                self.used.append(target)
        kill = self._arm()
        where = "back inside the projects" if to is None else f"to {target}"
        resp, said = self._running(lambda: verb(url, json={"to": to}))
        assert resp.status_code in (202, 409, 422, 507), resp.text
        self.count_as("move")
        self.done.append(f"move {kind} {where}{kill} -> {resp.status_code}{said}")

    def do_resume(self) -> None:
        move = self.open_move()
        kill = self._arm()
        resp, said = self._running(lambda: self.client.post(f"{API}/moves/{move['id']}/resume"))
        self.done.append(f"resume{kill}{said}")
        self.count_as("resume")
        ok = resp.status_code == 202 or (self._hindered() and resp.status_code == 409)
        assert ok, f"offered and refused: resume: {resp.text}"

    def _dying(self, name: str, press):
        """`press`, a request that answers by itself, which may die at one of its steps."""
        often, steps = (0.4, 1) if name == "abandon" else (0.35, 4)
        if self.random.random() < often and not self.calm:
            self.kill = {"in": self.random.randrange(steps)}
        self.killed = None
        try:
            answer = press()
        except Crash:
            answer = None
        finally:
            self.kill = None
        if self.killed:
            self.count_as(f"died {name}")
            self.done.append(f"  died at {self.killed}")
            self.restart(log=False)
            return None
        return answer

    def do_discard(self) -> None:
        move = self.open_move()
        self.done.append("discard")
        resp = self._dying("discard", lambda: self.client.post(f"{API}/moves/{move['id']}/discard"))
        if resp is not None:
            self.count_as("discard")
            ok = resp.status_code == 200 or self._hindered()
            assert ok, f"offered and refused: discard: {resp.text}"

    def do_abandon(self) -> None:
        move = self.open_move()
        name = self.catalogs()[0]["name"]
        body = {"confirm": name, "disk": move["missing"][0]}
        self.done.append(f"give up on {Path(move['missing'][0]).name}")
        resp = self._dying(
            "abandon", lambda: self.client.post(f"{API}/moves/{move['id']}/abandon", json=body)
        )
        if resp is not None:
            self.count_as("abandon")
            ok = resp.status_code == 200 or self._hindered()
            assert ok, f"offered and refused: give up: {resp.text}"

    def _hindered(self) -> bool:
        """A disk that cannot be written may refuse what was offered a moment before."""
        return bool(self.read_only)

    def do_refused(self) -> None:
        """What is not offered is refused, plainly."""
        move = self.open_move()
        for action in ("discard", "abandon"):
            if action not in move["actions"]:
                body = {"confirm": self.catalogs()[0]["name"], "disk": "nowhere"}
                resp = self.client.post(f"{API}/moves/{move['id']}/{action}", json=body)
                self.done.append(f"try {action}, not offered")
                self.count_as("refused")
                assert resp.status_code == 409, f"{action}: {resp.status_code} {resp.text}"

    def do_old(self) -> None:
        items = self.left()
        if not items:
            return
        item = self.random.choice(items)
        url = f"{API}/moves/{item['move']}/old-copies"
        listed = [Path(p) for p in item["paths"]]
        if item.get("takeable") and self.random.random() < 0.5:
            before = {p: digest(p) for p in listed if p.is_file()}
            resp = self.client.post(f"{url}/take-in")
            self.done.append(f"take in -> {resp.status_code}")
            rows = self.storage()["locations"]
            fine = all(rows[k]["state"] == "ok" for k in layout.KINDS) and not self.read_only
            assert resp.status_code == 200 or not fine, f"offered and refused: {resp.text}"
            if resp.status_code == 200:
                self.count_as("take in", bool(resp.json()["taken"]))
                anywhere = {digest(p) for p in files_under(self.base)}
                lost = [str(p) for p, sha in before.items() if sha not in anywhere]
                assert not lost, f"gone by taking in: {lost}"
            return
        if item["removable"] and self.random.random() < 0.7:
            body = {"confirm": self.catalogs()[0]["name"]}
            before = {p: digest(p) for p in listed if p.is_file()}
            self.done.append(f"remove {item['cause']} copies")
            resp = self._dying("remove", lambda: self.client.post(f"{url}/remove", json=body))
            if resp is None:
                return
            if self.read_only and resp.status_code != 200:
                return
            assert resp.status_code == 200, f"offered and refused: {resp.text}"
            gone = [p for p in before if not p.exists()]
            said = resp.json()
            assert said["removed"] == len(gone), f"removed {gone}, said {said}"
            assert said["removed"] + said["kept"] <= item["files"], said
            self.count_as("remove copies", bool(gone))
        else:
            resp = self.client.post(f"{url}/keep", json={"cause": item["cause"]})
            self.done.append(f"keep {item['cause']} files")
            if self.read_only and resp.status_code != 200:
                return
            assert resp.status_code == 200, f"offered and refused: {resp.text}"
            self.chosen |= {digest(p) for p in listed if p.is_file()}
            self.count_as("keep files")

    def do_edit(self) -> None:
        """A person changes a file behind the Studio's back, perhaps keeping its size and time,
        as a coarse clock would."""
        # A half-made copy where nothing has switched is the Studio's to write again.
        unswitched = [
            Path(pair["target"])
            for j in self.journals()
            if j["phase"] not in ("done", "cancelled", "abandoned", "switched", "removing")
            for pair in j["pairs"]
            if pair["target"] != pair["source"]
        ]
        found = sorted(
            (p for d in DISKS if d not in self.away and d not in self.read_only
             for p in files_under(self.base / d)
             if digest(p) in self.tracked and not any(t in p.parents for t in unswitched)),
            key=lambda p: (self.tracked[digest(p)], p.relative_to(self.base).as_posix()),
        )  # fmt: skip
        if not found:
            return
        path = self.random.choice(found)
        before = path.stat()
        name = self.tracked[digest(path)]
        self.count += 1
        old = path.read_bytes()
        new = f"edit {self.count} seed {self.seed} ".encode()
        if self.random.random() < 0.5:
            new = (new * (len(old) // len(new) + 1))[: len(old)]
        was = digest(path)
        path.write_bytes(new)
        if len(new) == len(old):
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        # An open move's other copy is the Studio's to write again from the newer one.
        open_ends = [
            Path(pair[end])
            for j in self.journals()
            if j["phase"] not in ("done", "cancelled", "abandoned")
            for pair in j["pairs"]
            for end in ("source", "target")
        ]
        rewritten = any(end in path.parents for end in open_ends)
        if rewritten or not any(digest(p) == was for p in files_under(self.base)):
            del self.tracked[was]
        self.tracked[digest(path)] = f"edited {name}"
        self.count_as("edit")
        self.done.append(f"edit {path.relative_to(self.base)}")

    def _make(self, path: Path, what: str = "late") -> None:
        self.count += 1
        above = next(folder for folder in path.parents if folder.exists())
        if not os.access(above, os.W_OK):  # copied with a read-only source's folder modes
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"made {self.count} of seed {self.seed}".encode())
        self.tracked[digest(path)] = f"{what} {path.name}"

    def do_straggle(self) -> None:
        """A writer that still held the old path writes there after the switch, sometimes where
        the new place has a different file of that name already."""
        journals = [j for j in self.journals() if j["phase"] in ("switched", "removing")]
        if not journals:
            return
        journal = journals[-1]
        kind = journal["subject"]["kind"]
        n = self.count + 1
        relative = {
            "originals": f"runs/late{n}/images/{n}.jpg",
            "results": f"recce/reconstructions/late{n}/{n}.ply",
            "caches": f"recce/thumbs/late{n}/{n}.jpg",
            "catalog": f"Room/recce/late{n}/{n}.bin",
        }[kind]
        pairs = [
            p for p in journal["pairs"] if Path(p["source"]).is_dir() and Path(p["target"]).is_dir()
        ]
        pairs = [p for p in pairs if Path(p["source"]).name != "" and self._in_project(p, kind)]
        if not pairs:
            return
        pair = self.random.choice(pairs)
        source, target = Path(pair["source"]) / relative, Path(pair["target"]) / relative
        if any(self.base / d in source.parents for d in self.read_only | self.away):
            return
        if any(self.base / d in target.parents for d in self.read_only | self.away):
            return
        conflict = self.random.random() < 0.3
        if conflict:
            self._make(target, "there already")
            self.count_as("straggle conflict")
        self._make(source, "straggler")
        self.count_as("straggle")
        self.done.append(f"  straggler {kind}{' in conflict' if conflict else ''}: {relative}")

    def _in_project(self, pair: dict, kind: str) -> bool:
        """Whether the pair is a project's (not the catalog's shared staging)."""
        if kind == "catalog":
            return True
        return not any(r.startswith((".uploads", ".exports")) for r in pair["relpaths"] or ())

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
                f"recce/reconstructions/late{n}/{n}.sqlite3-wal",
                f"recce/thumbs/late{n}/{n}.jpg",
            ]
        )
        location = config.locations.get(layout.kind_of(relative))
        if location is None:
            path = folder / relative
        elif (location / config.uid / layout.MARKER).is_file():
            path = location / config.uid / self.pid / relative
        else:
            return
        if any(self.base / d in path.parents for d in self.read_only | self.away):
            return
        self._make(path)
        self.done.append(f"make {relative}")

    def do_delete(self) -> None:
        resp = self.client.post(f"{API}/projects", json={"name": f"Later {self.count}"})
        if resp.status_code != 200:
            return
        pid = resp.json()["id"]
        files = {"file": ("a.png", png_bytes(), "image/png")}
        started = self.client.post(f"{API}/projects/{pid}/uploads", json={"device": "d"})
        if started.status_code == 200:
            upload_id = started.json()["run_id"]
            self.client.post(f"{API}/projects/{pid}/uploads/{upload_id}/files", files=files)
            self.client.delete(f"{API}/projects/{pid}/uploads/{upload_id}")
        name = f"Later {self.count}"
        self.count += 1
        gone = self.client.delete(f"{API}/projects/{pid}", params={"confirm": name})
        assert gone.status_code in (200, 409, 503, 422, 507), gone.text
        self.done.append(f"make and delete a project -> {gone.status_code}")

    def do_remove_open(self) -> None:
        """The open catalog is asked off the list: refused, and nothing of it changes."""
        before = json.dumps([self.journals(), self.catalogs()], sort_keys=True)
        resp = self.client.delete(f"{API}/catalogs/{self.first()}")
        self.done.append(f"remove the open catalog -> {resp.status_code}")
        assert resp.status_code == 409, resp.text
        after = json.dumps([self.journals(), self.catalogs()], sort_keys=True)
        assert before == after, "a refused removal changed something"
        self.count_as("remove open catalog")

    def _whole_of(self, entry: dict) -> dict[str, str]:
        return self._snapshot(self.phys(entry["path"]) / entry["uid"])

    def do_forget(self) -> None:
        kinds = self.missing()
        if not kinds:
            return
        kind = self.random.choice(kinds)
        cat = self.catalogs()[0]
        url = f"{API}/catalogs/{cat['id']}/locations/{kind}/forget"
        resp = self.client.post(url, json={"confirm": cat["name"]})
        self.done.append(f"forget {kind} -> {resp.status_code}")
        row = self.storage()["locations"][kind]
        if resp.status_code == 409 and "marker" in resp.text:
            return  # the folder is there without its marker: rightly not forgotten
        assert resp.status_code == 200, f"cannot forget: {resp.text} {row}"
        self.count_as("forget")
        entry = forgotten.entries(Path(cat["path"]))[-1]
        self.on_forgotten[entry["id"]] = self._whole_of(entry)
        self.takes_captures()

    def takes_captures(self) -> None:
        """After a forget, with nothing else that a capture needs away, it comes in."""
        rows = self.storage()["locations"]
        folder = Path(self.catalogs()[0]["path"]) / "Room" / "recce" / "project.json"
        if not folder.is_file() or any(rows[k]["state"] != "ok" for k in ("originals", "caches")):
            return
        body = {"kind": "capture_set", "device": "test", "manifest": HEADER}
        made = self.client.post(f"{API}/projects/{self.pid}/runs", json=body)
        assert made.status_code == 200, made.text
        run_id = made.json()["run_id"]
        self.count += 1
        color = (self.count % 251, self.seed % 251, 7)
        got = upload(self.client, self.pid, run_id, 1, color=color, depth=False)
        assert got.status_code == 202, f"no capture after a forget: {got.text}"
        self.tracked[got.json()["sha256"]] = f"captured {run_id}"
        ended = self.client.post(f"{API}/projects/{self.pid}/runs/{run_id}/end")
        assert ended.status_code == 200, ended.text
        self.app.state.drain(self.pid)
        self.count_as("capture")
        self.done.append("capture")

    def do_bring(self, leave: bool | None = None) -> None:
        items = self.returned()
        if not items:
            return
        item = self.random.choice(items)
        url = f"{API}/catalogs/{self.first()}/forgotten/{item['id']}"
        if not leave and self.random.random() < 0.5:
            ready = self.storage()["locations"][item["kind"]]["state"] == "ok"
            resp = self.client.post(f"{url}/bring-back")
            self.done.append(f"bring back {item['kind']} -> {resp.status_code}")
            ok = resp.status_code == 200 or (not ready and resp.status_code == 409)
            assert ok or self._hindered(), resp.text
            self.count_as("bring back")
        else:
            entry = next(
                e
                for e in forgotten.entries(Path(self.catalogs()[0]["path"]))
                if e["id"] == item["id"]
            )
            resp = self.client.post(f"{url}/leave")
            self.done.append(f"leave {item['kind']}")
            if self._hindered() and resp.status_code != 200:
                return
            assert resp.status_code == 200, f"offered and refused: {resp.text}"
            self.chosen |= set(self._whole_of(entry).values())
            self.count_as("leave")

    # the invariants

    def pointed(self) -> set[Path]:
        """Every file where a listed catalog's pointer looks."""
        out: set[Path] = set()
        for row in self.catalogs():
            real = self.phys(row["path"])
            config = layout.read_config(real)
            if not (real / layout.CONFIG).is_file():
                # Half renamed: catalog.json and the projects may be in either folder, and the
                # locations they name stay where they are.
                for journal in self.journals():
                    if journal["kind"] != "catalog" or journal["phase"] != "switching":
                        continue
                    moved = layout.read_config(self.phys(journal["subject"]["new"]))
                    for at in moved.locations.values():
                        out.update(files_under(self.phys(at) / moved.uid))
            for shared in (".uploads", ".exports"):
                at = config.locations.get("caches")
                root = real if at is None else self.phys(at) / config.uid
                out.update(files_under(root / shared))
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
                            for p in files_under(root)
                            if config.locations.get(layout.kind_of(p.relative_to(root).as_posix()))
                            == at
                        )
        return out

    def listed(self) -> set[Path]:  # noqa: C901 - one walk of every listing
        """Every file the Studio shows a person now, beside what the pointer names."""
        out: set[Path] = set()

        def add(paths) -> None:
            for named in paths:
                path = self.phys(named)
                out.update(files_under(path) if path.is_dir() else [path])

        def journalled(journal: dict) -> None:
            """What cannot be listed while its disk is away: the record holds it."""
            lines = (self.base / "home/moves" / f"{journal['id']}.manifest.jsonl").read_text()
            add(journal.get("strays", []))
            add(k["path"] for k in journal.get("kept", []))
            for line in lines.splitlines():
                record = json.loads(line)
                if record["t"] not in ("file", "claim"):
                    continue
                pair = journal["pairs"][record["pair"]]
                for end in ("source", "target"):
                    path = Path(pair[end]) / record["rel"]
                    if self.phys(path) != path:  # its disk is away
                        add([path, path.with_name(path.name + moves.PART)])

        for row in self.catalogs():
            for entry in forgotten.entries(self.phys(row["path"])):
                add([Path(entry["path"]) / entry["uid"]])
        ids = {row["id"] for row in self.catalogs()}
        for journal in self.journals():
            over = journal["phase"] in ("done", "cancelled", "abandoned") or (
                journal["phase"] == "failed" and journal["rolled_back"]
            )
            if not over:
                add(p[end] for p in journal["pairs"] for end in ("source", "target"))
                continue
            journalled(journal)
            # What was written into an old place before its disk went cannot be listed now.
            add(
                p["source"] for p in journal["pairs"] if self.phys(p["source"]) != Path(p["source"])
            )
            subject = journal["subject"]
            # With the catalog's own disk away the Studio can list nothing of it.
            if any(self.phys(r["path"]) != Path(r["path"]) for r in self.catalogs()[:1]):
                add(p["source"] for p in journal["pairs"])
                continue
            if subject["catalog"] not in ids or not Path(subject["catalog_path"]).is_dir():
                add(p[end] for p in journal["pairs"] for end in ("source", "target"))
                continue
            said = self.client.get(f"{API}/moves/{journal['id']}").json()
            add((said.get("abandoned") or {}).get("not_taken", {}).get("files", []))
        if self.off_the_list:
            return out
        for row in self.catalogs():
            got = self.client.get(f"{API}/catalogs/{row['id']}/old-copies")
            for item in got.json().get("items", []):
                add(item["paths"])
        return {p for p in out if p.is_file()}

    def check(self) -> None:
        held = {digest(p) for p in self.pointed() | self.listed()}
        lost = [
            (sha, name)
            for sha, name in self.tracked.items()
            if sha not in held and sha not in self.chosen
        ]
        if lost:
            anywhere = {digest(p): str(p) for p in files_under(self.base)}
            where = [(name, anywhere.get(sha, "GONE")) for sha, name in lost]
            raise AssertionError(f"not at any place the Studio names or lists: {where}")
        gone = [name for sha, name in self.tracked.items() if sha in self.chosen]
        if gone:
            anywhere = {digest(p) for p in files_under(self.base)}
            deleted = [n for s, n in self.tracked.items() if s in self.chosen and s not in anywhere]
            assert not deleted, f"kept by the person's choice, and deleted: {deleted}"
        for disk in self.away:
            found = self._snapshot(self.base / disk) if (self.base / disk).is_dir() else {}
            assert found == self.substitutes.get(disk, {}), f"written on {disk}: {found}"
        for disk, before in self.neighbours.items():
            now = self._theirs(disk)
            assert now == before, f"the second catalog on {disk} changed: {before} -> {now}"
        self._check_records()
        self._check_forgotten()
        self._note_census()

    def _check_records(self) -> None:
        for row in self.catalogs():
            real = self.phys(row["path"])
            if not real.is_dir():
                continue
            if (real / "Room").is_dir():
                move = self.open_move()
                if move is None:
                    assert (real / "Room" / "recce" / "project.json").is_file(), "no record"
                    assert (real / "Room" / "recce" / "catalog.sqlite3").is_file() or any(
                        (real / "Room" / "recce").glob("*.sqlite3")
                    ), "no database"
            if any(j["subject"]["catalog"] == row["id"] for j in self.journals()):
                move = self.open_move()
                if move is None:
                    assert (real / "catalog.json").is_file(), "no catalog.json"

    def _check_forgotten(self) -> None:
        for row in self.catalogs():
            for entry in forgotten.entries(self.phys(row["path"])):
                before = self.on_forgotten.get(entry["id"])
                if before is None or entry.get("settled"):
                    continue
                now = self._whole_of(entry)
                changed = [
                    name
                    for name, sha in before.items()
                    if now.get(name) != sha and now.get(name) not in self.tracked
                ]
                assert not changed, f"changed on a forgotten disk: {changed}"

    def _note_census(self) -> None:
        for journal in self.journals():
            if journal.get("late_files"):
                self.census[f"late:{journal['id']}"] = 1
            if any("different file" in k["why"] for k in journal.get("kept", [])):
                self.census[f"conflict:{journal['id']}"] = 1

    def totals(self) -> Counter:
        out = Counter(
            {k: v for k, v in self.census.items() if not k.startswith(("late:", "conflict:"))}
        )
        out["late files taken"] = sum(1 for k in self.census if k.startswith("late:"))
        out["late conflict kept"] = sum(1 for k in self.census if k.startswith("conflict:"))
        return out

    # no wedge

    def close_the_move(self) -> None:
        """With some disk perhaps gone for good, the offered actions reach "no move open"."""
        for disk in sorted(self.read_only):
            self._writable(disk)
        self.budget.clear()
        self.calm = True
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
        self._take_off_the_list()

    def _take_off_the_list(self) -> None:
        """The catalog's own disk is gone: it can be taken off the list."""
        made = self.client.post(
            f"{API}/catalogs", json={"name": "Spare", "path": str(self.base / "spare")}
        )
        assert made.status_code == 200, made.text
        first = made.json()["catalogs"][0]["id"]
        spare = next(c["id"] for c in made.json()["catalogs"] if c["name"] == "Spare")
        assert self.client.post(f"{API}/catalogs/{spare}/open").status_code == 200
        before = self.tracked.keys() & {digest(p) for p in files_under(self.base)}
        removed = self.client.delete(f"{API}/catalogs/{first}")
        if removed.status_code == 409 and "giving it up" in removed.text:
            params = {"give_up_move": True}
            removed = self.client.delete(f"{API}/catalogs/{first}", params=params)
        assert removed.status_code == 200, f"wedged: cannot be removed: {removed.text}"
        self.done.append("take the catalog off the list")
        self.off_the_list = True
        assert before <= {digest(p) for p in files_under(self.base)}, "deleted"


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
    is refused a rename across them, and sees a disk taken out as it would see a real one go."""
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
    monkeypatch.setattr(moving, "_SHOWN", 10**6)

    def disk_of(path) -> str:
        parts = Path(path).parts
        return next((p for p in reversed(parts) if p in DISKS), "d0")

    monkeypatch.setattr(mounts, "same_device", lambda a, b: disk_of(a) == disk_of(b))
    for name in ("rename", "replace"):
        real = getattr(os, name)

        def across(source, target, *args, real=real, **kw):
            base = World.current
            inside = base is not None and str(source).startswith(str(base))
            # shutil.move, which takes a disk away, is the test's own.
            if inside and "away" not in Path(target).parts + Path(source).parts:
                if disk_of(source) != disk_of(target):
                    raise OSError(errno.EXDEV, "Invalid cross-device link", str(source))
            return real(source, target, *args, **kw)

        monkeypatch.setattr(os, name, across)


class _Failures(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.said: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage().startswith("the move"):
            self.said.append(f"{record.getMessage()}: {record.exc_info and record.exc_info[1]!r}")


def run(base: Path, template, seed: int) -> Counter:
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
                world.do_bring()
                world.check()
            world.do_bring(leave=True)  # whatever is still offered is left where it is
            world.check()
        assert not failures.said, failures.said
        return world.totals()
    except BaseException as exc:
        actions = "\n  ".join(world.done if world else [])
        where = "".join(traceback.format_exception(exc)[-6:])
        raise AssertionError(f"seed {seed}: {exc}\nactions:\n  {actions}\n{where}") from exc
    finally:
        logging.getLogger("recon.service").removeHandler(failures)
        if world is not None:
            world.close()


@pytest.mark.parametrize("first", range(0, SEEDS, BLOCK))
def test_random_sequences(tmp_path, template, cheap, first):
    seeds = range(first, min(first + BLOCK, SEEDS))
    if ONE is not None:
        seeds = [int(ONE)] if int(ONE) in seeds or first == 0 else []
    found = []
    for seed in seeds:
        base = tmp_path / f"seed{seed}"
        try:
            CENSUS.update(run(base, template, seed))
        except AssertionError as exc:
            found.append(str(exc))
        shutil.rmtree(base, ignore_errors=True)
    BLOCKS_RUN.add(first)
    assert not found, f"{len(found)} sequences failed\n\n" + "\n\n".join(found[:6])


def test_the_sequences_reach_every_path():
    if ONE is not None or len(BLOCKS_RUN) < len(range(0, SEEDS, BLOCK)) or SEEDS < 200:
        pytest.skip("the census is of a whole run of 200 seeds or more")
    print("census:", {k: CENSUS[k] for k in REACHED})
    never = [k for k in REACHED if not CENSUS[k]]
    assert not never, f"no sequence reached: {never}; {dict(CENSUS)}"
