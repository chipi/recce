"""A similarity as the reference figures use it: `b = scale * turn @ a + shift`."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from recon.service.pass_cameras import similarity


@dataclass(frozen=True)
class Fit:
    scale: float
    turn: np.ndarray
    shift: np.ndarray

    def __call__(self, points: np.ndarray) -> np.ndarray:
        return self.scale * points @ self.turn.T + self.shift

    def back(self, points: np.ndarray) -> np.ndarray:
        return (points - self.shift) @ self.turn / self.scale

    def stated(self) -> dict:
        return {
            "scale": self.scale,
            "rotation": self.turn.tolist(),
            "translation": self.shift.tolist(),
        }


def robust(a: np.ndarray, b: np.ndarray) -> tuple[Fit, dict] | None:
    """`a` onto `b`, both n x 3, by the alignment of recon.service.pass_cameras; the second value
    states its inliers and rms. Fitted about the targets' mean, so that large survey coordinates
    lose no precision."""
    if len(a) < 3:
        return None
    middle = b.mean(axis=0)
    found = similarity(a, b - middle)
    if found is None:
        return None
    fit = Fit(
        found["scale"],
        np.array(found["rotation"]),
        np.array(found["translation"]) + middle,
    )
    return fit, {"inliers": found["matched"], "rms": found["rms"]}
