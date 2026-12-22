"""Projects on disk: a folder per project, a SQLite catalog per project.

The layout is RC-03 section 3: originals under `runs/<run>/`, Recce's own work under `recce/`.
The catalog holds the index; `images.json` in a run folder is the capture-set record and is
rewritten from it, so a lost catalog can be rebuilt from the files.
"""

import json
import os
import re
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

PROJECT_SCHEMA = 1
_ID_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"

_SCHEMA = """
create table if not exists runs (
  id text primary key, folder text not null, kind text not null, device text,
  started_at text not null, ended_at text, notes text, pose_convention text, header text
);
create table if not exists photos (
  run text not null, id text not null, idx integer not null, sha256 text not null,
  format text, lossy integer, width integer, height integer, taken_at text, sensor text,
  depth_file text, confidence_file text, record text not null,
  primary key (run, id)
);
create table if not exists priors (
  run text not null, photo text not null, position text, quaternion text, frame text,
  source text, sigma text, tracking_state text,
  primary key (run, photo)
);
create table if not exists reconstructions (
  id text primary key, kind text not null, recipe text, recipe_version text, parent text,
  status text not null, created_at text not null, folder text not null
);
create table if not exists jobs (
  id text primary key, kind text not null, state text not null, progress real not null,
  result text, error text, created_at text not null, server text
);
create table if not exists shares (
  id text primary key, url text not null, kind text not null, created_at text not null,
  reconstruction text
);
create table if not exists history (
  id integer primary key autoincrement, at text not null, who text, client text, what text
);
"""


class ProjectError(Exception):
    """A project, run or job is missing, or the request does not fit its state."""


def new_id(prefix: str) -> str:
    return f"{prefix}-" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(6))


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def projects_root() -> Path:
    return Path(os.environ.get("RECCE_PROJECTS_DIR", "~/Recce")).expanduser()


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


class Project:
    def __init__(self, path: Path) -> None:
        self.path = path
        meta = json.loads((path / "recce" / "project.json").read_text())
        self.id: str = meta["id"]
        self.name: str = meta["name"]
        self.created_at: str = meta["created_at"]
        self._lock = threading.Lock()

    @property
    def runs_dir(self) -> Path:
        return self.path / "runs"

    @property
    def recce_dir(self) -> Path:
        return self.path / "recce"

    @property
    def catalog_path(self) -> Path:
        return self.recce_dir / "catalog.sqlite3"

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        # One short-lived connection per use: workers and request threads never share one.
        with closing(sqlite3.connect(self.catalog_path, timeout=30)) as conn:
            conn.row_factory = sqlite3.Row
            with conn:
                yield conn

    def init_catalog(self) -> None:
        with self.db() as conn:
            conn.executescript(_SCHEMA)

    def summary(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "created_at": self.created_at,
            "photo_count": self.photo_count(),
        }

    def photo_count(self) -> int:
        with self.db() as conn:
            return conn.execute("select count(*) from photos").fetchone()[0]

    def log(self, what: str, who: str = "studio", client: str | None = None) -> None:
        with self.db() as conn:
            conn.execute(
                "insert into history (at, who, client, what) values (?, ?, ?, ?)",
                (now_iso(), who, client, what),
            )

    # runs

    def create_run(self, kind: str, device: str | None, header: dict) -> str:
        """`header` is the run's manifest header; its `pose_convention` is already normalised."""
        run_id = new_id("run")
        (self.runs_dir / run_id / "images").mkdir(parents=True)
        with self.db() as conn:
            conn.execute(
                "insert into runs (id, folder, kind, device, started_at, pose_convention, header)"
                " values (?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    f"runs/{run_id}",
                    kind,
                    device,
                    now_iso(),
                    json.dumps(header.get("pose_convention")),
                    json.dumps(header),
                ),
            )
        return run_id

    def run(self, run_id: str) -> dict:
        with self.db() as conn:
            row = conn.execute("select * from runs where id = ?", (run_id,)).fetchone()
        if row is None:
            raise ProjectError(f"no run {run_id}")
        out = dict(row)
        out["pose_convention"] = json.loads(out["pose_convention"] or "null")
        out["header"] = json.loads(out["header"] or "{}")
        return out

    def run_dir(self, run_id: str) -> Path:
        return self.runs_dir / run_id

    def photos(self, run_id: str | None = None) -> list[dict]:
        with self.db() as conn:
            if run_id is None:
                rows = conn.execute("select * from photos order by run, idx").fetchall()
            else:
                rows = conn.execute(
                    "select * from photos where run = ? order by idx", (run_id,)
                ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["record"] = json.loads(d["record"])
            out.append(d)
        return out

    def store_photo(
        self,
        run_id: str,
        idx: int,
        ext: str,
        image: bytes,
        sha256: str,
        record: dict,
        width: int,
        height: int,
        depth: bytes | None = None,
        confidence: bytes | None = None,
    ) -> dict:
        """Write one original and its catalog rows; the caller has checked for duplicates."""
        name = f"{idx:06d}.{ext}"
        rdir = self.run_dir(run_id)
        atomic_write(rdir / "images" / name, image)
        depth_file = conf_file = None
        if depth is not None:
            depth_file = f"depth/{idx:06d}.png"
            atomic_write(rdir / depth_file, depth)
        if confidence is not None:
            conf_file = f"confidence/{idx:06d}.png"
            atomic_write(rdir / conf_file, confidence)
        rec = {k: v for k, v in record.items() if k not in ("file", "sha256", "index")}
        rec.update(index=idx, file=f"images/{name}", sha256=sha256)
        if depth_file:
            rec["depth"] = depth_file
        if conf_file:
            rec["confidence"] = conf_file
        pose = rec.get("pose") or {}
        with self.db() as conn:
            conn.execute(
                "insert into photos (run, id, idx, sha256, format, lossy, width, height,"
                " taken_at, sensor, depth_file, confidence_file, record)"
                " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    name,
                    idx,
                    sha256,
                    ext,
                    int(ext in ("jpeg", "heic")),
                    width,
                    height,
                    now_iso(),
                    rec.get("sensor", "cam0"),
                    depth_file,
                    conf_file,
                    json.dumps(rec),
                ),
            )
            if pose:
                conn.execute(
                    "insert into priors (run, photo, position, quaternion, frame, source, sigma,"
                    " tracking_state) values (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        name,
                        json.dumps(pose.get("position")),
                        json.dumps(pose.get("orientation")),
                        pose.get("frame"),
                        pose.get("source"),
                        json.dumps(rec.get("pose_sigma")),
                        rec.get("tracking_state"),
                    ),
                )
        self.write_images_json(run_id)
        return {"photo_id": name, "path": rdir / "images" / name, "record": rec}

    def write_images_json(self, run_id: str) -> None:
        with self._lock:
            images = [p["record"] for p in self.photos(run_id)]
            atomic_write(
                self.run_dir(run_id) / "images.json",
                json.dumps({"images": images}, indent=1).encode(),
            )

    def end_run(self, run_id: str, manifest: dict, cameras: dict) -> None:
        rdir = self.run_dir(run_id)
        atomic_write(rdir / "manifest.json", json.dumps(manifest, indent=1).encode())
        atomic_write(rdir / "cameras.json", json.dumps(cameras, indent=1).encode())
        with self.db() as conn:
            conn.execute("update runs set ended_at = ? where id = ?", (now_iso(), run_id))

    # reconstructions

    def new_reconstruction(self, kind: str, recipe: str | None = None) -> tuple[str, Path]:
        rec_id = new_id("rec")
        folder = self.recce_dir / "reconstructions" / rec_id
        folder.mkdir(parents=True)
        with self.db() as conn:
            conn.execute(
                "insert into reconstructions (id, kind, recipe, status, created_at, folder)"
                " values (?, ?, ?, 'running', ?, ?)",
                (rec_id, kind, recipe, now_iso(), f"recce/reconstructions/{rec_id}"),
            )
        return rec_id, folder

    def set_reconstruction_status(self, rec_id: str, status: str) -> None:
        with self.db() as conn:
            conn.execute("update reconstructions set status = ? where id = ?", (status, rec_id))

    def latest_reconstruction(self, kind: str, status: str | None = None) -> Path | None:
        sql = "select folder from reconstructions where kind = ?"
        args: list = [kind]
        if status:
            sql += " and status = ?"
            args.append(status)
        with self.db() as conn:
            row = conn.execute(sql + " order by rowid desc limit 1", args).fetchone()
        return self.path / row["folder"] if row else None

    # jobs and shares

    def create_job(self, kind: str, server: str) -> str:
        job_id = new_id("job")
        with self.db() as conn:
            conn.execute(
                "insert into jobs (id, kind, state, progress, created_at, server)"
                " values (?, ?, 'queued', 0, ?, ?)",
                (job_id, kind, now_iso(), server),
            )
        return job_id

    def update_job(
        self,
        job_id: str,
        state: str,
        progress: float,
        result: dict | None = None,
        error: str | None = None,
    ) -> None:
        with self.db() as conn:
            conn.execute(
                "update jobs set state = ?, progress = ?, result = ?, error = ? where id = ?",
                (state, progress, json.dumps(result) if result else None, error, job_id),
            )

    def job(self, job_id: str) -> dict:
        with self.db() as conn:
            row = conn.execute("select * from jobs where id = ?", (job_id,)).fetchone()
        if row is None:
            raise ProjectError(f"no job {job_id}")
        return {
            "job_id": row["id"],
            "state": row["state"],
            "progress": row["progress"],
            "result": json.loads(row["result"]) if row["result"] else {},
            "error": row["error"],
        }

    def running_job(self) -> str | None:
        with self.db() as conn:
            row = conn.execute(
                "select id from jobs where state in ('queued', 'running') limit 1"
            ).fetchone()
        return row["id"] if row else None

    def add_share(self, share_id: str, url: str, kind: str, rec_id: str | None) -> None:
        with self.db() as conn:
            conn.execute(
                "insert into shares (id, url, kind, created_at, reconstruction)"
                " values (?, ?, ?, ?, ?)",
                (share_id, url, kind, now_iso(), rec_id),
            )


class ProjectStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or projects_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def list(self) -> list[Project]:
        out = []
        for child in sorted(self.root.iterdir()):
            if child.name.startswith(".") or not (child / "recce" / "project.json").is_file():
                continue
            try:
                out.append(Project(child))
            except (OSError, KeyError, json.JSONDecodeError):
                continue
        return out

    def get(self, project_id: str) -> Project:
        for p in self.list():
            if p.id == project_id:
                return p
        raise ProjectError(f"no project {project_id}")

    def create(self, name: str) -> Project:
        name = name.strip()
        if not name or len(name) > 200:
            raise ProjectError("name must be 1 to 200 characters")
        pid = new_id("prj")
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.") or "project"
        with self._lock:
            folder = self.root / slug
            if folder.exists():
                folder = self.root / f"{slug}-{pid[4:]}"
            (folder / "runs").mkdir(parents=True)
            (folder / "references").mkdir()
            (folder / "recce").mkdir()
            meta = {
                "project": PROJECT_SCHEMA,
                "id": pid,
                "name": name,
                "created_at": now_iso(),
                "purpose": "measurement",
                "stays_home": True,
                "default_workflow": None,
                "frame": {"id": None, "georeference": None},
            }
            (folder / "recce" / "project.json").write_text(json.dumps(meta, indent=2))
        project = Project(folder)
        project.init_catalog()
        project.log(f"created project {pid}")
        return project
