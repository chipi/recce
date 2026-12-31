"""Every place that states the version states the same one: a release is tagged once, for all."""

import json
import plistlib
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IOS = ROOT / "apps" / "ios"


def _version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]


def _minor() -> str:
    return _version().rsplit(".", 1)[0]


def test_the_version_has_three_numbers():
    assert re.fullmatch(r"\d+\.\d+\.\d+", _version())


def test_the_studio_and_the_desktop_app_state_it():
    for app in ("studio", "desktop"):
        package = json.loads((ROOT / "apps" / app / "package.json").read_text())
        assert package["version"] == _version(), app


def test_the_lock_file_states_it():
    packages = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    assert [p["version"] for p in packages if p["name"] == "recon"] == [_version()]


def test_the_iphone_project_states_it_without_the_last_number():
    project = (IOS / "Recce.xcodeproj" / "project.pbxproj").read_text()
    stated = re.findall(r"MARKETING_VERSION = ([^;]*);", project)
    assert stated and set(stated) == {_minor()}


def test_the_iphone_app_takes_its_version_from_the_project():
    info = plistlib.loads((IOS / "Config" / "Info.plist").read_bytes())
    assert info["CFBundleShortVersionString"] == "$(MARKETING_VERSION)"
    assert info["CFBundleVersion"] == "$(CURRENT_PROJECT_VERSION)"


def test_no_release_fixture_is_newer():
    def numbers(release: str) -> tuple[int, ...]:
        return tuple(int(n) for n in release.split("."))

    releases = [p.name for p in (ROOT / "tests" / "fixtures" / "releases").iterdir() if p.is_dir()]
    assert releases and max(map(numbers, releases)) <= numbers(_version())
