"""The names a reference knows photographs by: the file's name as it was before the Studio
renamed it (`source_name` of the run's images.json)."""

from __future__ import annotations

from pathlib import Path

from recon.ruler.load import Camera, Runs, used_photographs

Key = tuple[str, str]


def given(sheet: dict, runs: Runs | None, cameras: list[Camera]) -> list[Key]:
    """The photographs the pass was given."""
    if said := used_photographs(sheet):
        return sorted(said)
    placed = {c.key for c in cameras}
    if runs:
        of = {k[0] for k in placed}
        return sorted(placed | {k for k in runs._records if k[0] in of})
    return sorted(placed)


def name_of(key: Key, runs: Runs | None) -> str:
    record = (runs.record(key) if runs else None) or {}
    return Path(record.get("source_name") or record.get("name") or key[1]).name


def matched(names: list[str], keys: list[Key], runs: Runs | None) -> tuple[dict, list[str]]:
    """For each of the reference's `names`, the one photograph it names: by file name, else by
    the name without its ending; letters' case does not count. Names that two photographs answer
    to are left out and listed."""
    by_name: dict[str, list[Key]] = {}
    by_stem: dict[str, list[Key]] = {}
    for key in keys:
        name = name_of(key, runs).casefold()
        by_name.setdefault(name, []).append(key)
        by_stem.setdefault(Path(name).stem, []).append(key)
    found, twice = {}, []
    for name in names:
        wanted = Path(name).name.casefold()
        mine = by_name.get(wanted) or by_stem.get(Path(wanted).stem) or []
        if len(mine) == 1:
            found[name] = mine[0]
        elif mine:
            twice.append(name)
    return found, twice
