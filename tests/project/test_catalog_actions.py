"""The project catalog: rename, tag, archive, delete to trash, export and import (owner,
2026-12-24)."""

import zipfile

import pytest

from recon.project import ProjectError, ProjectStore


def test_rename_tag_and_archive_are_kept(tmp_path):
    store = ProjectStore(tmp_path)
    p = store.create("Living room")
    p.update_meta(name="Living room, December", tags=["home", " Home ", "lidar"], archived=True)
    again = store.get(p.id)
    assert again.name == "Living room, December" and again.tags == ["home", "lidar"]
    assert again.archived and again.summary()["archived"]
    with pytest.raises(ProjectError):
        p.update_meta(name="  ")


def test_delete_moves_to_trash_and_the_list_skips_it(tmp_path):
    store = ProjectStore(tmp_path)
    p = store.create("Desk")
    moved = store.remove(p.id)
    assert moved.parent.name == ".trash" and (moved / "recce" / "project.json").is_file()
    assert [x.id for x in store.list()] == []


def test_export_then_import_into_another_studio(tmp_path):
    home, other = ProjectStore(tmp_path / "home"), ProjectStore(tmp_path / "other")
    p = home.create("Desk")
    (p.runs_dir / "run-a").mkdir()
    (p.runs_dir / "run-a" / "000001.jpg").write_bytes(b"jpeg")
    (p.recce_dir / "reconstructions" / "rec-1").mkdir(parents=True)
    (p.recce_dir / "reconstructions" / "rec-1" / "mesh.glb").write_bytes(b"glTF")
    archive = home.export(p.id, tmp_path / "desk.zip", results=False)
    names = zipfile.ZipFile(archive).namelist()
    assert any(n.endswith("runs/run-a/000001.jpg") for n in names)
    assert not any("reconstructions" in n for n in names)
    got = other.import_archive(archive)
    assert got.id == p.id and got.name == "Desk"
    assert (got.runs_dir / "run-a" / "000001.jpg").read_bytes() == b"jpeg"
    # The same export again into the same Studio: a new id and folder, both kept.
    twice = other.import_archive(archive)
    assert twice.id != p.id and len(other.list()) == 2


def test_an_archive_that_escapes_its_folder_is_refused(tmp_path):
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("Desk/recce/project.json", '{"id": "prj-x", "name": "x", "created_at": "t"}')
        z.writestr("Desk/../../escape.txt", "no")
    with pytest.raises(ProjectError):
        ProjectStore(tmp_path / "s").import_archive(bad)
    assert not (tmp_path / "escape.txt").exists()


def test_a_typed_name_fits_one_line_and_an_older_long_one_is_kept(tmp_path):
    from recon import limits

    store = ProjectStore(tmp_path)
    most = "x" * limits.PROJECT_NAME_CHARS
    p = store.create(most)
    with pytest.raises(ProjectError, match="30 characters"):
        store.create(most + "x")
    with pytest.raises(ProjectError, match="30 characters"):
        p.update_meta(name=most + "x")
    meta = p.recce_dir / "project.json"
    meta.write_text(meta.read_text().replace(most, "y" * 120))
    old = ProjectStore(tmp_path).get(p.id)
    assert old.name == "y" * 120
    old.update_meta(tags=["kept"])
    assert ProjectStore(tmp_path).get(p.id).name == "y" * 120


def test_an_export_leaves_out_a_write_in_progress(tmp_path):
    """`atomic_write`'s temporary file is renamed away while the archive is made, and the export
    then failed on a file that had gone."""
    store = ProjectStore(tmp_path)
    p = store.create("Desk")
    (p.recce_dir / ".datasheet.json.0a1b2c3d.tmp").write_bytes(b"{")
    (p.runs_dir / "scan.tmp").write_bytes(b"a file of the person's")
    names = zipfile.ZipFile(store.export(p.id, tmp_path / "desk.zip")).namelist()
    assert not any(n.endswith(".datasheet.json.0a1b2c3d.tmp") for n in names)
    assert any(n.endswith("runs/scan.tmp") for n in names)
