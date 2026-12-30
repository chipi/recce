"""Every Python that Recce starts is started as this one was: the desktop app's is isolated from
the person's own packages and writes nothing into its bundle."""

import subprocess
import sys
from types import SimpleNamespace

import pytest

from recon import rough, supervised
from recon.stages import child


class _SeenError(Exception):
    pass


def _started(monkeypatch, isolated: int, module: str, start) -> list[str]:
    flags = SimpleNamespace(isolated=isolated, dont_write_bytecode=isolated)
    monkeypatch.setattr(supervised, "sys", SimpleNamespace(executable="py", flags=flags))
    seen: list[list[str]] = []

    def note(command, **_):
        seen.append(command)
        raise _SeenError

    monkeypatch.setattr(subprocess, "Popen", note)
    monkeypatch.setattr(subprocess, "run", note)
    with pytest.raises(_SeenError):
        start()
    command = seen[0]
    return command[: command.index("-m") + 2] if module in command else command


@pytest.mark.parametrize(
    "isolated,flags", [(1, ["-I", "-B"]), (0, ["-P"])], ids=["app", "checkout"]
)
def test_a_stage_and_the_rough_surface_are_started_as_their_parent(
    tmp_path, monkeypatch, isolated, flags
):
    for module, start in (
        ("recon.stages.child", lambda: child.run("x", {}, {}, tmp_path, memory_gb=None, time_s=1)),
        ("recon.rough", lambda: rough.make(tmp_path, tmp_path / "out")),
    ):
        command = _started(monkeypatch, isolated, module, start)
        assert command == ["py", *flags, "-m", module], module


def test_this_interpreter_is_the_one_named():
    assert supervised.interpreter()[0] == sys.executable
