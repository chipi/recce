"""Every limit a finding rests on, each with where its number comes from. The analysis lists them,
so that a reader sees which statements rest on a first guess."""

from __future__ import annotations

from recon import advice, photo_reason
from recon.ruler import agreement

GUESS = "a first guess, to be tuned on the ladder"

# A fifth of the capture missing is a part of the subject missing.
NOT_PLACED_BLOCKS = 0.2
# The capture advice reports cameras that disagree with the phone's poses above this share.
NOT_CONFIRMED_WEAKENS = 0.03
# A stretch of the walk is this many consecutive photographs, as the capture advice counts it.
STRETCH = advice.MIN_RUN
# A first guess. The one healthy baseline measured, ETH3D kicker, has 3.88.
TRACK_LENGTH_MIN = 3.0
# A first guess. ETH3D kicker has about 770 points for each placed photograph.
POINTS_PER_PHOTO_MIN = 200
# A first guess. Healthy passes measured so far lie near 0.75 to 0.9 px.
REPROJECTION_MAX_PX = 1.5
# The product's own rule of a blurred photograph, measured (recon.photo_reason).
BLURRED_OF_MEDIAN = photo_reason.BLURRED_OF_MEDIAN
# The product's own rule of a mostly clipped photograph (recon.photo_reason).
MOSTLY_CLIPPED = photo_reason.MOSTLY
# A first guess: this share of a set blurred or clipped is a habit, not a slip.
BAD_PHOTOS_SHARE = 0.1
# The product's own limit of "one height" in metres (recon.advice).
ONE_HEIGHT_M = advice.ONE_HEIGHT_IQR_M
# A first guess for a model of unknown size: the middle half of the heights against the distance
# to what is photographed.
ONE_HEIGHT_OF_DISTANCE = 0.1
# A first guess: the next photograph shows less than this of the sparse points of the one before.
SHARED_POINTS_MIN = 0.2
# A first guess, without sparse points: the view turns this much from one photograph to the next.
STEP_TURN_DEG = 45.0
# A first guess, without sparse points: the step against the distance to what is photographed.
STEP_OF_DISTANCE = 0.5
# A first guess: this share of the cameras looking at one spot makes it a walk around a subject.
INWARD_SHARE = 0.8
# A first guess: a camera looks at the spot when it lies within this angle of its axis.
INWARD_ANGLE_DEG = 45.0
# A first guess: a walk around a subject that misses this much of the circle is not closed; more
# than half a circle missing is a capture of one side, and nothing is said.
RING_GAP_DEG = 60.0
# A first guess: the steps lie along the view, and the view hardly turns.
FORWARD_COSINE = 0.9
FORWARD_TURN_DEG = 10.0
# A first guess. ETH3D kicker, whose dense mesh is visibly holed, has a median of 0.66.
COVERED_FAIR = 0.75
# The ruler's widest level (recon.ruler.agreement): 2% of the scene's size.
FAR_OF_SCENE = agreement.LEVELS[-1]
# A first guess: this share of the sparse points farther than that, or hidden by the mesh.
FAR_SHARE_MAX = 0.1
HIDDEN_SHARE_MAX = 0.1
# A first guess: a solved focal length this far from the one the file stated.
FOCAL_OFF_PRIOR = 0.05
# A first guess: one step that takes this share of the seconds dominates.
DOMINANT_STEP = 0.5

# A first guess, set after seeing both trial sets: this share of the surface seen by fewer than
# three cameras. ETH3D kicker, 31 photographs of a room, has 0.19; a phone's 89 round a table 0.004.
FEW_VIEWS = 3
FEW_VIEWS_SHARE = 0.1
# A first guess for the estimate of how many photographs more: the guidance's two thirds overlap
# (recon.advice) puts a spot in about three neighbouring photographs, at each of three heights.
TARGET_VIEWS = 9
# First guesses, set after seeing the desk set, for a patch over the lens: its least share of the
# frame, the grey step per pixel inside it and at its rim, on a copy 160 px long.
PATCH_SHARE = 0.008
PATCH_SMOOTH = 5.0
PATCH_EDGE = 12.0
# A first guess: the mean change in grey of a 40 x 30 copy that says the scene moved.
SCENE_MOVED = 6.0
# First guesses, set after seeing the desk set, for a veil: the darkest twentieth of the picture
# is this many times the set's median, and this many grey levels over it.
VEIL_RATIO = 1.6
VEIL_LEVELS = 20.0
# A first guess: the softest edge direction is this much less sharp than the sharpest. Sharp and
# unevenly textured photographs of the desk set lie between 0.65 and 0.97.
MOTION_RATIO = 0.6
# A first guess: this share of the rays at a place of the preview's gap meets the mesh there.
GAP_FILLED = 0.8

# A first guess, set after seeing the desk set: of the places the central rays meet, this
# percentage nearest the looked-at spot bounds the subject.
SUBJECT_HITS_KEPT = 80
# The matching strategies under which the order of the photographs matters (recon.sfm_pairs).
ORDERED_MATCHING = ("sequential", "retrieval")

# A first guess: expected smear over this many pixels of the working size blurs what the dense
# step sees.
SMEAR_PX = 3.0
# A first guess: this share of the photographs with an estimate, over it, is a habit of the capture.
SMEAR_SHARE = 0.1
# A first guess: photographs no farther apart in time than this give a rate of movement.
RATE_GAP_S = 3.0
# A first guess: fewer photographs with an estimate than this say nothing of a set.
SMEAR_LEAST = 8
# A first guess: under this rank correlation the estimate does not follow the measured softness.
TRACKS_SOFTNESS = 0.3
# A first guess for the handheld rule: longer than this many times 1 / (35 mm focal length).
HANDHELD_SLACK = 1.05
# Exposure value at ISO 100: an office is 7 to 9, a home at night 3 to 6, outdoor daylight 12 to
# 15 (the usual photographic tables). Where dim begins is a first guess.
DIM_EV = 6.0
# A first guess: this share of a set in dim light makes it a property of the whole capture.
DIM_SHARE = 0.8
# A first guess: a change of exposure between neighbours, in stops, that shows in the texture.
EXPOSURE_JUMP_EV = 1.0
# A first choice from four real sets: jumps in 1 of 76 and 2 of 142 neighbouring pairs were noise,
# so this share of the pairs, over three times those, makes the jumps a habit of the capture.
EXPOSURE_JUMP_SHARE = 0.05
# A first choice: one difference this large, in stops (eight times the light), is said however
# rare. No set checked so far says where it should lie.
EXPOSURE_JUMP_LARGE_EV = 3.0
# A first guess: the faster shutter the menu names, as the fraction 1/250.
FAST_SHUTTER_S = 1 / 250
# First guesses for why the dark parts of a photograph are grey: the mesh's own colours there are
# within this many grey levels (a pale scene); this much of the picture is clipped bright and the
# camera looks no further down than this (a lamp).
PALE_WITHIN = 20.0
# A first guess: the camera has turned this far within a stretch, so it looks at something else.
SMUDGE_TURN_DEG = 45.0
LAMP_CLIPPED = 0.02
LAMP_PITCH_DEG = -10.0
# A first choice. One photograph from another lens is a stray file (a map, another person's
# camera) and no habit of the capture; from two on it was taken on purpose, and at 1 in 25 of the
# set it is a part of it. Counted over all other lenses together, so a zoom moved through counts.
LENS_LEAST = 2
LENS_SHARE = 0.04
# The classes of severity, the worst first. The plan ranks by them before any share.
SEVERITIES = ("blocks", "weakens", "limit", "note")

# A first guess: smear over this many pixels of the working size is heavy.
SMEAR_HEAVY_PX = 10.0
# A first guess, set after seeing the desk set at 43 of 88: this share of the photographs over
# SMEAR_PX by the lower estimate is a property of the capture, not a slip.
SMEAR_MANY = 1 / 3
# A first guess: in dim light, more than this share over SMEAR_HEAVY_PX by the lower estimate
# leaves part of the subject out.
SMEAR_BLOCKS_SHARE = 0.5
# A first guess: dim light that concerns this share of the set is a cause of the whole capture.
ROOT_SHARE = 0.5

_GUESSED = (
    "SMEAR_HEAVY_PX SMEAR_MANY SMEAR_BLOCKS_SHARE ROOT_SHARE "
    "SMEAR_PX SMEAR_SHARE RATE_GAP_S SMEAR_LEAST TRACKS_SOFTNESS HANDHELD_SLACK DIM_EV "
    "DIM_SHARE EXPOSURE_JUMP_EV EXPOSURE_JUMP_SHARE EXPOSURE_JUMP_LARGE_EV SMUDGE_TURN_DEG "
    "FAST_SHUTTER_S PALE_WITHIN LAMP_CLIPPED "
    "LAMP_PITCH_DEG "
    "SUBJECT_HITS_KEPT LENS_LEAST LENS_SHARE "
    "FEW_VIEWS FEW_VIEWS_SHARE TARGET_VIEWS PATCH_SHARE PATCH_SMOOTH PATCH_EDGE SCENE_MOVED "
    "VEIL_RATIO VEIL_LEVELS MOTION_RATIO GAP_FILLED "
    "TRACK_LENGTH_MIN POINTS_PER_PHOTO_MIN REPROJECTION_MAX_PX BAD_PHOTOS_SHARE "
    "ONE_HEIGHT_OF_DISTANCE SHARED_POINTS_MIN STEP_TURN_DEG STEP_OF_DISTANCE INWARD_SHARE "
    "INWARD_ANGLE_DEG RING_GAP_DEG FORWARD_COSINE FORWARD_TURN_DEG COVERED_FAIR FAR_SHARE_MAX "
    "HIDDEN_SHARE_MAX FOCAL_OFF_PRIOR DOMINANT_STEP NOT_PLACED_BLOCKS"
).split()

_STATED = {
    "NOT_CONFIRMED_WEAKENS": "recon.advice: cameras that disagree with the device's poses",
    "STRETCH": "recon.advice.MIN_RUN",
    "BLURRED_OF_MEDIAN": "recon.photo_reason, measured on sharp ETH3D photographs",
    "MOSTLY_CLIPPED": "recon.photo_reason",
    "ONE_HEIGHT_M": "recon.advice.ONE_HEIGHT_IQR_M",
    "FAR_OF_SCENE": "recon.ruler.agreement.LEVELS",
}


def listed() -> dict:
    return {
        name.lower(): {"value": globals()[name], "from": _STATED.get(name, GUESS)}
        for name in sorted([*_GUESSED, *_STATED])
    }
