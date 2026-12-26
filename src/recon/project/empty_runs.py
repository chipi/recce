"""A run with nothing in it: what makes it so, and taking it away without a trace in the trash."""

import shutil

from recon.project import library
from recon.project.store import Project

# What ending a run writes; none of it is anybody's photograph.
_ENDING = {"manifest.json", "cameras.json", "images.json"}


def made_by(pairing_id: str) -> str:
    """What a run's `notes` hold when a paired phone started it."""
    return f"pairing:{pairing_id}"


def why_kept(project: Project, run_id: str) -> str | None:
    """Why the run is not empty; None when removing it loses nothing."""
    if project.photos(run_id):
        return "the run holds photographs: only the Studio deletes it"
    if library.culled(project, run_id):
        return "photographs of this run are in the trash: they come back to it"
    with project.db() as conn:
        sql = "select 1 from inventory where scope_id = ? and scope in ('run', 'import') limit 1"
        if conn.execute(sql, (run_id,)).fetchone():
            return "the run keeps a record of files that did not arrive"
    if "import" in project.run(run_id)["header"]:
        return "the run belongs to an import: only the Studio deletes it"
    for folder in (project.originals_dir(run_id), project.run_dir(run_id)):
        if folder.is_dir() and any(
            p.is_file() and p.name not in _ENDING for p in folder.rglob("*")
        ):
            return "the run's folder holds files"
    return None


def remove(project: Project, run_id: str) -> None:
    """Drop a run `why_kept` says nothing about: its rows and its folders."""
    project.layout.require("originals", write=True)
    folders = {project.originals_dir(run_id), project.run_dir(run_id)}
    with project.db() as conn:
        conn.execute("delete from priors where run = ?", (run_id,))
        conn.execute("delete from runs where id = ?", (run_id,))
    for folder in folders:
        shutil.rmtree(folder, ignore_errors=True)
    project.log(f"removed empty run {run_id}")


def was_removed(project: Project, run_id: str) -> bool:
    """A phone whose answer was lost ends the run again."""
    with project.db() as conn:
        sql = "select 1 from history where what = ? limit 1"
        return conn.execute(sql, (f"removed empty run {run_id}",)).fetchone() is not None
