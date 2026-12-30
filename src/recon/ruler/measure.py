"""One run of the ruler over one reconstruction: `scorecard.json`, the panels and the pictures
that were compared."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from recon.ruler import (
    RULER_VERSION,
    agreement,
    complete,
    not_measured,
    panel,
    photo,
    reference,
    scale,
    surface_views,
    views,
    views_fixed,
)
from recon.ruler.cost import cost
from recon.ruler.definitions import DEFINITIONS
from recon.ruler.gauges import gauges
from recon.ruler.load import Camera, Reconstruction, Runs, cameras_of, load_mesh
from recon.ruler.placement import at_phone_poses, placement
from recon.ruler.render import Scene
from recon.ruler.repeat import repeatability
from recon.ruler.summary import shown, summary
from recon.service.pass_cameras import similarity


def _to_reference(
    measured: list[Camera] | None, other: list[Camera] | None
) -> tuple[float, np.ndarray, np.ndarray]:
    """The similarity that brings the measured reconstruction onto the one whose views it takes,
    by the cameras both have."""
    mine = {c.key: c.position for c in measured or []}
    theirs = {c.key: c.position for c in other or []}
    common = sorted(mine.keys() & theirs.keys())
    fit = similarity(
        np.array([mine[k] for k in common]).reshape(-1, 3),
        np.array([theirs[k] for k in common]).reshape(-1, 3),
    )
    if fit is None:
        raise ValueError(f"--frame-of: the {len(common)} common cameras do not fit one another")
    return fit["scale"], np.array(fit["rotation"]), np.array(fit["translation"])


def _moved_back(view: Camera, fit: tuple) -> Camera:
    """A view of the reference frame, in the measured one. A pinhole's picture does not change
    with the scale of the world."""
    size, turn, shift = fit
    return Camera(
        **vars(view)
        | {"position": turn.T @ (view.position - shift) / size, "rotation": turn.T @ view.rotation}
    )


def _up_against_cameras(up: np.ndarray, cameras: list[Camera] | None) -> dict:
    """How far the up used is from the one the cameras tell: a large angle is worth a look."""
    found = views_fixed.up_from_cameras(cameras)
    if not found:
        return not_measured("the cameras do not tell which way is up")
    return {"degrees": float(np.degrees(np.arccos(np.clip(up @ found[0], -1, 1))))}


class _Views:
    """The fixed views and the two camera views: as defined, and as seen from the measured
    model's frame."""

    def __init__(self, measured, cameras, frame_of, runs, scene, covered) -> None:
        self.reference = Reconstruction(frame_of) if frame_of else None
        of, seen_from, meshes = measured, cameras, scene.meshes
        if self.reference:
            seen_from, why = cameras_of(self.reference, runs)
            if not self.reference.meshes or not seen_from:
                raise ValueError(f"--frame-of: it has no mesh, or {why}")
            of = self.reference
            theirs = Scene(load_mesh(of.meshes[0].path))
            meshes, covered = theirs.meshes, complete.covered(theirs, seen_from)
        self.frame = views_fixed.view_frame(of.sheet, meshes, seen_from)
        self.defined = views_fixed.views(self.frame)
        roles = views_fixed.camera_views(seen_from, covered["per_camera"]) if seen_from else {}
        self.roles = {
            role: (camera.fitted(views_fixed.CELL[0]), share)
            for role, (camera, share) in roles.items()
        }
        self.fit = _to_reference(cameras, seen_from) if self.reference else None
        self.up = self.frame.basis[2]
        self.against_cameras = _up_against_cameras(self.up, seen_from)
        self.both_faces = not self.frame.inside
        if self.fit:
            self.up = self.fit[1].T @ self.up

    def seen(self, view: Camera) -> Camera:
        return _moved_back(view, self.fit) if self.fit else view

    def shots(self, cameras, photographs) -> list[panel.Shot]:
        mine = {c.key: c for c in cameras or []}
        found = []
        for role, (view, share) in self.roles.items():
            shot = panel.Shot(role, self.seen(view), share, None)
            if view.key not in mine:
                shot.why = "the measured reconstruction has no such camera"
            elif photographs is None:
                shot.why = "no --runs-dir given"
            else:
                try:
                    shot.photograph = photographs.taken(mine[view.key], shot.camera)[0]
                except photo.PhotoError as exc:
                    shot.why = str(exc)
            found.append(shot)
        return found


def _camera_caveat(measured: Reconstruction, mesh: str) -> dict:
    """What a render's offset from its photograph may be besides the mesh: the cameras."""
    if measured.cameras:
        return {}
    said = (
        "the cameras are the phone's poses, not corrected by the photographs: an offset between"
        " render and photograph is camera error as much as model error"
    )
    if mesh == "mesh_dense.glb":
        said += "; this mesh was built at refined cameras that the folder does not keep"
    return {"camera_caveat": said}


def _look_images(measured: Reconstruction, mesh: str) -> dict:
    """Whether the mesh's texture was painted from developed copies (the group's look), which are
    not the copies the ruler compares against."""
    working = (measured.sheet.get("provenance") or {}).get("working") or {}
    used = working.get("look_images")
    said = {"look_images": used or "none stated by datasheet.provenance.working"}
    which = {"mesh_textured.glb": "texture", "mesh_dense.glb": "dense_and_splat"}.get(mesh)
    if isinstance(used, dict) and used.get(which):
        said["look_note"] = (
            "the texture was painted from developed (look) copies; the ruler compares with the"
            " matching copy, so colour differences are partly the look"
        )
    return said


def _named(measured, scene, cameras, photographs, out, folder, taken, size, names) -> list[dict]:
    found = []
    for name, mine in views.asked(cameras, names):
        if not mine:
            found.append({"asked": name} | not_measured("no placed camera of that id"))
        for camera in mine:
            said = complete.shares(scene, camera)
            found.append(
                {"asked": name}
                | said
                | {
                    "sparse_points_in_picture": agreement.in_view(
                        scene, camera, measured.sparse_points, size
                    ),
                    "seen": views.named_view(scene, camera, photographs, out, folder, taken),
                }
            )
    return found


def _measure_meshes(measured, cameras, why, runs, frame_of, out, at, names, truth) -> dict:
    """Surface agreement and parts 3, 4 and 8, for every mesh, one in memory at a time."""
    found = measured.meshes
    if not found:
        none = not_measured("no mesh in products")
        return {
            "meshes": {},
            "surface_agreement": none,
            "views_per_surface": none,
            "seen_views": none,
            "completeness": none,
            "panel": none,
        }
    meshes = {m.name: m.described for m in found}
    seen, whole, panels, taken, surface, viewed = {}, {}, {}, {}, {}, {}
    photographs = photo.Photographs(runs, measured.sheet) if runs else None
    fixed = shots = None
    size = at["scene_size"] if isinstance(at["scene_size"], float) else None
    for product in found:
        if product.same_file_as:
            meshes[product.name] = meshes[product.name] | {
                "not_measured": f"the same file as {product.same_file_as}"
            }
            continue
        scene = Scene(load_mesh(product.path))
        first = fixed is None
        truth.mesh(product.name, scene)
        own = views_fixed.frame(measured.sheet, scene.meshes, cameras)
        whole[product.name] = complete.completeness(scene, cameras, why, own.diagonal, size)
        surface[product.name] = agreement.surface_agreement(
            scene, cameras, measured.sparse_points, at
        )
        viewed[product.name] = surface_views.views_per_surface(scene, cameras, why, at)
        if product.name == "mesh_dense.glb" and not measured.cameras and cameras:
            viewed[product.name] |= _camera_caveat(measured, product.name)
        if first:  # the main mesh: the camera views are chosen on it
            covered = whole[product.name]["covered"]
            fixed = _Views(measured, cameras, frame_of, runs, scene, covered)
            shots = fixed.shots(cameras, photographs)
            drawn = [fixed.seen(v) for v in fixed.defined]
        folder = f"views/{product.path.stem}"
        if cameras and photographs:
            found_views = views.seen_views(scene, cameras, photographs, out, folder, taken)
            seen[product.name] = (
                found_views
                | _camera_caveat(measured, product.name)
                | _look_images(measured, product.name)
            )
        if names:
            without = "no --runs-dir given" if runs is None else why
            seen.setdefault(product.name, not_measured(without))["named"] = _named(
                measured, scene, cameras, photographs, out, folder, taken, size, names
            )
        blocks = [
            panel.mesh_block(scene, drawn, shots, fixed.up, product.path.stem, fixed.both_faces)
        ]
        cloud = panel.read_points(measured.points_file) if first else None
        if cloud:
            blocks.append(panel.points_block(cloud, drawn, shots, fixed.both_faces))
        file = "panel.png" if first else f"panel_{product.path.stem}.png"
        panel.write(out / file, blocks)
        panels[product.name] = {"file": file, "points": bool(cloud)}
    if not seen:
        seen = not_measured("no --runs-dir given" if runs is None else why)
    return {
        "meshes": meshes,
        "main_mesh": next(iter(whole)),
        "surface_agreement": surface,
        "views_per_surface": viewed,
        "seen_views": seen,
        "completeness": whole,
        "panel": {
            "meshes": panels,
            "views": [panel.defined(v) for v in fixed.defined]
            + [
                panel.defined(view, panel.Shot(role, view, share, None))
                for role, (view, share) in fixed.roles.items()
            ],
            "frame_of": fixed.reference.name if fixed.reference else None,
            "up": fixed.frame.up_from,
            "up_against_cameras": fixed.against_cameras,
            "fixed_views_draw": "both faces: the cameras stand outside the model"
            if fixed.both_faces
            else "only faces turned to the view: the cameras stand inside the model",
            "azimuth_zero_from": fixed.frame.azimuth_from,
            "axis_ratio": fixed.frame.axis_ratio,
        },
    }


def _placed(measured: Reconstruction, cameras: list[Camera] | None) -> dict:
    stated = placement(measured.sheet)
    if cameras and not measured.cameras:  # the phone's own poses
        return at_phone_poses(stated, measured, cameras)
    return stated


def measure(
    reconstruction: Path,
    out: Path,
    *,
    runs_dir: Path | None = None,
    repeat: Sequence[Path] = (),
    frame_of: Path | None = None,
    usage: Path | None = None,
    job_id: str | None = None,
    lengths: Path | None = None,
    named: Sequence[str] = (),
    against: reference.Inputs | None = None,
) -> dict:
    measured = Reconstruction(reconstruction)
    others = [Reconstruction(folder) for folder in repeat]
    if out.resolve().is_relative_to(reconstruction.resolve()):
        raise ValueError("--out lies inside the reconstruction, which the ruler does not write to")
    out.mkdir(parents=True, exist_ok=True)
    runs = Runs(runs_dir) if runs_dir else None
    cameras, source = cameras_of(measured, runs)
    at = gauges(cameras, measured.sparse_points, source)
    against = against or reference.Inputs()
    truth = reference.Measuring(against, measured.sheet, cameras, source, runs)
    card = {
        "ruler_version": RULER_VERSION,
        "measured": measured.identity(),
        "options": {
            "runs_dir_given": runs_dir is not None,
            "repeat": [o.name for o in others],
            "frame_of": frame_of.name if frame_of else None,
            "usage": usage.name if usage else None,
            "job_id": job_id,
            "lengths": lengths.name if lengths else None,
            "long_side": views.LONG_SIDE,
            "supersample": views.SUPERSAMPLE,
            "max_views": views.MAX_VIEWS,
            "views": list(named),
            "reference_files": against.files(),
        },
        "definitions": DEFINITIONS,
        "cameras": {"source": source, "count": len(cameras)} if cameras else not_measured(source),
        "gauges": at,
        "placement": _placed(measured, cameras),
        "repeatability": repeatability(measured, others, runs),
        "scale": scale.scale(measured.sheet, lengths),
        "cost": cost(measured.sheet, usage, job_id, measured.server_job),
    } | _measure_meshes(measured, cameras, source, runs, frame_of, out, at, list(named), truth)
    card["reference"] = truth.part()
    card = {"summary": summary(card)} | card
    text = json.dumps(card, indent=2, allow_nan=False)
    (out / "scorecard.json").write_text(text + "\n")
    return card


def _say(value: object) -> str:
    if isinstance(value, dict):
        if "not_measured" in value:
            return f"not measured ({value['not_measured']})"
        if "per_mesh" in value:
            return ", ".join(f"{k} {_say(v)}" for k, v in value["per_mesh"].items())
        if "per_stage" in value:
            return ", ".join(
                f"{k} {v['seconds']:.4g} on {v['node']}" for k, v in value["per_stage"].items()
            )
        noted = " (noted: see the scorecard)" if "note" in value else ""
        value = value.get("value", value)
        if noted:
            return _say(value) + noted
    return f"{value:.4g}" if isinstance(value, float) else str(value)


def table(card: dict) -> str:
    head = f"ruler {card['ruler_version']}: {card['measured']['folder']}"
    wide = max(len(shown(name)) for name in card["summary"])
    rows = [
        f"  {shown(name):<{wide}}  {_say(figure)}  [{figure['unit']}]"
        for name, figure in card["summary"].items()
    ]
    return "\n".join([head, *rows, *_block_lines(card), *_named_lines(card)])


def _block_lines(card: dict) -> list[str]:
    across = card["repeatability"].get("cameras_across_runs") or {}
    found = across.get("blocks")
    if not found:
        return []
    return ["cameras listed across the runs (relative rule), by block:"] + [
        f"  {block['line']}" for block in found
    ]


def _named_lines(card: dict) -> list[str]:
    lines = []
    for mesh, seen in card["seen_views"].items():
        for view in seen.get("named", []) if isinstance(seen, dict) else []:
            if "covered_share" not in view:
                lines.append(f"  {mesh} {view['asked']}: {_say(view)}")
                continue
            points = view["sparse_points_in_picture"]
            near = (
                _say(points)
                if "not_measured" in points
                else f"{points['points']} sparse points, median"
                f" {points['median_distance_of_scene_size']:.3g} of scene size from the mesh"
            )
            seen_as = view["seen"]
            ssim = _say(seen_as) if "not_measured" in seen_as else _say(seen_as["ssim_raw"])
            lines.append(
                f"  {mesh} {view['run_id']}/{view['photo_id']}: covered"
                f" {view['covered_share']:.3f}; {near}; SSIM {ssim}"
            )
    return ["named cameras:", *lines] if lines else []
