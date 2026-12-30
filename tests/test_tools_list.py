"""The list of programs a build may fetch (ADR-0044): its schema and the platform names."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from recon import tools
from recon.tools import catalog

ROOT = Path(__file__).resolve().parents[1]


def _raw() -> dict:
    return json.loads((ROOT / "src/recon/tools/downloads.json").read_text(encoding="utf-8"))


def test_the_list_this_build_carries_passes_its_own_check():
    programs = tools.load()
    assert {n: p.version for n, p in programs.items()} == {"openmvs": "2.4.0", "brush": "0.3.0"}
    for program in programs.values():
        assert set(program.platforms) == {"macos-arm64", "linux-x86_64"}


def test_platform_names_are_the_ones_the_bundle_is_built_for():
    spec = importlib.util.spec_from_file_location("dist", ROOT / "scripts/dist_platforms.py")
    dist = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dist)
    assert set(catalog.KNOWN_PLATFORMS) == set(dist.PLATFORMS) | {"windows-x86_64"}


@pytest.mark.parametrize(
    ("system", "machine", "name"),
    [
        ("darwin", "arm64", "macos-arm64"),
        ("darwin", "x86_64", "macos-x86_64"),
        ("linux", "x86_64", "linux-x86_64"),
        ("linux", "aarch64", "linux-aarch64"),
        ("win32", "AMD64", "windows-x86_64"),
    ],
)
def test_the_name_of_this_platform(monkeypatch, system, machine, name):
    monkeypatch.setattr(catalog.sys, "platform", system)
    monkeypatch.setattr(catalog.platform_module, "machine", lambda: machine)
    assert tools.current_platform() == name


@pytest.mark.parametrize(
    ("name", "said"),
    [
        ("windows-x86_64", "Windows"),
        ("linux-aarch64", "Linux on ARM"),
        ("macos-x86_64", "an Intel Mac"),
    ],
)
def test_a_platform_without_an_entry_is_answered_in_words(name, said):
    with pytest.raises(tools.NotOfferedError) as caught:
        tools.entry("openmvs", name)
    assert str(caught.value) == f"Recce has no download of OpenMVS for {said}."


def test_a_program_the_list_does_not_name():
    with pytest.raises(tools.NotOfferedError):
        tools.entry("colmap", "linux-x86_64")


def _mac(raw: dict) -> dict:
    return raw["programs"]["openmvs"]["platforms"]["macos-arm64"]


BROKEN = {
    "another schema": lambda r: r.update(schema=2),
    "an unknown key": lambda r: r.update(mirror="x"),
    "http": lambda r: _mac(r).update(url="http://github.com/a/b.zip"),
    "a name in the address": lambda r: _mac(r).update(url="https://me@github.com/a.zip"),
    "another host than the page": lambda r: _mac(r).update(url="https://example.com/a.zip"),
    "http page": lambda r: r["programs"]["openmvs"].update(page="http://github.com/a"),
    "a short hash": lambda r: _mac(r).update(sha256="ab" * 31),
    "an upper-case hash": lambda r: _mac(r).update(sha256="AB" * 32),
    "no size": lambda r: _mac(r).update(size=0),
    "a size in words": lambda r: _mac(r).update(size="1"),
    "true as a size": lambda r: _mac(r).update(unpacked_size=True),
    "another format": lambda r: _mac(r).update(format="7z"),
    "no program": lambda r: _mac(r).update(executables=[]),
    "a program above": lambda r: _mac(r).update(executables=["../x"]),
    "an absolute program": lambda r: _mac(r).update(executables=["/bin/sh"]),
    "a program outside bin": lambda r: _mac(r).update(bin="other"),
    "a folder above": lambda r: _mac(r).update(bin=".."),
    "a version that is a path": lambda r: r["programs"]["openmvs"].update(version="../1"),
    "a program name that is a path": lambda r: r["programs"].update(
        {"../x": r["programs"]["brush"]}
    ),
    "an unknown platform": lambda r: r["programs"]["openmvs"]["platforms"].update(
        {"plan9-x86_64": _mac(r)}
    ),
    "a key missing": lambda r: _mac(r).pop("sha256"),
}


@pytest.mark.parametrize("how", BROKEN)
def test_a_list_that_is_wrong_is_refused(how):
    raw = copy.deepcopy(_raw())
    BROKEN[how](raw)
    with pytest.raises(tools.DamagedListError):
        catalog.parse(json.dumps(raw))


@pytest.mark.parametrize("text", ["", "[]", "{", '{"schema": 1, "schema": 1, "programs": {}}'])
def test_a_list_that_is_not_one_is_refused(text):
    with pytest.raises(tools.DamagedListError):
        catalog.parse(text)


@pytest.mark.parametrize(
    ("have", "offered"),
    [("glibc 2.38", True), ("glibc 2.41", True), ("glibc 2.35", False), ("", False)],
)
def test_a_linux_too_old_for_the_programs_is_told_so(monkeypatch, tmp_path, have, offered):
    monkeypatch.setattr(catalog, "current_platform", lambda: "linux-x86_64")
    monkeypatch.setattr(catalog.os, "confstr", lambda _: have)
    found = tools.state(tmp_path, platform="linux-x86_64")["openmvs"]
    assert found.offered is offered
    assert ("newer Linux" in found.note) is not offered
    if not offered:
        with pytest.raises(tools.NotOfferedError, match=r"glibc 2\.38 or later"):
            tools.entry("openmvs", "linux-x86_64")
