"""Record a live run from a Recce Studio as the mock-up's data, outside git.

Subscribes to the project's event stream before the first photograph arrives, writes each event
with its arrival time, and when the run ends (or the time limit passes) fetches the preview, the
gaps, thumbnails and the latest surface.

Usage:
    python3 export_capture.py <studio_address> <project_id> <token_file> [<data_dir> [<run_id>]]

<token_file> is the JSON answer of POST /api/v1/pair (it holds "token"); keep it outside git.
<studio_address> may carry a scheme (https://host:8710); without one it is http. Over HTTPS the
Studio's self-signed certificate is not verified: this is a development recorder on the owner's own
network, and the phone app, not this script, pins the key.
"""

import json
import ssl
import sys
import time
import urllib.request
from pathlib import Path

LIMIT_S = 900
THUMBS = 300


_TLS = ssl.create_default_context()
_TLS.check_hostname = False
_TLS.verify_mode = ssl.CERT_NONE


def request(base: str, token: str, path: str, timeout: float = 30):
    req = urllib.request.Request(  # noqa: S310 (base is http(s)://<address>/api/v1)
        base + path, headers={"Authorization": f"Bearer {token}"}
    )
    return urllib.request.urlopen(req, timeout=timeout, context=_TLS)  # noqa: S310 (as above)


def record(base: str, token: str, project: str, out: Path) -> list[dict]:
    events: list[dict] = []
    start = None
    frame: dict = {}
    deadline = time.monotonic() + LIMIT_S
    with (
        request(base, token, f"/projects/{project}/events", timeout=60) as stream,
        (out / "events.jsonl").open("w") as log,
    ):
        print("subscribed", flush=True)
        for raw in stream:
            line = raw.decode().rstrip("\n")
            if line.startswith("id: "):
                frame["seq"] = int(line[4:])
            elif line.startswith("event: "):
                frame["type"] = line[7:]
            elif line.startswith("data: "):
                frame["data"] = json.loads(line[6:])
            elif line == "" and "type" in frame:
                now = time.monotonic()
                start = start if start is not None else now
                frame["t_ms"] = round((now - start) * 1000)
                events.append(frame)
                log.write(json.dumps(frame) + "\n")
                log.flush()
                if len(events) % 50 == 0:
                    print(f"{len(events)} events, last {frame['type']}", flush=True)
                if frame["type"] == "run_ended":
                    break
                frame = {}
            if time.monotonic() > deadline:
                print("time limit reached", flush=True)
                break
    return events


def photo_ids(events: list[dict]) -> tuple[str | None, list[str]]:
    run = next((e["data"].get("run_id") for e in events if e["type"] == "run_ended"), None)
    ids = [e["data"]["photo_id"] for e in events if e["type"] == "photo_received"]
    return run, list(dict.fromkeys(ids))


def main() -> int:
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    address, project, token_file = sys.argv[1:4]
    out = Path(sys.argv[4]) if len(sys.argv) > 4 else Path(__file__).parent / "data"
    base = (address if "://" in address else f"http://{address}") + "/api/v1"
    token = json.loads(Path(token_file).read_text())["token"]
    out.mkdir(parents=True, exist_ok=True)

    events = record(base, token, project, out)
    for name in ("preview", "gaps"):
        with request(base, token, f"/projects/{project}/{name}") as r:
            (out / f"{name}.json").write_bytes(r.read())

    run, ids = photo_ids(events)
    if len(sys.argv) > 5:
        run = sys.argv[5]
    thumbs = out / "thumbs"
    thumbs.mkdir(exist_ok=True)
    got = 0
    for photo in ids[:THUMBS] if run else []:
        try:
            with request(base, token, f"/projects/{project}/thumbs/{run}/{photo}") as r:
                (thumbs / f"{Path(photo).stem}.jpg").write_bytes(r.read())
                got += 1
        except OSError as err:
            print(f"thumb {photo}: {err}", flush=True)
    surface = json.loads((out / "preview.json").read_text()).get("surface") or {}
    if surface.get("file"):
        try:
            with request(base, token, f"/projects/{project}/files/{surface['file']}") as r:
                (out / "surface.glb").write_bytes(r.read())
        except OSError as err:
            print(f"surface: {err}", flush=True)

    counts: dict[str, int] = {}
    for e in events:
        counts[e["type"]] = counts.get(e["type"], 0) + 1
    summary = {"events": len(events), "by_type": counts, "thumbs": got, "run": run}
    print(json.dumps(summary), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
