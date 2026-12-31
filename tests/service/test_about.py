"""What the Studio says of itself and of what it carries: in the packaged app the list its build
wrote, from source what the environment holds; to the Studio's own window only."""

from __future__ import annotations

import json
import socket

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app

from recon import __version__, licences, tools

API = "/api/v1"


@pytest.fixture
def looked(monkeypatch):
    """A stand-in for the environment, counting how often it is read."""
    calls = []

    def components(site, studio, electron):
        calls.append((studio, electron))
        return [
            {"name": "heavy", "family": "program copyleft", "licence": "GPL-2.0"},
            {"name": "light", "family": "permissive", "licence": "MIT"},
            {"name": "other", "family": "permissive", "licence": "BSD-3-Clause"},
        ]

    monkeypatch.setattr(licences, "components", components)
    return calls


def test_a_run_from_source_lists_its_environment_once(tmp_path, monkeypatch, looked):
    monkeypatch.setattr(licences, "shipped", lambda: tmp_path / "none" / "third-party.json")
    with TestClient(make_app(tmp_path), headers=AUTH) as client:
        said = client.get(f"{API}/licences").json()
        assert client.get(f"{API}/licences").json() == said
    assert len(looked) == 1
    assert said["from"] == "environment" and said["package"] is None and said["source"] == "MIT"
    assert [(f["name"], f["parts"]) for f in said["families"]] == [
        ("permissive", 2),
        ("program copyleft", 1),
    ]
    assert all(f["licences"] and f["asks"] for f in said["families"])
    assert len(said["components"]) == 3


def test_a_damaged_list_in_the_packaged_app_is_answered_from_what_runs(
    tmp_path, monkeypatch, looked
):
    built = tmp_path / "resources"
    (built / "engine").mkdir(parents=True)
    (built / "licenses").mkdir()
    (built / "licenses" / "third-party.json").write_text('{"package": "GPL-3.0-or-la')
    monkeypatch.setattr(licences.sys, "prefix", str(built / "engine"))
    with TestClient(make_app(tmp_path), headers=AUTH) as client:
        said = client.get(f"{API}/licences")
        about = client.get(f"{API}/about")
    assert said.status_code == 200 and about.status_code == 200
    assert said.json()["from"] == "environment" and len(said.json()["components"]) == 3


def test_the_packaged_app_serves_the_file_its_build_wrote(tmp_path, monkeypatch, looked):
    built = tmp_path / "resources"
    (built / "engine").mkdir(parents=True)
    part = {"name": "certifi", "family": "file copyleft", "licence": "MPL-2.0"}
    shell = {"name": "Electron", "kind": "shell", "family": "permissive", "licence": "MIT"}
    (built / "licenses").mkdir()
    (built / "licenses" / "third-party.json").write_text(
        json.dumps({"package": "GPL-3.0-or-later", "components": [part, shell]})
    )
    monkeypatch.setattr(licences.sys, "prefix", str(built / "engine"))
    with TestClient(make_app(tmp_path), headers=AUTH) as client:
        said = client.get(f"{API}/licences").json()
        about = client.get(f"{API}/about").json()
    assert not looked
    assert said["from"] == "package" and said["package"] == "GPL-3.0-or-later"
    assert said["components"] == [part, shell]
    assert [(f["name"], f["parts"]) for f in said["families"]] == [
        ("permissive", 1),
        ("file copyleft", 1),
    ]
    assert about["packaged"] is True and about["installed"] is False
    assert about["licence"] == {"package": "GPL-3.0-or-later", "source": "MIT"}


@pytest.mark.parametrize("package", [None, "GPL-3.0-or-later"])
def test_a_nodes_or_servers_installation_is_not_the_packaged_app(
    tmp_path, monkeypatch, looked, package
):
    built = tmp_path / "installed"
    (built / "venv").mkdir(parents=True)
    (built / "licenses").mkdir()
    part = {"name": "light", "kind": "python package", "family": "permissive", "licence": "MIT"}
    (built / "licenses" / "third-party.json").write_text(
        json.dumps({"package": package, "components": [part]})
    )
    monkeypatch.setattr(licences.sys, "prefix", str(built / "venv"))
    with TestClient(make_app(tmp_path), headers=AUTH) as client:
        said = client.get(f"{API}/licences").json()
        about = client.get(f"{API}/about").json()
    assert not looked
    assert said["from"] == "installation" and said["package"] == package
    assert about["packaged"] is False and about["installed"] is True
    assert about["licence"] == {"package": package, "source": "MIT"}


def test_about_says_what_a_bug_report_needs_and_names_no_one(tmp_path, monkeypatch):
    monkeypatch.setattr(licences, "shipped", lambda: tmp_path / "none" / "third-party.json")
    with TestClient(make_app(tmp_path), headers=AUTH) as client:
        answer = client.get(f"{API}/about")
        health = client.get(f"{API}/health").json()
    said = answer.json()
    assert said["version"] == __version__
    assert said["packaged"] is False and said["licence"] == {"package": None, "source": "MIT"}
    assert (said["api"], said["min_app_api"]) == (health["api"], health["min_app_api"])
    assert said["python"] and said["system"] and said["release"] and said["machine"]
    assert said["this_computer"] == {"state": "off", "reason": "not_requested"}
    assert said["programs"] == []
    assert socket.gethostname() not in answer.text and str(tmp_path) not in answer.text


def test_about_names_the_programs_that_are_installed(tmp_path, monkeypatch):
    def state(home, **_):
        return {
            name: tools.ProgramState(
                name=name, title=name.title(), version="1.2", licence="", page="", offered=True,
                note="", size=0, unpacked_size=0, installed=name == "brush", partial=0, others=(),
            )
            for name in ("openmvs", "brush")
        }  # fmt: skip

    monkeypatch.setattr(tools, "state", state)
    with TestClient(make_app(tmp_path), headers=AUTH) as client:
        said = client.get(f"{API}/about").json()
    assert said["programs"] == [{"name": "brush", "title": "Brush", "version": "1.2"}]


@pytest.mark.parametrize("route", ["about", "licences"])
def test_only_the_studio_itself_is_told(tmp_path, route):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get(f"{API}/{route}").status_code == 401
        phone = app.state.auth.pair(app.state.auth.start_pairing(), "a phone", "test")
        headers = {"Authorization": f"Bearer {phone}"}
        assert client.get(f"{API}/{route}", headers=headers).status_code == 403
