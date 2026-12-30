"""The analysis as a job of its own: the entry of the process the Studio starts
(recon.stages.child)."""

from __future__ import annotations

import json
import os
from pathlib import Path

NICE = 10


def make(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    # A person is using the machine; the analysis can wait. Windows has no nice.
    if hasattr(os, "nice"):
        os.nice(NICE)
    from recon.coach import report
    from recon.coach.facts import ProjectRuns

    runs = ProjectRuns(inputs["records"], inputs["originals"])
    out = workdir / "analysis.json"
    found = report.analyse(inputs["reconstruction"], runs=runs)
    out.write_text(json.dumps(found, allow_nan=False))
    return {"out": out}
