"""Starts a built desktop app as a new person would, makes a full pass with its own server and
node, ends it, and looks that nothing is left running.

    <the app's python> -I -B scripts/smoke_app.py --app <executable> --root <empty folder>
        [--end quit|kill] [--picture "command"] [--wrapper "xvfb-run -a"]

The app gets a home, a HOME and a user data folder of its own under --root. The photographs are
ten synthetic ones with depth and pose, so that no stage needs OpenMVS or Brush. With `--end kill`
the shell is killed while a stage of the pass runs. Writes nothing outside --root.

On macOS give a copy made by apps/desktop/scripts/test-copy.mjs: a HOME without a keychain would
make the system ask a question that holds up the quit.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

# The app's Python is isolated, so the scene's folder is named here.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "preview"))

import cv2
import httpx
import synthetic_scene as scene

API = "/api/v1"


def until(what, seconds: float, message: str):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := what():
            return found
        time.sleep(0.2)
    raise SystemExit(f"smoke: FAIL: {message} within {seconds:g} s")


def processes() -> dict[int, tuple[int, str]]:
    out = subprocess.run(
        ["ps", "-ww", "-o", "pid=,ppid=,stat=,command=", "-A"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    found = {}
    for line in out.splitlines():
        pid, ppid, stat, *command = line.split(None, 3)
        if not stat.startswith("Z"):
            found[int(pid)] = (int(ppid), " ".join(command))
    return found


def descendants(root: int) -> dict[int, str]:
    running = processes()
    found, todo = {}, [root]
    while todo:
        parent = todo.pop()
        for pid, (ppid, command) in running.items():
            if ppid == parent and pid not in found:
                found[pid] = command
                todo.append(pid)
    return found


def left(seen: dict[int, str], bundle: str, data: str) -> dict[int, str]:
    """Of the processes seen, those still there, and any other that runs from the app's folder or
    names its data: what this run alone can have started."""
    return {
        pid: command
        for pid, (_, command) in processes().items()
        if pid != os.getpid()
        and "smoke_app.py" not in command
        and (seen.get(pid) == command or command.startswith(bundle) or data in command)
    }


def environment(root: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RECCE_", "PYTHON"))}
    env["HOME"] = str(root / "user")
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        env[name] = str(root / "xdg" / name)
    env["RECCE_DESKTOP_HOME"] = str(root / "studio")
    env["RECCE_PROJECTS_DIR"] = str(root / "projects")
    env["RECCE_DATA_DIR"] = str(root / "data")
    env["DOCKER_HOST"] = f"unix://{root}/no-docker"
    (root / "user").mkdir(parents=True, exist_ok=True)
    return env


def png(array) -> bytes:
    return cv2.imencode(".png", array)[1].tobytes()


def send_photographs(client: httpx.Client) -> str:
    project = client.post(f"{API}/projects", json={"name": "Corner"}).json()["id"]
    header = {
        "pose_convention": {"direction": "camera_to_world", "axes": "opengl", "up": "+y"},
        "frame": {"name": "arkit"},
        "clock": {"epoch": "test"},
        "depth": {"registration": "aligned"},
    }
    run = client.post(f"{API}/projects/{project}/runs", json={"manifest": header}).json()["run_id"]
    k = {"fx": scene.FOCAL, "fy": scene.FOCAL, "cx": scene.CX, "cy": scene.CY}
    for i, azimuth in enumerate(range(20, 75, 6)):
        centre = scene.arc_centre(azimuth)
        depth = scene.render_depth(centre)
        record = {
            "index": i,
            "sensor": "cam0",
            "pose": scene.arkit_record(centre) | {"frame": "arkit", "source": "belief"},
            "intrinsics": k | {"width": scene.W, "height": scene.H},
            "tracking_state": "normal",
        }
        files = {
            "image": (f"{i}.png", png(scene.render(centre)), "image/png"),
            "depth": ("d.png", png(depth), "image/png"),
            "confidence": ("c.png", png((depth > 0).astype("uint8") * 2), "image/png"),
        }
        sent = client.post(
            f"{API}/projects/{project}/runs/{run}/photos",
            files=files,
            data={"meta": json.dumps(record)},
        )
        if sent.status_code != 202:
            raise SystemExit(f"smoke: FAIL: a photograph was refused: {sent.text}")
    client.post(f"{API}/projects/{project}/runs/{run}/end").raise_for_status()
    return project


def isolated(command: str) -> None:
    print(f"smoke: process: {command}")
    if " -I " not in command:
        raise SystemExit("smoke: FAIL: a Python of the app is not isolated")


def main(argv: list[str]) -> int:  # noqa: C901 - one run, told in order
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--app", type=Path, required=True)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--end", choices=("quit", "kill"), default="quit")
    ap.add_argument(
        "--picture", help="run after the pass; APP_PID, APP_URL, APP_TOKEN_FILE are set"
    )
    ap.add_argument("--wrapper", default="", help="put before the executable, for a display")
    args = ap.parse_args(argv)
    root, executable = args.root.resolve(), args.app.resolve()
    root.mkdir(parents=True, exist_ok=True)
    env = environment(root)
    log = root / "app.log"
    with log.open("ab") as out:
        app = subprocess.Popen(  # noqa: S603
            [*shlex.split(args.wrapper), str(executable)],
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    bundle = executable.parents[1] if sys.platform == "darwin" else executable.parent
    marks = (f"{bundle}/", f"{root}/studio")
    seen: dict[int, str] = {}
    began = time.monotonic()
    try:

        def started():
            if app.poll() is not None:
                raise SystemExit(f"smoke: FAIL: the app ended with {app.returncode}")
            found = re.search(r"service pid (\d+), port (\d+)", log.read_text(errors="replace"))
            return found if found and (root / "studio" / "token").is_file() else None

        service, port = (int(x) for x in until(started, 90, "no service").groups())
        # Under a wrapper the app is not the child started here but the service's parent.
        shell = processes()[service][0]
        token = (root / "studio" / "token").read_text().strip()
        client = httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        )

        def computer():
            try:
                said = client.get(f"{API}/nodes").json()["this_computer"]
            except (httpx.HTTPError, KeyError, ValueError):
                return None
            if said["state"] == "failed":
                raise SystemExit(f"smoke: FAIL: {said['detail']}")
            return said if said["state"] == "ready" else None

        until(computer, 180, "this_computer not ready")
        print(f"smoke: this_computer ready after {time.monotonic() - began:.0f} s")
        project = send_photographs(client)
        client.post(f"{API}/projects/{project}/full-pass", json={}).raise_for_status()

        def held_here():
            items = client.get(f"{API}/activity").json()["items"]
            return [i for i in items if i["kind"] == "local_pass"]

        work = until(held_here, 120, "the pass was not held by this computer")
        print(f"smoke: activity: {work[0]['label']}")
        seen |= descendants(shell) | {shell: processes()[shell][1]}
        for command in seen.values():
            if "recon.local.child" in command or "supervised.py" in command:
                isolated(command)

        # The node's own stage: the server starts such a child too, to decode a photograph.
        def stage():
            seen.update(descendants(shell))
            return next(
                (
                    c
                    for c in seen.values()
                    if "recon.stages.child" in c and f"{root}/studio/local/node/" in c
                ),
                None,
            )

        isolated(until(stage, 300, "no stage of the node was seen running"))

        if args.end == "kill":
            began = time.monotonic()
            os.kill(shell, signal.SIGKILL)
        else:

            def ended():
                seen.update(descendants(shell))
                found = client.get(f"{API}/projects/{project}/jobs").json()[0]
                return found if found["state"] not in ("queued", "running") else None

            done = until(ended, 900, "the pass did not end")
            failed = [s for s in done["stages"] if s["state"] == "failed"]
            if done["state"] != "done" or failed:
                raise SystemExit(f"smoke: FAIL: the pass is {done['state']}: {failed}")
            print("smoke: full pass done: " + ", ".join(s["stage"] for s in done["stages"]))
            if args.picture:
                time.sleep(3)
                shown = {
                    "APP_PID": str(shell),
                    "APP_URL": f"http://127.0.0.1:{port}/projects/{project}",
                    "APP_TOKEN_FILE": str(root / "studio" / "token"),
                }
                subprocess.run(shlex.split(args.picture), env=env | shown, check=False)  # noqa: S603
            seen |= descendants(shell)
            began = time.monotonic()
            os.kill(shell, signal.SIGTERM)

        until(lambda: app.poll() is not None, 180, "the app did not end")
        until(lambda: not left(seen, *marks), 90, "processes were left")
        took = time.monotonic() - began
        print(f"smoke: {args.end}: all {len(seen)} processes seen are gone after {took:.1f} s")
        print("smoke: PASS")
        return 0
    finally:
        # Only what this run started, by id.
        for pid in left(seen, *marks):
            print(f"smoke: ending a process left behind: {pid}")
            os.kill(pid, signal.SIGKILL)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
