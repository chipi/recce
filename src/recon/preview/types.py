"""Value types of the preview engine (Contract 1 of the E2E-1 build plan, with Amendment 1)."""

from dataclasses import dataclass, field
from pathlib import Path

from recon.capture_set import CaptureSetError, PoseConvention
from recon.model import Pose

Event = dict

# A tracking state that says the pose is not to be trusted; ARKit's "limited" carries a reason.
_UNTRUSTED_TRACKING = ("limited", "not_available")


@dataclass(frozen=True)
class RunHeader:
    """The manifest header of a run (RC-03 §2): how its poses and intrinsics are to be read.

    `intrinsics_origin` says where the principal point counts from: `centre` (the centre of the
    top-left pixel is (0, 0), as in OpenCV and calibration files) or `corner` (COLMAP's, where it
    is (0.5, 0.5)). A run that does not say is read as `centre`.
    """

    pose_convention: PoseConvention | None = None
    frame: dict = field(default_factory=dict)
    clock: dict = field(default_factory=dict)
    depth_registration: str | None = None
    intrinsics_origin: str = "centre"

    @classmethod
    def from_dict(cls, header: dict | None) -> "RunHeader":
        """Reads the run header, bare or nested under `manifest`; key aliases `axes` and `up`."""
        header = header or {}
        header = header.get("manifest", header)
        raw = header.get("pose_convention")
        conv = None
        if raw is not None:
            aliases = {"axes": "camera_axes", "up": "world_up"}
            fields = {aliases.get(k, k): v for k, v in raw.items()}
            try:
                conv = PoseConvention(**fields)
            except TypeError as exc:
                raise CaptureSetError(f"unreadable pose_convention {raw!r}: {exc}") from exc
            conv.validate()
        origin = (header.get("intrinsics") or {}).get("pixel_origin", "centre")
        if origin not in ("centre", "corner"):
            raise CaptureSetError(f"intrinsics.pixel_origin {origin!r} unknown")
        return cls(
            pose_convention=conv,
            frame=header.get("frame") or {},
            clock=header.get("clock") or {},
            depth_registration=(header.get("depth") or {}).get("registration"),
            intrinsics_origin=origin,
        )


@dataclass(frozen=True)
class PhotoMeta:
    """One record of RC-03 §2.3, already parsed.

    The prior is `pose` (already in the engine's convention) or `pose_record`, the wire record
    `{"position": {x,y,z}, "orientation": {x,y,z,w}}` that the session converts with its run's
    declared convention. Giving both is an error.
    """

    photo_id: str
    run_id: str
    sha256: str
    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float
    pose: Pose | None = None
    pose_record: dict | None = None
    pose_source: str | None = None
    tracking_state: str | None = None
    depth_path: Path | None = None
    confidence_path: Path | None = None

    @property
    def uid(self) -> str:
        return f"{self.run_id}/{self.photo_id}"

    @property
    def prior_usable(self) -> bool:
        """A prior from a limited or lost tracking state is not weighed in the alignment."""
        if self.pose is None:
            return False
        return not (self.tracking_state or "normal").startswith(_UNTRUSTED_TRACKING)
