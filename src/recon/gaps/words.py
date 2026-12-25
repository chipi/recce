"""What a gap says to the person holding the camera.

Each gap's `text` has a tag (`label`), a line for the strip over the camera (`short`, at most
`SHORT_MAX` characters), what to do (`title`), how many photographs and from where
(`instruction`), what goes wrong in the result otherwise (`why`) and, apart from all of them,
the measured facts (`where`). The words speak of the scene, never of the model or the solver.
"""

SHORT_MAX = 34

# The tag on a card and a pin; `apps/studio/src/lib/model.ts` carries the same ones.
LABELS = {
    "not_seen": "Hidden side",
    "no_depth": "Shiny spot",
    "few_photos": "Few photos",
    "grazing": "Slanted view",
    "far": "Too far",
    "thin_angle": "One side",
    "photo_not_joined": "Not used",
    "pose_disagreement": "Misplaced",
}

# An anchor farther than this from the gap is not where to stand.
NEAR_M = 2.0

# variant -> (kind, short, title, instruction, why). `{two}` is "one from a step to the left and
# one from a step to the right", with the photograph to start from when one is near.
_WORDS = {
    "hidden": (
        "not_seen",
        "Shoot behind this from two sides",
        "Step round and shoot behind this",
        "3 more photos from within 2 m, {round}.",
        "What is behind this edge will be a hole.",
    ),
    "seen_once": (
        "not_seen",
        "Shoot it again from two sides",
        "Shoot behind this from two sides",
        "2 more photos, {two}.",
        "Only one photo shows what is behind this, so it will be a hole.",
    ),
    "no_depth": (
        "no_depth",
        "Get closer, unless it is glass",
        "Move closer, unless it is glass",
        "2 photos from closer, a step apart. Glass, a mirror or a dark, shiny surface needs "
        "nothing: the full pass fills it from your photos.",
        "Anything else here stays a hole.",
    ),
    "seen_by_one": (
        "few_photos",
        "Shoot it again from two sides",
        "Shoot this again from two sides",
        "2 more photos, {two}.",
        "With one photo only, this part can come out wrong.",
    ),
    "grazing": (
        "grazing",
        "Face it straight on",
        "Shoot this from straight in front",
        "2 photos facing it, not looking along it.",
        "Seen only from the side, it comes out bumpy or smeared.",
    ),
    "far": (
        "far",
        "Get closer: within 2 m",
        "Move closer, within 2 m",
        "2 photos of it from within 2 m, a step apart.",
        "From this far, it comes out blurred and rough.",
    ),
    "one_side": (
        "thin_angle",
        "Move to the side, shoot again",
        "Shoot this from further round",
        "3 more photos, moving a little further round it each time.",
        "Seen from one side only, its depth comes out wrong.",
    ),
    "seen_by_two": (
        "few_photos",
        "Take 2 more photos of this",
        "Take 2 more photos of this",
        "2 more photos from close by, one from further left and one from further right.",
        "Two photos are too few: this part can come out wrong.",
    ),
    "too_few_in_all": (
        "few_photos",
        "Keep shooting, with overlap",
        "Keep shooting",
        "Take more photos, each showing at least half of what the one before shows.",
        "Recce needs {photos} photos that fit together before it can say what is missing.",
    ),
    "not_used": (
        "photo_not_joined",
        "Retake {photo}",
        "Retake {photo}",
        "2 photos from the same spot, each showing at least half of what it shows.",
        "It is left out: {reason}.",
    ),
    "misplaced": (
        "pose_disagreement",
        "Shoot this stretch again, slowly",
        "Shoot this stretch again, slowly",
        "3 or more photos of this stretch, moving slowly, with edges and objects in view and "
        "nothing over the lens.",
        "{count} here may be out of place, so edges can come out doubled or blurred.",
    ),
}

VARIANTS = {variant: row[0] for variant, row in _WORDS.items()}

_LEFT_OUT = {
    "no_pairs_matched": "it shows nothing that the other photos show",
    "too_few_matches": "too little of it shows in the other photos",
}


def photo_name(photo_id: str) -> str:
    """`photo 19` for the Studio's and the phone's numbered files, else the file's own name."""
    stem = photo_id.rsplit(".", 1)[0]
    return f"photo {int(stem)}" if stem.isascii() and stem.isdigit() else photo_id


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def photo_list(photo_ids: list[str], most: int = 5) -> str:
    """The photographs of a stretch, as a line of facts."""
    names = [photo_name(p) for p in photo_ids]
    if all(n.startswith("photo ") for n in names):
        names = [n.removeprefix("photo ") for n in names]
        head = "Photo" if len(names) == 1 else "Photos"
    else:
        head = "File" if len(names) == 1 else "Files"
    if len(names) > most:
        return f"{head} {', '.join(names[:most])} and {len(names) - most} more"
    return f"{head} {_list(names)}"


def place_line(
    height_m: float | None, length_m: float | None, anchor: dict | None, named: bool = False
) -> str:
    """The measured facts, apart from the instruction. With `named`, the instruction above already
    names the anchor's photograph."""
    parts = []
    if length_m is not None:
        parts.append(f"{length_m:.1f} m long")
    if height_m is not None:
        if height_m < 0.3:
            parts.append("at floor level")
        elif height_m > 2.0:
            parts.append(f"high up, {height_m:.1f} m above the floor")
        else:
            parts.append(f"{height_m:.1f} m above the floor")
    if anchor:
        there = "there" if named else f"where {photo_name(anchor['photo_id'])} was taken"
        parts.append(f"{anchor['distance_m']:.1f} m from {there}")
    line = ", ".join(parts)
    return line[:1].upper() + line[1:]


def words(
    variant: str,
    *,
    place: dict | None = None,
    photo_id: str | None = None,
    reason: str | None = None,
    count: int = 0,
    photos: int = 3,
    where: str = "",
) -> dict:
    """The `text` of one gap. `place` is what was measured: `length_m`, `height_m` and `from`, the
    nearest photograph as `{photo_id, distance_m}`; `where` stands in for it."""
    kind, short, title, instruction, why = _WORDS[variant]
    place = place or {}
    anchor = place.get("from")
    near = anchor if anchor and anchor["distance_m"] <= NEAR_M else None
    at = f" of where {photo_name(near['photo_id'])} was taken" if near else ""
    name = photo_name(photo_id) if photo_id else ""
    fill = {
        "two": f"one from a step to the left and one from a step to the right{at}",
        "round": f"stepping to the left and to the right{at}",
        "photo": name,
        "reason": _LEFT_OUT.get(reason, "it does not fit with the other photos"),
        "count": f"{count} photo" if count == 1 else f"{count} photos",
        "photos": photos,
    }
    short, title = short.format(**fill), title.format(**fill)
    if len(short) > SHORT_MAX:
        short = "Retake this photo"
    out = {
        "label": LABELS[kind],
        "short": short,
        "title": title,
        "instruction": instruction.format(**fill),
        "why": why.format(**fill),
    }
    named = near is not None and ("{two}" in instruction or "{round}" in instruction)
    if line := where or place_line(place.get("height_m"), place.get("length_m"), anchor, named):
        out["where"] = line
    return out
