"""A new version of a fetched program makes other results, so the stage that runs it gets a new
version too (ADR-0045); without one a stored result of the old program is used again."""

import itertools

import pytest

from recon import tools
from recon.stages import STAGES

# By program: the stage that runs it, and for every version a build has listed, oldest first, the
# first stage version that ran it.
MADE_WITH = {
    "openmvs": ("mesh/openmvs", [("2.4.0", 8)]),
    "brush": ("splat/brush", [("0.3.0", 3)]),
}


def test_every_listed_program_has_its_stage():
    assert set(MADE_WITH) == set(tools.load())


@pytest.mark.parametrize("name", MADE_WITH)
def test_the_stage_version_rose_with_the_program(name):
    stage, rows = MADE_WITH[name]
    listed, version = tools.load()[name].version, int(STAGES[stage].version)
    what = (
        f"{name} is at {listed} in tools/downloads.json: raise the version of {stage} in"
        " src/recon/stages/__init__.py, then add the pair to MADE_WITH here"
    )
    assert rows[-1][0] == listed, what
    assert version >= rows[-1][1], what
    for (_, before), (_, after) in itertools.pairwise(rows):
        assert after > before, what
