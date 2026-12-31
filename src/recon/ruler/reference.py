"""Part 5 against a reference: cameras with known poses, a scanned or reference surface, and
surveyed check points; each usable alone, and each not measured, with its reason, without its
input. A reference has its own error and coverage: `kind` says what it was."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from recon.ruler import not_measured, reference_cameras
from recon.ruler.control_points import ControlPoints
from recon.ruler.load import Camera, Runs
from recon.ruler.reference_surface import Reference as Surface
from recon.ruler.reference_surface import read_transform
from recon.ruler.render import Scene

NOT_STATED = "not stated: give --reference-kind"


@dataclass(frozen=True)
class Inputs:
    cameras: Path | None = None
    surface: Path | None = None
    transform: Path | None = None
    control_points: Path | None = None
    control_observations: Path | None = None
    point_roles: Path | None = None
    kind: str | None = None

    def files(self) -> dict[str, str]:
        given = {
            "cameras": self.cameras,
            "surface": self.surface,
            "transform": self.transform,
            "control_points": self.control_points,
            "control_observations": self.control_observations,
            "point_roles": self.point_roles,
        }
        return {name: path.name for name, path in given.items() if path}


class Measuring:
    """One reconstruction against its reference: the camera figures and the alignments first,
    then each mesh."""

    def __init__(
        self,
        inputs: Inputs,
        sheet: dict,
        cameras: list[Camera] | None,
        why: str,
        runs: Runs | None,
    ) -> None:
        if (inputs.control_points is None) != (inputs.control_observations is None):
            raise ValueError("give both --check-points and --check-observations")
        if inputs.point_roles is not None and inputs.control_points is None:
            raise ValueError("--point-roles needs --check-points and --check-observations")
        self.inputs = inputs
        fit = None
        self.cameras = not_measured("no --reference-cameras given")
        if inputs.cameras:
            self.cameras, fit = reference_cameras.compare(inputs.cameras, sheet, cameras, why, runs)
        self.control = None
        if inputs.control_points:
            self.control = ControlPoints(
                inputs.control_points,
                inputs.control_observations,
                sheet,
                cameras,
                why,
                runs,
                inputs.point_roles,
            )
        self.surface = Surface(inputs.surface) if inputs.surface else None
        self.meshes: dict[str, dict] = {}
        self.to_mesh: dict[str, dict] = {}
        self.fit, self.aligned_by = None, None
        for found, said in (
            (
                read_transform(inputs.transform) if inputs.transform else None,
                "--reference-transform",
            ),
            (fit, "the reference cameras"),
            (self.control.fit if self.control else None, "the check points"),
        ):
            if found:
                self.fit, self.aligned_by = found, said
                break

    def mesh(self, name: str, scene: Scene) -> None:
        if self.surface and self.fit:
            self.meshes[name] = self.surface.against(scene.meshes, self.fit)
        if self.control:
            self.to_mesh[name] = self.control.to_mesh(scene)

    def _surface(self) -> dict:
        if not self.surface:
            return not_measured("no --reference-surface given")
        if not self.fit:
            return self.surface.stated() | not_measured(
                "nothing aligns the model to it: no --reference-transform, reference cameras or"
                " check points that fit"
            )
        if not self.meshes:
            return self.surface.stated() | not_measured("no mesh in products")
        return self.surface.stated() | {
            "aligned_by": self.aligned_by,
            "alignment": self.fit.stated(),
            "meshes": self.meshes,
        }

    def part(self) -> dict:
        control = not_measured("no --check-points given")
        if self.control:
            control = self.control.said | ({"to_mesh": self.to_mesh} if self.to_mesh else {})
        return {
            "kind": self.inputs.kind or NOT_STATED,
            "files": self.inputs.files(),
            "cameras": self.cameras,
            "surface": self._surface(),
            "control_points": control,
        }
