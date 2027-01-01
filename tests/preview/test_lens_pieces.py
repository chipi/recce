"""A set two cameras took (ADR-0056): the preview's evidence is every piece of a real size, per
camera, and a poor pass with a guessed lens type is placed once as the other type too.

The figures are a real set's: 571 photographs under water, two action cameras of one maker (290
and 281). The preview placed all of them as normal lenses, in two pieces that do not connect; the
full pass, a fisheye by the maker's name, placed 61. Mapping is stood in for."""

from types import SimpleNamespace

import pytest

from recon import sfm
from recon.service import fullpass as fp
from recon.stages import datasheet, sfm_colmap

WORKING = {"long_side": 1600, "depth": False}
LENS = {"model": "SIMPLE_RADIAL", "focal_share": 0.7}


def _snapshot(*pieces: tuple[int, int], unplaced: int = 0) -> dict:
    """`pieces`: (camera, how many of its photographs are in one piece of the preview)."""
    cameras, taken = [], {}
    for component, (camera, count) in enumerate(pieces):
        for _ in range(count):
            n = taken[camera] = taken.get(camera, 0) + 1
            cameras.append(
                {
                    "run_id": f"cam{camera}",
                    "photo_id": f"{n}.jpg",
                    "registered": True,
                    "component": component,
                }
            )
    cameras += [
        {"run_id": "cam0", "photo_id": f"x{n}.jpg", "registered": False, "component": None}
        for n in range(unplaced)
    ]
    return {"cameras": cameras, "lens": LENS}


def _groups(*counts: int) -> list[dict]:
    return [
        {
            "meta": {"make": "GoPro", "model": f"HERO{c}"},
            "names": [f"cam{c}/{n}.jpg" for n in range(1, count + 1)],
        }
        for c, count in enumerate(counts)
    ]


def _previewed(evidence: dict, groups: list[dict]) -> list[int]:
    """Which cameras the node would try as normal lenses first: their places in `groups`."""
    every = [n for g in groups for n in g["names"]]
    got = sfm_colmap._placed_by_name(sfm_colmap._evidence({"evidence": evidence}), every)
    if "placed_names" in got:  # the model's names are the places among `every`
        got["placed_names"] = [every[int(n.split(".")[0])] for n in got["placed_names"]]
    starts = sfm._previewed(groups, got)
    return [i for i, g in enumerate(groups) if any(g is s for s in starts)]


def test_two_pieces_of_a_real_size_are_both_counted():
    said = fp.solve_document(_snapshot((0, 290), (1, 281)), WORKING)["evidence"]

    assert said["placed"] == 290 and said["photos"] == 571
    assert len(said["placed_photos"]) == 571
    assert _previewed(said, _groups(290, 281)) == [0, 1]


def test_a_document_without_the_new_field_is_read_as_before():
    said = fp.solve_document(_snapshot((0, 290), (1, 281)), WORKING)["evidence"]
    old = {k: v for k, v in said.items() if k != "placed_photos"}

    assert _previewed(old, _groups(290, 281)) == []


def test_each_camera_is_judged_by_its_own_photographs():
    said = fp.solve_document(_snapshot((0, 290), (1, 40), unplaced=241), WORKING)["evidence"]

    assert _previewed(said, _groups(290, 281)) == [0]


def test_pieces_of_a_handful_are_not_counted():
    said = fp.solve_document(_snapshot(*[(0, 5)] * 20, (0, 6)), WORKING)["evidence"]

    assert len(said["placed_photos"]) == 6
    assert _previewed(said, _groups(106)) == []


def test_a_real_fisheye_whose_preview_failed_stays_a_fisheye():
    said = fp.solve_document(_snapshot((0, 4), unplaced=200), WORKING)["evidence"]

    assert "placed_photos" not in said and _previewed(said, _groups(204)) == []


@pytest.mark.parametrize("listed", ["cam0/1.jpg", [1, 2], [None]])
def test_a_list_that_is_not_whole_is_not_read(listed):
    said = {"placed": 2, "photos": 4, "model": "SIMPLE_RADIAL", "placed_photos": listed}

    assert "placed_photos" not in sfm_colmap._evidence({"evidence": said})


class Stand:
    """Mapping places what `placed` says for the lens type: (photographs, reprojection px)."""

    def __init__(self, monkeypatch, placed: dict[str, tuple[int, float]]) -> None:
        self.tried = []

        def mapped(db_path, folder, out, photos, threads, lenses):
            self.tried.append(lenses["kind"])
            count, error = placed[lenses["kind"]]
            rec = SimpleNamespace(
                num_reg_images=lambda: count, compute_mean_reprojection_error=lambda: error
            )
            return sfm._Placed({}, [rec], rec, {str(i) for i in range(count)}, [], set(), {})

        def relens(db_path, groups, to, changed, port, threads):
            for group in changed:
                group["chosen_by"] = sfm.SECOND_TRY
            return {"kind": to}, {}

        monkeypatch.setattr(sfm, "_map", mapped)
        monkeypatch.setattr(sfm, "_relens", relens)


def _place(tmp_path, chosen_by: str | None, first: str, lens="auto", camera_model=None):
    groups = [{"meta": {"make": "GoPro"}, "names": ["a"], "chosen_by": chosen_by}]
    (tmp_path / "database.db").write_bytes(b"")
    placed, _, _, block = sfm._place(
        tmp_path / "database.db", tmp_path, tmp_path, 571, 4, groups, {"kind": first}, {}, 100,
        None, lens, camera_model, check=False,
    )  # fmt: skip
    return len(placed.main), groups[0]["chosen_by"], block.get("lens")


def test_a_poor_pass_takes_the_other_type_when_that_places_more(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, {"fisheye": (61, 1.0), "normal": (290, 1.1)})

    count, chosen_by, block = _place(tmp_path, "camera maker", "fisheye")

    assert stand.tried == ["fisheye", "normal"]
    assert count == 290 and chosen_by == "second try"
    assert block == {
        "tried": ["fisheye", "normal"],
        "solved_as": "normal",
        "first_chosen_by": "camera maker",
        "first_placed": 61,
        "placed": 290,
    }


def test_two_unconnected_pieces_keep_the_first_type(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, {"fisheye": (61, 0.9), "normal": (290, 1.1)})

    count, chosen_by, block = _place(tmp_path, "live preview", "normal")

    assert stand.tried == ["normal", "fisheye"]
    assert count == 290 and chosen_by == "live preview"
    assert block == {
        "tried": ["normal", "fisheye"],
        "solved_as": "normal",
        "first_chosen_by": "live preview",
        "kept_first": True,
        "first_placed": 290,
        "second_placed": 61,
    }


@pytest.mark.parametrize(
    ("first", "second", "kept"),
    [
        ((290, 1.2), (292, 0.8), "normal"),  # within 2%: the smaller reprojection
        ((292, 0.8), (290, 1.2), "fisheye"),
        ((290, 1.2), (270, 0.5), "fisheye"),  # over 2%: the count
        ((290, 1.0), (290, 1.0), "fisheye"),  # no difference: the first
    ],
    ids=["tie-second", "tie-first", "not-a-tie", "equal"],
)
def test_the_better_of_two(tmp_path, monkeypatch, first, second, kept):
    Stand(monkeypatch, {"fisheye": first, "normal": second})

    _, _, block = _place(tmp_path, "camera maker", "fisheye")

    assert block["solved_as"] == kept


@pytest.mark.parametrize(
    ("lens", "camera_model", "chosen_by"),
    [
        ("fisheye", None, "lens setting"),
        ("normal", None, "lens setting"),
        ("auto", "OPENCV_FISHEYE", "camera model setting"),
        ("auto", None, "lens name"),
    ],
)
def test_a_poor_pass_with_a_chosen_lens_is_not_tried_again(
    tmp_path, monkeypatch, lens, camera_model, chosen_by
):
    stand = Stand(monkeypatch, {"fisheye": (61, 1.0)})

    count, _, block = _place(tmp_path, chosen_by, "fisheye", lens, camera_model)

    assert stand.tried == ["fisheye"] and count == 61 and block is None


def test_a_pass_that_is_not_poor_is_not_tried_again(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, {"fisheye": (372, 1.0)})  # 65% of 571

    _place(tmp_path, "camera maker", "fisheye")

    assert stand.tried == ["fisheye"]


def _stats(lens: dict, chosen_by: str, model: str, **preview) -> dict:
    camera = {"camera": "GoPro HERO10", "model": model, "chosen_by": chosen_by}
    return {"photos": 571, "cameras": [camera], "lens": lens, "preview": preview}


def test_the_datasheet_says_that_the_other_lens_won():
    lens = {"first_chosen_by": "camera maker", "first_placed": 61, "placed": 290}
    (line,) = datasheet._guessed_lens(_stats(lens, "second try", "OPENCV"))

    assert line == (
        "The camera is a GoPro HERO10: only 61 of 571 photographs could be placed with a fisheye"
        " lens, so a normal lens was tried too, which placed 290; that result is kept."
    )
    tie = lens | {"first_placed": 290, "placed": 292}
    (line,) = datasheet._guessed_lens(_stats(tie, "second try", "OPENCV"))
    assert "placed about as many (292) and fits the pictures more closely" in line


def test_the_datasheet_says_that_the_other_lens_did_no_better():
    lens = {
        "tried": ["fisheye", "normal"],
        "first_chosen_by": "camera maker",
        "kept_first": True,
        "first_placed": 290,
        "second_placed": 61,
    }
    (line,) = datasheet._guessed_lens(_stats(lens, "camera maker", "OPENCV_FISHEYE"))

    assert line == (
        "Only 290 of 571 photographs were placed, so the other lens type was tried too: as a"
        " normal lens it placed 61, no better, and the fisheye result is kept."
    )
    assert "set Lens" not in line


def test_the_datasheet_counts_every_piece_the_preview_placed():
    stats = _stats({}, "live preview", "OPENCV", placed=290, photos=571, in_pieces=571)
    (line,) = datasheet._guessed_lens(stats)

    assert "the live preview placed 571 of 571 photographs as one" in line
