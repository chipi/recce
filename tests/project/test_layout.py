"""Where the files of each kind are, with every location at its default, one elsewhere, or all."""

import json
import shutil

import pytest

from recon import capture_set
from recon.project import ProjectStore, layout
from recon.safe import UnsafeNameError

FILES = {
    "runs/run-1/images/000001.jpg": "originals",
    "runs/run-1/depth/000001.png": "originals",
    "runs/run-1/confidence/000001.png": "originals",
    "runs/run-1/video/walk.mp4": "originals",
    "runs/run-1/images.json": "catalog",
    "runs/run-1/ledger.json": "catalog",
    "recce/reconstructions/rec-1/products/mesh.ply": "results",
    "recce/reconstructions/rec-1/products/points_view.ply": "results",
    "recce/reconstructions/rec-1/products/mesh_dense_view.glb": "results",
    "recce/reconstructions/rec-1/database.db": "results",
    "recce/renditions/abc-1600/run-1/000001.jpg": "caches",
    "recce/thumbs/run-1/000001.jpg": "caches",
    "recce/catalog.sqlite3": "catalog",
    "recce/develop.json": "catalog",
    "recce/thumbnail.jpg": "catalog",
    ".uploads/upl-1/a.jpg": "caches",
    ".uploads/finished/upl-1.json": "catalog",
    ".exports/a.zip": "caches",
    ".trash/photos/b1/batch.json": "catalog",
    ".trash/photos/b1/run-1/images/000001.jpg": "originals",
    ".trash/photos/b1/run-1/thumbs/000001.jpg": "caches",
    ".trash/photos/b1/run-1/images.json": "catalog",
}
LAYOUTS = {
    "default": (),
    "originals": ("originals",),
    "results": ("results",),
    "caches": ("caches",),
    "all": layout.KINDS,
}


def split(tmp_path, catalog, kinds):
    disks = {}
    for kind in kinds:
        disks[kind] = tmp_path / f"disk-{kind}"
        disks[kind].mkdir(exist_ok=True)
    if disks:
        layout.configure(catalog, disks)
    return disks


@pytest.fixture
def catalog(tmp_path):
    folder = tmp_path / "catalog"
    folder.mkdir()
    return folder


@pytest.mark.parametrize("name", LAYOUTS)
def test_every_kind_goes_where_it_is_kept_and_comes_back(tmp_path, catalog, name):
    disks = split(tmp_path, catalog, LAYOUTS[name])
    project = ProjectStore(catalog).create("Room")
    for relative, kind in FILES.items():
        assert layout.kind_of(relative) == kind, relative
        found = project.layout.file(relative, write=True)
        expected = project.path
        if kind in disks:
            expected = disks[kind] / layout.read_config(catalog).uid / project.id
        assert found == expected / relative
        assert project.layout.logical(found) == relative


def test_a_catalog_moved_by_hand_reads_and_writes_once_adopted(tmp_path, catalog):
    disks = split(tmp_path, catalog, ("originals",))
    said = json.loads((catalog / "catalog.json").read_text())
    assert said["locations"] == {
        "originals": str(disks["originals"]),
        "results": None,
        "caches": None,
    }
    project = ProjectStore(catalog).create("Room")
    photograph = project.layout.file("runs/run-1/images/a.jpg", write=True)
    photograph.parent.mkdir(parents=True)
    photograph.write_bytes(b"photograph")
    marker = disks["originals"] / said["uid"] / layout.MARKER
    before = marker.read_bytes()

    moved = tmp_path / "moved"
    catalog.rename(moved)
    theirs = ProjectStore(moved).list()[0]
    assert theirs.layout.file("runs/run-1/images/a.jpg").read_bytes() == b"photograph"
    with pytest.raises(layout.LocationReadOnlyError, match=f"was at {catalog}: confirm"):
        theirs.layout.require("originals", write=True)
    # Neither opening it nor naming the folder again takes the marker over.
    with pytest.raises(layout.LocationReadOnlyError):
        layout.configure(moved, {"originals": disks["originals"]})
    assert marker.read_bytes() == before

    layout.adopt(moved, "originals")
    theirs.layout.require("originals", write=True)
    assert json.loads(marker.read_text())["catalog"] == str(moved)


def test_a_copy_cannot_adopt_while_its_original_is_there(tmp_path, catalog):
    split(tmp_path, catalog, ("originals",))
    copy = tmp_path / "copy"
    shutil.copytree(catalog, copy)
    with pytest.raises(layout.LocationReadOnlyError):
        layout.adopt(copy, "originals")


def test_configuring_again_never_marks_an_empty_mount_point(tmp_path, catalog):
    disks = split(tmp_path, catalog, ("originals",))
    shutil.rmtree(disks["originals"])
    disks["originals"].mkdir()
    with pytest.raises(layout.LocationMissingError):
        layout.configure(catalog, {"originals": disks["originals"]})
    (tmp_path / "caches").mkdir()
    layout.configure(catalog, {"caches": tmp_path / "caches"})
    assert not list(disks["originals"].iterdir())


@pytest.mark.parametrize(
    "relative", ["../x", "/etc/passwd", "runs/run-1/images/../../../../x", "a\x00b", ".."]
)
def test_a_path_that_leaves_the_project_is_refused(tmp_path, catalog, relative):
    split(tmp_path, catalog, layout.KINDS)
    project = ProjectStore(catalog).create("Room")
    with pytest.raises(UnsafeNameError):
        project.layout.file(relative)
    with pytest.raises(UnsafeNameError):
        project.layout.where(relative)


def test_a_link_out_of_a_location_is_refused(tmp_path, catalog):
    split(tmp_path, catalog, ("originals",))
    project = ProjectStore(catalog).create("Room")
    images = project.layout.where("runs/run-1/images")
    images.parent.mkdir(parents=True)
    images.symlink_to(tmp_path)
    with pytest.raises(UnsafeNameError):
        project.layout.file("runs/run-1/images/x.jpg")


@pytest.mark.parametrize("kind", layout.KINDS)
def test_without_its_marker_a_location_is_neither_read_nor_written(tmp_path, catalog, kind):
    disks = split(tmp_path, catalog, (kind,))
    project = ProjectStore(catalog).create("Room")
    # The disk is taken out and an empty mount point stands where it was.
    shutil.rmtree(disks[kind])
    disks[kind].mkdir()
    relative = next(r for r, k in FILES.items() if k == kind)
    for write in (False, True):
        with pytest.raises(layout.LocationMissingError) as found:
            project.layout.file(relative, write)
        assert found.value.kind == kind
        assert str(disks[kind]) in str(found.value)
    with pytest.raises(layout.LocationMissingError):
        if kind == "originals":
            project.create_run("capture_set", "test", {})
        elif kind == "results":
            project.new_reconstruction("full")
        else:
            project.catalog_layout.require("caches", write=True)
    assert not list(disks[kind].iterdir())


def test_a_copy_of_a_catalog_only_reads_the_locations(tmp_path, catalog):
    split(tmp_path, catalog, layout.KINDS)
    ProjectStore(catalog).create("Room")
    copy = tmp_path / "copy"
    shutil.copytree(catalog, copy)
    theirs = ProjectStore(copy).list()[0]
    for kind in layout.KINDS:
        theirs.layout.require(kind)
        with pytest.raises(layout.LocationReadOnlyError):
            theirs.layout.require(kind, write=True)
    ProjectStore(catalog).list()[0].layout.require("originals", write=True)


def test_a_config_that_cannot_be_read_is_not_taken_for_the_defaults(catalog):
    project = ProjectStore(catalog).create("Room")
    (catalog / "catalog.json").write_text("{")
    with pytest.raises(layout.LocationError):
        project.layout.where("runs/run-1/images/a.jpg")


def test_a_location_that_is_not_there_is_not_configured(tmp_path, catalog):
    with pytest.raises(layout.LocationMissingError):
        layout.configure(catalog, {"caches": tmp_path / "nowhere"})
    assert not (catalog / "catalog.json").exists()


def test_only_the_databases_need_a_local_disk():
    assert [k for k in (*layout.KINDS, "catalog") if layout.local_required(k)] == [
        "results",
        "catalog",
    ]


def test_a_run_folder_whose_photographs_are_elsewhere_names_export(tmp_path, catalog):
    split(tmp_path, catalog, ("originals",))
    project = ProjectStore(catalog).create("Room")
    run = project.run_dir("run-1")
    run.mkdir(parents=True)
    (run / "manifest.json").write_text('{"manifest": 1}')
    camera = {"model": "pinhole", "width": 4, "height": 4, "fx": 1, "fy": 1, "cx": 2, "cy": 2}
    (run / "cameras.json").write_text(json.dumps({"cam0": camera}))
    image = {"file": "images/000001.jpg", "index": 1, "sensor": "cam0"}
    (run / "images.json").write_text(json.dumps({"images": [image]}))
    with pytest.raises(capture_set.CaptureSetError, match="export"):
        capture_set.load(run)
