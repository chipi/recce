from pathlib import Path

import pytest

from recon import safe


@pytest.mark.parametrize(
    "name",
    [
        "IMG_0001.JPG",
        "DSC_0001 (1).NEF",
        "prj-ab23cd",
        "000001.heic",
        "Ronjenje-Šibenik_2.png",
        "Cafe\u0301.jpg",  # the decomposed form macOS hands out
        "写真.jpg",
        "console.txt",
    ],
)
def test_plain_names_pass_unchanged(name):
    assert safe.safe_name(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        ".hidden",
        "-rf",
        "a/b",
        "a\\b",
        "/etc",
        "a\x00b",
        "a\nb",
        "a:b",
        "CON",
        "nul.txt",
        "com7.log",
        "x" * 129,
        "é" * 128 + ".jpg",
        None,
        7,
    ],
)
def test_anything_that_is_not_a_plain_name_is_refused(name):
    with pytest.raises(safe.UnsafeNameError, match="run id"):
        safe.safe_name(name, what="run id")


def test_a_longer_name_passes_when_asked_for():
    assert safe.safe_name("x" * 200, max_len=200)


def test_resolve_within_stays_inside(tmp_path):
    root = tmp_path / "run"
    (root / "depth").mkdir(parents=True)
    assert safe.resolve_within(root, "depth/1.png") == (root / "depth" / "1.png").resolve()
    assert safe.resolve_within(root, Path("depth/../x")) == (root / "x").resolve()


@pytest.mark.parametrize("relative", ["../x", "depth/../../x", "", ".", "a\x00"])
def test_resolve_within_refuses_what_leaves_the_root(tmp_path, relative):
    with pytest.raises(safe.UnsafeNameError):
        safe.resolve_within(tmp_path / "run", relative)


def test_resolve_within_refuses_an_absolute_path_even_one_inside(tmp_path):
    with pytest.raises(safe.UnsafeNameError):
        safe.resolve_within(tmp_path, str(tmp_path / "inside"))


def test_resolve_within_follows_links_before_it_judges(tmp_path):
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "link").symlink_to(outside)
    with pytest.raises(safe.UnsafeNameError):
        safe.resolve_within(root, "link/file")
    (tmp_path / "alias").symlink_to(root)  # a root that is itself a link is fine
    assert safe.resolve_within(tmp_path / "alias", "f") == (root / "f").resolve()


@pytest.mark.parametrize(
    ("text", "ok"),
    [("0" * 64, True), ("ab" * 32, True), ("AB" * 32, False), ("0" * 63, False),
     ("../" + "0" * 61, False), ("0" * 64 + "\n", False), (None, False), (5, False)],
)  # fmt: skip
def test_is_sha256(text, ok):
    assert safe.is_sha256(text) is ok
