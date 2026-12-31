"""The list of what the desktop app carries: every package and native library, on what terms, and
which of those are not permissive."""

import json
from pathlib import Path

import pytest

from recon import licences


def _package(site: Path, name: str, lines: str, files: dict[str, str] | None = None) -> None:
    info = site / f"{name}-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n{lines}\n")
    for relative, text in (files or {}).items():
        (site / relative).parent.mkdir(parents=True, exist_ok=True)
        (site / relative).write_text(text)
    record = [f"{name}-1.0.dist-info/METADATA", *(files or {})]
    (info / "RECORD").write_text("".join(f"{path},,\n" for path in record))


@pytest.mark.parametrize(
    "said,permissive",
    [
        ("MIT", True),
        ("BSD-3-Clause AND 0BSD AND MIT AND Zlib", True),
        ("Apache-2.0 OR BSD-3-Clause", True),
        ("MIT OR GPL-2.0-only", True),
        ("MPL-2.0 AND MIT", False),
        ("LGPL-3.0", False),
        ("GNU General Public License v3", False),
        ("", None),
        ("Some terms of our own", None),
    ],
)
def test_terms_are_told_apart(said, permissive):
    assert licences.permissive(said) is permissive


def test_every_package_and_library_is_listed_with_its_terms(tmp_path):
    site = tmp_path / "site"
    _package(site, "plain", "License-Expression: MIT", {"plain/a.py": ""})
    _package(site, "certs", "Classifier: License :: OSI Approved :: Mozilla Public License 2.0")
    _package(site, "silent", "", {"silent/a.py": ""})
    _package(
        site,
        "heavy",
        "License: BSD-3-Clause",
        {
            "heavy/.dylibs/libavcodec.63.dylib": "",
            "heavy/.dylibs/libmystery.1.dylib": "",
            "heavy.libs/libheif-9f8e7d6c.so.1": "",
            "heavy/ext.cpython-312-x86_64-linux-gnu.so": "",
            "heavy.libs/libgfortran-040039e1-0352e75f.so.5.0.0": "",
            "heavy.libs/libopenblasp-r0-bda5cc1f.3.28.so": "",
            "heavy.libs/libaom-3a1b2c4d.so.3": "",
        },
    )
    _package(site, "pycolmap", "License: BSD-3-Clause", {"pycolmap/a.py": ""})
    out = tmp_path / "out"
    found = licences.write(out, site, studio=None, electron="1.2.3")

    said = json.loads((out / "third-party.json").read_text())
    assert said == found
    names = {e["name"]: e for e in said["components"]}
    assert names["plain"]["permissive"] is True
    assert names["certs"]["permissive"] is False
    assert names["silent"]["permissive"] is None
    assert names["libavcodec"]["licence"].startswith("LGPL")
    assert names["libheif"]["permissive"] is False
    assert names["libgfortran"]["permissive"] is False
    assert names["libopenblasp-r0"]["permissive"] and names["libaom"]["permissive"]
    assert names["libmystery"]["permissive"] is None
    assert not [n for n in names if n.startswith("ext.")], "a Python extension is its package's"
    assert names["CPython"]["permissive"] is True and names["Electron"]["version"] == "1.2.3"
    text = (out / "THIRD-PARTY.md").read_text()
    top = text.split("## Everything")[0]
    for name in ("certs", "silent", "libavcodec", "libheif", "libmystery"):
        assert f"| {name} " in top
    assert "| plain " not in top
    assert said["package"] == "GPL-3.0-or-later" and "`COPYING`" in top
    assert (out / "COPYING").read_text().lstrip().startswith("GNU GENERAL PUBLIC LICENSE")
    assert names["plain"]["family"] == "permissive"
    assert names["libheif"]["family"] == "library copyleft"
    assert names["libgfortran"]["family"] == "copyleft with a runtime exception"
    assert names["silent"]["family"] == "not determined"
    assert "| library copyleft | LGPL |" in top and "| network copyleft |" not in top


def test_a_build_without_a_gpl_part_is_not_called_gpl_and_carries_no_gpl_text(tmp_path):
    site = tmp_path / "site"
    _package(site, "plain", "License-Expression: MIT", {"plain/a.py": ""})
    _package(site, "pi-heif", "", {"pi_heif.libs/libheif-9f8e7d6c.so.1": ""})
    out = tmp_path / "out"
    (out).mkdir()
    (out / "COPYING").write_text("left by an earlier build")
    found = licences.write(out, site, studio=None, electron=None, version="9.9.9")
    assert found["package"] is None and not (out / "COPYING").exists()
    text = (out / "THIRD-PARTY.md").read_text()
    assert "carries no part under the GPL" in text and "tag `v9.9.9`" in text
    assert "| library copyleft | LGPL |" in text


def test_the_kind_of_terms_takes_the_lighter_of_a_choice_and_the_heavier_of_a_sum():
    assert licences.family("LGPL-2.1 OR CDDL-1.0") == "library copyleft"
    assert licences.family("FTL OR GPL-2.0") == "permissive"
    assert licences.family("MIT AND GPL-2.0-or-later") == "program copyleft"
    assert licences.family("Apache-2.0 with the LLVM exception") == "permissive"
    assert licences.family("AGPL-3.0") == "network copyleft"
    assert licences.family("GPL-3.0-or-later WITH GCC-exception-3.1") == (
        "copyleft with a runtime exception"
    )
    assert licences.family("Mozilla Public License 2.0 (MPL 2.0)") == "file copyleft"
    assert licences.family("OFL-1.1") == "font licence"
    assert licences.family("") == "not determined"
