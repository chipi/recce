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
    assert said["cannot_tell"] == [next_pass.NO_ROUGH, next_pass.NEVER_SEEN]
    assert said["change"] is None


def test_a_poor_pass_of_photographs_alone_ranks_what_harms_most_first():
    said = next_pass.block(poor())
    assert said["headline"] is None and said["top"] == 3
    # The two thin places are one task with two places.
    assert kinds(said) == ["tilt", "missed", "thin", "off"]
    assert [t["number"] for t in said["things"]] == [1, 2, 3, 4]
    tilt, missed, thin = said["things"][:3]
    assert tilt["do"] == "Go round once more with the camera tilted 20 to 30 degrees."
    assert tilt["picture"] is None and tilt["where"] == "This is about the whole set."
    assert missed["do"] == (
        "Shoot here again in small steps, 8 to 10 photographs. Hold still for each."
    )
    assert missed["why"] == "5 photographs here were not placed: they look blurred."
    assert missed["picture"] == {"run_id": RUN, "photo_id": "007.jpg", "turn": 0, "mark": None}
    assert missed["where"] == "The picture was taken just before them."
    assert thin["do"] == "Take 6 to 8 photographs of each circled part, from two heights."
    assert thin["why"] == "Too few photographs see them."
    assert [p["place"]["centre"] for p in thin["places"]] == [[1.0, 4.0, 1.5], [3.0, 4.0, 1.5]]
    assert thin["place"] == thin["places"][0]["place"]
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
    assert next_pass.NO_HOLES in said["cannot_tell"]


def test_photographs_added_since_are_said():
    said = next_pass.block(seen(added=12))
    assert said["added"] == "12 photographs added since this pass. A full pass will count them."


def test_the_size_is_a_note_and_not_a_thing():
    said = next_pass.block(seen(size="unknown"))
    assert said["things"] == []
    assert said["note"] == (
        "While you are there, measure one distance with a tape: it gives the model its size."
    )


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
    assert [t["id"].split(":")[0] for t in first] == ["thin", "missed"]
    assert (stayed["state"], stayed["number"]) == ("open", first[0]["number"])
    assert stayed["do"] == "Take 6 to 8 photographs of the circled part, from two heights."
    assert fresh["state"] == "new" and fresh["id"].startswith("off:")
    # A task with a place still open is not fixed, whatever became of its other places.
    assert [(f["id"], f["number"], f["state"]) for f in said["fixed"]] == [
        (first[1]["id"], 2, "fixed")
    ]
    assert fresh["number"] == 3


def test_a_fixed_place_is_told_where_it_lies_in_this_passes_frame():
    before = seen(20, name="full-a", thin=[[1.0, 4.0, 1.5]])
    after = seen(26)
    after.cameras[20:] = [camera(n, x=1.0, z=1.5 + 0.1 * (n - 23)) for n in range(20, 26)]
    was = next_pass.block(before)["things"][0]["place"]
    said = next_pass.block(after, before, fit=next_pass.SAME_FRAME)
    assert [p["place"] for p in said["fixed"][0]["places"]] == [was]


def rough_place(x: float, z: float = 1.5, why: str = "few", photo: int = 5, views: int = 2) -> dict:
    return {
        "centre": [x, 4.0, z],
        "radius": 0.8,
        "views": views,
        "angle": 4,
        "why": why,
        "photo": key(photo),
    }


def test_the_rough_surfaces_places_are_the_advice_and_the_coachs_thin_ones_are_not():
    said = next_pass.block(seen(rough=[rough_place(1.0)], thin=[[3.0, 4.0, 1.5]]))
    [thing] = said["things"]
    assert thing["do"] == "Take 6 to 8 photographs of the circled part, from two heights."
    assert thing["why"] == "Only 2 photographs see it."
    assert thing["where"] == "The circle marks the part."
    assert thing["picture"]["photo_id"] == "005.jpg" and thing["picture"]["mark"]
    assert thing["place"] == {"centre": [1.0, 4.0, 1.5], "radius": 0.8}
    assert len(thing["stand"]) == 2
    assert said["headline"] is None and said["cannot_tell"] == [next_pass.NEVER_SEEN]


def test_places_with_one_sentence_are_one_task_and_one_side_is_another():
    places = [
        rough_place(1.0),
        rough_place(2.0, why="one-side", views=9),
        rough_place(3.0, views=3),
    ]
    said = next_pass.block(seen(rough=places))
    few, side = said["things"]
    assert few["why"] == "Few photographs see them." and len(few["places"]) == 2
    assert few["where"] == "The circles mark the parts."
    assert side["do"] == (
        "Photograph the circled part again from several steps to each side, more the farther it"
        " is, 4 to 6 photographs."
    )
    assert side["why"] == (
        "All its photographs were taken from almost the same direction, so its depth can come out"
        " wrong."
    )


def test_a_part_high_above_the_cameras_is_said_to_be_high():
    said = next_pass.block(seen(points=ground(), rough=[rough_place(1.0, z=4.0)]))
    [thing] = said["things"]
    assert thing["do"].startswith("Tilt up or step back")
    assert thing["where"].endswith("It is high up, above where you photographed from.")


def test_a_place_whose_picture_does_not_hold_it_names_one_that_is_near():
    said = next_pass.block(seen(rough=[rough_place(1.0, z=60.0, photo=2)], cameras=row(6)))
    [thing] = said["things"]
    assert thing["picture"] == {"run_id": RUN, "photo_id": "002.jpg", "turn": 0, "mark": None}
    assert thing["where"] == "The part is just outside this picture."


def test_a_handful_of_a_large_set_not_placed_is_no_task():
    assert next_pass.block(seen(228, unplaced=(4, 90)))["things"] == []
    assert next_pass.block(seen(400, unplaced=(3, 4, 5)))["things"] == []
    assert kinds(next_pass.block(seen(400, unplaced=range(30, 36)))) == ["missed"]


def test_places_rank_above_what_did_not_fit():
    said = next_pass.block(seen(40, unplaced=(3, 11, 30), rough=[rough_place(1.0)]))
    assert kinds(said) == ["thin", "scattered"]


def test_a_pass_without_a_rough_surface_says_so():
    said = next_pass.block(seen())
    assert said["cannot_tell"] == [next_pass.NO_ROUGH, next_pass.NEVER_SEEN]
    assert said["headline"] == next_pass.NOTHING


def test_a_rough_surface_is_enough_to_say_nothing_is_needed():
    said = next_pass.block(seen(surface=False, rough=[]))
    assert said["headline"] == next_pass.NOTHING
    assert said["cannot_tell"] == [next_pass.NEVER_SEEN]


def test_nothing_is_not_said_while_the_pass_is_still_being_read():
    said = next_pass.block(seen(rough=[], unread=True))
    assert said["headline"] == next_pass.READING


def test_a_pass_still_being_read_is_not_said_to_have_no_surface():
    said = next_pass.block(seen(surface=False, unread=True))
    assert next_pass.NO_HOLES not in said["cannot_tell"]
    before = seen(name="full-a", off=[[1.0, 4.0, 1.5]])
    said = next_pass.block(seen(30, unread=True), before, fit=next_pass.SAME_FRAME)
    assert said["fixed"] == [] and "1 place cannot be compared" in said["change"]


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


def test_the_map_is_thinned_and_seen_from_above():
    found = next_pass.plan_map(seen(points=ground(10_000)))
    assert len(found["cameras"]) == 20 and len(found["cameras"][0]) == 2
    assert 2000 < len(found["points"]) <= next_pass.MAP_POINTS
    assert found["points"][0] == [0.0, 4.0, 10, 20, 30]
    assert next_pass.plan_map(seen(up=False)) is None


def test_a_part_few_photographs_see_comes_before_one_seen_from_one_direction():
    said = next_pass.block(
        seen(rough=[rough_place(1.0, why="one-side", views=9), rough_place(3.0)])
    )
    assert [t["why"].split()[0] for t in said["things"]] == ["Only", "All"]


def round_camera(n: int, angle: float, radius: float = 4.0) -> dict:
    """A camera on a circle round the origin, level, that looks at its middle."""
    a = math.radians(angle)
    return camera(n, x=radius * math.cos(a), y=radius * math.sin(a)) | {
        "rotation": [
            [-math.sin(a), 0, -math.cos(a)],
            [math.cos(a), 0, -math.sin(a)],
            [0, -1, 0],
        ]
    }


def middle(count: int = 200) -> list[list[float]]:
    """Sparse points of a subject at the origin."""
    return [[(n % 10) * 0.1 - 0.45, (n % 7) * 0.1 - 0.3, 1.0 + (n % 5) * 0.1, 1, 2, 3]
            for n in range(count)]  # fmt: skip


def walked(angles, **more) -> Seen:
    """A pass of photographs taken on a circle at these angles."""
    cameras = [round_camera(n, a) for n, a in enumerate(angles)]
    fields = {"cameras": cameras, "points": middle()}
    return seen(len(cameras), **(fields | more))


def side_thing(block: dict) -> dict:
    [thing] = [t for t in block["things"] if t.get("kind") == "side"]
    return thing


def test_a_side_never_photographed_is_offered_with_what_a_drawing_needs():
    said = next_pass.block(walked(range(0, 241, 12)))
    thing = side_thing(said)
    assert thing["id"] == "side:run-a/020.jpg"
    assert thing["do"] == (
        "You have not photographed it from this side. If you can get there, take 9 to 11"
        " photographs in small steps."
    )
    assert thing["why"] == "No photograph was taken from about 120 degrees of the circle round it."
    assert thing["where"] == (
        "The side is between photograph 21 and photograph 1. The picture is photograph 21."
    )
    arc = thing["arc"]
    assert arc["centre"] == [0.0, 0.0, 1.5] and arc["radius"] == 4.0
    assert (arc["from_deg"], arc["to_deg"], arc["mid"]) == (240.0, 360.0, 300.0)
    assert [(p["photo_id"], p["number"]) for p in thing["between"]] == [
        ("020.jpg", 21),
        ("000.jpg", 1),
    ]
    assert len(thing["stand"]) == 9 and all(s["suggested"] for s in thing["stand"])
    at = [
        math.degrees(math.atan2(s["position"][1], s["position"][0])) % 360 for s in thing["stand"]
    ]
    assert at == sorted(at) and 240 < at[0] < at[-1] < 360
    assert all(
        math.isclose(math.hypot(*s["position"][:2]), 4, abs_tol=0.01) for s in thing["stand"]
    )
    assert thing["stand"][0]["toward"] == arc["centre"]
    assert thing["place"] is None and thing["picture"]["photo_id"] == "020.jpg"
    assert thing["places"][0]["stand"] == thing["stand"]
    assert said["headline"] is None
    assert next_pass.NEVER_SEEN not in said["cannot_tell"]  # the task beside it does tell


def test_a_wide_gap_ranks_above_thin_parts_and_a_narrow_one_below():
    thin = [{"centre": [0.0, 0.0, 1.5], "radius": 0.5, "views": 2, "angle": 4, "why": "few",
             "photo": key(0)}]  # fmt: skip
    wide = next_pass.block(walked(range(0, 241, 12), rough=thin))
    assert kinds(wide) == ["side", "thin"]
    narrow = next_pass.block(walked(range(0, 281, 10), rough=thin))
    assert kinds(narrow) == ["thin", "side"]


def test_something_standing_in_the_gap_is_said_and_ranks_lower():
    wall = [
        [3.5 * math.cos(math.radians(a)), 3.5 * math.sin(math.radians(a)), 1.5 + z, 1, 2, 3]
        for a in range(250, 351, 2)
        for z in (0.0, 0.3, 0.6)
    ]
    thin = [{"centre": [0.0, 0.0, 1.5], "radius": 0.5, "views": 2, "angle": 4, "why": "few",
             "photo": key(0)}]  # fmt: skip
    said = next_pass.block(walked(range(0, 241, 12), points=middle() + wall, rough=thin))
    assert kinds(said) == ["thin", "side"]
    assert side_thing(said)["do"] == (
        "You have not photographed it from this side. Something seems to stand there. If you can"
        " still get there, take 9 to 11 photographs in small steps."
    )


def test_no_side_is_claimed_where_photographs_were_left_unplaced_or_up_is_unknown():
    assert next_pass.block(walked(range(0, 241, 12), up=False))["things"] == []
    lost = walked(range(0, 241, 12))
    lost.given += [key(n) for n in range(100, 103)]
    lost.missing = {key(n): "Looks blurred" for n in range(100, 103)}
    assert "side" not in kinds(next_pass.block(lost))
    assert "side" not in kinds(next_pass.block(walked(range(0, 241, 12), pieces=2)))


def test_a_side_since_photographed_is_fixed():
    before = walked(range(0, 241, 12), name="full-a")
    after = walked(range(0, 360, 12))
    said = next_pass.block(after, before, fit=next_pass.SAME_FRAME)
    assert said["things"] == []
    [fixed] = said["fixed"]
    assert fixed["id"] == "side:run-a/020.jpg" and fixed["number"] == 1
    assert said["change"] == "Since the pass before: +9 placed, 1 of 1 place fixed."


def test_a_side_still_open_keeps_its_name_and_number():
    before = walked(range(0, 241, 12), name="full-a")
    said = next_pass.block(walked(range(0, 265, 12)), before, fit=next_pass.SAME_FRAME)
    thing = side_thing(said)
    assert (thing["id"], thing["number"], thing["state"]) == ("side:run-a/020.jpg", 1, "open")
    assert said["fixed"] == [] and "0 of 1 place fixed" in said["change"]


def test_a_side_of_a_pass_in_another_frame_cannot_be_compared():
    before = walked(range(0, 241, 12), name="full-a")
    said = next_pass.block(walked(range(0, 360, 12)), before, fit=None)
    assert said["fixed"] == [] and "1 place cannot be compared" in said["change"]


def test_a_side_is_compared_through_the_way_between_the_frames():
    before = walked(range(0, 241, 12), name="full-a")
    quarter = {
        "scale": 1.0,
        "rotation": [[0, -1, 0], [1, 0, 0], [0, 0, 1]],
        "translation": [0, 0, 0],
    }
    said = next_pass.block(walked([a + 90 for a in range(0, 360, 12)]), before, fit=quarter)
    assert [f["id"] for f in said["fixed"]] == ["side:run-a/020.jpg"]


def test_too_few_photographs_with_no_place_to_name_is_one_thing_about_the_whole_set():
    said = next_pass.block(seen(rough=[], too_few=True))
    [thing] = said["things"]
    assert thing["id"] == "too-few" and said["headline"] is None
    assert thing["do"] == "Go round twice more, once lower and once higher."
    assert thing["why"] == "Too few photographs see much of it."


def test_a_place_that_is_named_already_says_that_photographs_are_too_few():
    assert kinds(next_pass.block(seen(rough=[rough_place(3.0)], too_few=True))) == ["thin"]
    assert kinds(next_pass.block(seen(thin=[[1.0, 4.0, 1.5]], too_few=True))) == ["thin"]


def test_too_few_still_to_do_keeps_its_number():
    before = seen(rough=[], too_few=True, name="full-a")
    said = next_pass.block(seen(rough=[], too_few=True), before, None)
    assert [(t["number"], t["state"]) for t in said["things"]] == [(1, "open")]


def test_nothing_is_not_said_of_a_pass_older_than_its_photographs():
    said = next_pass.block(seen(added=2))
    assert said["things"] == [] and said["headline"] is None and said["added"]
