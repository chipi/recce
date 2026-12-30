"""What is set for the Studio as a whole: off until asked for, kept in its home."""

from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app

from recon.service import studio_settings

API = "/api/v1/studio-settings"


def test_rented_nodes_are_off_until_switched_on_and_stay_so(tmp_path):
    with TestClient(make_app(tmp_path), headers=AUTH) as c:
        assert c.get(API).json() == {"rented_nodes": False, "phones_run_passes": False}
        assert c.put(API, json={"rented_nodes": True}).json() == {
            "rented_nodes": True,
            "phones_run_passes": False,
        }
    with TestClient(make_app(tmp_path), headers=AUTH) as c:
        assert c.get(API).json() == {"rented_nodes": True, "phones_run_passes": False}


def test_only_a_boolean_is_taken(tmp_path):
    with TestClient(make_app(tmp_path), headers=AUTH) as c:
        for body in ({"rented_nodes": "yes"}, {"rented_nodes": True, "other": 1}, {}):
            assert c.put(API, json=body).status_code == 422
        assert c.get(API).json() == {"rented_nodes": False, "phones_run_passes": False}


def test_a_file_that_cannot_be_read_leaves_it_off(tmp_path):
    for text in ("{", "[]", '{"rented_nodes": "true"}'):
        (tmp_path / studio_settings.FILE).write_text(text)
        assert studio_settings.read(tmp_path) == {"rented_nodes": False, "phones_run_passes": False}
