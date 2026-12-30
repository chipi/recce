"""What to do before the next pass (recon.next_pass): the choice, the ranking and what changed,
on made-up passes."""

import math

from recon import next_pass
from recon.next_pass import Seen

RUN = "run-a"


def key(n: int) -> tuple[str, str]:
    return (RUN, f"{n:03d}.jpg")


def camera(n: int, x: float = 0.0, y: float = 0.0, z: float = 1.5) -> dict:
    """A camera that looks along +y, level: image right is +x, image down is -z."""
    return {
        "run_id": RUN,
        "photo_id": f"{n:03d}.jpg",
        "position": [x, y, z],
        "rotation": [[1, 0, 0], [0, 0, 1], [0, -1, 0]],
        "width": 4000,
        "height": 3000,
        "fx": 3000.0,
        "fy": 3000.0,
        "cx": 2000.0,
        "cy": 1500.0,
        "model": "PINHOLE",
    }


def row(count: int = 20) -> list[dict]:
    """Photographs side by side, looking at what lies four units ahead."""
    return [camera(n, x=n * 0.2) for n in range(count)]


def seen(count: int = 20, unplaced=(), why: str = "Looks blurred", **more) -> Seen:
    given = [key(n) for n in range(count)]
    missing = {key(n): why for n in unplaced}
    cameras = [c for c in row(count) if (c["run_id"], c["photo_id"]) not in missing]
    fields = {
        "name": "full-b",
        "given": given,
        "placed": count - len(missing),
        "photos": count,
        "missing": missing,
        "cameras": cameras,
        "surface": True,
    }
    return Seen(**(fields | more))


def poor() -> Seen:
    return seen(
        20,
        unplaced=(8, 9, 10, 11, 12),
        tilt=True,
        thin=[[1.0, 4.0, 1.5], [3.0, 4.0, 1.5]],
        off=[[2.0, 4.0, 0.5]],
    )


def kinds(block: dict) -> list[str]:
    return [t["id"].split(":")[0] for t in block["things"]]


def ids(block: dict) -> list[str]:
    return [t["id"] for t in block["things"]]


def test_no_pass_says_nothing():
    assert next_pass.block(None) is None


def test_a_good_pass_leaves_nothing_and_says_what_it_cannot_tell():
    said = next_pass.block(seen())
    assert said["things"] == []
    assert said["headline"] == next_pass.NOTHING
    assert said["cannot_tell"] == ["What you never photographed."]
    assert said["change"] is None


def test_a_poor_pass_of_photographs_alone_ranks_what_harms_most_first():
    said = next_pass.block(poor())
    assert said["headline"] is None and said["top"] == 3
    assert kinds(said) == ["tilt", "missed", "thin", "thin", "off"]
    assert [t["number"] for t in said["things"]] == [1, 2, 3, 4, 5]
    tilt, missed, thin = said["things"][:3]
    assert tilt["do"] == "Go round once more with the camera tilted 20 to 30 degrees."
    assert tilt["picture"] is None and tilt["where"] == "This is about the whole set."
    assert missed["do"] == (
        "Shoot here again in small steps, 8 to 10 photographs. Hold still for each."
    )
    assert missed["why"] == "5 photographs here were not placed: they look blurred."
    assert missed["picture"] == {"run_id": RUN, "photo_id": "007.jpg", "turn": 0, "mark": None}
    assert missed["where"] == "The picture was taken just before them."
    assert thin["do"] == "Take 6 to 8 photographs of the circled part, from two heights."
    mark = thin["picture"]["mark"]
    assert math.isclose(mark["x"], 0.5, abs_tol=0.1) and math.isclose(mark["y"], 0.5, abs_tol=0.1)


def test_few_left_out_of_a_large_set_come_after_the_places():
    said = next_pass.block(seen(40, unplaced=(3, 4, 5), thin=[[1.0, 4.0, 1.5]]))
    assert kinds(said) == ["thin", "missed"]


def test_scattered_photographs_are_one_thing_and_pieces_lead():
    said = next_pass.block(seen(40, unplaced=(3, 11, 30), why="Too dark", pieces=2))
    assert ids(said) == ["pieces", "scattered"]
    assert said["things"][1]["why"] == "3 photographs did not fit: they are too dark."
    assert said["things"][1]["picture"]["photo_id"] == "003.jpg"


def test_a_place_no_photograph_looks_at_is_said_to_be_unknown():
    said = next_pass.block(seen(thin=[[0.0, -50.0, 0.0]]))
    assert said["things"][0]["picture"] is None
    assert said["things"][0]["where"] == "The place cannot be shown."


def test_a_pass_without_a_surface_never_says_nothing_is_needed():
    said = next_pass.block(seen(surface=False))
    assert said["headline"] == next_pass.NO_SURFACE
    assert "Holes and thin parts: this pass made no surface." in said["cannot_tell"]


def test_photographs_added_since_are_said():
    said = next_pass.block(seen(added=12))
    assert said["added"] == "12 photographs added since this pass. A full pass will count them."


def test_the_size_is_a_note_and_not_a_thing():
    said = next_pass.block(seen(size="unknown"))
    assert said["things"] == []
    assert said["note"] == (
        "While you are there, measure one distance with a tape: it gives the model its size."
    )


def test_the_preview_speaks_after_the_pass_and_is_named():
    gap = {
        "id": "g1",
        "kind": "far",
        "score": 0.5,
        "status": {"state": "open"},
        "text": {"title": "Move closer to this", "instruction": "2 photos.", "why": "Rough."},
        "place": {"from": {"run_id": RUN, "photo_id": "002.jpg"}},
    }
    advice = [
        {"id": "tilt", "do": "x", "why": "y"},
        {"id": "height", "do": "Walk it again lower.", "why": "Holes."},
        {"id": "far", "do": "Move within 2 m.", "why": "Rough."},
    ]
    said = next_pass.block(seen(thin=[[1.0, 4.0, 1.5]], gaps=[gap], advice=advice))
    assert kinds(said) == ["thin", "preview", "preview"]
    assert ids(said)[1:] == ["preview:g1", "preview:height"]
    preview = said["things"][1]
    assert preview["do"] == "Move closer to this. 2 photos."
    assert preview["where"] == "From the live preview, not the full pass."
    assert preview["gap_id"] == "g1"
    assert preview["picture"] == {"run_id": RUN, "photo_id": "002.jpg", "turn": 0, "mark": None}


def test_a_second_pass_says_what_was_fixed_what_stayed_and_what_is_new():
    before = seen(
        20,
        unplaced=(8, 9, 10),
        name="full-a",
        thin=[[1.0, 4.0, 1.5], [3.0, 4.0, 1.5]],
    )
    # The stretch now places, six new photographs look at the first place, the second stays thin,
    # and a part off the mesh appears.
    after = seen(26, thin=[[3.0, 4.0, 1.5]], off=[[5.0, 4.0, 0.0]])
    after.cameras[20:] = [camera(n, x=1.0, z=1.5 + 0.1 * (n - 23)) for n in range(20, 26)]
    said = next_pass.block(after, before, fit=next_pass.SAME_FRAME)
    assert said["change"] == "Since the pass before: +9 placed, 2 of 3 places fixed."
    stayed, fresh = said["things"]
    first = next_pass.block(before)["things"]
    assert (stayed["state"], stayed["id"], stayed["number"]) == (
        "open",
        first[1]["id"],
        first[1]["number"],
    )
    assert fresh["state"] == "new" and fresh["id"].startswith("off:")
    assert [(f["id"], f["number"], f["state"]) for f in said["fixed"]] == [
        (first[0]["id"], 1, "fixed"),
        (first[2]["id"], 3, "fixed"),
    ]
    assert fresh["number"] == 4


def test_a_place_no_new_photograph_looks_at_is_not_called_fixed():
    before = seen(name="full-a", thin=[[1.0, 4.0, 1.5]])
    said = next_pass.block(seen(), before, fit=next_pass.SAME_FRAME)
    assert said["change"] == (
        "Since the pass before: as many placed as before, 1 place cannot be compared."
    )


def test_passes_in_different_frames_compare_counts_and_not_places():
    before = seen(18, name="full-a", thin=[[1.0, 4.0, 1.5]])
    said = next_pass.block(seen(20, thin=[[9.0, 4.0, 1.5]]), before, fit=None)
    assert said["change"] == "Since the pass before: +2 placed, 1 place cannot be compared."
    assert said["things"][0]["state"] == "new"


def test_passes_of_other_photographs_cannot_be_compared():
    other = Seen(name="full-a", given=[("run-z", "1.jpg")], placed=1, photos=1)
    said = next_pass.block(seen(), other, fit=None)
    assert said["change"] == "This pass cannot be compared with the one before."


def test_a_photograph_still_not_placed_is_the_same_thing():
    before = seen(20, unplaced=(8, 9, 10), name="full-a")
    said = next_pass.block(seen(30, unplaced=(8, 9, 10)), before, fit=next_pass.SAME_FRAME)
    assert said["change"] == "Since the pass before: +10 placed, 0 of 1 place fixed."
    assert said["things"][0]["state"] == "open"


def test_a_phone_photograph_is_turned_as_it_was_held():
    held = [camera(n, x=n * 0.2) for n in range(10)]
    for c in held:
        # Turned a quarter: image right is down in the world.
        c["rotation"] = [[0, 1, 0], [0, 0, 1], [1, 0, 0]]
    said = next_pass.block(
        seen(10, thin=[[1.0, 4.0, 1.5]], cameras=held, sensor_frame={key(n) for n in range(10)})
    )
    assert said["things"][0]["picture"]["turn"] in (90, 270)


def ground(count: int = 200) -> list[list[float]]:
    """Sparse points four units ahead of the row of cameras."""
    return [[(n % 40) * 0.1, 4.0, 1.0 + (n % 7) * 0.1, 10, 20, 30] for n in range(count)]


def test_a_place_far_behind_the_subject_is_nothing_to_do():
    said = next_pass.block(seen(points=ground(), thin=[[1.0, 60.0, 1.5], [1.0, 4.0, 1.5]]))
    assert [t["place"]["centre"] for t in said["things"]] == [[1.0, 4.0, 1.5]]


def test_a_place_says_who_sees_it_and_suggests_a_step_to_either_side():
    [thing] = next_pass.block(seen(thin=[[1.0, 4.0, 1.5]]))["things"]
    assert thing["source"] == "pass" and thing["id"].startswith("thin:run-a/")
    assert 0 < len(thing["seen_by"]) <= 6
    left, right = thing["stand"]
    assert left["suggested"] and left["toward"] == [1.0, 4.0, 1.5]
    assert left["position"][0] != right["position"][0]
    assert math.isclose(math.dist(left["position"], left["toward"]), 4.0, abs_tol=0.01)
    assert next_pass.block(seen(thin=[[1.0, 4.0, 1.5]], up=False))["things"][0]["stand"] == []


def test_a_preview_place_is_brought_into_the_passs_frame_or_left_out():
    gap = {
        "id": "g1",
        "score": 1.0,
        "text": {"title": "Move closer"},
        "region": {"centre": [0.5, 2.0, 0.75], "radius": 0.2},
        "viewpoints": [{"position": [0.5, 0.0, 0.75]}],
    }
    twice = next_pass.SAME_FRAME | {"scale": 2.0}
    [thing] = next_pass.block(seen(gaps=[gap], preview_fit=twice))["things"]
    assert thing["place"] == {"centre": [1.0, 4.0, 1.5], "radius": 0.4}
    assert thing["stand"][0]["position"] == [1.0, 0.0, 1.5]
    [thing] = next_pass.block(seen(gaps=[gap]))["things"]
    assert thing["place"] is None and thing["stand"] == []
    far = gap | {"region": {"centre": [0.5, 60.0, 0.75], "radius": 0.2}}
    assert next_pass.block(seen(points=ground(), gaps=[far], preview_fit=twice))["things"] == []


def test_the_map_is_thinned_and_seen_from_above():
    found = next_pass.plan_map(seen(points=ground(10_000)))
    assert len(found["cameras"]) == 20 and len(found["cameras"][0]) == 2
    assert 2000 < len(found["points"]) <= next_pass.MAP_POINTS
    assert found["points"][0] == [0.0, 4.0, 10, 20, 30]
    assert next_pass.plan_map(seen(up=False)) is None
