import os
from pathlib import Path

import pytest

from recon import decode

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
    home = tmp_path / "home"
    monkeypatch.setenv("RECCE_STUDIO_HOME", str(home))
    # Everything the code writes by default (an agent's cache and task folders, a server's
    # database and blobs, downloaded tools) hangs off this variable. A test run once removed a
    # running pass's working folder through it (2026-12-24); datasets come from `data_dir`.
    monkeypatch.setenv("RECCE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    monkeypatch.setenv("RECCE_PROJECTS_DIR", str(tmp_path / "env-projects"))
    return home
