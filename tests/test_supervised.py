"""The watcher that ends a child with its parent waits for what it is told to wait for."""

import subprocess
import sys

import pytest

CODE = """
import pathlib, signal, sys, time
from recon.supervised import watch_parent
note = pathlib.Path(sys.argv[1])
signal.signal(signal.SIGTERM, lambda *_: sys.exit(7 if note.exists() else 8))
watch_parent(grace_s=5, before=lambda: (time.sleep(0.3), note.touch()))
print("up", flush=True)
time.sleep(60)
"""


@pytest.mark.skipif(sys.platform == "win32", reason="signals to a thread")
def test_the_end_of_the_parent_is_waited_on_before_the_child_is_asked_to_stop(tmp_path):
    with subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", CODE, str(tmp_path / "waited")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:
        assert child.stdout.readline() == b"up\n"
        child.stdin.close()
        assert child.wait(10) == 7
