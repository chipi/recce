"""Which kind of capture a project's gaps speak to: the workflow says."""

from collections.abc import Callable

from recon.project import Project

_SYSTEM = {
    "iphone": "phone",
    "camera": "camera",
    "cameras": "camera",
    "action": "camera",
    "dslr": "camera",
    "uw-dslr": "diver",
    "uw-action": "diver",
    "drone": "drone",
}


def mode_of(workflow_id: str | None, record: Callable[[str], dict | None]) -> str | None:
    """A copy of a system workflow keeps its mode; `record` gives a person's own workflow."""
    for _ in range(10):
        if workflow_id in _SYSTEM:
            return _SYSTEM[workflow_id]
        based = (record(workflow_id) or {}).get("based_on") if workflow_id else None
        if not based:
            break
        workflow_id = based["id"]
    return None


def capture_mode(project: Project, record: Callable[[str], dict | None]) -> str | None:
    """By the workflow of the latest run, else the project's as it is now; None when no workflow
    says."""
    runs = project.run_ids()
    latest = project.run(runs[-1])["header"].get("workflow") if runs else None
    return mode_of((latest or Project(project.path).workflow or {}).get("id"), record)
