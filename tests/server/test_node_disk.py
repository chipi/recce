"""What a node may hold, and leave free, on its disk is its own setting (ADR-0045)."""

import pytest

from recon.agent import Agent, housekeeping, runner
from recon.agent import settings as settings_mod

SHA = "a" * 64


def _agent(tmp_path, **kw):
    return Agent(None, cache_dir=tmp_path / "node", **kw)


def test_the_defaults_are_the_figures_the_node_had():
    s = settings_mod.Settings()
    assert s.resume_max_gb * 1e9 == housekeeping.RESUME_MAX_BYTES
    assert s.matching_max_gb * 1e9 == housekeeping.MATCHING_MAX_BYTES
    assert s.keep_free_gb * 1e9 == runner.ROOM_MARGIN


def test_the_settings_are_stored_and_read_back(tmp_path):
    s = settings_mod.Settings(resume_max_gb=3, matching_max_gb=2.5, keep_free_gb=5)
    found = settings_mod.load(settings_mod.save(s, tmp_path / "agent.toml"))
    assert (found.resume_max_gb, found.matching_max_gb, found.keep_free_gb) == (3, 2.5, 5)


def _kept(data, name, size, database=False):
    folder = data / housekeeping.RESUME_DIR / name
    folder.mkdir(parents=True)
    (folder / ("database.db" if database else "steps.bin")).write_bytes(b"x" * size)
    return folder


def test_a_node_keeps_no_more_than_its_own_caps(tmp_path):
    agent = _agent(tmp_path, resume_max_gb=1e-6, matching_max_gb=2e-6)  # 1000 and 2000 bytes
    data = agent.cache.parent
    steps = _kept(data, "steps", 1500)
    matching = _kept(data, "matching", 1500, database=True)
    agent._prune_work()
    assert not steps.exists() and matching.exists()


def test_the_free_space_it_leaves_is_part_of_what_a_task_needs(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "free_bytes", lambda path: 6 * 10**9)
    wanted, sizes = {"one": SHA}, {"one": 10**9}
    _agent(tmp_path)._make_room(wanted, sizes)  # 3 GB with the 1 GB it always left
    with pytest.raises(runner.NotThisNodeError, match=r"^no room on its disk: 6\.0 GB free"):
        _agent(tmp_path, keep_free_gb=5)._make_room(wanted, sizes)


def test_making_room_leaves_what_the_task_and_an_unsent_result_need(tmp_path, monkeypatch):
    agent = _agent(tmp_path, keep_free_gb=5)
    data = agent.cache.parent
    mine = _kept(data, "b" * 64, 10)
    other = _kept(data, "c" * 64, 10)
    result = agent.results / "t1"
    result.mkdir(parents=True)
    (result / "result.json").write_text("{}")
    (agent.cache / SHA).write_bytes(b"x")
    monkeypatch.setattr(runner, "free_bytes", lambda path: 10**9)
    with pytest.raises(runner.NotThisNodeError):
        agent._make_room({"one": SHA}, {"one": 1}, resumes="b" * 64)
    assert mine.exists() and (agent.cache / SHA).exists() and result.exists()
    assert not other.exists()
