"""The release check of the listed downloads, against the same stand-in."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from test_tools_install import PLATFORM, asset, listed, standin  # noqa: F401

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_downloads.py"


def _script():
    spec = importlib.util.spec_from_file_location("check_downloads", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_list_that_holds_passes_twice(standin, tmp_path, capsys):  # noqa: F811
    programs = listed(standin)
    for _ in range(2):
        standin.seen.clear()
        code = _script().run(tmp_path, programs=programs, transport=standin)
        assert code == 0 and standin.seen
    assert "CHECK DOWNLOADS: PASS" in capsys.readouterr().out


def test_a_file_that_is_gone_fails_it(standin, tmp_path, capsys):  # noqa: F811
    programs = listed(standin)
    asset(standin)["status"] = 404
    assert _script().run(tmp_path, programs=programs, transport=standin) == 1
    out = capsys.readouterr().out
    assert f"FAIL  demo 1.0.0 {PLATFORM}" in out and "CHECK DOWNLOADS: FAIL" in out
