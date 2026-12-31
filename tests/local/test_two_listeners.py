"""With phones on the Studio serves two listeners, and each starts and ends the app's lifespan:
the computer still has one server and one node, stopped in order."""

import signal
import ssl
import sys

import httpx
import pytest
import rig

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="not on Windows yet")


class OnTheNetwork(rig.Studio):
    """As the desktop app starts it with phones on; the "network" is loopback in this test."""

    def __init__(self, tmp_path, home):
        super().__init__(tmp_path, home)
        self.network_port = rig.free_port()

    def arguments(self):
        network = ["--host", "0.0.0.0", "--network-port", str(self.network_port)]  # noqa: S104
        return [*super().arguments(), *network]


def roles(root: int) -> list[str]:
    return sorted(
        role
        for command in rig.descendants(root).values()
        for role in ("server", "node")
        if "recon.local.child" in command and f"/local {role}" in command
    )


@pytest.mark.parametrize("how", [signal.SIGTERM, signal.SIGINT], ids=["term", "int"])
def test_two_listeners_have_one_server_and_one_node(
    tmp_path, monkeypatch, studio_home_under_tmp, how
):
    rig.isolate(monkeypatch, tmp_path)
    monkeypatch.delenv("RECCE_TEST_STANDIN")
    monkeypatch.setenv("RECCE_TEST_NETWORK", "127.0.0.1")
    studio = OnTheNetwork(tmp_path, studio_home_under_tmp)
    studio.start()
    try:
        studio.ready()
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        health = f"https://127.0.0.1:{studio.network_port}/api/v1/health"
        assert httpx.get(health, verify=context, timeout=5).json()["ok"]
        assert roles(studio.proc.pid) == ["node", "server"]
        studio.end(how)
    finally:
        studio.close()
    log = (tmp_path / "studio.log").read_text()
    assert "Traceback" not in log, log[-4000:]
    assert log.count("linked to the server of this computer") == 1
    assert "did not stop" not in log
    node = studio_home_under_tmp / "local" / "node.log"
    assert not node.is_file() or "Aborted" not in node.read_text(), node.read_text()[-600:]
