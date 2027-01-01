# ADR-0058: A flight's own is its height and a small drift sideways

**Status:** Accepted
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

[ADR-0055](ADR-0055-one-gps-height-per-flight.md) says that only the height is a flight's own and
rejects an offset in all three directions, and it also fits a drift sideways for each flight. The
second is what is built: the fit has an offset in all three directions, limited sideways.

## Decision

This supersedes "only the height is a flight's own" and the rejection of "an offset in all three
directions" in ADR-0055. The rest stands.

- **Each flight after the first judged one has a height and a drift sideways of its own.** The
  flights are fitted first with the drift only as a test: past 3 m apart they are not joined.
- **What cannot be seen.** A wrong join of up to that 3 m sideways, or of any size in height, is
  taken up by this fit and cannot be seen from the GPS. Size and turn still have to agree.
- **It is said.** Where the flights stand over 1 m apart sideways, the result says how far, that it
  was taken as the receiver drifting, and that a wrong join by that much would look the same.
- **The height of the place is the first judged flight's,** and `offsets_m` count from it. That is
  not always the first in time.
- **Who is left out, and why.** Photographs with no time and photographs of a flight that cannot be
  judged are counted apart (`untimed` within `not_judged`) and said apart.

## Alternatives considered

- **Heights only.** A real second flight 1.6 m aside bent the fit by 1.3% and the GPS was refused.
- **A tighter limit sideways.** A receiver drifts by a metre or two between flights.
- **Say nothing under the limit.** The reader could not tell a drift from a wrong join.

## Consequences

- A set whose flights are joined wrongly by under 3 m gets a size from it, with a sentence.
- The 1 m and 3 m limits are first guesses, tried on synthetic flights.
- `sfm/colmap` stays 27.
