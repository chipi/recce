#!/usr/bin/env python3
"""Writes the demo's sample project into Sources/Demo/: a made-up model and made-up results.

Everything is computed here: a stone column on a patch of ground, from a few formulas. No
photograph, capture or dataset goes in, and the numbers in the results are invented. The same
script gives the same bytes. Standard library only:

    python3 apps/ios/Tools/make_demo_sample.py
"""

import itertools
import json
import math
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "Sources" / "Demo"
AROUND = 56


def noise(x: float, y: float, z: float) -> float:
    """A smooth, repeatable unevenness in -1..1."""
    return (
        math.sin(13.1 * x + 5.3 * z) * math.sin(11.7 * y - 3.1 * x)
        + 0.5 * math.sin(29.0 * z + 17.0 * y) * math.sin(23.0 * x + 31.0 * y)
    ) / 1.5


class Mesh:
    def __init__(self) -> None:
        self.vertices: list[float] = []
        self.colors: list[int] = []
        self.triangles: list[int] = []

    def add(self, point: tuple[float, float, float], color: tuple[int, int, int]) -> int:
        shade = 1.0 + 0.16 * noise(point[2] * 1.7, point[0] * 1.3, point[1] * 2.1)
        self.vertices += [round(c, 3) for c in point]
        self.colors += [max(0, min(255, round(c * shade))) for c in color]
        return len(self.vertices) // 3 - 1

    def turned(
        self,
        profile: list[tuple[float, float]],
        color: tuple[int, int, int],
        flutes: int = 0,
        rough: float = 0.004,
    ) -> None:
        """A surface of revolution about y, from (radius, height) pairs, bottom to top."""
        rows = []
        for radius, height in profile:
            row = []
            for i in range(AROUND):
                a = 2 * math.pi * i / AROUND
                r = radius
                if flutes and radius > 0:
                    r -= 0.012 * max(0.0, math.cos(flutes * a))
                if radius > 0:
                    r += rough * noise(math.cos(a), height * 3, math.sin(a))
                row.append(self.add((r * math.cos(a), height, r * math.sin(a)), color))
            rows.append(row)
        for low, high in itertools.pairwise(rows):
            for i in range(AROUND):
                j = (i + 1) % AROUND
                self.triangles += [low[i], high[i], high[j], low[i], high[j], low[j]]

    def ground(self) -> None:
        """A ragged disc with one wedge left out: the side nobody photographed."""
        rings = 16
        rows = []
        for k in range(rings + 1):
            row = []
            for i in range(AROUND):
                a = 2 * math.pi * i / AROUND
                edge = 1.0 + 0.09 * math.sin(5 * a) + 0.05 * math.sin(11 * a + 1)
                r = 0.25 + (edge - 0.25) * k / rings
                x, z = r * math.cos(a), r * math.sin(a)
                tone = (116, 104, 86) if noise(x, z, x + z) > 0.1 else (92, 108, 70)
                row.append(self.add((x, 0.015 * noise(x, 0.0, z), z), tone))
            rows.append(row)
        for k, (inner, outer) in enumerate(itertools.pairwise(rows)):
            for i in range(AROUND):
                j = (i + 1) % AROUND
                if k > 6 and 37 <= i < 45:
                    continue
                self.triangles += [inner[i], inner[j], outer[j], inner[i], outer[j], outer[i]]


def model() -> dict:
    mesh = Mesh()
    mesh.ground()
    stone, pale = (168, 156, 136), (190, 180, 162)
    base = [
        (0.34, 0.0),
        (0.34, 0.1),
        (0.3, 0.12),
        (0.26, 0.14),
        (0.24, 0.18),
        (0.2, 0.2),
        (0.17, 0.2),
    ]
    mesh.turned(base, stone)
    shaft = [(0.18 - 0.035 * (k / 40) ** 2, 0.2 + 0.92 * k / 40) for k in range(41)]
    mesh.turned(shaft, pale, flutes=16)
    head = [(0.145, 1.12), (0.17, 1.15), (0.22, 1.18), (0.22, 1.23), (0.08, 1.24), (0.04, 1.27)]
    mesh.turned(head, stone)
    ball = [
        (0.11 * math.sin(math.pi * k / 24), 1.37 - 0.11 * math.cos(math.pi * k / 24))
        for k in range(1, 25)
    ]
    mesh.turned(ball, (150, 120, 96), rough=0.002)
    return {"vertices": mesh.vertices, "colors": mesh.colors, "triangles": mesh.triangles}


RESULTS = {
    "project": {
        "id": "demo-sample",
        "name": "Sample: stone column",
        "photo_count": 48,
        "updated_at": "2026-01-15T10:30:00Z",
        "has_full_pass": True,
        "placed_share": 0.96,
        "thumbnail": "sample-1",
        "tags": ["sample"],
    },
    "detail": {"runs": [{"started_at": "2026-01-15T10:05:00Z"}]},
    "phone": {
        "pass": {"made_at": "2026-01-15T10:30:00Z"},
        "photographs": {"sent": 48, "placed": 46, "added": 0, "removed": 0},
    },
    "scale": {"state": "metric-from-priors", "checked": False},
    "limits": [
        "One side of the ground was not photographed: it is left open.",
        "The top of the ball was seen only from below.",
    ],
    "uses": [
        {"use": "Looking at it", "verdict": "Ready", "because": "46 of 48 photographs are placed."},
        {
            "use": "Measuring from it",
            "verdict": "Not known",
            "because": "The size comes from the phone's positions and was not checked.",
        },
        {"use": "3D printing", "verdict": "Not ready", "because": "The surface has an opening."},
    ],
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, data in (("sample-model.json", model()), ("sample-results.json", RESULTS)):
        path = OUT / name
        path.write_text(json.dumps(data, separators=(",", ":")) + "\n")
        print(path.name, path.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
