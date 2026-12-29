"""Why a solve from photographs placed none of them, or a handful, read from its matching database:
the photographs did not match, or they matched and the cameras could not be placed."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pycolmap

# The thresholds are first guesses, from one set (2026-12-27): 228 photographs under water, 12,307
# of 25,878 pairs verified, 95% of them without the lens data, and 3 photographs placed with the
# wrong lens (226 with the right one).
# A pair is verified with this many inliers (COLMAP's own least).
VERIFIED_INLIERS = 15
# A photograph has a partner to be placed by with this many (COLMAP's `abs_pose_min_num_inliers`).
PARTNER_INLIERS = 30
# The photographs match each other when this share of them have a partner.
MATCHED_SHARE = 0.5
# The lens is suspected when more than this share of the verified pairs hold only without it.
UNCALIBRATED_SHARE = 0.5
_BANDS = (VERIFIED_INLIERS, PARTNER_INLIERS, 100, 1000)

_CAMERAS_SAID = 3
# What the Studio keeps of a stage's sentence, and what of it is left for the node's note on what
# it kept (recon.agent.housekeeping.kept_note).
SHOWN_CHARS, NOTE_CHARS = 500, 60
# Held back from the sentence's optional parts, so that one count still fits.
_COUNT_CHARS = 35
# What `keep` leaves beside the model; the node keeps it for a while (recon.agent.housekeeping).
FOLDER = "diagnosis"


def _camera(camera: pycolmap.Camera, images: int) -> dict:
    return {
        "model": camera.model.name,
        "width": camera.width,
        "height": camera.height,
        "params": [round(float(p), 4) for p in camera.params],
        "prior_focal": bool(camera.has_prior_focal_length),
        "images": images,
    }


def counts(
    db_path: Path,
    pairs: int,
    models: list[int],
    port: str | None,
    lens: str,
    mapped: pycolmap.Reconstruction | None = None,
    guessed: str | None = None,
    camera_model: str | None = None,
    differ: bool = False,
) -> dict:
    """What the database holds of a solve that tried `pairs` pairs and built models of `models`
    photographs, the largest of them `mapped`. `guessed` is a camera taken for a fisheye by its
    maker's name, which was then tried as a normal lens too. `camera_model` is the setting that
    overrides the lens's; `differ` says the photographs are of more than one camera."""
    db = pycolmap.Database.open(db_path)
    try:
        images = db.read_all_images()
        keypoints = [db.num_keypoints_for_image(i.image_id) for i in images]
        inliers, configs, partnered = [], [], set()
        for pair_id, count in zip(*db.read_two_view_geometry_num_inliers(), strict=True):
            if count < VERIFIED_INLIERS:
                continue
            a, b = pycolmap.pair_id_to_image_pair(pair_id)
            inliers.append(count)
            configs.append(db.read_two_view_geometry(a, b).config)
            if count >= PARTNER_INLIERS:
                partnered |= {a, b}
        of_camera = [i.camera_id for i in images]
        cameras = [_camera(c, of_camera.count(c.camera_id)) for c in db.read_all_cameras()]
    finally:
        db.close()
    kinds = pycolmap.TwoViewGeometryConfiguration
    found = {
        "photos": len(images),
        "pairs": pairs,
        "verified": len(inliers),
        "verified_at_least": {str(n): sum(i >= n for i in inliers) for n in _BANDS},
        "calibrated": configs.count(kinds.CALIBRATED),
        "uncalibrated": configs.count(kinds.UNCALIBRATED),
        "best_inliers": max(inliers, default=0),
        "median_inliers": int(np.median(inliers)) if inliers else 0,
        "photos_with_a_partner": len(partnered),
        "keypoints": {
            "min": min(keypoints, default=0),
            "median": int(np.median(keypoints)) if keypoints else 0,
            "max": max(keypoints, default=0),
        },
        "cameras": sorted(cameras, key=lambda c: -c["images"]),
        "models": models,
        "port": port,
        "lens": lens,
        "guessed": guessed,
        "camera_model": camera_model,
        "differ": differ,
    }
    if mapped is not None:
        found["mapped_cameras"] = [
            _camera(c, sum(i.camera_id == n for i in mapped.images.values()))
            for n, c in sorted(mapped.cameras.items())
        ]
    return found


def _both_tried(found: dict) -> str:
    """The sentence of a solve that tried both lens types, else ""."""
    if name := found.get("previewed"):
        return f" Tried {name} as a normal lens, as the live preview did, and as a fisheye."
    if (found.get("tried") or [None])[0] == "normal":
        return " Tried as a normal lens and as a fisheye (the files state no focal length)."
    # A guessed fisheye is only reported after the normal lens failed too.
    if guess := found.get("guessed"):
        return f" Tried as a fisheye, because the camera is a {guess}, and as a normal lens."
    return ""


def said(found: dict, placed: int | None = None) -> str:
    """The sentences for a person: of a solve with no model, or with only `placed` of the
    photographs, a handful. One line, and short (SHOWN_CHARS)."""
    if placed is None:
        head = "no model: "
    else:
        head = f"only {placed} of {found['photos']} photographs were placed: "
    room = SHOWN_CHARS - NOTE_CHARS - _COUNT_CHARS
    both = _both_tried(found)
    pairs, verified = found["pairs"], found["verified"]
    if found["photos_with_a_partner"] < MATCHED_SHARE * found["photos"]:
        if verified:
            head += (
                f"too few photographs matched each other ({verified} of {pairs} pairs tried were"
                f" verified, median {found['median_inliers']} inliers)."
            )
        else:
            head += f"the photographs did not match each other (0 of {pairs} pairs tried were"
            head += " verified)."
        head += both
        return (
            f"{head} Usual causes: the photographs do not overlap, are blurred or dark, or show"
            " little detail (open water, plain surfaces)."
        )
    head += (
        f"the photographs match each other ({verified} of {pairs} pairs, best"
        f" {found['best_inliers']} matches), but the cameras could not be placed."
    )
    head += both
    camera = found["cameras"][0]
    start = f"{camera['model']}, {camera['params'][0]:.0f} px focal at {camera['width']} px wide"
    evidence = not both and found["uncalibrated"] > UNCALIBRATED_SHARE * verified
    if both:
        why = ""
    elif not evidence:
        why = f"The matches do not show why. The solve started from {start}."
    elif any(c["prior_focal"] for c in found["cameras"]):
        why = (
            f"{found['uncalibrated']} of {verified} verified pairs fit only without the lens data:"
            f" the starting lens is the likely cause ({start})."
        )
    else:
        # Without a focal length to hold, COLMAP calls every pair uncalibrated: no evidence.
        why = f"The lens the solve started from may be the cause ({start})."
    why = f" {why}" if why else ""
    text = head
    # An advice that does not fit whole goes without its second sentence.
    for choices in ((why,), _advice(found, camera, both)):
        text += next((c for c in choices if len(text) + len(c) <= room), "")
    return text


def _advice(found: dict, camera: dict, both: str) -> tuple[str, ...]:
    """What to set differently, the fuller wording first."""
    port = f"Housing port (now: {found['port'] or 'not set'})"
    if both:
        return (f" Under water check {port}.",)
    lens = found["lens"]
    if model := found.get("camera_model"):
        # The lens setting does nothing while a camera model is set.
        first = f" Try Camera model: not set (now: {model})."
    elif lens != "auto" and found.get("differ"):
        first = f" Try Lens: auto (now: {lens}), to choose per camera."
    else:
        other = "normal" if "FISHEYE" in camera["model"] else "fisheye"
        first = f" Try Lens: {other} (now: {lens})."
    return (f"{first} Under water also check {port}.", first)


def _cameras_line(cameras: list[dict]) -> str:
    """The first few: the server keeps 4,000 characters of a failure. diagnosis.json has all."""
    text = "; ".join(
        f"{c['model']} {c['width']}x{c['height']} x{c['images']} {c['params']}"
        for c in cameras[:_CAMERAS_SAID]
    )
    more = len(cameras) - _CAMERAS_SAID
    return f"{text}; and {more} more" if more > 0 else text


def line(found: dict) -> str:
    """The counts on one line, for the node's log."""
    bands = ", ".join(f"{n}+ {v}" for n, v in found["verified_at_least"].items())
    k = found["keypoints"]
    text = (
        f"Counts: {found['pairs']} pairs tried, verified {bands}; calibrated"
        f" {found['calibrated']}, uncalibrated {found['uncalibrated']}; keypoints"
        f" {k['min']}/{k['median']}/{k['max']} min/median/max; started from"
        f" {_cameras_line(found['cameras'])}; models of {found['models'][:20] or 'no'} photographs"
    )
    if mapped := found.get("mapped_cameras"):
        text += f"; the largest ended at {_cameras_line(mapped)}"
    return text


def short(found: dict, room: int) -> str:
    """The most useful counts, as many as fit in `room` characters; `line` has all."""
    useful = [
        f"keypoints median {found['keypoints']['median']}",
        f"{found['verified_at_least']['100']} pairs with 100+ inliers",
        f"{found['calibrated']} pairs calibrated",
    ]
    if found["models"]:
        useful.insert(0, f"models of {', '.join(map(str, found['models'][:5]))}")
    text = ""
    for n in range(1, len(useful) + 1):
        longer = f" Counts: {'; '.join(useful[:n])}."
        if len(longer) > room:
            break
        text = longer
    return text


def sentence_and_counts(found: dict, placed: int | None = None) -> str:
    """`said`, then the counts that still leave room for the node's note."""
    text = said(found, placed)
    return text + short(found, SHOWN_CHARS - NOTE_CHARS - len(text))


def keep(out: Path, db_path: Path, found: dict) -> None:
    """The counts and the matching database in `out/diagnosis`; the database stays where it is
    too."""
    folder = out / FOLDER
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    (folder / "diagnosis.json").write_text(json.dumps(found, indent=1))
    try:
        (folder / db_path.name).hardlink_to(db_path)  # no second copy of a large file
    except OSError:  # a disk without links
        shutil.copyfile(db_path, folder / db_path.name)
