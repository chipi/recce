"""A figure from the mesh as it is read back from a project's catalog, which may have come from
elsewhere in an archive: every field is bounded, and nothing but these fields goes on. The page
that draws them loops over their counts."""

from __future__ import annotations

import math

from recon.service.shape_jobs import MOST_LINES, MOST_POINTS
from recon.shapes.outline import MASK_SIDE

_MOST = 1e15
_MOST_CODES = 32
_MOST_TEXT = 64


def _number(v, low: float = -_MOST, high: float = _MOST) -> float:
    if type(v) not in (int, float) or not (math.isfinite(v) and low <= v <= high):
        raise ValueError("not a number in bounds")
    return v


def _whole(v, low: int, high: int) -> int:
    if type(v) is not int or not low <= v <= high:
        raise ValueError("not a count in bounds")
    return v


def _list(v, most: int, least: int = 0) -> list:
    if not isinstance(v, list) or not least <= len(v) <= most:
        raise ValueError("not a list in bounds")
    return v


def _point(v) -> list:
    return [_number(x) for x in _list(v, 3, 3)]


def _flag(v) -> bool:
    if type(v) is not bool:
        raise ValueError("not yes or no")
    return v


def _text(v) -> str:
    if not isinstance(v, str) or len(v) > _MOST_TEXT:
        raise ValueError("not a code")
    return v


def _codes(v) -> list:
    return [_text(c) for c in _list(v, _MOST_CODES)]


def _figure(v) -> dict:
    if not isinstance(v, dict):
        raise ValueError("not a figure")
    sigma = v.get("raw_sigma")
    return {
        "raw": _number(v.get("raw")),
        "raw_sigma": None if sigma is None else _number(sigma, 0),
        "reasons": _codes(v.get("reasons")),
    }


def _share(v) -> float:
    return _number(v, 0, 1 + 1e-9)


def _run(v, nx: int, ny: int) -> tuple[int, int]:
    row = _whole(v[0], 0, ny - 1)
    return row, _whole(v[1], 0, nx - 1)


def _drawn(v) -> dict:
    if not isinstance(v, dict):
        raise ValueError("nothing to draw")
    nx, ny = (_whole(v.get(k), 1, MASK_SIDE) for k in ("nx", "ny"))
    most = ny * (nx // 2 + 1)
    empty = []
    for run in _list(v.get("empty"), most):
        row, first = _run(_list(run, 3, 3), nx, ny)
        empty.append([row, first, _whole(run[2], 1, nx - first)])
    counted = []
    for run in _list(v.get("counted"), most):
        row, first = _run(_list(run, 3, 3), nx, ny)
        counted.append([row, first, [_number(h) for h in _list(run[2], nx - first, 1)]])
    return {
        **{k: _point(v.get(k)) for k in ("origin", "u", "v", "normal", "base")},
        "band": _number(v.get("band"), 0),
        "cell": _number(v.get("cell"), 0),
        "nx": nx,
        "ny": ny,
        "empty": empty,
        "counted": counted,
    }


def _mesh_figure(found: dict) -> dict:
    return {
        "twice_share": _share(found.get("twice_share")),
        "unjoined_share": _share(found.get("unjoined_share")),
        "told": _flag(found.get("told")),
        "reasons": _codes(found.get("reasons")),
        "drawn": _drawn(found.get("drawn")),
    }


def _area(found: dict) -> dict:
    return _mesh_figure(found) | {
        **{k: _figure(found.get(k)) for k in ("surface", "seen", "coarse")},
        "no_surface_share": _share(found.get("no_surface_share")),
    }


def _volume(found: dict) -> dict:
    return _mesh_figure(found) | {
        **{k: _figure(found.get(k)) for k in ("above", "below")},
        **{
            k: [_number(x) for x in _list(found.get(k), 2, 2)]
            for k in ("above_range", "below_range")
        },
        "empty_share": _share(found.get("empty_share")),
        "widest_hole": _number(found.get("widest_hole"), 0),
    }


def _section(found: dict) -> dict:
    lines = _list(found.get("polylines"), MOST_LINES, 1)
    closed = [_flag(c) for c in _list(found.get("closed"), len(lines), len(lines))]
    # Thinning keeps each line's last point besides.
    left = MOST_POINTS + 2 * MOST_LINES
    for line in lines:
        left -= len(_list(line, left, 1))
    out = {
        "polylines": [[_point(p) for p in line] for line in lines],
        "closed": closed,
        "capped": _flag(found.get("capped", False)),
        "reasons": _codes(found.get("reasons")),
        "width": _figure(found.get("width")),
        "height": _figure(found.get("height")),
    }
    ends = found.get("along")
    if ends is None:
        return out
    if not isinstance(ends, dict):
        raise ValueError("not the ends of a cut")
    if "refused" in ends:
        return out | {"along": {"refused": _text(ends["refused"])}}
    along = ends.get("along")
    return out | {
        "along": {
            "along": None if along is None else _figure(along),
            "level": _figure(ends.get("level")),
            "reasons": _codes(ends.get("reasons")),
        }
    }


_KINDS = {"area": _area, "volume": _volume, "section": _section}


def checked(kind: str, found: object) -> dict:
    """The stored figure of a shape of `kind`, or ValueError."""
    if not isinstance(found, dict):
        raise ValueError("not a figure")
    return _KINDS[kind](found)
