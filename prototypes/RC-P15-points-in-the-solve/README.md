# RC-P15: Surveyed points in the solve

**Proves:** whether a last adjustment of a solved model, with the control points' marks in it and
each point held softly at its surveyed place, lowers the error at points it never saw, with
pycolmap alone. It is step 1 of [RFC-0029](../../docs/rfc/RFC-0029-points-and-gps-inside-the-solve.md),
design A, made after Step 0.

**Proven when:** on made scenes that bend as real ones do, the adjustment lowers the median check
error of the bent ones, leaves a sound one as it was, names a control point that is 10 cm off, and a
rule that reads only control points and photographs says when to keep the result.

**Status (2027-01-01): partly proven, on made scenes only.** The adjustment works with no new
dependency where the lens is refit. A wrong point is named when it is large beside the survey's
accuracy. No rule read from the control points decides well whether to keep the result. No real set
has been run.

## How the survey is held

pycolmap 4.2.1 weighs no point and no single observation (RFC-0029). Each control point is a new 3D
point with its marks as observations, and **three synthetic cameras that cannot move**, looking
along the three axes, each see the surveyed place at their middle.

A move `d` of the point across such a camera is `f d / D` pixels, at focal length `f` and distance
`D`. An image residual weighs as `1/s`, `s` being its standard deviation in pixels, and each axis is
seen by two of the three cameras. So

    f = D s / (sqrt(2) sigma)

makes the survey weigh as `1/sigma` metres on every axis. `s` is read from the model (the median of
the points' mean reprojection errors over 1.2, about 0.4 px here), `sigma` is the survey's stated
accuracy, `D` only keeps the projection near linear. The loss is the squared one. Marks have the
weight of any observation, whatever their own noise.

The other ways were not needed. pycolmap's position priors hold camera positions, not points. An own
solver in SciPy was not written.

## Scenes

Points and cameras in metres with a known truth, 0.4 px noise, solved by pycolmap's adjustment with
the lens centre held. No photograph is rendered: `scenes.py` uses the camera helpers of
`tests/preview/sfm_synthetic.py` and the ground with blocks of `tests/preview/survey_scene.py`.

| Scene | Set | Solved with | How it bends |
|---|---|---|---|
| `lens` | 30 photographs in an arc before a 12 by 5 m facade | one radial term; the lens has k1 -0.064, k2 0.051 | mildly |
| `dome` | 36 straight down, 60 by 40 m from 30 m | one radial term; k1 -0.03, k2 0.012 | domes |
| `corridor` | 44 walking a 34 m corridor | one radial term; the first lens | banana |
| `orbit` | 30 around an 8 m block, every third on its side | the true lens model | sound |

4, 6 or 10 control points, in the middle or around the edge; survey noise 5, 20 or 50 mm per axis;
mark noise 0.3 or 1 px, at most 8 marks a point. 20 check points, never in any fit, without survey
noise. A run's figure is the median distance at its 20 check points, in millimetres. "Before" is the
similarity fit to the control points (ADR-0049), "after" the adjusted model.

## Results

### Lens

6 control points on the edge, mark 0.3 px, 10 seeds, median check error.

| Survey 5 mm | before | lens held | focal and distortion refit | one-term camera made `OPENCV` |
|---|---|---|---|---|
| lens | 5.7 | 5.6 | 5.6 | 4.9 |
| dome | 24.0 | 19.4 | 13.7 | 10.7 |
| corridor | 20.0 | 17.9 | 17.9 | 6.6 |
| orbit | 5.8 | 5.8 | 5.8 | 5.8 |

The lens must be refit, with the term it lacks. Weighting: the image residual as measured or 1 px,
and the soft L1 or Cauchy loss, come out alike. Weighing the survey 10 times heavier than derived is
worse (at 20 mm, the sound orbit worse in 4 runs of 10).

### The grid

Lens upgraded and refit, 8 seeds, 1,146 runs. Always keeping the adjusted model:

| Scene, survey | runs | before | after | worse runs (worst of them) |
|---|---|---|---|---|
| corridor 5 mm | 94 | 20.7 | 10.3 | 1% (22.6 to 24.0) |
| corridor 20 mm | 94 | 32.0 | 26.0 | 6% (28.4 to 41.1) |
| corridor 50 mm | 94 | 69.2 | 65.8 | 11% (69.9 to 86.6) |
| dome 5 mm | 96 | 30.5 | 21.9 | 11% (23.5 to 35.9) |
| dome 20 mm | 96 | 40.8 | 32.2 | 20% (18.2 to 50.1) |
| dome 50 mm | 96 | 61.9 | 61.4 | 26% (42.3 to 68.6) |
| lens 5 mm | 96 | 8.8 | 8.0 | 11% (9.7 to 13.7) |
| lens 20 mm | 96 | 22.8 | 21.2 | 16% (47.3 to 51.7) |
| lens 50 mm | 96 | 53.1 | 51.7 | 4% (50.4 to 53.4) |
| orbit 5 mm | 96 | 10.9 | 11.6 | 8% (24.4 to 26.5) |
| orbit 20 mm | 96 | 22.8 | 22.7 | 0% |
| orbit 50 mm | 96 | 54.1 | 54.1 | 0% |

Worse or better means by more than 5% and 0.5 mm. It is worse in 110 runs, by a median of 3.2 mm
(9 in 10 under 12.2, most 31.9), and better in 471, by a median of 8.8 mm (most 59.7).

| Control points | 4 middle | 4 edge | 6 middle | 6 edge | 10 middle | 10 edge |
|---|---|---|---|---|---|---|
| Median before | 45.0 | 30.7 | 33.7 | 29.4 | 30.4 | 24.8 |
| Median after | 43.9 | 26.1 | 32.1 | 22.1 | 29.0 | 17.9 |
| Worse runs | 17% | 9% | 9% | 5% | 13% | 4% |

The gain wants control around the edge and a survey that is fine beside the bend.

### Keep or not

Rule tried first: leave each control point out, predict it with the similarity and with the
adjustment, and keep when the rms after is at most a share of the rms before.

| Rule | kept | kept, and worse | refused, though better | wrong in all | median check |
|---|---|---|---|---|---|
| always keep | 100% | 9.6% | 0% | 9.6% | 27.0 |
| never keep | 0% | 0% | 41.1% | 41.1% | 31.7 |
| share 1.3 | 96% | 8.8% | 2.5% | 11.3% | 27.5 |
| share 1.0 | 60% | 5.0% | 12.9% | 17.9% | 28.3 |
| share 0.8 | 13% | 0.4% | 29.1% | 29.5% | 29.7 |
| the similarity's misfit at control over 1 sigma | 35% | 2.6% | 18.1% | 20.7% | 28.5 |
| the adjusted misfit under 1 sigma | 88% | 8.6% | 5.7% | 14.3% | 27.7 |

**No rule beats keeping always.** Leaving out a point at the edge asks the model to reach past its
control, which is not what a check point among them asks. `run_on_model.py` uses the share 1.0: it
halves the runs made worse and gives up a third of the gain. It is advice, not a switch.

### A control point 10 cm off

The rule: the adjusted control points sit further from the survey than 1 sigma (rms per axis), and
leaving one out alone brings that under 0.65 of it. That one is named and set aside. Limits chosen
on seeds 0 to 3 and judged on 4 to 7 (6 and 10 control points): found 39%, another named 2%; with no
wrong point, one named in 1.8%.

| Found | 5 mm, mark 0.3 / 1 px | 20 mm | 50 mm |
|---|---|---|---|
| 4 control points | 0% (under 5 it names none) | 0% | 0% |
| 6 control points | 94% / 97% | 62% / 44% | 3% / 3% |
| 10 control points | 88% / 88% | 9% / 6% | 0% / 0% |

| Median check error, 6 and 10 control points | 5 mm | 20 mm | 50 mm |
|---|---|---|---|
| no wrong point | 8.2 | 18.1 | 39.6 |
| wrong point, similarity | 21.8 | 29.7 | 48.2 |
| wrong point, adjusted with it | 19.3 | 24.8 | 42.6 |
| with the naming rule and the share 1.0 | 9.3 | 23.5 | 42.8 |
| the wrong point set aside by hand | 8.9 | 19.3 | 41.9 |

With ten points one wrong one is a small part of the rms, and the rule misses it at 20 mm, where
10 cm is five sigma. A test on the largest single misfit is the next thing to try.

## On real photographs

Run by hand on a drone flight and four summits after this was written: see
[RFC-0029](../../docs/rfc/RFC-0029-points-and-gps-inside-the-solve.md), "Design A: measured on real
photographs". Against all matches the survey hardly moves a flight bent by a metre; with
`--max-points 1000` it comes to about 0.1 m. On sound sets that does harm, and the leave-one-out
error at the control points tells the two apart.

## Run it on a model

    uv run --frozen python prototypes/RC-P15-points-in-the-solve/run_on_model.py \
        MODEL_DIR points.csv marks.csv LABEL [LABEL ...] --sigma 0.01

`MODEL_DIR` holds the distorted model (`sparse/0`). `points.csv` is `label,x,y,z` in metres,
`marks.csv` `label,photograph,x,y` in pixels of the photographs, the labels are the control points.
It prints check error before and after for that choice, leaving each point out in turn, and for
random halves as control. `--sigma` is the survey's accuracy (0.01 m if not said). `--marks-width`
says the width the marks' pixels are of where the model's photographs are smaller; `--names` gives
a CSV `name in the model,name in the marks` (a pass names its photographs `000000.jpg` on).
`--max-points` samples the tie points, which also makes the survey weigh more; `--halves`,
`--no-leave-one-out`, `--lens`, `--pixel-sigma` and `--threads` are there too. It imports numpy,
scipy, pycolmap and the standard library.

## Run the made scenes

    sh prototypes/RC-P15-points-in-the-solve/run.sh

About an hour, one process at a time, into `results/` (not in git). `report.py` prints the tables.

## Not covered

- No real photographs and no real set. Made scenes have independent noise, no outliers, no rolling
  shutter, one camera and marks without bias.
- The bends are those of a missing lens term. A dome from near-parallel views with the right lens
  model, a drift over hundreds of photographs or a model in two weak halves is not made.
- The refit keeps the principal point where the solve left it.
- Fisheye lenses, housing ports, several cameras, priors from GPS (design B) and scale bars.
- Time and memory on a large model. The made ones hold about 2,000 points and adjust in under a
  second.
- `run_on_model.py` is run end to end on one made model.
