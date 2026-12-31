"""The list of what the desktop app carries and on what terms, written beside it at packaging.

    <the app's python> -I -B scripts/bundle_licences.py OUT [--studio UI] [--electron VERSION]

Run by the app's own Python, so it lists what is in the bundle and not what a lock file names.
Writes `THIRD-PARTY.md` (what is not permissive, or not known, first) and `third-party.json`. The
licence texts stay where their packages put them.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import sys
import sysconfig
from importlib.metadata import Distribution, distributions
from pathlib import Path

_PERMISSIVE = re.compile(
    r"\b(MIT(-CMU|-0)?|0BSD|BSD(-[234]-Clause)?|Apache|ISC|PSF|Python Software Foundation|"
    r"HPND|Zlib|zlib|Unlicense|Public Domain|CC0|FTL|JasPer|curl|libtiff|IJG|bzip2|"
    r"Boost|BSL-1\.0|Blue Oak|BlueOak)\b",
    re.IGNORECASE,
)
_COPYLEFT = re.compile(
    r"\b(A?GPL|LGPL|GNU (Lesser |Library |Affero )?General Public|MPL|Mozilla Public|CDDL|EPL|"
    r"EUPL|SSPL|CC-BY-NC)",
    re.IGNORECASE,
)

# What a wheel carries of others, by the library's name. Said by the projects that publish these
# libraries; the wheel's own licence files are beside it.
LIBRARIES = {
    "libavcodec": "LGPL-2.1-or-later (FFmpeg)",
    "libavdevice": "LGPL-2.1-or-later (FFmpeg)",
    "libavfilter": "LGPL-2.1-or-later (FFmpeg)",
    "libavformat": "LGPL-2.1-or-later (FFmpeg)",
    "libavutil": "LGPL-2.1-or-later (FFmpeg)",
    "libswresample": "LGPL-2.1-or-later (FFmpeg)",
    "libswscale": "LGPL-2.1-or-later (FFmpeg)",
    "libheif": "LGPL-3.0",
    "libde265": "LGPL-3.0",
    "libraw_r": "LGPL-2.1 OR CDDL-1.0",
    "libraw": "LGPL-2.1 OR CDDL-1.0",
    "libgeos": "LGPL-2.1",
    "libgeos_c": "LGPL-2.1",
    "libquadmath": "LGPL-2.1-or-later",
    "libgfortran": "GPL-3.0 with the GCC runtime exception",
    "libgcc_s": "GPL-3.0 with the GCC runtime exception",
    "libgomp": "GPL-3.0 with the GCC runtime exception",
    "libstdc++": "GPL-3.0 with the GCC runtime exception",
    "libomp": "Apache-2.0 with the LLVM exception",
    "libcrypto": "Apache-2.0",
    "libssl": "Apache-2.0",
    "libdav1d": "BSD-2-Clause",
    "libvpx": "BSD-3-Clause",
    "libopenblas": "BSD-3-Clause",
    "libopenblasp-r0": "BSD-3-Clause",
    "libaom": "BSD-2-Clause",
    "libscipy_openblas": "BSD-3-Clause",
    "libscipy_openblas64_": "BSD-3-Clause",
    "liblzma": "0BSD",
    "libX11": "MIT",
    "libXau": "MIT",
    "libXdmcp": "MIT",
    "libxcb": "MIT",
    "libbrotlicommon": "MIT",
    "libbrotlidec": "MIT",
    "liblcms2": "MIT",
    "libpng16": "libpng (zlib)",
    "libpng": "libpng (zlib)",
    "libjpeg": "IJG AND BSD-3-Clause",
    "libfreetype": "FTL OR GPL-2.0",
    "libharfbuzz": "MIT",
    "libsharpyuv": "BSD-3-Clause",
    "libwebp": "BSD-3-Clause",
    "libwebpdemux": "BSD-3-Clause",
    "libwebpmux": "BSD-3-Clause",
    "libopenjp2": "BSD-2-Clause",
    "libavif": "BSD-2-Clause",
    "libtiff": "libtiff",
    "libz": "Zlib",
    "libzstd": "BSD-3-Clause",
    "libbz2": "bzip2",
    "libjasper": "JasPer-2.0",
    "libOpen3D": "MIT",
    "libtbb": "Apache-2.0",
    "libspatialindex": "MIT",
    "libspatialindex_c": "MIT",
    "lib3mf": "BSD-2-Clause",
}
# What is linked inside a package's own compiled code, where no file name shows it.
INSIDE = {
    "pycolmap": (
        "SuiteSparse CHOLMOD, supernodal module",
        "GPL-2.0-or-later",
        "its names are in the compiled module; the wheel's licence file does not list it",
    ),
}
# Terms a project states in words of its own, or gives no field for.
PACKAGES = {"pi-heif": "LGPL-3.0 (the wheel, by its libraries)"}

_SHARED = re.compile(r"\.(dylib|so(\.\d+)*)$")
_EXTENSION = re.compile(r"\.(cpython-[\w-]+|abi3)\.so$")


def permissive(said: str) -> bool | None:
    """Whether a person may take these terms as permissive; None where that cannot be told.

    A choice (`A OR B`) is permissive when one side is; a sum (`A AND B`) only when all are."""
    if not said.strip():
        return None
    choices = re.split(r"\s+OR\s+", said)
    found = [_all_permissive(c) for c in choices]
    if True in found:
        return True
    return False if False in found else None


def _all_permissive(said: str) -> bool | None:
    if _COPYLEFT.search(said):
        return False
    return True if _PERMISSIVE.search(said) else None


def _licence(dist: Distribution) -> str:
    meta = dist.metadata
    if said := PACKAGES.get(meta["Name"]):
        return said
    if said := meta.get("License-Expression"):
        return said
    classifiers = [
        c.split(" :: ")[-1]
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::") and not c.endswith(":: OSI Approved")
    ]
    if classifiers:
        return " AND ".join(classifiers)
    said = (meta.get("License") or "").strip()
    # Some put the whole text there: its first line names it.
    return said.splitlines()[0][:100] if said else ""


def _library(path: Path) -> str:
    """`libheif-9f8e7d6c.so.1` and `libheif.1.23.0.dylib` are libheif; a wheel repaired twice
    leaves two hashes."""
    name = path.name.split(".")[0]
    return re.sub(r"(-[0-9a-f]{8})+$", "", name)


def libraries(site: Path) -> list[dict]:
    found: dict[str, dict] = {}
    for path in sorted(site.rglob("*")):
        if not path.is_file() or not _SHARED.search(path.name) or _EXTENSION.search(path.name):
            continue
        if not path.name.startswith("lib"):
            continue
        name = _library(path)
        package = path.relative_to(site).parts[0].removesuffix(".libs")
        said = LIBRARIES.get(name, "")
        entry = found.setdefault(
            name,
            {
                "name": name,
                "version": "",
                "kind": "library",
                "licence": said,
                "permissive": permissive(said),
                "in": [],
            },
        )
        if package not in entry["in"]:
            entry["in"].append(package)
    return list(found.values())


def components(site: Path, studio: Path | None, electron: str | None) -> list[dict]:
    found = []
    for dist in distributions(path=[str(site)]):
        said = _licence(dist)
        found.append(
            {
                "name": dist.metadata["Name"],
                "version": dist.version,
                "kind": "python package",
                "licence": said,
                "permissive": permissive(said),
                "in": [],
            }
        )
    for name, (part, said, why) in INSIDE.items():
        if any(e["name"] == name for e in found):
            found.append(_other(part, "", said, "linked inside", [name, why]))
    found += libraries(site)
    found.append(_other("CPython", platform.python_version(), "PSF-2.0", "interpreter", []))
    if electron:
        found.append(_other("Electron", electron, "MIT", "shell", []))
        found.append(_other("Chromium", "", "BSD-3-Clause", "shell", ["electron-licenses"]))
        found.append(_other("FFmpeg in Electron", "", "LGPL-2.1-or-later", "shell", []))
    if studio and (studio / "licenses").is_dir():
        found.append(_other("IBM Plex fonts", "", "OFL-1.1", "web UI", ["studio-ui/licenses"]))
        found.append(_other("Phosphor icons", "", "MIT", "web UI", ["studio-ui/licenses"]))
    return sorted(found, key=lambda e: (e["kind"], e["name"].lower()))


def _other(name: str, version: str, licence: str, kind: str, where: list[str]) -> dict:
    return {
        "name": name,
        "version": version,
        "kind": kind,
        "licence": licence,
        "permissive": permissive(licence),
        "in": where,
    }


def _table(entries: list[dict]) -> str:
    lines = ["| Name | Version | What | Licence | In |", "|---|---|---|---|---|"]
    for e in entries:
        said = (e["licence"] or "not determined").replace("|", "/")
        lines.append(
            f"| {e['name']} | {e['version']} | {e['kind']} | {said} | {', '.join(e['in'])} |"
        )
    return "\n".join(lines)


def write(out: Path, site: Path, studio: Path | None, electron: str | None) -> dict:
    found = {"components": components(site, studio, electron)}
    out.mkdir(parents=True, exist_ok=True)
    (out / "third-party.json").write_text(json.dumps(found, indent=1))
    exceptions = [e for e in found["components"] if e["permissive"] is not True]
    (out / "THIRD-PARTY.md").write_text(
        "# What Recce Studio carries, and on what terms\n\n"
        "Recce itself is MIT (`LICENSE`). Each package's licence text is in its `.dist-info` folder"
        " or beside its code under `engine/`, Electron's in `electron-licenses/`, the web UI's in"
        " `studio-ui/licenses/`.\n\n"
        f"## Not permissive, or not determined\n\n{_table(exceptions)}\n\n"
        f"## Everything\n\n{_table(found['components'])}\n"
    )
    return found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--studio", type=Path)
    ap.add_argument("--electron")
    args = ap.parse_args(argv)
    found = write(args.out, Path(sysconfig.get_paths()["purelib"]), args.studio, args.electron)
    others = [e for e in found["components"] if e["permissive"] is not True]
    print(f"licences: {len(found['components'])} listed, {len(others)} not permissive or not known")
    for e in others:
        print(f"  {e['name']} {e['version']}: {e['licence'] or 'not determined'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
