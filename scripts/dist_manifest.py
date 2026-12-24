"""Write dist/agent/manifest.json: the wheel's name, version, sha256 and the requirements file's,
for the Studio to serve and the installer to check (make dist)."""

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
    wheel, req = wheels[0], out / "requirements.txt"
    commit = git("rev-parse", "--short=12", "HEAD")
    dirty = git("status", "--porcelain", "--untracked-files=no")
    manifest = {
        "build": commit + ("-dirty" if dirty else ""),
        "wheel": wheel.name,
        "version": wheel.name.split("-")[1],
        "wheel_sha256": sha256(wheel),
        "requirements": req.name,
        "requirements_sha256": sha256(req),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps(manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
