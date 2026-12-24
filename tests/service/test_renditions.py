"""What the renditions read of the stored recipes, and how they develop a RAW file."""

import json
from dataclasses import replace

import numpy as np
from PIL import Image

from recon import develop
from recon.develop import Recipe
from recon.project import ProjectStore
from recon.service import renditions


def test_a_stored_creative_matching_recipe_is_read_as_the_look(tmp_path):
    """Before anyone opens the Develop page, the full pass and the thumbnails must not read the
    old creative recipe for geometry."""
    project = ProjectStore(tmp_path).create("Old")
    old = replace(Recipe(exposure=0.5), saturation=0.3).to_dict() | {"recipe": 2}
    (project.recce_dir / "develop.json").write_text(
        json.dumps({"groups": {"run-1": {"preset": "neutral", "matching": old, "look": None}}})
    )
    _, matching, look = renditions.group(project, "run-1")
    assert matching == Recipe(exposure=0.5)
    assert look is not None and look.saturation == 0.3


def test_the_red_of_a_raw_file_is_restored_before_libraw_clips_it(tmp_path, monkeypatch):
    asked = []

    def linear(path, wb=None, half=False, upright=True, red=0.0):
        asked.append((red, upright))
        return np.zeros((4, 6, 3), np.uint16)

    monkeypatch.setattr(develop, "linear", linear)
    out = tmp_path / "a.jpg"
    renditions._render(tmp_path / "a.nef", Recipe(red=0.4), None, out)
    assert asked == [(0.4, False)]
    with Image.open(out) as im:
        assert im.size == (6, 4)
