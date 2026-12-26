"""A project's protection switch in its own record (owner, 2026-12-26)."""

import json

import pytest

from recon.project import ProjectStore
from recon.project.store import ProtectedError


def test_the_switch_is_kept_in_the_record_and_survives_other_writes(tmp_path):
    store = ProjectStore(tmp_path / "projects")
    made = store.create("Church")
    assert made.protected is False and made.summary()["protected"] is False
    made.update_meta(protected=True)
    made.set_thumbnail(b"\xff\xd8 picture", pinned=True)
    store.get(made.id).update_meta(name="Chapel", archived=True)
    found = store.get(made.id)
    assert found.protected and found.name == "Chapel"
    assert json.loads((found.recce_dir / "project.json").read_text())["protected"] is True


def test_the_store_does_not_remove_a_protected_project(tmp_path):
    store = ProjectStore(tmp_path / "projects")
    made = store.create("Church")
    made.update_meta(protected=True)
    with pytest.raises(ProtectedError, match="switch protection off first"):
        store.remove(made.id)
    assert made.path.is_dir()
    made.update_meta(protected=False)
    assert store.remove(made.id).is_dir() and not made.path.exists()


def test_an_export_carries_the_protection_into_the_import(tmp_path):
    there = ProjectStore(tmp_path / "there")
    made = there.create("Church")
    made.update_meta(protected=True)
    archive = there.export(made.id, tmp_path / "church.zip")
    assert ProjectStore(tmp_path / "here").import_archive(archive).protected
