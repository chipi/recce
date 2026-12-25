"""Write dist/agent/manifest.json and dist/server/manifest.json: the wheel's name, version, sha256
and the requirements file's, for the Studio to serve and the installer to check (make dist). A
server package also says its database schema, so no update goes back across one."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args: str) -> str:
    cmd = ["git", "-C", str(Path(__file__).parent), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603


def main(folder: str) -> int:
    out = Path(folder)
    wheels = sorted(out.glob("recon-*.whl"))
    if len(wheels) != 1:
        print(f"expected one wheel in {out}, found {len(wheels)}", file=sys.stderr)
        return 1
    wheel = wheels[0]
    # Every file a node may fetch, with its sha256: the Studio serves these and no others.
    files = {
        p.name: sha256(p)
        for p in sorted(out.iterdir())
        if p.is_file() and p.name not in ("manifest.json", "agent.sh", "server.sh")
    }
    commit = git("rev-parse", "--short=12", "HEAD")
    dirty = git("status", "--porcelain", "--untracked-files=no")
    manifest = {
        "build": commit + ("-dirty" if dirty else ""),
        "wheel": wheel.name,
        "version": wheel.name.split("-")[1],
        "wheel_sha256": sha256(wheel),
        "platforms": sorted(p.name[9:-4] for p in out.glob("platform-*.env")),
        "files": files,
    }
    if (out / "server.sh").is_file():
        from recon.server.coordinator import SCHEMA_VERSION

        manifest["schema"] = SCHEMA_VERSION
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps(manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
