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
