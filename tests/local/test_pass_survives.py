"""Quit, crash and restart of the Studio during a pass: nothing is left running, the pass goes on
from its finished steps and spends no attempt. Real processes; the stages are stand-ins."""

import signal

import pytest
import rig


@pytest.fixture
def studio(tmp_path, monkeypatch, studio_home_under_tmp):
    rig.isolate(monkeypatch, tmp_path)
    studio = rig.Studio(tmp_path, studio_home_under_tmp)
    studio.start()
    yield studio
    (tmp_path / "release").touch()
    studio.close()


def _dense(home, job_id):
    return next(s for s in rig.job(home, job_id)["stages"] if s["stage"] == "mesh/tsdf")


@pytest.mark.parametrize("how", [signal.SIGTERM, signal.SIGKILL], ids=["quit", "sigkill"])
def test_a_pass_goes_on_after_the_studio_ended_in_it(studio, tmp_path, how):
    studio.ready()
    job_id = rig.send_pass(studio.home)
    rig.until(lambda: len(rig.runs(tmp_path)) >= 2, message="the stage did not start")
    work = [i for i in studio.get("/activity")["items"] if i["kind"] == "local_pass"]
    assert [i["label"] for i in work] == ["A full pass of a project is running on this computer"]
    assert 0 <= work[0]["progress"] < 1
    stage_pid = int(rig.runs(tmp_path)[-1].split()[1])
    assert stage_pid in rig.descendants(studio.proc.pid)

    took = studio.end(how)  # server, node and stage are gone with it
    print(f"all processes gone {took:.1f} s after {how.name}")
    assert not rig.alive([stage_pid])

    studio.start()
    studio.ready()
    rig.until(lambda: rig.runs(tmp_path).count("step one was there"), message="not taken up")
    assert _dense(studio.home, job_id)["attempts"] == 1  # the one that runs now
    (tmp_path / "release").touch()
    rig.until(lambda: rig.job(studio.home, job_id)["state"] == "done", message="not done")
    assert _dense(studio.home, job_id)["attempts"] == 1
    assert rig.runs(tmp_path).count("step one made") == 1
