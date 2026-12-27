"""The action menu: what a person can shoot differently, what Recce can run differently and what
gives the model its size. `recce_can` says whether the product does it today, and `how` by which
request, workflow step or control. An action says what it changes; it promises no result."""

from __future__ import annotations


def _action(kind: str, do: str, why: str, cost: str, how: str | None) -> dict:
    return {
        "kind": kind,
        "do": do,
        "why": why,
        "cost": cost,
        "recce_can": how is not None,
        "how": how,
    }


_FULL_RUN = "POST /api/v1/projects/{id}/full-pass"
_WORKFLOW = (
    "duplicate the workflow (POST /api/v1/workflows), set {what} (PUT /api/v1/workflows/{{id}}),"
    " give it to the project (PATCH /api/v1/projects/{{id}}) and start a full pass"
)
_CAPTURE = "add the photographs to the project and start a full pass (" + _FULL_RUN + ")"

ACTIONS: dict[str, dict] = {
    "retake-stretch": _action(
        "capture",
        "Shoot the listed stretch again, slowly and in smaller steps, with detail in every frame.",
        "Gives those photographs neighbours to match with.",
        "about as many photographs as the stretch has",
        _CAPTURE,
    ),
    "smaller-steps": _action(
        "capture",
        "Take smaller steps, so each photograph shows about two thirds of the one before.",
        "More of each surface is in several photographs, from places a little apart.",
        "up to twice the photographs for the same subject",
        _CAPTURE,
    ),
    "two-heights": _action(
        "capture",
        "Go round twice more, once lower and once higher.",
        "Shows tops, undersides and ledges from directions the capture lacks.",
        "about two further rounds of photographs",
        _CAPTURE,
    ),
    "close-loop": _action(
        "capture",
        "Carry the walk round to where it began, with a few photographs of the same view.",
        "Adds the side the walk left out and ties its two ends to each other.",
        "the photographs of the missing arc",
        _CAPTURE,
    ),
    "step-sideways": _action(
        "capture",
        "Move sideways or around the subject while shooting, not only forward.",
        "Depth is told apart by views from places beside each other.",
        "one further pass along the subject",
        _CAPTURE,
    ),
    "tilt-round": _action(
        "capture",
        "Go round once more with the camera tilted 20 to 30 degrees from before.",
        "Views in other directions let the focal length and the depths be told apart.",
        "one further round",
        _CAPTURE,
    ),
    "move-slower": _action(
        "capture",
        "Stop for each photograph, or move and turn more slowly.",
        "The scene crosses less of the sensor while the shutter is open.",
        "a slower walk; the listed photographs again",
        _CAPTURE,
    ),
    "faster-shutter": _action(
        "capture",
        "Where the camera allows it, use shutter priority at 1/250 s or faster.",
        "A shorter exposure smears less; the camera raises the ISO, and with it the noise.",
        "no further photographs beyond the retakes",
        _CAPTURE,
    ),
    "more-light": _action(
        "capture",
        "Add light or shoot in daylight; for close work, a flash or a lamp on the camera.",
        "The camera can use a shorter exposure and a lower ISO.",
        "setting up light, then the retakes",
        _CAPTURE,
    ),
    "wider-lens": _action(
        "capture",
        "Use a wider lens, or the wide end of the zoom.",
        "The same movement crosses fewer pixels; each pixel then covers more of the subject.",
        "a new capture",
        _CAPTURE,
    ),
    "lock-exposure": _action(
        "capture",
        "Lock exposure and white balance for the whole set, where the camera allows it.",
        "Neighbouring photographs agree in brightness and colour.",
        "none",
        None,
    ),
    "clear-lens": _action(
        "capture",
        "Keep fingers, straps and the housing's edge out of the frame.",
        "A covered corner shows none of the scene and can be painted onto the model.",
        "no further photographs beyond the retakes",
        _CAPTURE,
    ),
    "wipe-lens": _action(
        "capture",
        "Wipe the lens, and keep bright lamps out of the frame or behind you.",
        "A smudge or glare lays a veil over the picture, which hides faint detail and dulls the"
        " colour of the texture.",
        "a cloth; the listed photographs again",
        _CAPTURE,
    ),
    "even-light": _action(
        "capture",
        "Light the subject evenly, and keep lamps and windows out of the frame.",
        "Clipped or dark parts of a picture hold nothing to match.",
        "setting up light, then the retakes",
        _CAPTURE,
    ),
    "add-texture": _action(
        "capture",
        "Lay printed pages, tape or markers on blank or glossy surfaces before shooting.",
        "The photographs have points to match where the surface itself has none.",
        "some minutes to place them, then a new capture",
        _CAPTURE,
    ),
    "thorough-features": _action(
        "processing",
        "Run the pass with the thorough feature search.",
        "Features are pooled over several sizes and matched again; the search runs on the"
        " processor, not the graphics card, and takes longer.",
        "one full pass, slower than the standard search",
        _WORKFLOW.format(what="the step sfm's setting sift to thorough")
        + " (sent only when the dense mesh or the splat is on)",
    ),
    "dense-full-size": _action(
        "processing",
        "Build the dense mesh from the pictures at their full working size.",
        "The dense step halves the pictures no times in place of once, so it sees finer detail; it"
        " needs more memory and time.",
        "one dense step, with about four times the pixels",
        _WORKFLOW.format(what="the step dense's setting resolution_level to 0"),
    ),
    "add-dense": _action(
        "processing",
        "Add the dense mesh to the finished pass.",
        "A surface from the photographs themselves, beside the one from depth.",
        "one dense step; the cameras are kept",
        _FULL_RUN + ' with {"add": ["dense"]}',
    ),
    "from-scratch": _action(
        "processing",
        "Run the pass again from scratch.",
        "Nothing of an earlier pass is reused; placement can come out differently.",
        "one full pass",
        _FULL_RUN + ' with {"from_scratch": true}',
    ),
    "more-features": _action(
        "processing",
        "Raise the number of features sought in each photograph.",
        "More features give more to match on faint texture.",
        "a longer camera step",
        None,
    ),
    "leave-out-bad": _action(
        "processing",
        "Look at the listed photographs, reject those that are spoilt, and run the pass again.",
        "Spoilt pictures no longer take part in matching or in the texture.",
        "a look at each, and one full pass",
        "PATCH /api/v1/projects/{id}/photos marks them rejected; then " + _FULL_RUN,
    ),
    "print-markers": _action(
        "reference",
        "Print the scale markers at 100% and lay a sheet in view before shooting.",
        "The pass reads the markers and gives the model metres.",
        "one printed A4 sheet and a new capture",
        "Print scale markers (GET /api/v1/markers/sheet.pdf), then capture and run a full pass",
    ),
    "set-distance": _action(
        "reference",
        "Measure one distance on the subject, and set it between the same two points in the model.",
        "The model gets metres from that distance; a second distance checks the first.",
        "a tape measure and two points picked in the Studio",
        "PUT /api/v1/projects/{id}/scale-reference with the two points and the distance",
    ),
    "fewer-products": _action(
        "processing",
        "Switch off a product you do not use, or halve the dense step's pictures once more.",
        "The pass has less to compute in its longest step.",
        "none; the product switched off is not made",
        _WORKFLOW.format(what="the product step off, or dense's resolution_level higher"),
    ),
}
