"""The local server and node: started, linked, started again, given up, and left alone where the
computer has its own already. Real processes."""

import os
import signal
import stat
import sys
from types import SimpleNamespace

import pytest
import rig
from fastapi.testclient import TestClient

from recon import local
from recon.agent import settings as agent_settings
from recon.local import link, supervisor
from recon.local.supervisor import LocalCompute
from recon.service import servers
from recon.service.app import create_app

API = "/api/v1"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="not on Windows yet")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    rig.isolate(monkeypatch, tmp_path)
    monkeypatch.delenv("RECCE_TEST_STANDIN")


@pytest.fixture
def home(studio_home_under_tmp):
    studio_home_under_tmp.mkdir(parents=True, exist_ok=True)
    return studio_home_under_tmp


@pytest.fixture
def compute(home):
    made = []

    def make() -> LocalCompute:
        made.append(LocalCompute(home, "Test Studio"))
        made[-1].start()
        return made[-1]

    yield make
    for one in made:
        one.stop()


def reached(one: LocalCompute, state: str) -> dict:
    try:
        rig.until(lambda: one.status()["state"] == state)
    except AssertionError as exc:
        raise AssertionError(f"not {state}: {one.status()}") from exc
    return one.status()


def token_of(home) -> str:
    return servers.get(home, link.read(home)["server_id"])["token"]


def mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_first_start_makes_and_links_the_pair(home, compute):
    one = compute()
    reached(one, "ready")

    entry = servers.default(home)
    assert entry["label"] == "This computer"
    assert entry["id"] == one.status()["server_id"]
    assert entry["server"].startswith("https://127.0.0.1:")
    assert entry["pin"].startswith("sha256/")
    settings = agent_settings.load(link.agent_config(home))
    assert (settings.server, settings.pin) == (entry["server"], entry["pin"])
    assert settings.token != entry["token"]
    assert (settings.cache_max_gb, settings.cache_max_days) == (5, 7)
    assert settings.cache == str(link.node_dir(home))
    for private in (link.agent_config(home), link.folder(home) / "link.json", servers.path(home)):
        assert mode(private) == 0o600
    assert mode(link.folder(home)) == mode(link.server_dir(home)) == 0o700

    def node_listed():
        with rig.client(home) as http:
            nodes = http.get("/server/v1/nodes").json()["nodes"]
        return [n for n in nodes if n["state"] == "idle"]

    rig.until(node_listed, message="the node did not register")
    pids = one.pids()
    assert set(pids) == {"server", "node"}
    commands = [rig.processes()[pid][1] for pid in pids.values()]
    secrets = [entry["token"], settings.token, (link.server_dir(home) / "owner.key").read_text()]
    logs = (link.server_dir(home) / "server.log").read_text()
    logs += (link.folder(home) / "node.log").read_text()
    for secret in secrets:
        assert secret not in " ".join(commands) and secret not in logs

    one.stop()
    assert not rig.alive(pids.values())


def test_the_children_are_given_no_token_of_the_studio(monkeypatch):
    monkeypatch.setenv("RECCE_STUDIO_TOKEN", "secret")
    monkeypatch.setenv("RECCE_SERVER_DIR", "/elsewhere")
    env = supervisor._environment({"RECCE_TOOLS_DIR": "/tools"})
    assert "RECCE_STUDIO_TOKEN" not in env and "RECCE_SERVER_DIR" not in env
    assert env["RECCE_TOOLS_DIR"] == "/tools"


def test_a_later_start_uses_what_is_there(home, compute):
    first = compute()
    reached(first, "ready")
    before = (token_of(home), link.agent_config(home).read_text(), link.read(home))
    first.stop()
    second = compute()
    reached(second, "ready")
    assert (token_of(home), link.agent_config(home).read_text(), link.read(home)) == before


def test_a_refused_token_is_paired_again(home, compute):
    first = compute()
    reached(first, "ready")
    first.stop()
    entry = servers.default(home)
    servers.update(home, entry["id"], token="not-a-token")  # noqa: S106
    stored = agent_settings.load(link.agent_config(home))
    old_node, stored.token = stored.token, "nor-this"
    agent_settings.save(stored, link.agent_config(home))

    second = compute()
    reached(second, "ready")
    assert token_of(home) not in ("not-a-token", entry["token"])
    assert agent_settings.load(link.agent_config(home)).token not in ("nor-this", old_node)
    assert [s["id"] for s in servers.entries(home)] == [entry["id"]]


@pytest.mark.parametrize(
    "role,who", [("node", "The render node"), ("server", "The server")], ids=["node", "server"]
)
def test_a_child_that_ends_is_started_again_three_times(home, compute, role, who):
    one = compute()
    reached(one, "ready")
    seen = []
    for _ in range(supervisor.RESTARTS):
        pid = one.pids()[role]
        seen.append(pid)
        os.kill(pid, signal.SIGKILL)
        rig.until(lambda: one.pids().get(role) not in (None, *seen), message="not started again")
        reached(one, "ready")
    os.kill(one.pids()[role], signal.SIGKILL)

    said = reached(one, "failed")["detail"]
    assert said.startswith(f"{who} of this computer stopped 4 times in 5 minutes")
    assert local.why_not(home, servers.default(home)) == said
    # Without the node the server stays; without the server both are gone.
    assert set(one.pids()) == ({"server"} if role == "node" else set())

    one.retry()
    reached(one, "ready")
    assert set(one.pids()) == {"server", "node"}


def test_a_linked_server_stays_and_nothing_is_added(home, compute):
    other = servers.add(home, "https://10.0.0.9:8711", "t", "")
    one = compute()
    assert reached(one, "off")["reason"] == "other_server"
    assert one.pids() == {}
    assert [s["id"] for s in servers.entries(home)] == [other["id"]]

    one.enable()
    reached(one, "ready")
    assert servers.default(home)["id"] == other["id"]
    assert len(servers.entries(home)) == 2
    one.stop()
    again = compute()
    reached(again, "ready")  # asked for once, it stays asked for
    assert servers.default(home)["id"] == other["id"]


def test_a_removed_link_is_not_made_again(home, compute):
    first = compute()
    reached(first, "ready")
    first.stop()
    servers.remove(home, servers.default(home)["id"])
    second = compute()
    assert reached(second, "off")["reason"] == "removed"
    assert second.pids() == {} and servers.entries(home) == []
    second.enable()
    reached(second, "ready")


def test_an_installed_node_means_none_is_started(home, compute):
    installed = agent_settings.save(agent_settings.Settings(server="https://x:1", token="t"))  # noqa: S106
    before = installed.read_text()
    one = compute()
    said = reached(one, "other_node")
    assert "installed on this computer" in said["detail"]
    assert "~/.config/recce/agent.toml" in said["detail"]
    assert one.pids() == {} and servers.entries(home) == []
    assert installed.read_text() == before


def test_a_port_that_was_taken_moves_the_link(home, compute):
    first = compute()
    reached(first, "ready")
    first.stop()
    old = servers.default(home)
    port = link.read(home)["port"]
    with rig.socket.socket() as holder:
        holder.setsockopt(rig.socket.SOL_SOCKET, rig.socket.SO_REUSEADDR, 1)
        holder.bind(("127.0.0.1", port))
        holder.listen()
        second = compute()
        reached(second, "ready")
    entry = servers.default(home)
    assert entry["id"] == old["id"] and entry["server"] != old["server"]
    # What a job or a share recorded still finds its server.
    assert servers.find(home, old["server"])["id"] == old["id"]


def test_new_programs_restart_the_node_only_when_it_is_idle(home, compute, monkeypatch):
    one = compute()
    reached(one, "ready")
    busy = ["running task x"]
    monkeypatch.setattr(supervisor, "busy_with", lambda *a: busy[0] if busy else None)
    node = one.pids()["node"]
    local.programs_changed()
    drain = link.agent_config(home).with_name("agent.drain")
    rig.until(drain.exists, message="not drained")
    assert one.pids()["node"] == node
    busy.clear()
    rig.until(lambda: one.pids().get("node") not in (None, node), message="not restarted")
    assert not drain.exists()


def _app(home, tmp_path, **kwargs):
    return create_app(home=home, projects_dir=tmp_path / "projects", launch_token="t", **kwargs)  # noqa: S106


def _client(app) -> TestClient:
    client = TestClient(app, base_url="http://127.0.0.1")
    client.headers["Authorization"] = "Bearer t"
    return client


def test_without_the_app_the_local_link_is_shown_and_not_reachable(home, tmp_path, compute):
    one = compute()
    reached(one, "ready")
    one.stop()
    plain = _client(_app(home, tmp_path))
    said = plain.get(f"{API}/nodes").json()
    assert said["this_computer"] == {
        "state": "off",
        "reason": "not_requested",
        "detail": local.AWAY,
        "server_id": link.read(home)["server_id"],
    }
    (row,) = said["servers"]
    assert (row["label"], row["reachable"], row["error"]) == (local.AWAY_LABEL, False, local.AWAY)
    (listed,) = plain.get(f"{API}/servers").json()["servers"]
    assert (listed["label"], listed["reachable"]) == (local.AWAY_LABEL, False)
    assert local.why_not(home, servers.default(home)) == local.AWAY
    assert plain.post(f"{API}/this-computer/retry").status_code == 409


def test_the_studios_own_start_and_end_start_and_end_the_pair(home, tmp_path):
    with _client(_app(home, tmp_path, local_compute=True)) as client:
        one = local.active(home)
        reached(one, "ready")
        pids = one.pids()
        said = client.get(f"{API}/nodes").json()["this_computer"]
        assert said["state"] == "ready"
        # What the app linked by itself does not make this a Studio that was used before.
        assert client.get(f"{API}/setup").json()["needed"] is True
        pair = client.post(f"{API}/nodes/pair-code")
        assert pair.status_code == 409 and "no other computers" in pair.json()["detail"]
        assert (
            client.post(f"{API}/this-computer/retry", headers={"Authorization": ""}).status_code
            == 401
        )
        assert client.post(f"{API}/this-computer/retry").status_code == 200
    assert local.active(home) is None and not rig.alive(pids.values())


def test_nothing_is_started_unless_it_is_asked_for(home, tmp_path):
    with _client(_app(home, tmp_path)) as client:
        said = client.get(f"{API}/nodes").json()
    assert said["this_computer"]["state"] == "off" and said["servers"] == []
    assert not link.folder(home).exists() and servers.entries(home) == []


def test_a_link_asked_for_and_then_removed_stays_removed(home, compute):
    servers.add(home, "https://10.0.0.9:8711", "t", "")
    first = compute()
    reached(first, "off")
    first.enable()
    reached(first, "ready")
    first.stop()
    servers.remove(home, link.read(home)["server_id"])
    second = compute()
    assert reached(second, "off")["reason"] == "removed"


@pytest.mark.parametrize(("free_gb", "kept"), [(500, 5.0), (30, 3.0), (4, 0.4), (0, 0.0)])
def test_what_the_apps_node_keeps_fits_the_free_disk(free_gb, kept):
    assert supervisor.node_kept_gb(free_gb * 10**9) == kept


def test_the_apps_node_is_given_limits_for_a_persons_disk(home, compute, monkeypatch):
    disk = SimpleNamespace(disk_usage=lambda path: SimpleNamespace(free=30 * 10**9))
    monkeypatch.setattr(supervisor, "shutil", disk)
    reached(compute(), "ready")
    s = agent_settings.load(link.agent_config(home))
    assert (s.resume_max_gb, s.matching_max_gb, s.keep_free_gb) == (3.0, 3.0, 5)
    assert s.battery_when_alone and not s.on_battery


_SILENT = (
    "import socket, sys, time\n"
    "s = socket.socket()\n"
    "s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
    "s.bind(('127.0.0.1', int(sys.argv[1])))\n"
    "s.listen()\n"
    "print('still making its database')\n"
    "time.sleep(600)\n"
)


def test_a_server_that_never_answers_is_given_up_and_said(home, monkeypatch):
    real, started = supervisor._command, []

    def silent(home, role, *args):
        if role != "server":
            return real(home, role, *args)
        started.append(role)
        return [sys.executable, "-u", "-c", _SILENT, args[args.index("--port") + 1]]

    monkeypatch.setattr(supervisor, "_command", silent)
    one = LocalCompute(home, "Test Studio", start_s=1.0)
    one.start()
    try:
        said = reached(one, "failed")["detail"]
        assert said.startswith("The server of this computer did not answer within 1 s")
        assert "4 times" in said and "still making its database" in said
        assert len(started) == supervisor.RESTARTS + 1 and one.pids() == {}

        monkeypatch.setattr(supervisor, "_command", real)
        one.start_s = supervisor.START_S
        one.retry()
        reached(one, "ready")
        assert set(one.pids()) == {"server", "node"}
    finally:
        one.stop()


def test_passes_that_cannot_be_asked_are_unknown_and_not_none(home):
    entry = servers.add(home, "https://127.0.0.1:9", "t", "sha256/" + "A" * 43 + "=")
    link.folder(home).mkdir(parents=True, exist_ok=True)
    link.write(home, {"server_id": entry["id"]})
    one = LocalCompute(home, "Test Studio")
    assert one.passes() == []  # no node runs: nothing is being made here
    one._procs["node"] = SimpleNamespace(poll=lambda: None)
    assert one.passes() is None
