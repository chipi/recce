"""A Recce server on a machine of its own: the service it writes, what it refuses, status, update
and uninstall. Nothing here starts, stops or asks about a real service."""

import os
import platform
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest
from package_helpers import SCRIPT, fake_build, serve_folder

from recon import tlspin
from recon.server import __main__ as server_main
from recon.server import service, status, update, upgrade
from recon.server.coordinator import SCHEMA_VERSION, Coordinator, SchemaError
from recon.service import install

PIN = "sha256/" + "/" + "A" * 42 + "="
CURL_PIN = "sha256//" + PIN.removeprefix("sha256/")


@pytest.fixture(autouse=True)
def this_machine_is_not_touched(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("RECCE_SERVER_CONFIG", str(tmp_path / "server.toml"))
    monkeypatch.setenv("RECCE_SERVER_APP", str(tmp_path / "app"))
    monkeypatch.delenv("RECCE_SERVER_DIR", raising=False)
    ran = []
    monkeypatch.setattr(service, "run_commands", ran.extend)
    monkeypatch.setattr(service, "_asked", lambda cmd: None)
    monkeypatch.setattr(service, "machine_addresses", lambda: ["10.0.0.5"])
    monkeypatch.setattr(service, "_port_taken", lambda host, port: False)
    home = tmp_path / "home"
    monkeypatch.setattr(
        service,
        "_service_folders",
        lambda: [
            (home / "Library" / "LaunchAgents", "*.plist"),
            (home / ".config" / "systemd" / "user", "*.service"),
        ],
    )
    return ran


def on(monkeypatch, system):
    monkeypatch.setattr(platform, "system", lambda: system)


def installed(tmp_path, **kw):
    return service.Installed(**({"host": "10.0.0.5", "dir": str(tmp_path / "data")} | kw))


def old_database(root, schema):
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(root / "server.sqlite")) as con, con:
        con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        con.execute("INSERT INTO meta VALUES ('schema', ?)", (str(schema),))
        con.execute("CREATE TABLE keepsake (x)")
        con.execute("INSERT INTO keepsake VALUES (7)")


# Service files ------------------------------------------------------------------------------


def test_the_systemd_unit_restarts_on_failure_and_logs_in_the_data_folder(tmp_path):
    unit = service.systemd_unit(installed(tmp_path, dir="/srv/my data/100%"))
    assert f'ExecStart="{sys.executable}" "-m" "recon.cli" "server" "--host" "10.0.0.5"' in unit
    assert '"--port" "8711" "--dir" "/srv/my data/100%%"' in unit
    assert "Restart=on-failure" in unit and "WantedBy=default.target" in unit
    assert "StandardOutput=append:/srv/my data/100%%/server.log" in unit
    assert "Memory" not in unit


def test_the_launchd_agent_restarts_on_failure_and_logs_in_the_data_folder(tmp_path):
    plist = service.launchd_plist(installed(tmp_path, dir="/srv/a&b"))
    assert "<string>net.recce.server</string>" in plist
    assert "<string>--dir</string>\n      <string>/srv/a&amp;b</string>" in plist
    assert "<key>SuccessfulExit</key><false/>" in plist
    assert "<string>/srv/a&amp;b/server.log</string>" in plist


@pytest.mark.parametrize("system", ["Linux", "Darwin"])
def test_install_writes_the_service_and_the_certificate_and_keeps_both_again(
    tmp_path, monkeypatch, capsys, system, this_machine_is_not_touched
):
    on(monkeypatch, system)
    data = tmp_path / "data"
    args = ["install", "--host", "10.0.0.5", "--port", "9000", "--dir", str(data)]
    assert server_main.main(args) == 0
    said = capsys.readouterr().out
    assert service.service_path().is_file() and service.MARKER in service.service_path().read_text()
    assert service.load() == service.Installed("10.0.0.5", 9000, str(data.resolve()))
    assert "address: https://10.0.0.5:9000" in said and f"pin: {service.pin_of(data)}" in said
    assert this_machine_is_not_touched == []  # without --start the commands are only printed
    key = (data / "tls" / "key.pem").read_bytes()
    assert server_main.main(["install"]) == 0  # nothing named: as it was installed
    assert service.load() == service.Installed("10.0.0.5", 9000, str(data.resolve()))
    assert (data / "tls" / "key.pem").read_bytes() == key


def test_started_it_gives_one_studio_code_and_where_to_type_it(tmp_path, monkeypatch, capsys):
    on(monkeypatch, "Linux")
    asked = []

    class Answer:
        status_code = 200

        def json(self):
            return {"code": "424242", "expires_in_s": 300}

    monkeypatch.setattr(service, "wait_until_serving", lambda s: True)
    monkeypatch.setattr(
        server_main, "_start_code", lambda port, root, role: (asked.append(role), (Answer(), ""))[1]
    )
    assert server_main.main(["install", "--dir", str(tmp_path / "data"), "--start"]) == 0
    said = capsys.readouterr().out
    assert asked == ["studio"]
    assert "424242" in said and "Settings → Recce servers → Link a server → Pairing code" in said
    assert "only this machine reaches it" in said and "10.0.0.5" in said
    assert "loginctl enable-linger" in said


def test_the_node_line_takes_the_build_from_the_source_and_pairs_here(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "serves_node_build", lambda *a: True)
    said = service.guide(installed(tmp_path), "https://studio:8710", CURL_PIN)
    assert (
        f"curl -fsSL --insecure --pinnedpubkey {CURL_PIN} https://studio:8710/install/agent.sh"
        " | sh -s -- http://10.0.0.5:8711 CODE"
    ) in said
    assert service.node_line("https://studio:8710", PIN, "https://s:8711", "").startswith(
        f"curl -fsSL --insecure --pinnedpubkey {CURL_PIN} "
    )


def test_a_server_run_by_hand_before_is_not_silently_replaced_by_an_empty_one(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("RECCE_DATA_DIR", str(tmp_path / "cache"))
    old_database(tmp_path / "cache" / "server", SCHEMA_VERSION)
    with pytest.raises(service.InstallError, match="--dir"):
        service.resolve(None, None, None)


def test_another_recce_server_service_is_left_alone(tmp_path, monkeypatch):
    on(monkeypatch, "Darwin")
    agents = tmp_path / "home" / "Library" / "LaunchAgents"
    agents.mkdir(parents=True)
    other = agents / "net.recce.server-dev.plist"
    other.write_text(f"<string>--dir</string><string>{tmp_path / 'dev'}</string>")
    (agents / "net.recce.agent.plist").write_text(
        "<string>recon.cli</string><string>agent</string>"
    )
    told = service.preflight(installed(tmp_path), SCHEMA_VERSION)
    assert len(told) == 1 and str(other) in told[0] and "left as it is" in told[0]
    with pytest.raises(service.InstallError, match="must not share"):
        service.preflight(installed(tmp_path, dir=str(tmp_path / "dev")), SCHEMA_VERSION)
    assert other.read_text().startswith("<string>")


def test_a_hand_written_service_of_the_same_name_is_not_overwritten(tmp_path, monkeypatch):
    on(monkeypatch, "Linux")
    path = service.service_path()
    path.parent.mkdir(parents=True)
    path.write_text("[Service]\nExecStart=recon server\n")
    for refused in (
        lambda: service.preflight(installed(tmp_path), SCHEMA_VERSION),
        service.uninstall,
    ):
        with pytest.raises(service.InstallError):
            refused()
    assert path.read_text() == "[Service]\nExecStart=recon server\n"


def test_the_data_folder_cannot_be_inside_the_program(tmp_path, monkeypatch):
    on(monkeypatch, "Linux")
    with pytest.raises(service.InstallError, match="inside"):
        service.preflight(installed(tmp_path, dir=str(tmp_path / "app" / "data")), SCHEMA_VERSION)


@pytest.mark.parametrize("system", ["Linux", "Darwin"])
def test_uninstall_removes_the_service_and_the_program_and_keeps_the_data(
    tmp_path, monkeypatch, system, this_machine_is_not_touched
):
    on(monkeypatch, system)
    s = installed(tmp_path)
    service.save(s)
    service.write_service(s)
    (tmp_path / "app" / "python").mkdir(parents=True)
    (tmp_path / "app" / service.BUILD_FILE).write_text("{}")
    old_database(tmp_path / "data", SCHEMA_VERSION)
    said = service.uninstall()
    assert not service.service_path().exists() and not (tmp_path / "app").exists()
    assert (tmp_path / "data" / "server.sqlite").is_file()
    assert f"rm -r {tmp_path / 'data'}" in said
    assert this_machine_is_not_touched == service.stop_commands()


# The database across builds -----------------------------------------------------------------


def test_an_older_database_is_copied_before_a_newer_build_changes_it(tmp_path):
    old_database(tmp_path, SCHEMA_VERSION - 1)
    copy = upgrade.backup_before_upgrade(tmp_path)
    assert copy.name.startswith(f"server.sqlite.before-schema{SCHEMA_VERSION}-")
    assert upgrade.db_schema(copy) == SCHEMA_VERSION - 1
    with closing(sqlite3.connect(copy)) as con:
        assert con.execute("SELECT x FROM keepsake").fetchone() == (7,)
    assert copy.stat().st_mode & 0o777 == 0o600
    assert upgrade.backup_before_upgrade(tmp_path) != copy  # never written over


def test_no_copy_for_a_current_or_a_new_database(tmp_path):
    assert upgrade.backup_before_upgrade(tmp_path) is None
    old_database(tmp_path, SCHEMA_VERSION)
    assert upgrade.backup_before_upgrade(tmp_path) is None


def test_the_server_copies_the_database_before_it_starts(tmp_path, monkeypatch):
    root = tmp_path / "data"
    Coordinator(tmp_path / "made.sqlite", lambda: 0.0)
    root.mkdir()
    (tmp_path / "made.sqlite").rename(root / "server.sqlite")
    with closing(sqlite3.connect(root / "server.sqlite")) as con, con:
        con.execute("UPDATE meta SET value=? WHERE key='schema'", (str(SCHEMA_VERSION - 1),))
    seen = {}
    monkeypatch.setattr(server_main.uvicorn, "run", lambda app, **kw: seen.update(kw))
    assert server_main.main(["--dir", str(root), "--no-tls"]) == 0
    (copy,) = upgrade.backups(root)
    assert upgrade.db_schema(copy) == SCHEMA_VERSION - 1
    assert upgrade.db_schema(root / "server.sqlite") == SCHEMA_VERSION


def test_a_build_older_than_the_database_is_refused_with_the_way_back(tmp_path):
    old_database(tmp_path, SCHEMA_VERSION - 1)
    upgrade.backup_before_upgrade(tmp_path)
    with closing(sqlite3.connect(tmp_path / "server.sqlite")) as con, con:
        con.execute("UPDATE meta SET value=? WHERE key='schema'", (str(SCHEMA_VERSION),))
    with pytest.raises(SchemaError, match=r"before-schema.*server\.sqlite"):
        upgrade.refuse_older_build(tmp_path, SCHEMA_VERSION - 1)
    upgrade.refuse_older_build(tmp_path, SCHEMA_VERSION)


# Status -------------------------------------------------------------------------------------


def test_status_counts_what_the_server_holds(tmp_path, monkeypatch):
    on(monkeypatch, "Linux")
    root = tmp_path / "data"
    root.mkdir()
    c = Coordinator(root / "server.sqlite", lambda: 1000.0)
    c.add_token("n" * 64, "node", "node")
    c.add_token("q" * 64, "gone node", "node")
    c.register_agent("here", ["cpu"], 8, [], token_sha256="n" * 64)
    with c._db:
        for job, state in (("a", "running"), ("b", "queued"), ("c", "queued"), ("d", "done")):
            c._db.execute("INSERT INTO jobs (job_id, state) VALUES (?,?)", (job, state))
    (root / "blobs" / "ab").mkdir(parents=True)
    (root / "blobs" / "ab" / "x").write_bytes(b"0" * 20_000_000)
    said = status.report(root, installed(tmp_path), now=1010.0)
    assert "service: not installed" in said and "address: http://10.0.0.5:8711" in said
    assert "TLS: off" in said and f"schema: {SCHEMA_VERSION}" in said
    assert "members: 1" in said and "render nodes: 2 paired, 1 live" in said
    assert "jobs: 1 running, 2 queued" in said
    assert "blobs: 0.02 GB; free on this disk:" in said


def test_status_of_a_folder_with_no_database(tmp_path, monkeypatch):
    on(monkeypatch, "Linux")
    assert "no database yet" in status.report(tmp_path, None)


# Update -------------------------------------------------------------------------------------


@pytest.fixture
def program(tmp_path, monkeypatch):
    """An installed build "one", as the installer leaves it, and a data folder beside it."""
    on(monkeypatch, "Linux")
    app = tmp_path / "app"
    (app / "python").mkdir(parents=True)
    (app / service.BUILD_FILE).write_text('{"build": "one"}')
    monkeypatch.setattr(update.sys, "prefix", str(app / "python"))
    monkeypatch.setattr(update, "this_platform", lambda: "linux-x86_64")
    monkeypatch.setattr(service, "wait_until_serving", lambda s: True)
    service.save(installed(tmp_path))
    return app


def test_update_installs_the_sources_build_and_restarts(
    tmp_path, program, capsys, this_machine_is_not_touched
):
    fake_build(tmp_path / "dist", "two", SCHEMA_VERSION)
    with serve_folder(tmp_path / "dist") as url:
        said = update.update(url, insecure=True)
        assert "not protected" in capsys.readouterr().out and "updated to build two" in said
        assert update.installed_build(program) == "two"
        assert (program / "recon-server").read_text() == update.wrapper(program)
        assert this_machine_is_not_touched == service.start_commands()
        assert "already on build two" in update.update(url, insecure=True)
    assert not program.with_name("app.old").exists()


def test_a_file_that_does_not_match_the_manifest_is_refused(
    tmp_path, program, this_machine_is_not_touched
):
    fake_build(tmp_path / "dist", "two", SCHEMA_VERSION)
    (tmp_path / "dist" / "wheels-linux-x86_64.tar").write_bytes(b"other")
    with serve_folder(tmp_path / "dist") as url, pytest.raises(service.InstallError, match="match"):
        update.update(url, insecure=True)
    assert update.installed_build(program) == "one" and this_machine_is_not_touched == []


def test_update_does_not_go_back_across_a_schema(tmp_path, program):
    fake_build(tmp_path / "dist", "older", SCHEMA_VERSION - 1)
    old_database(tmp_path / "data", SCHEMA_VERSION)
    with serve_folder(tmp_path / "dist") as url, pytest.raises(SchemaError, match="knows up to"):
        update.update(url, insecure=True)
    assert update.installed_build(program) == "one"


def test_update_is_for_the_installed_program_only(tmp_path):
    with pytest.raises(service.InstallError, match="git"):
        update.update("http://127.0.0.1:1", insecure=True)


@pytest.mark.parametrize("name", ["../x", "a/b", ".hidden", ""])
def test_a_source_cannot_name_a_file_outside_the_download(tmp_path, name):
    with pytest.raises(service.InstallError, match="cannot take"):
        update.Source("http://127.0.0.1:1").get(name, tmp_path)


def test_update_over_plain_http_needs_insecure_and_says_so_first(tmp_path, program, capsys):
    fake_build(tmp_path / "dist", "two", SCHEMA_VERSION)
    with serve_folder(tmp_path / "dist") as url:
        with pytest.raises(service.InstallError, match="--insecure"):
            update.update(url)
        assert server_main.main(["update", "--from", url]) == 1
    assert update.installed_build(program) == "one"
    assert "not protected" in capsys.readouterr().err


def test_update_says_the_download_is_unprotected_before_it_downloads(
    tmp_path, program, capsys, monkeypatch
):
    def stop(*a):
        raise service.InstallError(f"at the manifest, after: {capsys.readouterr().out}")

    monkeypatch.setattr(update, "manifest_of", stop)
    with pytest.raises(service.InstallError, match="not protected"):
        update.update("http://127.0.0.1:1", insecure=True)


def test_update_refuses_a_pin_for_a_plain_source(tmp_path, program):
    with pytest.raises(service.InstallError, match="pin"):
        update.update("http://127.0.0.1:1", PIN, insecure=True)


PLAIN_PIN = "sha256/" + "A" * 43 + "="


def _script(tmp_path, script, *args, filled=None):
    text = script.read_text()
    for name, value in (filled or {}).items():
        text = text.replace(f'{name}="__{name}__"', f'{name}="{value}"')
    path = tmp_path / script.name
    path.write_text(text)
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    (bin_ / "curl").write_text('#!/bin/sh\necho "$*" >> "$HOME/curled"\nexit 22\n')
    (bin_ / "curl").chmod(0o755)
    env = os.environ | {"HOME": str(tmp_path), "PATH": f"{bin_}:{os.environ['PATH']}"}
    return subprocess.run(  # noqa: S603 -- the script under test, a fake curl first on PATH
        ["/bin/sh", str(path), *args], env=env, capture_output=True, text=True
    )


@pytest.mark.parametrize(
    "args",
    [
        ["--pin", PIN, "--from", "http://10.0.0.1:8711"],
        ["--from", "http://10.0.0.1:8711", "--pin", PIN],
    ],
)
def test_the_server_installer_refuses_a_pin_for_a_plain_source(tmp_path, args):
    ran = _script(tmp_path, SCRIPT, *args)
    assert ran.returncode and "pin" in ran.stderr, ran.stderr
    assert not (tmp_path / "curled").exists()


def test_the_server_installer_keeps_a_pin_given_before_the_source(tmp_path):
    _script(tmp_path, SCRIPT, "--pin", PLAIN_PIN, "--from", "https://10.0.0.1:8711")
    curled = (tmp_path / "curled").read_text()
    assert f"--pinnedpubkey sha256//{'A' * 43}=" in curled


def test_the_server_installer_drops_the_baked_pin_with_another_source(tmp_path):
    filled = {"STUDIO": "https://studio:8710", "PIN": CURL_PIN}
    _script(tmp_path, SCRIPT, "--from", "https://10.0.0.1:8711", filled=filled)
    assert "--pinnedpubkey" not in (tmp_path / "curled").read_text()


def test_the_agent_installer_refuses_a_pin_for_a_plain_source(tmp_path):
    filled = {"STUDIO": "http://studio:8710", "PIN": CURL_PIN}
    agent = SCRIPT.with_name("install-agent.sh")
    ran = _script(tmp_path, agent, "http://s:8711", "123456", filled=filled)
    assert ran.returncode and "pin" in ran.stderr, ran.stderr
    assert not (tmp_path / "curled").exists()


# A pin's base64 may begin with a slash or a plus, about one key in 32.
SLASH, PLUS = "/" + "A" * 42 + "=", "+" + "A" * 42 + "="


@pytest.mark.parametrize("digest", [SLASH, PLUS])
@pytest.mark.parametrize("form", ["sha256/", "sha256//"])
def test_the_server_installer_hands_curl_the_whole_pin(tmp_path, form, digest):
    _script(tmp_path, SCRIPT, "--pin", form + digest, "--from", "https://10.0.0.1:8711")
    assert f"--pinnedpubkey sha256//{digest} " in (tmp_path / "curled").read_text()


@pytest.mark.parametrize("digest", [SLASH, PLUS])
def test_the_agent_installer_and_python_keep_the_whole_pin(tmp_path, digest):
    filled = {"STUDIO": "https://studio:8710", "PIN": f"sha256//{digest}"}
    _script(tmp_path, SCRIPT.with_name("install-agent.sh"), "https://s:8711", "1", filled=filled)
    assert f"--pinnedpubkey sha256//{digest} " in (tmp_path / "curled").read_text()
    for text in (f"sha256/{digest}", f"sha256//{digest}"):
        assert tlspin.normal_pin(text) == f"sha256/{digest}"
    assert install.curl_form(f"sha256/{digest}") == f"sha256//{digest}"
