"""The server package: what goes into it, its manifest, how it is served, the install line and
the installer script."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from package_helpers import SCRIPT, fake_build, serve_folder

from recon.server import ServerConfig, create_app
from recon.server.coordinator import SCHEMA_VERSION
from recon.service import auth, install

ROOT = Path(__file__).resolve().parents[2]


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# What goes into it --------------------------------------------------------------------------

LOADED = """
import sys, pathlib
from importlib.metadata import packages_distributions
import recon.cli, recon.server.__main__
from recon import limits
limits.register_heif()
from recon.server import ServerConfig, create_app
create_app(ServerConfig(root=pathlib.Path(sys.argv[1])))
by_module = packages_distributions()
print(" ".join({d for m in list(sys.modules) if "." not in m for d in by_module.get(m, ())}))
"""


@pytest.mark.parametrize("platform", ["linux-x86_64", "linux-aarch64", "macos-arm64"])
def test_the_package_holds_every_library_a_server_loads(tmp_path, platform):
    dist = script("dist_platforms")
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    need = dist.closure(lock, dist.PLATFORMS[platform][2], dist.SERVER_ROOTS)
    assert not {"open3d", "pycolmap", "opencv-python-headless", "rawpy", "scipy"} & set(need)
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", LOADED, str(tmp_path / "s")],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    loaded = {d.lower().replace("_", "-") for d in done.stdout.split()} - {"recon"}
    # Taken up when a development environment happens to have them; a server runs without.
    loaded -= {"pygments", "python-multipart", "setuptools"}
    assert loaded and loaded <= set(need), loaded - set(need)


def test_the_manifest_names_every_file_and_the_schema(tmp_path):
    for name in ("recon-0.0.0-py3-none-any.whl", "platform-linux-x86_64.env", "server.sh"):
        (tmp_path / name).write_text(name)
    assert script("dist_manifest").main(str(tmp_path)) == 0
    m = json.loads((tmp_path / "manifest.json").read_text())
    assert m["schema"] == SCHEMA_VERSION and m["platforms"] == ["linux-x86_64"]
    assert set(m["files"]) == {"recon-0.0.0-py3-none-any.whl", "platform-linux-x86_64.env"}
    (tmp_path / "server.sh").unlink()
    script("dist_manifest").main(str(tmp_path))
    assert "schema" not in json.loads((tmp_path / "manifest.json").read_text())


# Served -------------------------------------------------------------------------------------


@pytest.fixture
def dist(tmp_path):
    fake_build(tmp_path / "dist" / "server", "abc123", SCHEMA_VERSION)
    (tmp_path / "dist" / "server" / "secret.txt").write_text("not served")
    return tmp_path / "dist"


def served(client):
    got = client.get("/install/server.sh")
    assert got.status_code == 200 and f'STUDIO="{client.base_url}"' in got.text
    assert client.get("/install/server/manifest.json").json()["build"] == "abc123"
    assert client.get("/install/server/secret.txt").status_code == 404
    assert client.get("/install/server/..%2Fserver%2Fsecret.txt").status_code == 404


def test_a_server_serves_the_server_build_beside_the_agents_without_a_token(tmp_path, dist):
    app = create_app(ServerConfig(root=tmp_path / "s", agent_dist=dist / "agent"))
    with TestClient(app, base_url="http://10.0.0.9:8711") as c:
        served(c)
        assert c.get("/install/agent.sh").status_code == 404


def test_a_studio_serves_it_once_its_policy_declares_the_routes(tmp_path, dist, monkeypatch):
    from fastapi import FastAPI

    def studio():
        app = FastAPI()
        install.add_routes(app, dist / "agent", None, lambda: ["studio.local"])
        return TestClient(app, base_url="http://studio.local:8710")

    monkeypatch.setattr(auth, "ROUTES", {})
    assert studio().get("/install/server.sh").status_code == 404
    monkeypatch.setattr(auth, "ROUTES", {("GET", "/install/server.sh"): "public"})
    served(studio())


def test_the_install_line_with_and_without_a_pin():
    assert install.server_install_line("http://s:8710", "") == (
        "curl -fsSL http://s:8710/install/server.sh | sh"
    )
    assert install.server_install_line("https://s:8710", "sha256//AAAA+bb=", "10.0.0.5", 9000) == (
        "curl -fsSL --insecure --pinnedpubkey sha256//AAAA+bb= https://s:8710/install/server.sh"
        " | sh -s -- --host 10.0.0.5 --port 9000"
    )
    assert "'a;id'" in install.server_install_line("http://s:1", "", "a;id")


# The installer ------------------------------------------------------------------------------


@pytest.fixture
def run(tmp_path):
    """The script as served from a local source, in a temporary HOME."""
    source = fake_build(tmp_path / "source", "one", SCHEMA_VERSION)
    home = tmp_path / "home"
    home.mkdir()
    env = {"HOME": str(home), "TMPDIR": str(tmp_path), "PATH": os.environ["PATH"]}

    def go(url, *args):
        text = SCRIPT.read_text().replace("__STUDIO__", url).replace("__PIN__", "")
        (tmp_path / "server.sh").write_text(text)
        return subprocess.run(  # noqa: S603
            ["sh", str(tmp_path / "server.sh"), *args],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )

    go.source, go.home = source, home
    go.app = home / ".local" / "share" / "recce" / "server-app"
    return go


@pytest.mark.skipif(not shutil.which("curl"), reason="the installer needs curl")
def test_the_installer_checks_installs_and_leaves_the_start_to_the_server(run):
    with serve_folder(run.source) as url:
        done = run(url, "--host", "10.0.0.5", "--dir", "/srv/my data", "--no-start")
        assert done.returncode == 0, done.stdout + done.stderr
        assert "not protected" in done.stdout
        asked = (run.home / "asked").read_text().splitlines()
        where = "--host 10.0.0.5 --dir /srv/my data"
        assert [a for a in asked if "recon.cli" in a] == [
            f"-m recon.cli server check {where}",
            f"-m recon.cli server install {where} --node-source {url}",
        ]
        assert "--require-hashes -r requirements.txt" in asked[0]
        assert json.loads((run.app / "python" / "recce-build.json").read_text())["build"] == "one"
        assert f'exec "{run.app}/python/bin/python3"' in (run.app / "recon-server").read_text()

        (run.home / "asked").unlink()
        assert run(url).returncode == 0  # again, in place, and started
        assert (run.home / "asked").read_text().splitlines()[-1].endswith(f"{url} --start")


@pytest.mark.skipif(not shutil.which("curl"), reason="the installer needs curl")
def test_the_installer_changes_nothing_when_a_file_or_the_check_fails(run):
    with serve_folder(run.source) as url:
        assert run(url, "--no-start").returncode == 0
        fake_build(run.source, "two", SCHEMA_VERSION)
        (run.home / "refuse").write_text("")
        refused = run(url, "--no-start")
        assert refused.returncode != 0 and "nothing was changed" in refused.stderr
        (run.home / "refuse").unlink()
        for platform in ("linux-x86_64", "linux-aarch64", "macos-arm64"):
            (run.source / f"wheels-{platform}.tar").write_bytes(b"other")
        bad = run(url, "--no-start")
        assert bad.returncode != 0 and "does not match" in bad.stderr
    assert json.loads((run.app / "python" / "recce-build.json").read_text())["build"] == "one"
    assert not run.app.with_name("server-app.new").exists()


def test_the_installer_refuses_what_it_does_not_understand(run):
    assert run("http://127.0.0.1:1", "--memory").returncode == 2
    assert run("http://127.0.0.1:1", "--host").returncode == 2
    assert "name the source" in run("__STUDIO__").stderr
    assert not (run.home / ".local").exists()
