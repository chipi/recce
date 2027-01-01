"""datasheet/full: the datasheet of a full pass (RC-03 §5.2), from the mesh and the preview."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from recon import gps, pass_outcome
from recon.capture_set import YUP_TO_ZUP

from . import memory, mesh_size

STATEMENTS = {
    "metric": "In metres, from exact poses.",
    "metric-from-priors": (
        "Metres from the device's own pose estimates; not checked against a reference."
    ),
    "scaled-by-markers": "Sized from references in the scene.",
    "arbitrary": "Size unknown.",
}


def _sha256(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


_SOURCE_LIMIT = {
    True: "Built from the photographs alone: the size is unknown until a known distance or a "
    "marker sets it, and surfaces without texture are missing.",
    False: "The mesh is fused from the phone's depth maps; where depth was missing or low "
    "confidence the surface is absent.",
}


def _surface(inputs: dict[str, Path]) -> mesh_size.Size:
    """The fused surface, or without depth the dense mesh, z-up as the stated frame is: the PLY
    is already, a product GLB is y-up (recon.export)."""
    if "mesh_ply" in inputs:
        return mesh_size.of_ply(inputs["mesh_ply"])
    if "mesh_dense_glb" in inputs:
        return mesh_size.of_glb(inputs["mesh_dense_glb"], np.array(YUP_TO_ZUP))
    return mesh_size.Size()


UP_NOT_CHECKED = (
    "Whether the dense mesh stands the right way up was not checked: there was no point cloud to"
    " hold it against."
)


def _scale_and_limits(
    from_photos: bool, sfm: dict, snapshot: dict, surface: bool = True
) -> tuple[str, list[str]]:
    """The scale state, and the limits a reader is told about the size and the source."""
    if from_photos and "scale" in sfm:
        state = sfm["scale"]
    else:
        # A model built at the device's poses (no scale of its own) is in the device's metres.
        state = snapshot.get("scale_state", "arbitrary")
    by_markers = sfm.get("markers") if state == "scaled-by-markers" else None
    by_gps = state == "metric-from-priors" and bool(sfm.get("gps"))
    source = _SOURCE_LIMIT[from_photos]
    if by_gps:
        source = "Built from the photographs alone, sized by the GPS in their files; surfaces "
        source += "without texture are missing."
    elif from_photos and state.startswith("metric"):
        source = "Built from the photographs at the device's poses; surfaces without texture "
        source += "are missing."
    if by_markers:
        source = "Built from the photographs alone, sized by printed markers; surfaces without "
        source += "texture are missing."
    if not surface:
        source = source.replace("surfaces without texture are missing", "no surface was made")
    limits = ["Coverage was not computed in this pass.", source]
    if by_markers and by_markers.get("dropped"):
        limits.append(f"Left out of the size: {', '.join(by_markers['dropped'])}.")
    if refused := sfm.get("marker_check"):
        limits.append(
            "The printed markers were not used for the size, because they do not agree:"
            f" {'; '.join(refused['disagreeing'])}. Print at 100%, lay each sheet flat and do not"
            " move it while photographing."
        )
    if not by_markers:
        limits.append("No accuracy check: no reference or check points were given.")
    return state, limits


def _unjudged(flights: dict) -> list[str]:
    """Whose GPS the fit by flights did without: those with no time, and those of a flight that
    could not be judged by itself."""
    untimed = flights.get("untimed", 0)
    other = flights.get("not_judged", 0) - untimed
    said = []
    if untimed:
        said.append(
            f"{_count(untimed)} {'says' if untimed == 1 else 'say'} no time of capture, so"
            f" {'its' if untimed == 1 else 'their'} flight is not known;"
            f" {'its' if untimed == 1 else 'their'} GPS was left out of the fit."
        )
    if other:
        said.append(
            f"{_count(other)} {'was' if other == 1 else 'were'} taken in a flight that could not"
            f" be judged by itself; the GPS of {'that photograph' if other == 1 else 'those'} was"
            " left out of the fit."
        )
    return said


def _gps_limits(sfm: dict, state: str) -> list[str]:
    """What the GPS in the photographs' files did and did not do (recon.gps)."""
    found = sfm.get("gps")
    if not found:
        return []
    if not found["usable"]:
        return [found["statement"]]
    limits = []
    limits += _unjudged(found.get("flights") or {})
    unjudged = (found.get("flights") or {}).get("not_judged", 0)
    if (left := len(found.get("left_out") or []) - unjudged) > 0:
        # Precise positions that did not correct the solve: a bent model misses good ones too.
        left_as_solved = (sfm.get("positions") or {}).get("applied") is False
        limits.append(
            f"{_count(left)}: GPS and camera as solved stand far apart, so"
            f" {'its' if left == 1 else 'their'} GPS was left out of the size; a bent model or a"
            " wrong position can cause this."
            if left_as_solved
            else f"{_count(left)} had a GPS position that does not fit where the pictures put"
            f" {'it' if left == 1 else 'them'}; left out of the fit."
        )
    if not found.get("up_applied"):
        limits.append(
            "The photographs were taken along a nearly straight line: GPS does not say which way"
            " is up or north."
        )
    # Under `metric-from-priors` the statement says it.
    if state != "metric-from-priors" and (said := gps.jumped(found)):
        limits.append(said)
    if state == "scaled-by-markers":
        over = found["over_markers"]
        what = "GPS gives up and north, and " if found.get("up_applied") else ""
        limits.append(
            f"{what}the markers give the size. The size GPS alone would give is"
            f" {abs(over) * 100:.1f}% {'larger' if over > 0 else 'smaller'}."
        )
    return limits


BEND_RISK = (
    "These photographs look straight down from about one height. The model may then be bent,"
    " higher or lower in the middle than at the edges, and the photographs alone cannot show it."
    " Some photographs taken at an angle help. So does measuring a few points on the ground to"
    " check the model against. With a drone, precise (RTK) GPS helps too."
)


def _position_limits(sfm: dict) -> list[str]:
    """What precise positions did to the solve, and whether a flight may be bent (ADR-0061)."""
    said = (sfm.get("positions") or {}).get("statement")
    return ([said] if said else []) + ([BEND_RISK] if sfm.get("bend_risk") else [])


def _untested(focal: dict) -> bool:
    """Neither re-fit of the focal length's test gave a result (ADR-0015)."""
    return focal.get("refits_failed") == 2


def _weakened(statement: str, state: str, focal: dict) -> str:
    """A size along the surface can hold while depths and heights, which follow the focal length,
    do not."""
    if state == "arbitrary" or focal.get("state") != "undetermined":
        return statement
    rest = "may not" if _untested(focal) else "do not"
    return f"{statement} Lengths along the surface may hold; heights and depths {rest}."


def _underwater(params: dict, sfm: dict) -> bool:
    workflow = str((params.get("workflow") or {}).get("id", ""))
    return bool(sfm.get("port")) or workflow.startswith("uw-")


def _focal(sfm: dict, underwater: bool) -> dict:
    """The datasheet's `focal`. Under water the file's focal length is the in-air one, so holding
    it determines nothing unless the port is known."""
    focal = dict(sfm.get("focal") or {})
    if underwater and focal.get("state") == "from-prior" and focal.get("port") is None:
        focal["state"] = "undetermined"
    return focal


_LENS_WORDS = {"fisheye": "a fisheye lens", "normal": "a normal lens"}


def _other_won(sfm: dict, camera: dict, unguided: str) -> str:
    """The other lens type placed a poor pass better (ADR-0056)."""
    tried, name = sfm["lens"], camera.get("camera")
    subject = f"The camera is a {name}" if name else "A camera is not named by its files"
    second = "fisheye" if "FISHEYE" in str(camera.get("model")) else "normal"
    first = "normal" if second == "fisheye" else "fisheye"
    before, after = tried["first_placed"], tried["placed"]
    photos = sfm.get("photos")
    close = abs(after - before) <= pass_outcome.NEAR_TIE_SHARE * (photos or 0)
    how = (
        f"placed about as many ({after}) and fits the pictures more closely"
        if close
        else f"placed {after}"
    )
    return (
        f"{subject}: only {before} of {photos} photographs could be placed with"
        f" {_LENS_WORDS[first]}, so {_LENS_WORDS[second]} was tried too, which {how}; that result"
        f" is kept{unguided}."
    )


# What `chosen_by` says of photographs that name no camera (recon.sfm, ADR-0057).
_SAME_SIZE = "same size as a known camera"


def _borrowed_lens(camera: dict) -> str:
    known = camera.get("same_size_as")
    return (
        f"{camera['images']} photographs whose files name no camera are the size of those of"
        f" {f'the {known}' if known else 'another camera'}: they were started with its lens model"
        " and focal length, as a camera of their own."
    )


def _guessed_lens(sfm: dict) -> list[str]:
    """What became of a lens type the files did not state: a fisheye taken from the maker's name
    that held, cameras the live preview had tried as normal lenses first, or cameras that were
    placed only as the other type."""
    cameras = sfm.get("cameras")
    cameras = cameras if isinstance(cameras, list) else []
    unguided = (
        ", without the second search for matches"
        if (sfm.get("matching") or {}).get("guided")
        else ""
    )
    preview = sfm.get("preview") or {}
    count = preview.get("in_pieces") or preview.get("placed")
    saw = f"the live preview placed {count} of {preview.get('photos')} photographs"
    tried = sfm.get("lens") or {}
    previewed = tried.get("first_chosen_by") == "live preview"
    # The other type was tried because the first placed too little (ADR-0056).
    kept_first = tried.get("kept_first") is True
    poor_first = "placed" in tried
    found = [_borrowed_lens(c) for c in cameras if c.get("chosen_by") == _SAME_SIZE]
    for camera in cameras:
        name = camera.get("camera")
        if camera.get("chosen_by") == "live preview":
            found.append(
                f"The camera is a {name}, a fisheye by its maker's name, but was tried as a normal"
                f" lens first, because {saw} as one."
            )
        elif camera.get("chosen_by") == "camera maker" and not kept_first:
            found.append(
                f"The lens is treated as a fisheye because the camera is a {name}: if its"
                " pictures are straightened this is wrong; set Lens to Normal."
            )
        elif camera.get("chosen_by") != "second try":
            continue
        elif poor_first:
            found.append(_other_won(sfm, camera, unguided))
        elif previewed:
            found.append(
                f"The camera is a {name}: {saw} as a normal lens, so that was tried first, but the"
                " pass could not place them that way and placed them as a"
                f" fisheye{unguided}."
            )
        elif "FISHEYE" in str(camera.get("model")):
            found.append(
                f"The files of {f'the {name}' if name else 'a camera they do not name'} state no"
                " focal length: the photographs could not be placed with a normal lens there, and"
                f" were placed as a fisheye{unguided}."
            )
        else:
            found.append(
                f"The camera is a {name}, taken for a fisheye by its maker's name: the"
                " photographs could not be placed that way, and were placed as a normal"
                f" lens{unguided}."
            )
    if kept_first:
        kept, other = tried["tried"]
        found.append(
            f"Only {tried['first_placed']} of {sfm.get('photos')} photographs were placed, so the"
            f" other lens type was tried too: as {_LENS_WORDS[other]} it placed"
            f" {tried['second_placed']}, no"
            f" better, and the {kept} result is kept."
        )
    guess_held = any(c.get("chosen_by") == "camera maker" for c in cameras)
    if guess_held and preview.get("sent") is False:
        found.append(
            "The lens type rests on the maker's name alone."
            if preview.get("why") == "no preview"
            else "The live preview did not confirm the lens type taken from the maker's name: no"
            " result of it went with this pass."
        )
    return list(dict.fromkeys(found))


def _focal_limits(focal: dict) -> list[str]:
    """What is said of a focal length the photographs do not fix."""
    state, untested = focal.get("state"), _untested(focal)
    if state == "from-prior":
        if untested:
            return [
                "The focal length is taken from the camera's file. The photographs' test of it"
                " could not be completed, so it is not known whether they hold it: a wrong value"
                " there changes depths and heights by the same share."
            ]
        return [
            "The focal length is taken from the camera's file, because these photographs cannot"
            " check it: a wrong value there changes depths and heights by the same share."
        ]
    if state != "undetermined":
        return []
    if untested:
        advice = (
            " These photographs all look the same way: add photographs tilted 20 to 30 degrees."
            if focal.get("parallel_views")
            else ""
        )
        return [
            "The photographs' test of the focal length could not be completed, so it is not known"
            f" whether they hold it: depths and heights may be off by tens of percent.{advice}"
        ]
    why, add = (
        (
            "These photographs all look the same way",
            "Add photographs tilted 20 to 30 degrees.",
        )
        if focal.get("parallel_views")
        else (
            "These photographs do not show how long the lens is",
            "Add photographs that look at the subject from other angles.",
        )
    )
    return [
        f"{why}, so the focal length and with it depths and heights are not determined: they"
        f" may be off by tens of percent. {add}"
    ]


def _lens_limits(sfm: dict, focal: dict, underwater: bool) -> list[str]:
    limits = _guessed_lens(sfm)
    limits += _focal_limits(focal)
    if underwater:
        limits.append(
            "Refraction at the housing's port is not modelled: lengths may be off by a few"
            " percent, more toward the frame's edges."
        )
    if spot := sfm.get("one_spot"):
        limits.append(
            f"{_count(len(spot))} {'was' if len(spot) == 1 else 'were'} taken from one spot: what"
            " only they see has no reliable depth."
        )
    if lost := sfm.get("view_lost_deg"):
        limits.append(
            f"Straightening the wide lens cut {lost:.0f} degrees off the width of each"
            " photograph's view."
        )
    if kept := sfm.get("detail_kept"):
        limits.append(
            "Straightening the wide lens left the middle of each photograph with"
            f" {kept:.0%} of its detail in the mesh and the splat."
        )
    if sfm.get("video_frames"):
        limits.append(
            "Frames from video are read line by line while the camera moves: fine detail may be"
            " bent."
        )
    if sfm.get("video_unnamed"):
        limits.append(
            "A video does not name its camera, so it was read as a normal lens. With a very wide"
            " lens the shape is bent."
        )
    return limits


# A scene this many times the marker length is told what a small error there does to it. A first
# guess.
MUCH_LARGER = 10


def _leverage(markers: dict, extent_m: float) -> str:
    from recon import markers as sheet

    by_bar = markers.get("from") == "bars"
    mm = sheet.BAR_MM if by_bar else sheet.SIDE_MM
    times = extent_m * 1000 / mm
    if times < MUCH_LARGER:
        return ""
    times = float(f"{times:.2g}")
    cm = times / 10
    across = f"{cm:.2g} cm" if cm < 100 else f"{cm / 100:.2g} m"
    what = "between the two markers" if by_bar else "of a marker's side"
    return (
        f" A small marker sizes a large scene less surely: this model is about {times:.0f} times"
        f" the {mm / 10:g} cm {what}, so 1 mm wrong there is {across} across the model. Measure"
        " one long distance to check it."
    )


def _statement(state: str, sfm: dict, extent_m: float = 0.0) -> str:
    """The scale in one sentence. A size from markers carries what it assumes: a sheet printed at
    95% shrinks bar and sides together, and nothing in the photographs can tell."""
    if state == "metric-from-priors" and (sfm.get("gps") or {}).get("usable"):
        return gps.statement(sfm["gps"]) or sfm["gps"]["statement"]
    markers = sfm.get("markers") if state == "scaled-by-markers" else None
    if not markers or markers.get("check") is None:
        return STATEMENTS.get(state, "Size unknown.")
    count = markers["markers"]
    return (
        f"Sized from {count} printed {'marker' if count == 1 else 'markers'}, assuming the sheet"
        " was printed at 100% and lies flat;"
        f" {'it agrees' if count == 1 else 'they agree'} within {markers['check'] * 100:.1f}%."
        f"{_leverage(markers, extent_m)}"
    )


def _working(
    snapshot: dict, inputs: dict[str, Path], sfm: dict, texture: dict, dense: dict
) -> dict:
    """The sizes this pass worked at: the copies the Studio sent, then each stage's own."""
    working = snapshot.get("working")
    if not working:
        return {}
    found: dict[str, Any] = {k: working[k] for k in ("long_side", "jpeg_quality") if k in working}
    if "image_long_side" in sfm:
        found["sfm"] = {k: sfm[k] for k in ("image_long_side", "features")}
    if "mesh_dense_glb" in inputs and "dense" in sfm:
        found["mesh_dense"] = sfm["dense"]["mesh_dense"] | dense.get("mesh_dense", {})
    if "mesh_dense_glb" in inputs and (apart := _point_distance(inputs)) is not None:
        found["mesh_dense"] = found.get("mesh_dense", {}) | {"point_distance": apart}
    if "splat_ply" in inputs and "image_long_side" in sfm:
        own = dense.get("splat", {})
        asked = own.get("splat_resolution", memory.SPLAT_RESOLUTION)
        found["splat"] = {
            "max_resolution": min(asked, sfm["image_long_side"]),
            "steps": own.get("splat_steps", memory.SPLAT_STEPS),
        }
    if "image_scale" in texture:
        found["texture"] = {"image_scale": texture["image_scale"]}
    look = {"texture": texture.get("look_images"), "dense_and_splat": sfm.get("look_images")}
    if used := {k: v for k, v in look.items() if v}:
        found["look_images"] = used
    return found


def _built_in(state: str, frame: str) -> dict:
    """What a product's own entry states of its size and frame."""
    metric = state.startswith("metric") or state == "scaled-by-markers"
    return {"scale": state, "unit": "m" if metric else "model units", "frame": frame}


def _frames(from_photos: bool, sfm: dict, state: str) -> tuple[dict, dict]:
    """What the fused surface and what the camera model's products were each built in. A model
    that solved the photographs on their own states a `scale` or `upright` of its own; it shares
    neither with a surface fused at the phone's poses."""
    own = "scale" in sfm or "upright" in sfm
    if from_photos:
        both = _built_in(state, "the model's own" if own else "the device's")
        return both, both
    fused = _built_in(state, "the device's")
    if not own:
        return fused, fused
    return fused, _built_in(sfm.get("scale", "arbitrary"), "the model's own")


def _sfm_limits(sfm: dict) -> list[str]:
    limits = []
    if left := sfm.get("without_poses"):
        if (placed := sfm.get("without_poses_placed")) is None:
            limits.append(f"{left} photographs without phone poses were not used.")
        else:
            rest = f", {left - placed} not" if left > placed else ""
            limits.append(
                f"{left} photographs came without phone poses: {placed} were placed against the"
                f" posed ones{rest}."
            )
    upright = sfm.get("upright", {})
    if upright.get("determined") is False:
        limits.append("Orientation not determined: the model is not turned upright.")
    elif upright.get("determined") and upright.get("from"):
        limits.append(f"Which way is up is estimated from {upright['from']}, not measured.")
    if sfm.get("frame_from") == "camera orientations":
        limits.append(
            "The photographs were taken along a nearly straight line: how the model is turned"
            " comes from the phone's record of how each was held."
        )
    elif sfm.get("frame_from") == "none":
        limits.append("The model could not be placed in the phone's frame.")
    if relaxed := sfm.get("relaxed"):
        one = len(relaxed) == 1
        limits.append(
            f"{len(relaxed)} {'photograph was' if one else 'photographs were'} placed with relaxed"
            f" thresholds; {'its position is' if one else 'their positions are'} less certain."
        )
    return limits


def _guarded_limits(sfm: dict) -> list[str]:
    limits = []
    if left := sfm.get("guarded"):
        limits.append(
            f"{left} {'photograph was' if left == 1 else 'photographs were'} left out because too"
            f" few points held {'it' if left == 1 else 'them'}."
        )
    if unjudged := (sfm.get("weak") or {}).get("not_confirmed"):
        limits.append(
            f"{_count(unjudged)} {'rests' if unjudged == 1 else 'rest'} on few points and"
            f" {'was' if unjudged == 1 else 'were'} not confirmed."
        )
    if (sfm.get("matching") or {}).get("guided") is False:
        limits.append(
            "The second search for matches was left out for want of memory: fewer photographs may"
            " have been placed."
        )
    if sfm.get("sift_on_cpu"):
        limits.append(
            "Features were looked for on the processor: the graphics card's SIFT has no"
            " domain-size pooling."
        )
    return limits


def _placing_limits(sfm: dict) -> list[str]:
    """What is said of placing the cameras again, only where something was wrong (ADR-0060)."""
    state = (sfm.get("placing") or {}).get("state")
    if state == "chosen":
        return [
            "The cameras were placed three times because two tries did not agree; the one the"
            " photographs support best was kept."
        ]
    if state == "unconfirmed":
        return [
            "The cameras were placed three times and no other try agrees with the one kept, which"
            " the photographs support best: the model may be wrong."
        ]
    if state == "once":
        return [
            "The cameras were placed once: placing them again to check them would have taken too"
            " long."
        ]
    return []


def _count(n: int, what: str = "photograph") -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _pieces(models: list) -> str | None:
    """What became of the photographs that joined each other but not the model."""
    if len(models) < 2:
        return None
    largest = set(models[0].get("registered", []))
    held = [
        len(set(m["registered"]) - largest) if "registered" in m else m["images"] for m in models
    ]
    rest = [str(n) for n in held[1:]]
    others = (
        f"the other holds {rest[0]}"
        if len(rest) == 1
        else f"the others hold {', '.join(rest[:-1])} and {rest[-1]}"
    )
    return (
        f"The photographs fell into {len(models)} pieces that do not connect; the model is the"
        f" largest ({_count(models[0]['images'])}); {others}."
    )


def _placement(sfm: dict, registration: dict, limits: list[str]) -> None:
    """The share of the photographs placed and the separate pieces: every photograph left out and
    every other piece is a limit, and a share short of complete leads them (after the outcome's
    own sentence, for a poor one). Those placed with relaxed thresholds are listed."""
    if relaxed := sfm.get("relaxed"):
        registration["relaxed"] = relaxed
    photos, registered = registration["photos"], registration["registered"]
    models = sfm.get("models") if isinstance(sfm.get("models"), list) else []
    if not (sfm and photos):
        return
    if models:
        registration |= {"share": round(registered / photos, 3), "pieces": len(models)}
    apart = _pieces(models)
    if registered / photos < pass_outcome.COMPLETE_FROM:
        poor = registered < pass_outcome.POOR_BELOW * photos
        opening = "Only" if poor else f"{pass_outcome.PARTIAL_LEAD}only"
        first = (
            f"{opening} {registered} of {photos} photographs could be placed: the others did not"
            f" connect to them. The model covers what those {registered} saw."
        )
        limits.insert(0, f"{first} {apart}" if apart else first)
        return
    if left := photos - registered:
        limits.append(
            f"{left} of {_count(photos)} {'is' if left == 1 else 'are'} not in the model."
        )
    if apart:
        limits.append(apart)


def _frame(snapshot: dict, sfm: dict) -> dict:
    """The datasheet's `frame`. The preview's own frame has no up for a set without a phone's
    gravity; when the pass turned the model upright, up is +z, whatever the preview knew."""
    frame = snapshot.get("frame")
    if not isinstance(frame, dict):
        return {}
    if frame.get("up") is None and sfm.get("upright", {}).get("determined") is True:
        frame = {**frame, "up": "+z"}
    return {"frame": frame}


def _made_from(snapshot: dict) -> dict:
    """The datasheet's `inputs`: what the model was made from, by hash, and what was left out
    (RFC-0022). The Studio's list, printed as given; nothing when it sent none."""
    listed = snapshot.get("inputs")
    if not isinstance(listed, dict):
        return {}
    return {"inputs": {"photos": listed.get("photos", []), "omitted": listed.get("omitted", [])}}


SEAMS_OFF = (
    "Seam levelling is off: this release paints black patches with it. Patches of the texture may"
    " differ a little in brightness at their borders."
)


def _program(inputs: dict[str, Path], product: str, stats: str) -> dict:
    """The program that made `product`, from its stage's statistics, which come from another
    node: {name, version, source}, with `switched_off` where part of it was; {} where they do not
    say."""
    if product not in inputs or stats not in inputs:
        return {}
    try:
        stated = json.loads(inputs[stats].read_text())
        said = stated["tool"]
        name, version, source = said["name"], said["version"], said["source"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return {}

    def short(value: object) -> bool:
        return isinstance(value, str) and 0 < len(value) <= 64

    if not short(name) or not (version is None or short(version)):
        return {}
    if source not in ("tools", "path", "image"):
        return {}
    found = {"name": name, "version": version, "source": source}
    # The words are Recce's own: none of a node's reach the reader here.
    return found | ({"switched_off": SEAMS_OFF} if "switched_off" in stated else {})


def _provenance(params: dict, working: dict, sfm: dict, programs: list[dict]) -> dict:
    """How it was made: the workflow, the server and nodes, the working sizes, how photographs
    were matched, with which libraries and by which programs; those known."""
    found = {k: params.get(k) for k in ("workflow", "made_by")} | {"working": working}
    found |= {k: sfm.get(k) for k in ("matching", "versions")}
    found["programs"] = {p["name"]: p for p in programs if p}
    return {k: v for k, v in found.items() if v}


def _mesh_block(mesh: mesh_size.Size, counts: dict, fusion: dict, unit: str) -> dict:
    """The datasheet's `mesh`; a pass of a splat alone has none, and states nothing of one."""
    if not mesh.vertices:
        return {}
    return {
        "mesh": {
            "vertices": mesh.vertices,
            "triangles": mesh.triangles,
            "bbox_min": mesh.low.round(4).tolist(),
            "bbox_max": mesh.high.round(4).tolist(),
            "unit": unit,
            "depth_maps": counts.get("depth_maps"),
            "poses": fusion.get("poses"),
            "min_confidence": fusion.get("min_confidence"),
        }
    }


def _outcome(sheet: dict, sfm: dict) -> None:
    """`outcome`: the solve's, else from the registration block (the pass was built, so it is
    not `failed`). A partial or poor one says so before anything else."""
    photos, registered = (sheet["registration"][k] for k in ("photos", "registered"))
    found = sfm.get("outcome") or (pass_outcome.judge(registered, photos) if photos else None)
    if found is None:
        return
    if _untested(sheet.get("focal") or {}):
        found = pass_outcome.untested_focal(found)
    sheet["outcome"] = found
    led = sheet["limits"][0].startswith(pass_outcome.PARTIAL_LEAD)
    if found["state"] == pass_outcome.PARTIAL and not led:
        sheet["limits"].insert(0, pass_outcome.said(found))


def _point_distance(inputs: dict[str, Path]) -> float | None:
    """The `--min-point-distance` the dense mesh was built with, where its stage said it."""
    try:
        apart = json.loads(inputs["mesh_dense_stats"].read_text())["point_distance"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return apart if type(apart) in (int, float) and 0 < apart < 1000 else None


def _say_up_not_checked(inputs: dict[str, Path], limits: list[str]) -> None:
    if "mesh_dense_glb" not in inputs or "mesh_dense_stats" not in inputs:
        return
    try:
        checked = json.loads(inputs["mesh_dense_stats"].read_text())["up_checked"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return
    if checked is False:
        limits.append(UP_NOT_CHECKED)


def _dense_reduced(inputs: dict[str, Path]) -> dict:
    """Where the dense mesh was made with less detail than asked, what it was made with, from its
    stage's statistics, which come from another node."""
    if "mesh_dense_glb" not in inputs or "mesh_dense_stats" not in inputs:
        return {}
    try:
        said = json.loads(inputs["mesh_dense_stats"].read_text())
    except (ValueError, RecursionError):
        return {}
    if not isinstance(said, dict):
        return {}

    def pair(name: str) -> tuple[int, int] | None:
        found = said.get(name), said.get(f"asked_{name}")
        return found if all(type(v) is int and v > 0 for v in found) else None

    used: dict = {}
    if depth := pair("depth_side"):
        used |= {"max_resolution": depth[0], "asked_max_resolution": depth[1]}
    if faces := pair("faces"):
        used |= {"triangles": faces[0], "asked_triangles": faces[1]}
    apart = said.get("min_point_distance")
    if type(apart) in (int, float) and 0 < apart < 1000:
        used["min_point_distance"] = apart
    plan = said.get("plan")
    if isinstance(plan, dict) and plan.get("after_out_of_memory") is True:
        used["after_out_of_memory"] = True
    return used


def _say_dense_reduced(inputs: dict[str, Path], limits: list[str], working: dict) -> None:
    if not (used := _dense_reduced(inputs)):
        return
    asked = used.pop("asked_max_resolution", None)
    faces = (used["asked_triangles"], used["triangles"]) if "triangles" in used else None
    used.pop("asked_triangles", None)
    again = used.pop("after_out_of_memory", False)
    fewer = "min_point_distance" in used
    limits.append(memory.dense_reduced(used.get("max_resolution"), asked, fewer, faces, again))
    if "mesh_dense" in working:
        working["mesh_dense"] = working["mesh_dense"] | used


def _percent(share: float) -> str:
    said = share * 100
    if said < 0.05:
        return "less than 0.1%"
    return f"{said:.1f}%" if said < 10 else f"{said:.0f}%"


def _say_dense_cut(inputs: dict[str, Path], limits: list[str]) -> None:
    """What mesh/openmvs cut out of the dense mesh, from its stage's statistics."""
    if "mesh_dense_glb" not in inputs or "mesh_dense_stats" not in inputs:
        return
    try:
        cut = json.loads(inputs["mesh_dense_stats"].read_text())["cut"]
        crop = cut["crop"]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return

    def share(of: object) -> float | None:
        found = of.get("area_share") if isinstance(of, dict) else None
        left = of.get("triangles") if isinstance(of, dict) else None
        if type(found) not in (int, float) or not 0 <= found <= 1 or type(left) is not int:
            return None
        return found if left > 0 else None

    if isinstance(crop, dict) and crop.get("no_subject") is True:
        limits.append("The mesh was not cut to the subject: the cameras do not look at one place.")
    elif (found := share(crop)) is not None:
        limits.append(
            f"The mesh was cut to the volume the cameras look at; {_percent(found)} lay outside it."
        )


def _rough(inputs: dict[str, Path], sfm: dict) -> dict:
    """The datasheet's `rough`: the solve's rough surface (ADR-0037), which is no product."""
    if "rough_ply" not in inputs:
        return {}
    said = sfm.get("rough") if isinstance(sfm.get("rough"), dict) else {}
    counts = {k: said[k] for k in ("vertices", "triangles") if k in said}
    return {"rough": {"file": "rough.ply", "sha256": _sha256(inputs["rough_ply"])} | counts}


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    snapshot: dict = json.loads(inputs["preview"].read_text()) if "preview" in inputs else {}
    counts = params.get("counts", {})
    fusion = params.get("fusion") or {}
    from_photos = "mesh_ply" not in inputs  # no depth: the photographs alone
    sfm = json.loads(inputs["sfm_stats"].read_text()) if "sfm_stats" in inputs else {}
    surface = any(name in inputs for name in ("mesh_ply", "mesh_dense_glb", "splat_ply"))
    state, limits = _scale_and_limits(from_photos, sfm, snapshot, surface)
    mesh = _surface(inputs)
    cameras = snapshot.get("cameras", [])
    registered = sum(1 for c in cameras if c.get("registered"))
    # The pass's own cameras, not the preview's: it may not have run. COLMAP's where the pass
    # solved them, else the poses the Studio sent, which the surface was fused at.
    listed = snapshot.get("inputs")
    if "images" in sfm:
        registered = int(sfm["images"])
    elif isinstance(listed, dict) and type(listed.get("posed")) is int:
        registered = max(listed["posed"], registered)
    fused, dense = _frames(from_photos, sfm, state)
    underwater = _underwater(params, sfm)
    focal = _focal(sfm, underwater)
    extent_m = float((mesh.high - mesh.low).max()) if mesh.vertices else 0.0

    sheet: dict[str, Any] = {
        "datasheet": 1,
        "reconstruction": "rec-" + str(params.get("job_id", "unknown")).removeprefix("job-"),
        "kind": "full",
        "made_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scale": {
            "state": state,
            "statement": _weakened(_statement(state, sfm, extent_m), state, focal),
        }
        | ({"markers": sfm["markers"]} if sfm.get("markers") else {})
        | ({"gps": sfm["gps"]} if sfm.get("gps") else {}),
        "registration": {"photos": counts.get("photos", len(cameras)), "registered": registered},
        "products": []
        if from_photos
        else [
            {"kind": "mesh", "file": "products/mesh.glb", "sha256": _sha256(inputs["mesh_glb"])}
            | fused,
            {
                "kind": "mesh_ply",
                "file": "products/mesh.ply",
                "sha256": _sha256(inputs["mesh_ply"]),
            }
            | fused,
        ],
        "limits": limits,
    }
    sheet |= _mesh_block(mesh, counts, fusion, fused["unit"])
    sheet["limits"] += _lens_limits(sfm, focal, underwater)
    sheet["limits"] += _sfm_limits(sfm) + _placing_limits(sfm) + _guarded_limits(sfm)
    sheet["limits"] += _gps_limits(sfm, state) + _position_limits(sfm)
    sheet |= {"focal": focal} if focal else {}
    sheet["registration"] |= {k: sfm[k] for k in ("sift", "guarded") if k in sfm}
    if from_photos:
        _placement(sfm, sheet["registration"], sheet["limits"])
    texture: dict = {}
    if "texture_stats" in inputs:
        texture = json.loads(inputs["texture_stats"].read_text())
        sheet["texture"] = {
            k: texture[k]
            for k in ("textured", "faces", "textured_share", "views_used", "views", "reason")
            if k in texture
        }
        if texture.get("textured") and "mesh_textured_glb" in inputs:
            sheet["products"].append(
                {
                    "kind": "mesh_textured",
                    "file": "products/mesh_textured.glb",
                    "sha256": _sha256(inputs["mesh_textured_glb"]),
                    "triangles": texture.get("faces"),
                }
                | fused
            )
            sheet["limits"].append(
                "The textured mesh is decimated to "
                f"{texture.get('faces'):,} triangles; the mesh statistics are the fused surface's."
            )
    # The products beyond the textured mesh, each with what it is good for (plan, products).
    openmvs = _program(inputs, "mesh_dense_glb", "mesh_dense_stats")
    brush = _program(inputs, "splat_ply", "splat_stats")
    if "mesh_dense_glb" in inputs:
        sheet["products"].append(
            {
                "kind": "mesh_dense",
                "file": "products/mesh_dense.glb",
                "sha256": _sha256(inputs["mesh_dense_glb"]),
                "renderer": "OpenMVS",
                "good_for": "sharp where the photographs overlap well; holes on blank surfaces",
            }
            | dense
            | ({"tool": openmvs} if openmvs else {})
        )
    if "splat_ply" in inputs:
        sheet["products"].append(
            {
                "kind": "splat",
                "file": "products/splat.ply",
                "sha256": _sha256(inputs["splat_ply"]),
                "renderer": "Brush",
                "good_for": "reads as the photographs near where the camera stood; hazy elsewhere",
            }
            | dense
            | ({"tool": brush} if brush else {})
        )
    working = _working(snapshot, inputs, sfm, texture, params.get("dense_params") or {})
    _say_dense_reduced(inputs, sheet["limits"], working)
    _say_up_not_checked(inputs, sheet["limits"])
    _say_dense_cut(inputs, sheet["limits"])
    if provenance := _provenance(params, working, sfm, [openmvs, brush]):
        sheet["provenance"] = provenance
    sheet.update(_made_from(snapshot))
    if sfm:
        # A photo-only model names its cameras (make, lens); one at given poses only counts them.
        sheet["sfm"] = ({"cameras": sfm["images"]} if "images" in sfm else {}) | sfm
    sheet.update(_frame(snapshot, sfm))
    sheet.update(_rough(inputs, sfm))
    _outcome(sheet, sfm)
    out = workdir / "datasheet.json"
    out.write_text(json.dumps(sheet, indent=2))
    return {"datasheet": out}
