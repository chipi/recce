"""A later camera solve with the same step key starts from the kept matching database (ADR-0025).

The scene is the small one of survey_scene. On it two fresh solves give the same cameras to the
last bit (measured 2026-12-28, three runs, 4 threads), so a reused database is held to that too,
within a rounding allowance for other machines.
"""

import ast
import hashlib
import inspect
import json
import shutil
import textwrap

import numpy as np
import pycolmap
import pytest
import survey_scene as ss
from PIL import ExifTags, Image

from recon import lens, sfm, sfm_matching, sfm_pairs
from recon.stages import camera_meta

SAME = 1e-6


class _KeyError(Exception):
    pass


class Asked(sfm_matching.Kept):
    """Stops the solve at the key, so that no features are extracted."""

    def take(self, key, into):
        raise _KeyError(key)


def _kept(folder, store, task="t", from_scratch=False) -> sfm_matching.Kept:
    folder.mkdir(parents=True, exist_ok=True)
    said = sfm_matching.note(store, task, from_scratch, "pictures")
    (folder / sfm_matching.NOTE).write_text(said)
    return sfm_matching.Kept.of(folder)


def _store(kept: sfm_matching.Kept) -> None:
    """What the agent does with what the stage left."""
    kept.store.mkdir(exist_ok=True)
    (kept.workdir / sfm_matching.OUTBOX).rename(kept.store / kept.key)


def _solve(images, folder, store, **kw):
    kept = _kept(folder, store, kw.pop("task", "t"), kw.pop("from_scratch", False))
    # One thread: with more, a crowded machine changes the order sums are made in, and two solves of
    # one database differ by a few points (5,295 and 5,312, 2026-12-29).
    stats = sfm.build_from_images(
        images, folder / "model", features=2000, threads=1, kept=kept, **kw
    )
    return stats, kept


def _cameras(folder) -> dict:
    cameras, _ = sfm.model_cameras(folder / "model" / "undistorted" / "sparse", 10)
    return {c["name"]: c for c in cameras}


def _assert_same(a: dict, b: dict) -> None:
    assert a.keys() == b.keys()
    for name in a:
        for field in ("position", "rotation", "fx", "fy"):
            np.testing.assert_allclose(a[name][field], b[name][field], atol=SAME)


def _no_matching(monkeypatch) -> None:
    def fail(*args, **kwargs):
        raise AssertionError("the photographs were matched again")

    for name in ("extract_features", "match_exhaustive", "match_image_pairs"):
        monkeypatch.setattr(pycolmap, name, fail)


@pytest.fixture(scope="module")
def first(tmp_path_factory):
    """A solve that made a database, and it kept."""
    tmp = tmp_path_factory.mktemp("kept")
    (tmp / "photos").mkdir()
    images = ss.grid(tmp / "photos", tilt=1.2, surfaces=ss.BLOCKS)
    stats, kept = _solve(images, tmp / "first", tmp / "store")
    _store(kept)
    return images, tmp, stats, kept.key


def test_a_second_solve_reuses_the_matching_and_places_the_same_cameras(
    first, tmp_path, monkeypatch
):
    images, tmp, made, key = first
    assert made["matching"]["database"] == "made"
    _no_matching(monkeypatch)

    stats, kept = _solve(images, tmp_path / "again", tmp / "store")

    assert kept.key == key
    assert stats["matching"] == made["matching"] | {"database": "reused"}
    assert (stats["points"], stats["registered"]) == (made["points"], made["registered"])
    _assert_same(_cameras(tmp / "first"), _cameras(tmp_path / "again"))
    # The agent is told it was used, and nothing new is left to keep.
    said = json.loads((tmp_path / "again" / sfm_matching.OUTBOX / "record.json").read_text())
    assert said["reused"] is True
    assert not (tmp_path / "again" / sfm_matching.OUTBOX / "database.db").exists()


def test_a_pass_from_scratch_takes_only_its_own_tasks_database(first, tmp_path):
    images, tmp, _, _ = first

    other, _ = _solve(images, tmp_path / "other", tmp / "store", task="u", from_scratch=True)
    own, _ = _solve(images, tmp_path / "own", tmp / "store", task="t", from_scratch=True)

    assert other["matching"]["database"] == "made"
    assert own["matching"]["database"] == "reused"


def test_a_database_matched_another_way_is_made_again(first, tmp_path):
    images, tmp, made, key = first
    assert made["matching"]["guided"] is True

    stats, kept = _solve(images, tmp_path / "unguided", tmp / "store", guided="off")

    assert kept.key == key
    assert stats["matching"]["database"] == "made" and stats["matching"]["guided"] is False


def test_a_database_that_cannot_be_read_is_made_again(first, tmp_path):
    images, _, _, key = first
    broken = tmp_path / "store" / key
    broken.mkdir(parents=True)
    (broken / "record.json").write_text("not json")
    (broken / "database.db").write_bytes(b"not a database")

    stats, _ = _solve(images, tmp_path / "broken", tmp_path / "store")

    assert stats["matching"]["database"] == "made"


def _models(database) -> set[str]:
    db = pycolmap.Database.open(database)
    try:
        return {c.model.name for c in db.read_all_cameras()}
    finally:
        db.close()


def test_a_lens_retry_does_not_change_the_kept_database(tmp_path, monkeypatch):
    (tmp_path / "photos").mkdir()
    images = ss.grid(tmp_path / "photos", tilt=1.2, surfaces=ss.BLOCKS)
    for path in images:  # a fisheye by its maker's name alone, which these are not
        exif = Image.Exif()
        exif[ExifTags.Base.Make] = "GoPro"
        with Image.open(path) as im:
            im.save(path, quality=95, exif=exif)
    real, calls = sfm._map, []

    def refuse_the_first(*args):
        calls.append(args)
        if len(calls) % 2:
            return sfm._Placed({}, [], None, set(), [], set(), {})
        return real(*args)

    monkeypatch.setattr(sfm, "_map", refuse_the_first)

    made, kept = _solve(images, tmp_path / "first", tmp_path / "store")
    assert made["lens"]["solved_as"] == "normal"
    _store(kept)
    assert _models(tmp_path / "store" / kept.key / "database.db") == {"OPENCV_FISHEYE"}
    assert "OPENCV_FISHEYE" not in _models(tmp_path / "first" / "model" / "database.db")

    _no_matching(monkeypatch)
    again, _ = _solve(images, tmp_path / "again", tmp_path / "store")

    assert again["matching"]["database"] == "reused" and again["lens"] == made["lens"]
    _assert_same(_cameras(tmp_path / "first"), _cameras(tmp_path / "again"))


def test_a_set_that_borrows_a_lens_is_solved_and_its_database_kept(first, tmp_path):
    """Photographs without camera data beside a known camera's (ADR-0057), with a node that keeps
    databases, as every real pass is run: this failed at the key on 2027-01-01."""
    images = []
    for i, path in enumerate(first[0]):
        meta = camera_meta.read(path)
        if i % 2:
            meta = {"original": meta["original"]}
        else:
            meta |= {"make": "Acme", "model": "One", "f35": meta.get("f35") or 28}
        images.append(tmp_path / path.name)
        with Image.open(path) as picture:
            picture.save(images[-1], quality=95, exif=camera_meta.to_exif(meta))

    made, kept = _solve(images, tmp_path / "one", tmp_path / "store")
    _store(kept)
    again, _ = _solve(images, tmp_path / "two", tmp_path / "store")

    assert sfm.SAME_SIZE in {c.get("chosen_by") for c in made["cameras"]}
    assert made["registered"] == len(images)
    assert again["matching"]["database"] == "reused"
    _assert_same(_cameras(tmp_path / "one"), _cameras(tmp_path / "two"))


def _photographs(folder, make="Acme", f35=24, count=4, shade=0) -> list:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(count):
        exif = Image.Exif()
        exif[ExifTags.Base.Make] = make
        if f35:
            exif[ExifTags.IFD.Exif] = {ExifTags.Base.FocalLengthIn35mmFilm: f35}
        path = folder / f"{i}.jpg"
        Image.new("RGB", (640, 480), (40 * i + shade, 0, 0)).save(path, exif=exif)
        paths.append(path)
    return paths


def _key(tmp_path, images, **kw) -> str:
    folder = tmp_path / f"k{len(list(tmp_path.iterdir()))}"
    folder.mkdir()
    asked = Asked(folder, tmp_path / "store", "t", False, "pictures")
    with pytest.raises(_KeyError) as raised:
        sfm.build_from_images(images, folder / "model", kept=asked, **kw)
    return str(raised.value)


def test_the_key_changes_with_what_the_database_holds(tmp_path, monkeypatch):
    images = _photographs(tmp_path / "a")
    base = _key(tmp_path, images)
    assert _key(tmp_path, images) == base
    changed = {
        "order": _key(tmp_path, images[::-1]),
        "pictures": _key(tmp_path, _photographs(tmp_path / "b", shade=9)),
        "count": _key(tmp_path, images[:3]),
        "focal": _key(tmp_path, _photographs(tmp_path / "c", f35=28)),
        "grouping": _key(tmp_path, images[:2] + _photographs(tmp_path / "d", make="Other")[2:]),
        "features": _key(tmp_path, images, features=4000),
        "sift": _key(tmp_path, images, sift="thorough"),
        "size": _key(tmp_path, images, max_image_size=320),
        "pairs": _key(tmp_path, images, matching="retrieval"),
        "budget that changes the pairs": _key(tmp_path, images, match_minutes=0),
        "camera_model": _key(tmp_path, images, camera_model="SIMPLE_RADIAL"),
        "lens": _key(tmp_path, images, lens="fisheye"),
        "port": _key(tmp_path, images, port="flat"),
    }
    with monkeypatch.context() as patch:
        patch.setattr(sfm_matching, "MATCH_CODE_VERSION", sfm_matching.MATCH_CODE_VERSION + 1)
        changed["code"] = _key(tmp_path, images)
    with monkeypatch.context() as patch:
        patch.setattr(pycolmap, "__version__", "0.0")
        changed["pycolmap"] = _key(tmp_path, images)

    assert not [name for name, key in changed.items() if key == base]
    # A port's three values are three starts.
    assert len({changed["port"], _key(tmp_path, images, port="dome")}) == 2
    assert _key(tmp_path, images, port="unknown") not in (base, changed["port"])


def test_the_key_tells_how_a_borrowed_focal_length_is_trusted(tmp_path):
    known = _photographs(tmp_path / "known")
    lost = []
    for i in range(3):
        lost.append(tmp_path / f"lost{i}.jpg")
        Image.new("RGB", (640, 480), (0, 40 * i, 0)).save(lost[-1])
    keys = [_key(tmp_path, known + lost, borrow_lens=how) for how in (True, "trusted", False)]
    assert len(set(keys)) == 3


def test_the_key_does_not_change_with_placing_or_judging(tmp_path):
    images = _photographs(tmp_path / "a")
    base = _key(tmp_path, images)
    same = {
        "threads": _key(tmp_path, images, threads=2),
        "a budget with the same pairs": _key(tmp_path, images, match_minutes=600),
        "the pairs named": _key(tmp_path, images, matching="exhaustive"),
        "guided": _key(tmp_path, images, guided="off"),
        "memory": _key(tmp_path, images, allowed_gb=64.0),
        "looks": _key(tmp_path, images, looks=images),
        "positions": _key(tmp_path, images, positions={"000000.jpg": {"east": 1.0}}),
        "a lens the files already say": _key(tmp_path, images, lens="normal"),
        "preview": _key(
            tmp_path, images, preview={"placed": 4, "photos": 4, "model": "SIMPLE_RADIAL"}
        ),
    }

    assert not [name for name, key in same.items() if key != base]


def test_the_previews_evidence_counts_only_where_it_changes_the_first_lens(tmp_path):
    images = _photographs(tmp_path / "a", make="GoPro", f35=None, count=12)
    seen = {"placed": 12, "photos": 12, "model": "SIMPLE_RADIAL"}

    assert _key(tmp_path, images, preview=seen) != _key(tmp_path, images)
    assert _key(tmp_path, images, preview=seen | {"placed": 0}) == _key(tmp_path, images)


def _database_of(tmp_path, size=1000):
    database = tmp_path / "database.db"
    database.write_bytes(b"d" * size)
    return database


def _left(kept):
    return kept.workdir / sfm_matching.OUTBOX / "database.db"


def test_a_database_over_the_cap_is_not_copied(tmp_path, caplog):
    said = sfm_matching.note(tmp_path / "store", "t", False, "pictures", max_bytes=999)
    (tmp_path / sfm_matching.NOTE).write_text(said)
    kept = sfm_matching.Kept.of(tmp_path)

    why = kept.keep(_database_of(tmp_path), {})

    assert why == "over the size a node keeps" and why in caplog.text
    assert not _left(kept).exists()


@pytest.mark.parametrize(("spare", "copied"), [(-1, False), (0, True)])
def test_a_database_is_not_copied_into_a_disk_without_room(tmp_path, monkeypatch, spare, copied):
    kept = _kept(tmp_path, tmp_path / "store")
    # The copy, the lens retry's copy and the margin.
    free = 2 * 1000 + sfm_matching.KEEP_MARGIN_BYTES + spare
    usage = shutil._ntuple_diskusage(free, 0, free)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage)

    why = kept.keep(_database_of(tmp_path), {})

    assert why == (None if copied else "too little room on the node's disk")
    assert _left(kept).exists() is copied


def test_a_solve_that_keeps_nothing_says_so_in_its_stats(tmp_path):
    (tmp_path / "photos").mkdir()
    images = ss.grid(tmp_path / "photos", tilt=1.2, surfaces=ss.BLOCKS)
    kept = _kept(tmp_path / "work", tmp_path / "store")
    kept.max_bytes = 1

    stats = sfm.build_from_images(
        images, tmp_path / "work" / "model", features=2000, threads=4, kept=kept
    )

    matching = stats["matching"]
    assert matching["database_kept"] is False and matching["database"] == "made"
    assert matching["database_not_kept"] == "over the size a node keeps"


def test_the_kept_copy_is_the_database_as_matching_left_it(tmp_path, monkeypatch):
    (tmp_path / "photos").mkdir()
    images = ss.grid(tmp_path / "photos", tilt=1.2, surfaces=ss.BLOCKS)
    for path in images:  # a fisheye by its maker's name alone, so that a lens retry runs
        exif = Image.Exif()
        exif[ExifTags.Base.Make] = "GoPro"
        with Image.open(path) as im:
            im.save(path, quality=95, exif=exif)
    matched, mapped = [], []
    match, place, mapping = sfm._match, sfm._map, pycolmap.incremental_mapping

    def noted(db_path, *args):
        said = match(db_path, *args)
        matched.append(db_path.read_bytes())
        return said

    def refuse_the_first(*args):
        mapped.append(args)
        if len(mapped) == 1:
            return sfm._Placed({}, [], None, set(), [], set(), {})
        return place(*args)

    def one_short(*args, **kwargs):
        models = mapping(*args, **kwargs)
        if "input_path" not in kwargs:  # the first round: leave one for relaxed registration
            rec = models[0]
            rec.deregister_frame(rec.image(max(rec.reg_image_ids())).frame_id)
        return models

    monkeypatch.setattr(sfm, "_match", noted)
    monkeypatch.setattr(sfm, "_map", refuse_the_first)
    monkeypatch.setattr(pycolmap, "incremental_mapping", one_short)

    stats, kept = _solve(images, tmp_path / "work", tmp_path / "store")

    assert stats["lens"]["solved_as"] == "normal" and stats["relaxed"]
    assert _left(kept).read_bytes() == matched[0]
    assert (tmp_path / "work" / "model" / "database.db").read_bytes() != matched[0]


def test_the_seed_is_set_before_matching():
    body = ast.parse(textwrap.dedent(inspect.getsource(sfm.build_from_images))).body[0].body
    said = [ast.unparse(statement) for statement in body]
    seeded = said.index("pycolmap.set_random_seed(SEED)")

    assert seeded < next(i for i, line in enumerate(said) if "_matched_database(" in line)


# What makes the database. A function or constant missing here is not guarded.
MADE_BY = (
    sfm._camera_groups,
    camera_meta.to_exif,
    # The 35 mm focal length `to_exif` writes, which COLMAP reads where no start is given.
    camera_meta.read,
    camera_meta._equivalent_focal,
    camera_meta._number,
    lens.plane_focal,
    lens.pixels_to_equivalent,
    lens._frame_diagonal,
    lens._squeezed,
    # When the kept copy is taken.
    sfm._matched_database,
    sfm_matching.Kept.keep,
    sfm._extraction,
    sfm._extract_on,
    sfm._extract_groups,
    sfm._set_prior_flags,
    sfm._verification,
    sfm._matching_options,
    sfm._match,
    sfm_pairs.sequential_pairs,
    sfm_pairs.build_vocabulary,
    sfm_pairs.retrieval_pairs,
)
CONSTANTS = (
    "SEQUENTIAL_OVERLAP",
    "RETRIEVAL_NEIGHBOURS",
    "RETRIEVAL_FEATURES",
    "VOCABULARY_SAMPLE",
    "MAX_VISUAL_WORDS",
    "_POINTS_PER_WORD",
    "_EMBEDDING_BITS",
)
LENS_CONSTANTS = ("DIAGONAL_35MM", "NATIVE_ASPECT", "_UNIT_MM")
GUARDED = (1, "2673abd05a14aafb")


def _code(function) -> str:
    """The function without its comments, layout and docstring."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    node = tree.body[0]
    if ast.get_docstring(node) is not None:
        node.body = node.body[1:]
    return ast.unparse(tree)


def test_a_change_to_the_matching_code_raises_its_version():
    parts = [_code(f) for f in MADE_BY]
    parts += [f"{name}={getattr(sfm_pairs, name)}" for name in CONSTANTS] + [f"SEED={sfm.SEED}"]
    parts += [f"{name}={getattr(lens, name)}" for name in LENS_CONSTANTS]
    found = hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]

    assert (sfm_matching.MATCH_CODE_VERSION, found) == GUARDED, (
        "the code that makes the matching database changed. If the change can alter what the"
        " database holds, raise MATCH_CODE_VERSION in src/recon/sfm_matching.py, so that nodes"
        " stop using what they kept; then, either way, set GUARDED here to"
        f" ({sfm_matching.MATCH_CODE_VERSION}, {found!r})."
    )
