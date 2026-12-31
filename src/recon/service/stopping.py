"""How long each part of a Studio's stop may take (ADR-0043), and so the longest a stop can be.

The desktop shell kills the Studio later than this (apps/desktop/lib/limits.mjs); a test holds
the two in order."""

# Open requests, on each listener (uvicorn's graceful shutdown).
REQUESTS_S = 3
# The program downloads that are running, all together.
PROGRAMS_S = 5.0
# The supervisor of the local server and node, which may be in a request that cannot be broken off.
THREAD_WAIT_S = 10.0
# The node first, so that it hands its task back to a server that still answers: its request for
# that gets 10 s. Then the server.
NODE_STOP_S = 15.0
SERVER_STOP_S = 8.0
# The coach's analyses that are running.
COACH_S = 30
# The imports that are running.
IMPORTS_S = 10.0
# A preview that is fusing as the Studio stops; the previews are shut side by side.
PREVIEW_S = 5.0

WORST_CASE_S = (
    REQUESTS_S + PROGRAMS_S + THREAD_WAIT_S + NODE_STOP_S + SERVER_STOP_S + COACH_S + IMPORTS_S
    + PREVIEW_S
)  # fmt: skip
# A Studio whose shell was killed ends itself after this.
ORPHAN_GRACE_S = WORST_CASE_S + 10
