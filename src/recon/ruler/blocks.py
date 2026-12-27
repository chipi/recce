"""Listed cameras that were taken one after another, moved together: a chain hanging off one
hinge reads as one line, not as forty names."""

from __future__ import annotations

import numpy as np

# Unlisted photographs that may lie between two of one block.
MOST_GAP = 2


def blocks(groups: list[tuple[str, list[dict]]], order: list, differences: dict) -> list[dict]:
    """`groups`: (pattern, its cameras); `order`: every photograph in capture order;
    `differences`: camera key -> [(position share, rotation degrees, the pair's two runs)]."""
    at = {key: i for i, key in enumerate(order)}
    found = []
    for pattern, cameras in groups:
        keys = sorted(((c["run_id"], c["photo_id"]) for c in cameras), key=at.__getitem__)
        run: list = []
        for key in keys:
            if run and (key[0] != run[-1][0] or at[key] - at[run[-1]] > MOST_GAP + 1):
                found.append(_block(pattern, run, differences))
                run = []
            run.append(key)
        if run:
            found.append(_block(pattern, run, differences))
    return sorted(found, key=lambda b: (at[b["run_id"], b["from"]], b["pattern"]))


def _block(pattern: str, keys: list, differences: dict) -> dict:
    # A camera placed differently in one run is described by that run's pairs.
    odd = pattern.removeprefix("placed differently in ")
    rows = [
        (position, rotation)
        for key in keys
        for position, rotation, runs in differences[key]
        if odd == pattern or odd in runs
    ]
    position, rotation = (np.array(column) for column in zip(*rows, strict=True))
    said = {
        "run_id": keys[0][0],
        "from": keys[0][1],
        "to": keys[-1][1],
        "count": len(keys),
        "pattern": pattern,
        "position_median": float(np.median(position)),
        "position_max": float(position.max()),
        "rotation_median_deg": float(np.median(rotation)),
        "rotation_max_deg": float(rotation.max()),
    }
    said["line"] = (
        f"{said['from']}"
        + (f" to {said['to']}" if len(keys) > 1 else "")
        + f" ({len(keys)}): position {said['position_median']:.3g} median,"
        f" {said['position_max']:.3g} max of scene size; rotation {said['rotation_max_deg']:.3g}"
        f" deg max; {pattern}"
    )
    return said
