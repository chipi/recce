"""The way in, at random: seeded sequences of uploads, folder imports, kills, damage, restarts and
deletions, with what has to stay true asked after every step.

`INTAKE_SEEDS` sets how many run (and `INTAKE_FIRST` the first); a failure prints its seed and
its steps."""

import hashlib
import io
import os
import random
import shutil
import threading
import time
from concurrent.futures import CancelledError
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from svc_helpers import AUTH, make_app

from recon import decode
from recon.project import Project
from recon.service import app as app_mod
from recon.service import integrity, pending

API = "/api/v1"
SEEDS = int(os.environ.get("INTAKE_SEEDS", "60"))
FIRST = int(os.environ.get("INTAKE_FIRST", "0"))


def jpeg(n: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (32, 24), (n * 37 % 256, n * 91 % 256, 60)).save(out, "JPEG")
    return out.getvalue()


POOL = {f"g{n}.jpg": jpeg(n) for n in range(1, 7)} | {
    "twin.jpg": jpeg(1),
    "bad.nef": b"not a raw file",
    "worse.nef": b"not a raw file either",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


HOOKS = [
    (app_mod, "store_upload", False),
    (app_mod, "store_upload", True),
    (app_mod, "finish_run", False),
    (app_mod, "finish_run", True),
    (pending, "remove", False),
    (pending, "remove", True),
    (pending, "set_aside", False),
    (pending, "set_aside", True),
    (pending, "save", True),
    (Project, "create_run", True),
    (integrity, "save_finished", False),
    (shutil, "rmtree", False),
]


class Killed(BaseException):
    pass


class World:
    def __init__(self, root: Path, rng: random.Random, patch) -> None:
        self.root, self.rng, self.patch = root, rng, patch
        self.release = threading.Event()
        self.before = set(threading.enumerate())
        self.reached = threading.Event()
        self.frozen: set[threading.Thread] = set()
        self.armed: tuple | None = None
        self.clients: list[TestClient] = []
        self.threads: list[threading.Thread] = []
        # What the Studio said it holds or keeps: sha256 -> name.
        self.promised: dict[str, str] = {}
        self.destroyed: set[str] = set()
        self.finished: list[tuple[str, dict]] = []
        self.steps: list[str] = []
        self.deleted_project = False
        # Uploads nobody finishes: folder -> {staged file: sha256}, until their sender deletes.
        self.unfinished: dict[Path, dict[str, str]] = {}
        for owner, name in {(o, n) for o, n, _ in HOOKS}:
            self._hook(owner, name)
        self.start()
        self.project = self.client.post(f"{API}/projects", json={"name": "P"}).json()["id"]

    def _hook(self, owner, name: str) -> None:
        real = getattr(owner, name)

        def call(*args, **kw):
            # Of what is removed, only an upload's staging is the import's.
            if name == "rmtree" and "upl-" not in str(args[0]):
                return real(*args, **kw)
            self._maybe_die(owner, name, False)
            out = real(*args, **kw)
            self._maybe_die(owner, name, True)
            return out

        self.patch.setattr(owner, name, call)

    def _maybe_die(self, owner, name: str, after: bool) -> None:
        armed = self.armed
        if not armed or armed[:3] != (owner, name, after):
            return
        if threading.current_thread() is threading.main_thread():
            return
        if armed[3] > 0:
            self.armed = (owner, name, after, armed[3] - 1)
            return
        self.armed = None
        self.frozen.add(threading.current_thread())
        self.reached.set()
        self.release.wait(120)
        raise Killed

    # the Studio

    def start(self) -> None:
        self.app = make_app(self.root)
        self.client = TestClient(self.app, headers=AUTH)
        self.client.__enter__()
        self.clients.append(self.client)

    def restart(self) -> None:
        self.app.state.die()
        self.start()
        # A kill while the other catalog was open: back to the one the project is in.
        listed = self.client.get(f"{API}/catalogs").json()
        if listed["open"] != listed["catalogs"][0]["id"]:
            first = listed["catalogs"][0]["id"]
            self.client.post(f"{API}/catalogs/{first}/open").raise_for_status()

    def store(self) -> Project:
        return self.app.state.store.get(self.project)

    def busy(self) -> bool:
        return self.app.state.runtime(self.store()).import_lock.locked()

    def act(self, call):
        """A request that the armed kill may freeze: None when it did."""
        out: list = []
        thread = threading.Thread(target=lambda: out.append(call()), daemon=True)
        thread.start()
        self.threads.append(thread)
        for _ in range(3000):
            if out or self.reached.is_set() or not thread.is_alive():
                break
            thread.join(0.01)
        return out[0] if out else None

    def working(self) -> bool:
        """An import's thread is still running: it closes runs after it gave up the lock."""
        return any(
            t.name.startswith("import-") and t not in self.frozen for t in threading.enumerate()
        )

    def settle(self) -> None:
        """Until nothing is being imported, restarting after a kill."""
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if self.reached.is_set():
                self.reached.clear()
                self.steps.append("  killed; restarted")
                self.restart()
                continue
            if self.deleted_project:
                return
            records = pending.of_project(self.store())
            if not self.busy() and not [r for r in records if r["state"] == "importing"]:
                if not self.store().open_runs() or records:
                    time.sleep(0.01)
                    if not (self.busy() or self.working() or self.reached.is_set()):
                        return
            time.sleep(0.01)
        raise AssertionError("it did not settle")

    def close(self) -> None:
        self.armed = None
        self.release.set()
        for thread in self.threads:
            thread.join(5)
        for thread in set(threading.enumerate()) - self.before:
            if thread.name.startswith("import-"):  # none runs on into the next sequence
                thread.join(5)
        for client in reversed(self.clients):
            try:
                client.__exit__(None, None, None)
            except (RuntimeError, CancelledError):  # its request a kill left hanging
                pass

    # steps

    def pick(self) -> dict[str, bytes]:
        names = self.rng.sample(sorted(POOL), self.rng.randint(1, 4))
        return {name: POOL[name] for name in names}

    def upload(self) -> None:
        files = self.pick()
        only_new = self.rng.random() < 0.5
        base = f"{API}/projects/{self.project}/uploads"
        url = f"{base}/{self.client.post(base, json={}).json()['run_id']}"
        sent = list(files)[: self.rng.randint(1, len(files))]
        for index, name in enumerate(sent, 1):
            got = self.client.post(
                f"{url}/files", files={"file": (name, files[name])}, data={"index": index}
            )
            assert got.status_code == 200, got.text
        self.steps.append(f"  upload {sent} only_new={only_new}")
        query = "?only_new=true" if only_new else ""
        done = self.act(lambda: self.client.post(f"{url}/finish{query}"))
        if done is None or done.status_code != 200:
            self.steps.append(f"  finish: {done and done.status_code}")
            return
        answer = done.json()
        self.finished.append((f"{url}/finish{query}", answer))
        deleted = set(answer.get("deleted_indices", []))
        for item in answer["items"]:
            data = files[item["name"]]
            held = item["status"] in ("verified", "unverified", "duplicate", "rejected")
            if held and item["index"] not in deleted:
                self.promised[digest(data)] = item["name"]

    def folder(self) -> None:
        folder = self.root / f"card{len(self.steps)}"
        folder.mkdir(exist_ok=True)
        files = self.pick()
        for name, data in files.items():
            (folder / name).write_bytes(data)
        url = f"{API}/projects/{self.project}/import"
        self.steps.append(f"  folder {list(files)}")
        self.act(lambda: self.client.post(url, json={"folder": str(folder)}))

    def kill_worker(self) -> None:
        decode.shutdown()

    def damage(self) -> None:
        found = [
            p
            for p in (self.root / "projects" / ".uploads").glob("upl-*/*")
            if p.is_file() and p.name != ".reading"
        ]
        if not found or self.busy():
            return
        path = self.rng.choice(sorted(found))
        self.destroyed.add(digest(path.read_bytes()))
        if self.rng.random() < 0.5:
            path.unlink()
        else:
            path.write_bytes(b"damaged")
        self.steps.append(f"  damaged {path.name}")

    def finish_importing(self) -> None:
        items = self.client.get(f"{API}/storage").json()["catalog"]["staging"]["items"]
        waiting = [i for i in items if i["kind"] == "pending"]
        if not waiting:
            return
        item = self.rng.choice(waiting)
        what = "put-aside" if self.rng.random() < 0.3 else "finish"
        self.steps.append(f"  {what} {item['name']}")
        url = f"{API}/storage/staging/{what}"
        self.act(lambda: self.client.post(url, json={"id": item["id"]}))

    def fill_the_disk(self) -> None:
        real = app_mod.store_upload

        def full(*args, **kw):
            raise OSError(28, "No space left on device")

        self.patch.setattr(app_mod, "store_upload", full)
        self.upload()
        self.settle()
        self.patch.setattr(app_mod, "store_upload", real)

    def cancel(self) -> None:
        self.client.post(f"{API}/projects/{self.project}/import/cancel")

    def delete_run(self) -> None:
        runs = self.client.get(f"{API}/projects/{self.project}").json()["runs"]
        done = [r for r in runs if r["ended_at"]]
        if done:
            run = self.rng.choice(done)["run_id"]
            url = f"{API}/projects/{self.project}/runs/{run}"
            got = self.act(lambda: self.client.delete(url))
            self.steps.append(f"  delete {run}: {got and got.status_code}")

    def delete_project(self) -> None:
        waiting = bool(pending.of_project(self.store())) or self.busy()
        name = self.store().name
        got = self.client.delete(f"{API}/projects/{self.project}", params={"confirm": name})
        self.steps.append(f"  delete project: {got.status_code}")
        assert (got.status_code == 409) == waiting, got.text
        self.deleted_project = got.status_code == 200

    def other_catalog(self) -> None:
        listed = self.client.get(f"{API}/catalogs").json()
        here = listed["open"]
        if len(listed["catalogs"]) == 1:
            path = str(self.root / "second")
            self.client.post(f"{API}/catalogs", json={"name": "B", "path": path})
            listed = self.client.get(f"{API}/catalogs").json()
        other = next(c["id"] for c in listed["catalogs"] if c["id"] != here)
        for catalog in (other, here):
            got = self.act(lambda c=catalog: self.client.post(f"{API}/catalogs/{c}/open"))
            self.steps.append(f"  open: {got and got.status_code}")
            if got is None:  # killed while opening
                return

    def repeat_finish(self) -> None:
        if self.finished:
            url, answer = self.rng.choice(self.finished)
            got = self.client.post(url)
            assert got.status_code == 200 and got.json()["items"] == answer["items"], got.text

    def leave_unfinished(self) -> None:
        """An upload is left unfinished, time passes; its sender sometimes takes it back."""
        files = self.pick()
        base = f"{API}/projects/{self.project}/uploads"
        made = self.client.post(base, json={})
        if made.status_code != 200:
            return
        upload_id = made.json()["run_id"]
        url = f"{base}/{upload_id}"
        for index, name in enumerate(files, 1):
            got = self.client.post(
                f"{url}/files", files={"file": (name, files[name])}, data={"index": index}
            )
            assert got.status_code == 200, got.text
        [folder] = (self.root / "projects" / ".uploads").glob(upload_id)
        self.unfinished[folder] = {p.name: digest(p.read_bytes()) for p in folder.iterdir()}
        self.steps.append(f"  left unfinished {upload_id}: {list(files)}")
        if self.rng.random() < 0.6:
            self.restart()
        then = time.time() - self.rng.choice((0.5, 3, 8, 40)) * 24 * 3600
        for path in [*folder.iterdir(), folder]:
            os.utime(path, (then, then))
        self.app.state.count_expired()
        self.client.get(f"{API}/storage").raise_for_status()
        if self.rng.random() < 0.3:
            gone = self.rng.choice(sorted(self.unfinished))
            got = self.client.delete(f"{base}/{gone.name}")
            self.steps.append(f"  sender deletes {gone.name}: {got.status_code}")
            assert got.status_code == 200, got.text
            del self.unfinished[gone]

    # what has to stay true

    def intact(self) -> dict[str, list[Path]]:
        found: dict[str, list[Path]] = {}
        for path in (self.root / "projects").rglob("*"):
            if not path.is_file() or path.name.endswith((".sqlite3", ".json")):
                continue
            # A file gone between the listing and the reading was a short-lived one of the
            # Studio's own (".datasheet.json.3d26d278.tmp", "catalog.sqlite3-shm"). A photograph
            # gone that way is not found, and the checks below fail for it.
            try:
                found.setdefault(digest(path.read_bytes()), []).append(path)
            except FileNotFoundError:
                continue
        return found

    def check(self) -> None:
        intact = self.intact()
        # 6. an unfinished upload goes only at the person's or its sender's word
        for folder, files in self.unfinished.items():
            for name, sha in files.items():
                path = folder / name
                whole = path.is_file() and digest(path.read_bytes()) == sha
                assert whole or sha in self.destroyed, f"{folder.name}/{name} is gone"
        # 1. nothing held or kept is gone
        for sha, name in self.promised.items():
            assert sha in intact or sha in self.destroyed, f"{name} is nowhere"
        if not self.deleted_project:
            self.check_project(intact)

    def check_project(self, intact: dict[str, list[Path]]) -> None:
        store = self.store()
        records = pending.of_project(store)
        # 5. only a record's staging holds an only copy, and it is never offered for clearing
        items = self.client.get(f"{API}/storage").json()["catalog"]["staging"]["items"]
        recorded = {r["id"] for r in records}
        for item in items:
            if item["name"] in recorded:
                assert item["kind"] == "pending", item
            elif item["kind"] in ("upload", "unimported"):
                for sha, name in self.promised.items():
                    paths = intact.get(sha, [])
                    only = paths and all(item["name"] in p.parts for p in paths)
                    assert not only, f"{name} is only in {item['name']}, offered for clearing"
        # 3. nothing is stored twice
        photos = store.photos()
        shas = [p["sha256"] for p in photos]
        assert len(shas) == len(set(shas)), "stored twice"
        for photo in photos:
            path = store.stored(photo["run"], photo["record"]["file"])
            assert path and digest(path.read_bytes()) == photo["sha256"], "the original differs"
        # 4. no run is left open with nothing waiting
        if not records:
            assert not store.open_runs(), "a run stays open"
        self.check_counts(store, records, photos)

    def check_counts(self, store: Project, records: list, photos: list) -> None:
        # 2. each run's counts add up
        waiting = {g["run_id"] for r in records for g in (*r["runs"], *r["clips"])}
        for run_id in store.run_ids():
            said = store.run(run_id)["header"].get("import", {})
            if "stored" not in said or run_id in waiting:
                continue
            parts = sum(said.get(k, 0) for k in ("stored", "duplicates", "unreadable", "failed"))
            assert said["found"] == parts + said.get("deleted", 0), (run_id, said)
            held = sum(1 for p in photos if p["run"] == run_id)
            assert held <= said["stored"], (run_id, held, said)
        for row in pending.set_aside_rows(store):
            path = pending.set_aside_path(store, row)
            if path.is_file():
                assert digest(path.read_bytes()) == row["sha256"], "a set-aside file differs"

    def run(self, count: int) -> None:
        steps = [
            (self.upload, 8), (self.folder, 2), (self.fill_the_disk, 2), (self.restart, 2),
            (self.kill_worker, 1), (self.damage, 2), (self.finish_importing, 4),
            (self.cancel, 1), (self.delete_run, 2), (self.delete_project, 1),
            (self.other_catalog, 1), (self.repeat_finish, 1), (self.leave_unfinished, 3),
        ]  # fmt: skip
        calls, weights = zip(*steps, strict=True)
        for _ in range(count):
            step = self.rng.choices(calls, weights)[0]
            if self.rng.random() < 0.35:
                owner, name, after = self.rng.choice(HOOKS)
                self.armed = (owner, name, after, self.rng.randint(0, 2))
                self.steps.append(f"kill {'after' if after else 'before'} {name} #{self.armed[3]}")
            self.steps.append(step.__name__)
            step()
            self.settle()
            self.armed = None
            self.check()
            if self.deleted_project:
                return


@pytest.mark.parametrize("block", range((SEEDS + 19) // 20))
def test_random_sequences_keep_every_file(block, tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "RETRY_S", 0.1)
    for seed in range(FIRST + block * 20, FIRST + min(SEEDS, (block + 1) * 20)):
        with monkeypatch.context() as patch:
            root = tmp_path / str(seed)
            root.mkdir()
            rng = random.Random(seed)  # noqa: S311 - a repeatable test sequence
            world = World(root, rng, patch)
            try:
                world.run(rng.randint(3, 7))
            except BaseException as exc:
                steps = "\n".join(world.steps)
                raise AssertionError(f"seed {seed}: {exc!r}\n{steps}") from exc
            finally:
                world.close()
        shutil.rmtree(root, ignore_errors=True)
