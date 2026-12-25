"""What a machine can run (recon.agent.capabilities, RFC-0020 step 1)."""

from recon.agent import capabilities


def test_a_cap_below_the_machine_is_what_the_agent_offers(monkeypatch):
    monkeypatch.setattr(capabilities, "total_memory_gb", lambda: 64.0)
    assert capabilities.probe(memory_cap_gb=6).memory_gb == 6
    assert capabilities.probe(memory_cap_gb=500).memory_gb == 64.0
    assert capabilities.probe().memory_gb == 64.0


def test_architecture_names_fold_to_two(monkeypatch):
    monkeypatch.setattr(capabilities.platform, "machine", lambda: "AMD64")
    assert capabilities.probe().arch == "x86_64"
    monkeypatch.setattr(capabilities.platform, "machine", lambda: "aarch64")
    assert capabilities.probe().arch == "arm64"


def test_cuda_only_when_a_device_answers(monkeypatch):
    monkeypatch.setattr(capabilities, "_has_cuda", lambda: True)
    assert capabilities.backends("linux", "arm64") == ("cpu", "cuda")
    monkeypatch.setattr(capabilities, "_has_cuda", lambda: False)
    assert capabilities.backends("linux", "x86_64") == ("cpu",)
    assert capabilities.backends("darwin", "arm64") == ("cpu", "mps")


def test_tools_are_found_in_the_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(capabilities.shutil, "which", lambda exe: None)
    monkeypatch.setattr(capabilities, "_has_pycolmap", lambda: False)
    monkeypatch.setattr(capabilities, "_has_open3d", lambda: False)
    monkeypatch.setattr(capabilities, "_has_image", lambda image: False)
    assert capabilities.find_tools(tmp_path) == ()
    brush = tmp_path / "brush/brush-app-aarch64-apple-darwin/brush_app"
    brush.parent.mkdir(parents=True)
    brush.write_text("")
    assert capabilities.find_tools(tmp_path) == ("brush",)


def test_an_agent_offers_what_its_machine_runs_and_its_owner_allows():
    from recon.agent.runner import Agent

    m = capabilities.Machine("linux", "arm64", 20, 6.0, ("cpu", "cuda"), ("open3d",))
    agent = Agent(client=None, cache_dir=None, machine=m)  # type: ignore[arg-type]
    assert agent.offered() == ["datasheet/full", "mesh/textured", "mesh/tsdf"]
    owner = Agent(client=None, machine=m, allowed=["datasheet/full"])  # type: ignore[arg-type]
    assert owner.offered() == ["datasheet/full"]
    nothing = capabilities.Machine("linux", "riscv", 4, 2.0, ("quantum",), ())
    assert Agent(client=None, machine=nothing).offered() == []  # type: ignore[arg-type]


def test_a_stage_needs_more_memory_with_more_photographs():
    from recon.stages import STAGES

    textured = STAGES["mesh/textured"]
    assert textured.memory_gb(529) > 6 > textured.memory_gb(89)
    assert textured.runs_on(("cpu",), "x86_64", ("open3d",))
    assert not textured.runs_on(("quantum",), "x86_64", ("open3d",))


def test_settings_are_written_private_and_read_back(tmp_path, monkeypatch):
    import os
    import platform

    from recon.agent import settings

    path = tmp_path / "agent.toml"
    fake = "not-a-real-token"
    s = settings.Settings(server="http://x:8711", token=fake, max_memory_gb=6.0, stages=["a", "b"])
    settings.save(s, path)
    if platform.system() != "Windows":
        assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    back = settings.load(path)
    assert back.token == fake and back.max_memory_gb == 6.0 and back.stages == ["a", "b"]


def test_the_systemd_unit_holds_the_agent_to_its_cap(tmp_path):
    from recon.agent import settings

    unit = settings.systemd_unit(
        settings.Settings(max_memory_gb=6, threads=4), tmp_path / "agent.toml"
    )
    for line in ("MemoryMax=6000000000", "MemorySwapMax=0", "CPUQuota=400%", "OOMPolicy=continue",
                 "Restart=on-failure", "Environment=OMP_NUM_THREADS=4", "Nice=15"):  # fmt: skip
        assert line in unit
    assert "MemoryMax" not in settings.systemd_unit(settings.Settings(), tmp_path / "a.toml")


def test_the_launchd_plist_keeps_the_agent_alive(tmp_path):
    from recon.agent import settings

    s = settings.Settings(threads=2)
    plist = settings.launchd_plist(s, tmp_path / "a.toml", tmp_path / "l")
    assert "<key>KeepAlive</key><true/>" in plist and "RECCE_THREADS" in plist


def test_pairing_stores_the_token_and_the_owners_limits(tmp_path, monkeypatch, clock):
    from fastapi.testclient import TestClient

    from recon.agent import __main__ as cli
    from recon.agent import settings
    from recon.server.app import create_app
    from recon.server.config import ServerConfig

    server = TestClient(create_app(ServerConfig(root=tmp_path / "s"), clock))
    code = server.post("/server/v1/pairing/start").json()["code"]

    def post(url, timeout=None, **kw):  # the test client takes no timeout
        return server.post(url, **kw)

    monkeypatch.setattr(cli.httpx, "post", post)
    monkeypatch.setattr(cli.httpx, "get", lambda url, **kw: server.get(url))
    monkeypatch.setenv("RECCE_AGENT_CONFIG", str(tmp_path / "agent.toml"))
    stored = settings.Settings(max_memory_gb=6, stages=["datasheet/full"], name="dgx")
    path = cli.pair("http://testserver", code, stored)
    back = settings.load(path)
    assert back.token and back.server == "http://testserver" and back.max_memory_gb == 6
    server.headers["Authorization"] = f"Bearer {back.token}"
    assert server.get("/server/v1/health").status_code == 200


def test_an_unreachable_server_is_retried_with_backoff(monkeypatch):
    import httpx

    from recon.agent import runner

    waits = []
    agent = runner.Agent(client=None, poll_s=2.0)  # type: ignore[arg-type]
    calls = iter([httpx.ConnectError("down")] * 4 + [False] * 3)

    def run_once():
        result = next(calls)
        if isinstance(result, Exception):
            raise result
        return result

    agent.run_once = run_once  # type: ignore[method-assign]
    monkeypatch.setattr(runner.time, "sleep", waits.append)
    clock = iter(range(0, 1000, 1))
    monkeypatch.setattr(runner.time, "monotonic", lambda: next(clock))
    agent.loop(max_idle_s=6)
    assert waits[:4] == [4.0, 8.0, 16.0, 32.0] and waits[4] == 2.0


def test_openmvs_in_a_container_gets_the_agents_caps(tmp_path, monkeypatch):
    from recon.stages import mesh_openmvs

    monkeypatch.setattr(mesh_openmvs.shutil, "which", lambda exe: None)
    monkeypatch.setattr(mesh_openmvs, "tool_path", lambda name: "recce/openmvs:develop")
    monkeypatch.setenv("RECCE_MAX_MEMORY_GB", "3")
    monkeypatch.setenv("RECCE_THREADS", "2")
    prefix, _ = mesh_openmvs._runner(tmp_path)
    assert prefix[:2] == ["docker", "run"]
    monkeypatch.setattr(mesh_openmvs, "_own_peak_bytes", lambda: 0.5e9)
    prefix, _ = mesh_openmvs._runner(tmp_path)
    # The agent's own half gigabyte comes off the owner's 3 GB.
    assert "--memory" in prefix and prefix[prefix.index("--memory") + 1] == "2500000000b"
    assert prefix[prefix.index("--memory-swap") + 1] == "2500000000b"
    assert prefix[prefix.index("--cpus") + 1] == "2"


def test_the_docker_context_is_stored_and_read_back(tmp_path):
    from recon.agent import settings

    path = tmp_path / "agent.toml"
    settings.save(settings.Settings(server="http://x", docker_context="dev"), path)
    assert settings.load(path).docker_context == "dev"


def test_the_open3d_stages_need_open3d_to_import(monkeypatch):
    """A node whose Open3D does not import (a missing dependency, 2026-12-24 on the X3) must not
    offer the stages that use it."""
    from recon.stages import STAGES

    tsdf, textured = STAGES["mesh/tsdf"], STAGES["mesh/textured"]
    assert tsdf.tools == ("open3d",) and textured.tools == ("open3d",)
    assert not tsdf.runs_on(("cpu",), "x86_64", ())
    assert tsdf.runs_on(("cpu",), "x86_64", ("open3d",))
    monkeypatch.setattr(capabilities.shutil, "which", lambda exe: None)
    monkeypatch.setattr(capabilities, "_has_image", lambda image: False)
    monkeypatch.setattr(capabilities, "_has_pycolmap", lambda: False)
    monkeypatch.setattr(capabilities, "_has_open3d", lambda: True)
    assert "open3d" in capabilities.find_tools(capabilities.Path("/nonexistent"))
