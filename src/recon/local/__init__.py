"""The server and render node a Studio runs for itself on the same computer (ADR-0043).

What other modules ask of it is here; `supervisor` does the work, and is not imported by this
file, so that `recon.service.servers` can ask about a link without loading it."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from . import link

if TYPE_CHECKING:
    from .supervisor import LocalCompute

# The supervisors running in this process, by Studio home.
_ACTIVE: dict[Path, LocalCompute] = {}

AWAY_LABEL = "This computer (runs with the Recce app)"
AWAY = "This computer's models run with the Recce app: open it, or choose another server."


def active(home: Path) -> LocalCompute | None:
    return _ACTIVE.get(home)


def programs_changed() -> None:
    """A program was installed or removed: each local node looks again once it is idle."""
    for compute in list(_ACTIVE.values()):
        compute.programs_changed()


def status(home: Path) -> dict:
    if compute := active(home):
        return compute.status()
    said = {"state": "off", "reason": "not_requested", "detail": None, "server_id": None}
    if server_id := link.read(home).get("server_id"):
        said |= {"detail": AWAY, "server_id": server_id}
    return said


def away(home: Path, entry: dict) -> bool:
    """A link to the local server while nothing here runs that server."""
    return active(home) is None and link.is_local(home, entry)


def why_not(home: Path, entry: dict) -> str | None:
    """Why a pass cannot be given to this server now; None where nothing stands in the way."""
    if not link.is_local(home, entry):
        return None
    if (compute := active(home)) is None:
        return AWAY
    said = compute.status()
    return said["detail"] if said["state"] in ("failed", "other_node") else None
