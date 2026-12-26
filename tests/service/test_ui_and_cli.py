import pytest
from fastapi.testclient import TestClient
from svc_helpers import TOKEN

from recon.cli import main
from recon.service.app import create_app

API = "/api/v1"


@pytest.fixture
def ui_app(tmp_path):
    ui = tmp_path / "build"
    (ui / "assets").mkdir(parents=True)
    (ui / "index.html").write_text("<html>studio</html>")
    (ui / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("outside")
    return TestClient(create_app(projects_dir=tmp_path / "projects", launch_token=TOKEN, ui_dir=ui))


def test_ui_serves_files_and_falls_back_to_index(ui_app):
    assert ui_app.get("/assets/app.js").text == "console.log(1)"
    assert ui_app.get("/projects/abc").text == "<html>studio</html>"
    assert ui_app.get(f"{API}/health").json()["ok"] is True


def test_ui_never_serves_outside_its_folder(ui_app):
    assert ui_app.get("/..%2Fsecret.txt").text == "<html>studio</html>"


def test_a_token_in_the_query_string_is_refused(tmp_path):
    client = TestClient(create_app(projects_dir=tmp_path / "p", launch_token=TOKEN))
    assert client.get(f"{API}/projects?token={TOKEN}").status_code == 401
    assert client.get(f"{API}/projects/x/events?token={TOKEN}").status_code == 401


@pytest.mark.parametrize("process", ["studio", "server", "agent", "share"])
def test_cli_dispatches_each_process(process, capsys):
    with pytest.raises(SystemExit) as exc:
        main([process, "--help"])
    assert exc.value.code == 0
    assert "usage:" in capsys.readouterr().out


def test_events_carry_latency_in_milliseconds():
    from types import SimpleNamespace

    from recon.service.runtime import ProjectRuntime

    sent = []
    bus = SimpleNamespace(publish=lambda pid, etype, data: sent.append((etype, data)))
    rt = ProjectRuntime(SimpleNamespace(id="p"), lambda d: None, bus)
    rt._emit([{"type": "photo_registered", "camera": {}, "latency_s": 0.4321}])
    rt._emit(None)
    assert sent == [("photo_registered", {"camera": {}, "latency_s": 0.4321, "latency_ms": 432.1})]


def test_share_viewer_reads_the_studio_about_card():
    from pathlib import Path

    import recon.share

    viewer = Path(recon.share.__file__).parent / "viewer"
    assert 'src="../_viewer/viewer.js"' in (viewer / "index.html").read_text()
    # The Studio's card has scale and limits, not lines; the page must build its lines from them.
    assert "a.lines??[a.scale?.statement,...(a.limits??[])]" in (viewer / "viewer.js").read_text()


def test_thumbnails_come_only_from_the_catalog(client, project, run):
    import io

    from PIL import Image
    from svc_helpers import upload

    assert upload(client, project, run, 1).status_code == 202
    photo = client.app.state.store.get(project).photos(run)[0]["id"]
    base = f"{API}/projects/{project}/thumbs"
    r = client.get(f"{base}/{run}/{photo}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert max(Image.open(io.BytesIO(r.content)).size) <= 192
    assert client.get(f"{base}/{run}/..%2F..%2Fproject.json").status_code == 404
    assert client.get(f"{base}/nope/{photo}").status_code == 404
    assert client.get(f"{base}/{run}/{photo}", headers={"Authorization": ""}).status_code == 401
