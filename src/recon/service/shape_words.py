"""Every sentence a person reads of a measured shape, by code. Written for someone who is no
surveyor (ADR-0054)."""

from __future__ import annotations

TITLES = {
    "length": "Length along the path",
    "height": "Height",
    "angle_level": "Angle from level",
    "angle_planes": "Angle between the two surfaces",
    "surface": "Area of the surface",
    "seen_from_above": "Area seen from above",
    "above": "Volume above the base",
    "below": "Volume below the base",
    "width": "Width of the cut",
    "cut_height": "Height of the cut",
    "along": "Length along the cut",
    "level": "Level distance between the two ends",
}

# Why there is no figure.
REASONS = {
    "bad_shape": "These spots do not make a shape of this kind.",
    "bad_points": "These spots do not make a shape of this kind.",
    "not_finite": "One of the spots is not a place on the model.",
    "bad_sigma": "One of the spots is not a place on the model.",
    "too_few_spots": "More spots are needed.",
    "too_many_spots": "There are too many spots for one shape.",
    "too_close": "The spots are too close together to tell them apart: pick them farther apart.",
    "in_a_line": "The spots lie almost on one line: pick one off to the side.",
    "outline_crosses": "The outline crosses itself: click the corners in order round the edge.",
    "bad_band": "The outline is too narrow to measure inside it.",
    "bad_plane": "These spots do not fix a cut.",
    "bad_up": "Which way is up is not known for this model.",
    "no_surface": "The model has no surface inside the outline or along the cut.",
    "too_thin": "The outline is too narrow to measure inside it.",
    "end_off_outline": "One end is not on the cut line: pick both ends on the line.",
    "empty_mesh": "The model has no surface to measure on.",
    "bad_mesh": "The model's file could not be read.",
    "bad_size": "The model's size cannot be read.",
    "too_many_shapes": "There are too many shapes to work out at once.",
    "level_unknown": "How level this model is has not been measured well enough: click three"
    " spots of floor, and it is taken as level.",
    "up_unknown": "Which way is up is not known for this model, so this cannot be measured.",
    "up_not_checked": "Which way up this mesh stands was not checked, so this cannot be"
    " measured on it.",
    "floor_needed": "Which way up this mesh stands was not checked: click three spots of floor,"
    " and it is taken as level.",
    "not_joined": "{share} of the outline has only a surface that is not joined to the one your"
    " clicks are on, so it cannot be told what belongs. Click the corners on one surface.",
    "lies_twice": "Over {share} of the outline the surface lies over itself, as under a roof or an"
    " overhang, so no figure would be right.",
    "big_hole": "One hole in the surface is too wide against the outline: what stands or lies in"
    " it cannot be guessed.",
    "rough_preview": "Measuring this needs a finished full model; the quick preview is too rough.",
    "points_or_splat": "Measuring this needs a surface: a point cloud or a splat has none. Show a"
    " mesh and click on that.",
    "no_mesh": "This pass has no mesh to measure on: add a dense mesh or the fused mesh to it.",
    "other_frame": "The mesh behind this view stands differently from the one the spots were"
    " clicked on: click them on the other model.",
    "earlier_pass": "This is an earlier pass: its shapes can be looked at and not added to.",
    "mostly_holes": "{share} of the outline has no surface under it, which is too much to give a"
    " figure.",
    "interrupted": "The Studio was stopped while it was working this out: try again.",
    "cancelled": "This was stopped before it was finished: try again.",
    "out_of_memory": "This computer did not have enough memory to work this out: close other"
    " programs and try again.",
    "stopped": "The work was stopped by the system, often for lack of memory: try again.",
    "timed_out": "This took too long and was stopped: try a smaller shape.",
    "failed": "This could not be worked out: try again.",
    "not_worked_out": "This is not worked out yet: open it in the Studio.",
    "working": "Still being worked out.",
    "too_many": "This project holds as many shapes as it can: delete some first.",
}

# What stands beside a figure.
NOTES = {
    "picking_assumed": "How exactly the spots were picked was not recorded; a typical pick is"
    " assumed.",
    "holes": "{share} of the outline has no surface to count.",
    "holes_range": "{share} of the outline has no surface to count, so a range is given. Each hole"
    " is filled level with the surface round it; a deeper pit or a higher peak inside a hole is"
    " not covered. The range also covers your clicks and, where that is known, how sure the size"
    " is.",
    "floaters_dropped": "Small loose pieces floating apart from the surface were left out.",
    "another_surface": "Another surface lies above or below this one; only the one your clicks"
    " are on is counted.",
    "not_joined": "Part of the inside of the outline has only a surface that is not joined to the"
    " one your clicks are on; it is not taken for that surface.",
    "surfaces_overlap": "In places the surface lies over itself, as under a roof or an overhang,"
    " so there is no plus-or-minus.",
    "joined_unsure": "It could not be told which surface your clicks are on: the largest inside"
    " the outline was taken, and there is no plus-or-minus.",
    "rough_surface": "The surface is rough. The model's own surface measures {own}; this is"
    " {smooth}, of a smoothed copy.",
    "plane_upright": "The surface picked is upright, so this is the distance from it.",
    "near_level": "The surface is level to within what the picks can tell.",
    "near_parallel": "The two surfaces are parallel to within what the picks can tell.",
    "spots_not_flat": "The spots are not on one flat surface, which makes the figure less sure.",
    "gaps": "The cut line has gaps where the model has no surface.",
    "open": "The cut line does not close on itself.",
    "plane_level": "The cut is level, so width and height are its long and short sides.",
    "gap_between_ends": "The two ends are on separate pieces of the cut line, so no length along"
    " it is given.",
    "shorter_way": "The cut line closes on itself: the shorter way round is given.",
    "outline_upright": "The outline stands upright, so it has no area seen from above.",
    "up_estimated": "Which way is up is an estimate, so level and upright are close and not exact.",
    "up_not_checked": "No area seen from above: which way up this mesh stands was not checked."
    " Click three spots of floor to have it.",
    "level_unknown": "No area seen from above: "
    + REASONS["level_unknown"][0].lower()
    + REASONS["level_unknown"][1:],
    "side_unknown": "Which side is up is not known, so the distance from the surface is given.",
    "no_size": "The model's size is not known, so figures are in its own units.",
    "size_not_checked": "The model's size has not been checked, so there is no plus-or-minus.",
    "size_gps": "The size comes from GPS, which does not say how sure it is, so there is no"
    " plus-or-minus.",
    "size_other_frame": "The size known for this pass does not belong to this mesh, so figures"
    " are in the model's own units.",
}

NO_SIZE = "No size: figures are in the model's own units."
EARLIER = "From an earlier pass."

_PICKS = "how exactly the spots were picked"
_SIZE = "how sure the size is"
_NOT_MODEL = "not how close the model is to the real thing"


def covers(kind: str, sized: bool, notes: set[str], floor: bool = False) -> str:
    """What the plus-or-minus of a shape's figures covers; `floor`: a figure rests on level."""
    if kind == "section":
        inside = [_SIZE] if sized else [_PICKS]
    else:
        inside = [_PICKS] + ([_SIZE] if sized and kind != "angle" else [])
    if floor:
        inside.append("how level the floor is")
    left = [_NOT_MODEL]
    if "rough_surface" in notes:
        left.append("how fine the model's surface is")
    listed = " and ".join([", ".join(inside[:-1]), inside[-1]] if len(inside) > 2 else inside)
    return f"The plus-or-minus covers {listed}; {', nor '.join(left)}."


def percent(share: float) -> str:
    said = share * 100
    return "Less than 1%" if said < 1 else f"{said:.0f}%"


def note(code: str, **values: str) -> dict:
    return {"code": code, "text": NOTES[code].format(**values)}


def reason(code: str, **values: str) -> dict:
    code = code if code in REASONS else "failed"
    return {"code": code, "text": REASONS[code].format(**values)}
