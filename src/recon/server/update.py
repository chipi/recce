"""`recon server update --from <Studio or server>`: the newer server package in place of this one.

The same steps as scripts/install-server.sh, which installs the first time: every file checked
against the source's manifest, the program built beside the old one and swapped in only when
complete. The database is copied by the new build before it changes it (recon.server.upgrade).
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import httpx

from ..tlspin import normal_pin, server_client
from . import service
from .service import BUILD_FILE, InstallError
from .upgrade import refuse_older_build

PLATFORMS = {
    ("Linux", "x86_64"): "linux-x86_64",
    ("Linux", "aarch64"): "linux-aarch64",
    ("Linux", "arm64"): "linux-aarch64",
    ("Darwin", "arm64"): "macos-arm64",
}


def this_platform() -> str:
    found = PLATFORMS.get((platform.system(), platform.machine()))
    if not found:
        raise InstallError(f"no Recce server build for {platform.system()} {platform.machine()}")
    return found


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


class Source:
    """A Studio or a Recce server that serves the server package, held to its pin."""

    def __init__(self, url: str, pin: str = "") -> None:
        self.url = url.rstrip("/")
        try:
            self.pin = normal_pin(pin) if pin else ""
            self.client = server_client(self.url, self.pin, timeout=httpx.Timeout(30.0, read=600.0))
        except ValueError as exc:
            raise InstallError(str(exc)) from None

    def get(self, name: str, into: Path) -> Path:
        if not name or Path(name).name != name or name.startswith("."):
            raise InstallError(f"the source names a file this cannot take: {name!r}")
        target = into / name
        url = f"{self.url}/install/server/{name}"
        try:
            with self.client.stream("GET", url) as r:
                if r.status_code != 200:
                    raise InstallError(f"{url}: HTTP {r.status_code}")
                with target.open("wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
        except httpx.HTTPError as exc:
            raise InstallError(f"cannot fetch {url}: {exc}") from None
        return target


def manifest_of(source: Source, work: Path) -> dict:
    try:
        m = json.loads(source.get("manifest.json", work).read_text())
        if not (isinstance(m["files"], dict) and isinstance(m["schema"], int) and m["build"]):
            raise KeyError("files")
    except (ValueError, KeyError, TypeError):
        raise InstallError("the source's manifest is not a server package's") from None
    return m


def download(source: Source, m: dict, target: str, work: Path) -> dict[str, str]:
    """The platform's files, each checked against the manifest; returns the platform list."""

    def checked(name: str) -> Path:
        want = m["files"].get(name)
        got = source.get(name, work) if want else None
        if got is None or sha256(got) != want:
            raise InstallError(f"{name} does not match the source's build; nothing was changed")
        return got

    env = checked(f"platform-{target}.env").read_text()
    listed = dict(line.split("=", 1) for line in env.splitlines() if "=" in line)
    for key in ("PYTHON", "WHEELS", "REQUIREMENTS"):
        if m["files"].get(listed.get(key, "")) != listed.get(f"{key}_SHA256"):
            raise InstallError(f"the platform list and the manifest differ on {key}")
        checked(listed[key])
    if not m.get("wheel", "").startswith("recon-"):
        raise InstallError("the source's manifest names no Recce wheel")
    checked(m["wheel"])
    return listed | {"WHEEL": m["wheel"]}


def wrapper(program: Path) -> str:
    return f'#!/bin/sh\nexec "{program}/python/bin/python3" -m recon.cli server "$@"\n'


def build(work: Path, listed: dict[str, str], stage: Path, program: Path) -> None:
    """A complete program in `stage`, offline, from the downloaded files."""
    stage.mkdir(parents=True)
    with tarfile.open(work / listed["PYTHON"]) as tar:
        tar.extractall(stage, filter="data")
    wheels = work / "wheels"
    wheels.mkdir()
    with tarfile.open(work / listed["WHEELS"]) as tar:
        tar.extractall(wheels, filter="data")
    shutil.copy(work / listed["REQUIREMENTS"], wheels / "requirements.txt")
    pip = [str(stage / "python" / "bin" / "python3"), "-m", "pip", "install", "--quiet",
           "--disable-pip-version-check", "--no-index", "--no-deps"]  # fmt: skip
    for extra in (["--require-hashes", "-r", "requirements.txt"], [str(work / listed["WHEEL"])]):
        if subprocess.run(pip + extra, cwd=wheels, check=False).returncode:  # noqa: S603
            raise InstallError("pip could not install the build; nothing was changed")
    shutil.copy(work / "manifest.json", stage / BUILD_FILE)
    script = stage / "recon-server"
    script.write_text(wrapper(program))
    script.chmod(0o755)


def installed_build(program: Path) -> str | None:
    try:
        return json.loads((program / BUILD_FILE).read_text()).get("build")
    except (OSError, ValueError):
        return None


def update(url: str, pin: str = "", insecure: bool = False) -> str:
    program = service.app_dir()
    if Path(sys.prefix).resolve() != (program / "python").resolve():
        raise InstallError(
            f"this is not the installed server in {program}: a checkout is updated with git"
        )
    installed = service.load()
    if installed is None:
        raise InstallError("no installed server here: run the server's installer")
    if not url.startswith("https:"):
        if pin:
            raise InstallError("a pin protects only https://: drop --pin, or use https")
        if not insecure:
            raise InstallError(
                "plain HTTP: the download is not protected, and it is a program this machine will"
                " run; `--insecure` goes on anyway"
            )
        print("plain HTTP: the download is not protected", flush=True)
    source = Source(url, pin)
    stage, old = program.with_name(program.name + ".new"), program.with_name(program.name + ".old")
    with source.client, tempfile.TemporaryDirectory(dir=program.parent) as tmp:
        work = Path(tmp)
        m = manifest_of(source, work)
        refuse_older_build(Path(installed.dir), m["schema"])
        if m["build"] == installed_build(program):
            return f"already on build {m['build']}"
        listed = download(source, m, this_platform(), work)
        shutil.rmtree(stage, ignore_errors=True)
        try:
            build(work, listed, stage, program)
            shutil.rmtree(old, ignore_errors=True)
            program.rename(old)
            try:
                stage.rename(program)
            except OSError:
                old.rename(program)
                raise
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    service.run_commands(service.start_commands())
    if not service.wait_until_serving(installed):
        raise InstallError(
            f"build {m['build']} is installed and does not answer; see"
            f" {Path(installed.dir) / 'server.log'}. The build before it is in {old}. To go back:"
            f" stop the service, move {program} aside, move {old} to {program}, and start it. If"
            " the new build changed the database, put back the copy it made first,"
            f" {Path(installed.dir) / 'server.sqlite'}.before-schema*, as server.sqlite,"
            " and remove server.sqlite-wal and server.sqlite-shm beside it if they exist."
        )
    shutil.rmtree(old, ignore_errors=True)
    return f"updated to build {m['build']}; the server answers"
