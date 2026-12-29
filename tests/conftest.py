import os
import tempfile
import zlib
from pathlib import Path

import pytest

from recon import decode

# macOS sets TMPDIR and CI's Linux does not, so code that reached the system's temporary folder
# took another path on a developer's machine than in CI. No test has these, here or there.
_TEMP_VARIABLES = ("TMPDIR", "TEMP", "TMP")
for _name in _TEMP_VARIABLES:
    os.environ.pop(_name, None)
tempfile.tempdir = None  # pytest has asked already, and Python keeps the answer

# Read once, before any test moves the variable: the datasets are read from here, never written.
_DATASETS = Path(os.environ.get("RECCE_DATA_DIR", "~/.cache/recce")).expanduser()


@pytest.fixture
def data_dir() -> Path:
    """Local cache for datasets and captures; never inside the repository. Read only."""
    return _DATASETS


@pytest.fixture(autouse=True)
def studio_home_under_tmp(tmp_path, monkeypatch) -> Path:
    """A test never reads or writes this machine's Studio home or projects folder."""
    # A Studio made by a test turns the decode worker on for the process: off again after it.
    monkeypatch.setattr(decode, "_isolated", False)
    monkeypatch.setattr(decode, "_scratch", None)
    for name in _TEMP_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    # A Studio a test leaves frozen never restores Python's temporary folder.
    monkeypatch.setattr(tempfile, "tempdir", tempfile.tempdir)
    home = tmp_path / "home"
    monkeypatch.setenv("RECCE_STUDIO_HOME", str(home))
    # Everything the code writes by default (an agent's cache and task folders, a server's
    # database and blobs, downloaded tools) hangs off this variable. A test run once removed a
    # running pass's working folder through it (2026-12-24); datasets come from `data_dir`.
    monkeypatch.setenv("RECCE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    monkeypatch.setenv("RECCE_PROJECTS_DIR", str(tmp_path / "env-projects"))
    return home


def _share(nodeid: str, count: int) -> int:
    """Which of `count` shares a test is in: by its own name, whatever the order of collection."""
    return zlib.crc32(nodeid.encode()) % count


def _keep_part(root, items):
    """Of a file named in RECCE_TEST_PART (`file@2/3`), the tests of its second share of three; of
    one named twice, both shares."""
    kept: dict[str, tuple[int, set[int]]] = {}
    for part in os.environ.get("RECCE_TEST_PART", "").split():
        name, _, which = part.partition("@")
        k, count = (int(n) for n in which.split("/"))
        kept.setdefault(name, (count, set()))[1].add(k - 1)
    for name, (count, parts) in kept.items():
        items[:] = [
            i
            for i in items
            if Path(str(i.path)).relative_to(root).as_posix() != name
            or _share(i.nodeid, count) in parts
        ]


# The long sweeps (every step of a move, seeded sequences): `make test` runs them with the rest;
# CI runs `-m "not deep"` and `-m deep` side by side, so each test is in exactly one job.
DEEP = frozenset(
    {
        "tests/project/test_moves.py",
        "tests/project/test_moves_away.py",
        "tests/service/test_intake_model.py",
        "tests/service/test_storage.py",
        "tests/service/test_storage_away.py",
        "tests/service/test_storage_model.py",
        "tests/service/test_storage_recovery.py",
        "tests/service/test_storage_stuck.py",
    }
)


def pytest_collection_modifyitems(config, items):
    root = Path(str(config.rootpath))
    _keep_part(root, items)
    for item in items:
        if Path(str(item.path)).relative_to(root).as_posix() in DEEP:
            item.add_marker(pytest.mark.deep)
