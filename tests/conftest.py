import os
from pathlib import Path

import pytest


@pytest.fixture
def data_dir() -> Path:
    """Local cache for datasets and captures; never inside the repository."""
    return Path(os.environ.get("RECCE_DATA_DIR", "~/.cache/recce")).expanduser()


@pytest.fixture(autouse=True)
def studio_home_under_tmp(tmp_path, monkeypatch) -> Path:
    """A test never reads or writes this machine's Studio home or projects folder."""
    home = tmp_path / "home"
    monkeypatch.setenv("RECCE_STUDIO_HOME", str(home))
    # The datasets stay where they are: only HOME and what hangs off it moves.
    data = os.environ.get("RECCE_DATA_DIR", "~/.cache/recce")
    monkeypatch.setenv("RECCE_DATA_DIR", str(Path(data).expanduser()))
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    monkeypatch.setenv("RECCE_PROJECTS_DIR", str(tmp_path / "env-projects"))
    return home
