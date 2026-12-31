"""Loaded by every Python of a test's Studio, server, node and stage process (it is on their
PYTHONPATH): with RECCE_TEST_STANDIN set, the pass's two stages are stand-ins.

The dense stage does one step, keeps it, and waits for `<folder>/release`. The node takes a few
seconds to hand a task back, so that the order in which node and server stop is not left to luck."""

import os
import sys

# A listener "on the network" that no other computer can reach. Only the Studio's process plans
# addresses; loading its code into the server's or the node's process would start them with
# pycolmap's handler for SIGTERM in place, which a real one never has.
if (_address := os.environ.get("RECCE_TEST_NETWORK")) and "recon.service" in sys.orig_argv:
    from recon.service import network

    network.plan_addresses = lambda *_a, **_k: ([_address], [_address])

if _folder := os.environ.get("RECCE_TEST_STANDIN"):
    import dataclasses
    import time
    from pathlib import Path

    from recon.agent.runner import Agent
    from recon.stages import STAGES, external

    _give_back = Agent._hand_back

    def _slowly(self, task_id):
        time.sleep(3)
        _give_back(self, task_id)

    Agent._hand_back = _slowly

    def _say(line: str) -> None:
        with (Path(_folder) / "runs.log").open("a") as f:
            f.write(f"{line}\n")

    def _fuse(inputs, params, workdir):
        kept = workdir / "standin"
        resumed = workdir / external.RESUME_DIR
        if resumed.is_dir():
            resumed.rename(kept)
        kept.mkdir(exist_ok=True)
        mark = kept / f"{external.DONE_PREFIX}one"
        if mark.exists():
            _say("step one was there")
        else:
            (kept / "one").write_text("made")
            mark.write_text("")
            _say("step one made")
        _say(f"waiting {os.getpid()}")
        while not (Path(_folder) / "release").exists():
            time.sleep(0.05)
        made = {name: workdir / name for name in ("mesh_ply", "mesh_glb")}
        for path in made.values():
            path.write_bytes(b"mesh")
        return made

    def _sheet(inputs, params, workdir):
        path = workdir / "datasheet.json"
        path.write_text("{}")
        return {"datasheet": path}

    STAGES["mesh/tsdf"] = dataclasses.replace(STAGES["mesh/tsdf"], fn=_fuse, keeps="standin")
    STAGES["datasheet/full"] = dataclasses.replace(STAGES["datasheet/full"], fn=_sheet)
