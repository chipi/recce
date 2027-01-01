"""Which computer a project's passes run on (ADR-0059): Automatic, or one render node, kept in
the project by what stays the same when the node is updated or paired again."""

from __future__ import annotations

from fastapi import HTTPException

from recon.server.scores import machine_of

AUTOMATIC = "auto"
FEATURE = "job_node"
_WHAT = {
    "sfm/colmap": "The camera positions are",
    "mesh/tsdf": "The mesh is",
    "mesh/textured": "The texture is",
    "mesh/openmvs": "The dense mesh is",
    "splat/brush": "The splat is",
}


def key_of(node: dict) -> str:
    return node.get("key") or machine_of(node.get("name", ""), node.get("machine") or {})


def choosable(view: dict | None) -> list[dict]:
    """The nodes a pass of this Studio may name, one per computer."""
    found: dict[str, dict] = {}
    for node in (view or {}).get("nodes", ()):
        if node.get("nameable", True):
            key = key_of(node)
            # A computer paired twice is listed by the pairing that answers.
            if key not in found or found[key].get("state") == "offline":
                found[key] = node
    return list(found.values())


def find(view: dict | None, key: str) -> dict | None:
    nodes = choosable(view)
    if found := next((n for n in nodes if key_of(n) == key), None):
        return found
    # Remembered by its host or name, from before the node said an id of its own.
    same = [n for n in nodes if key in ((n.get("machine") or {}).get("host"), n.get("name"))]
    return same[0] if len(same) == 1 else None


def state_of(node: dict) -> str:
    """A node's state in a few words."""
    if node.get("state") in ("offline", "paused"):
        return node["state"]
    if node.get("on_battery"):
        return "on battery"
    if resting := node.get("resting"):
        return resting
    return "busy" if node.get("state") == "busy" else "free"


def can(node: dict, stage: str, need: float) -> bool:
    memory = node.get("memory_gb")
    return (
        stage in node.get("stages", ())
        and stage not in (node.get("behind") or ())
        and (memory is None or need <= memory)
    )


def elsewhere(
    view: dict, node: dict, needs: dict[str, float], targets: dict, full: dict[str, float]
) -> str | None:
    """What of the pass `node` cannot make and who does, or makes smaller than asked (`full`:
    the memory the asked size takes), in words; None for neither."""
    said = []
    for stage, need in needs.items():
        named = targets.get(stage)

        def does(n: dict, stage: str = stage, need: float = need, named=named) -> bool:
            return can(n, stage, need) and (not named or n["name"] in named)

        if stage not in _WHAT:
            continue
        if does(node):
            memory = node.get("memory_gb")
            if stage in full and memory is not None and memory < full[stage]:
                why = "it has too little memory"
                said.append(f"The dense mesh comes out smaller on {node['name']}: {why}.")
            continue
        if others := [n["name"] for n in choosable(view) if n is not node and does(n)]:
            who = " or ".join(others)
            said.append(f"{_WHAT[stage]} made on {who}: {node['name']} cannot make it.")
    return "\n".join(said) or None


def gone(name: str) -> str:
    return f"{name} is no longer there: this runs on Automatic."


def options(
    view: dict | None, needs: dict[str, float], targets: dict, full: dict[str, float]
) -> list[dict]:
    """What a person may pick from; nothing where there is one computer."""
    nodes = choosable(view)
    if len(nodes) < 2:
        return []
    return [
        {
            "key": key_of(n),
            "name": n["name"],
            "state": state_of(n),
            "says": elsewhere(view, n, needs, targets, full),
        }
        for n in nodes
    ]


def resolve(
    asked: str | None, kept: dict | None, view: dict | None, takes: bool, server: str
) -> tuple[str | None, dict | None, str | None]:
    """For a pass being started: the key to send, what the project is to remember from now on,
    and what to tell. `asked`: the request's choice, None for the remembered one; `takes`: the
    server knows how to keep a job to one node. HTTPException when what was asked cannot be."""
    wanted = asked if asked is not None else (kept or {}).get("key")
    if wanted in (None, AUTOMATIC):
        return None, None, None
    node = find(view, wanted)
    if node is None and asked is not None:
        why = "that computer is not there to choose"
        if view is None:
            why = f"the server {server} does not answer"
        raise HTTPException(409, f"{why}, so nothing was started")
    if node is None and view is not None:
        return None, None, gone(kept["name"])
    # A server that does not say its nodes refuses one it does not know.
    if node is not None:
        wanted = key_of(node)
    keeps = kept if node is None else {"key": wanted, "name": node["name"]}
    if not takes:
        if asked is not None:
            why = (
                f"the server {server} is older than choosing a computer, so nothing was started:"
                " update the server, or choose Automatic"
            )
            raise HTTPException(409, why)
        return (
            None,
            kept,
            f"the server {server} is older than choosing a computer: this runs on Automatic.",
        )
    return wanted, keeps, None
