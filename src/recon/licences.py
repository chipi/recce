"""The list of what the desktop app carries and on what terms, written beside it at packaging.

    <the app's python> -I -B -m recon.licences OUT [--studio UI] [--electron VERSION]
        [--version APP_VERSION]

Run by the app's own Python, so it lists what is in the bundle and not what a lock file names.
Writes `THIRD-PARTY.md` (the package's own terms, what each kind of licence asks, what is not
permissive or not known, then everything) and `third-party.json`. The licence texts stay where their
packages put them.

The Studio gives the same list (`inventory`): a packaged app, a node or a server the file written
here, a run from source what its environment holds.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import sys
import sysconfig
from collections import Counter
from importlib.metadata import Distribution, distributions
from pathlib import Path

PACKAGE = "GPL-3.0-or-later"
SOURCE_LICENCE = "MIT"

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
# Read from pycolmap 4.2.1's compiled module, which holds the paths of the sources it was built
# from, and from SuiteSparse's own CHOLMOD/Doc/License.txt. Other libraries are linked in there
# too, all permissive, and are not listed.
_UNLISTED = "its names are in the compiled module; the wheel's licence file does not list it"
_SUITESPARSE = "7.13.0"
INSIDE = {
    "pycolmap": [
        ("SuiteSparse CHOLMOD, Supernodal module", _SUITESPARSE, "GPL-2.0-or-later", _UNLISTED),
        ("SuiteSparse CHOLMOD, MatrixOps module", _SUITESPARSE, "GPL-2.0-or-later", _UNLISTED),
        ("SuiteSparseQR", _SUITESPARSE, "GPL-2.0-or-later", _UNLISTED),
        (
            "SuiteSparse CHOLMOD: Check, Cholesky, Partition and Utility modules",
            _SUITESPARSE,
            "LGPL-2.1-or-later",
            _UNLISTED,
        ),
        ("Ceres Solver", "commit fa3e134b01", "BSD-3-Clause", "it calls SuiteSparse"),
    ],
}
# Terms a project states in words of its own, or gives no field for.
PACKAGES = {"pi-heif": "LGPL-3.0 (the wheel, by its libraries)"}

# The kinds of terms, from the least asked to the most, and what each asks of whoever passes the
# package on. `family` puts a component in one of them.
FAMILIES = {
    "permissive": (
        "MIT, BSD, ISC, Apache-2.0, PSF, zlib and alike",
        "Keep the copyright notice and the licence text with every copy. Apache-2.0 also asks for"
        " its NOTICE file and a note of changes. Use, change and sale are free.",
    ),
    "font licence": (
        "SIL Open Font License",
        "The fonts travel with their licence and are not sold on their own.",
    ),
    "file copyleft": (
        "MPL-2.0",
        "A changed file of that component stays under MPL and its source is offered. The rest of"
        " the package is not touched. Recce changes none.",
    ),
    "library copyleft": (
        "LGPL",
        "The library's source is offered, changed or not, and a person can put their own build of"
        " it in place of the one carried: each is a separate file. The program that uses it keeps"
        " its own terms.",
    ),
    "copyleft with a runtime exception": (
        "GPL-3.0 with the GCC runtime exception",
        "The compiler's support libraries. The exception lets any program use them, on any terms.",
    ),
    "program copyleft": (
        "GPL",
        "The whole program that holds it is passed on under the GPL: with this licence text, the"
        " source of every part, and the right to change it and pass it on again. This is why the"
        " package is GPL-3.0-or-later.",
    ),
    "network copyleft": (
        "AGPL",
        "As the GPL, and offering the program over a network counts as passing it on.",
    ),
    "other terms": (
        "CDDL, EPL, EUPL, SSPL, non-commercial",
        "Read the part's own terms.",
    ),
    "not determined": ("no licence was found", "Read the part's own licence file."),
}
_ORDER = list(FAMILIES)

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


def family(said: str) -> str:
    """The kind of terms. Of a choice (`A OR B`) the one that asks least is taken, as a person
    who passes the package on may; of a sum (`A AND B`) the one that asks most."""
    if not said.strip():
        return "not determined"
    choices = [
        max((_family(part) for part in re.split(r"\s+AND\s+", choice)), key=_ORDER.index)
        for choice in re.split(r"\s+OR\s+", said)
    ]
    return min(choices, key=_ORDER.index)


def _family(said: str) -> str:
    if re.search(r"\bAGPL|Affero", said, re.IGNORECASE):
        return "network copyleft"
    if re.search(r"\bLGPL|Lesser General|Library General", said, re.IGNORECASE):
        return "library copyleft"
    if re.search(r"\bGPL|GNU General Public", said, re.IGNORECASE):
        exception = re.search(r"runtime exception|GCC-exception", said, re.IGNORECASE)
        return "copyleft with a runtime exception" if exception else "program copyleft"
    if re.search(r"\bMPL|Mozilla Public", said, re.IGNORECASE):
        return "file copyleft"
    if re.search(r"\bOFL\b|Open Font", said, re.IGNORECASE):
        return "font licence"
    if _COPYLEFT.search(said):
        return "other terms"
    return "permissive" if _PERMISSIVE.search(said) else "not determined"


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
                "family": family(said),
                "permissive": permissive(said),
                "in": [],
            },
        )
        if package not in entry["in"]:
            entry["in"].append(package)
    return list(found.values())


def _site() -> Path:
    return Path(sysconfig.get_paths()["purelib"])


GPL_TEXT = Path(__file__).with_name("GPL-3.0.txt")


def shipped() -> Path:
    """Where a build keeps the list it wrote, beside the engine that runs it."""
    return Path(sys.prefix).parent / "licenses" / "third-party.json"


def shipped_list() -> dict | None:
    """What the build of this installation wrote: the desktop app's, a node's or a server's.
    None from source, and where the file cannot be read."""
    try:
        found = json.loads(shipped().read_text())
        return found if {"package", "components"} <= found.keys() else None
    except (OSError, ValueError, AttributeError):
        return None


def packaged(found: dict | None = None) -> bool:
    """Whether this is the desktop app, whose list alone names the shell it comes in: a node's or
    a server's build writes a list too, and is installed, not packaged."""
    found = found or shipped_list()
    try:
        return any(e["name"] == "Electron" for e in (found or {}).get("components", []))
    except (TypeError, KeyError):
        return False


def families(parts: list[dict]) -> list[dict]:
    """The kinds of terms that have parts, from the least asked to the most."""
    counts = Counter(e["family"] for e in parts)
    return [
        {"name": name, "licences": licences, "asks": asks, "parts": counts[name]}
        for name, (licences, asks) in FAMILIES.items()
        if counts[name]
    ]


def inventory(studio: Path | None = None) -> dict:
    """What this Studio carries. A run from source passes nothing on, so it names no terms for a
    package."""
    found = shipped_list()
    said = "environment"
    if found is not None:
        said = "package" if packaged(found) else "installation"
    else:
        found = {"package": None, "components": components(_site(), studio, None)}
    return {
        "from": said,
        "package": found["package"],
        "source": SOURCE_LICENCE,
        "families": families(found["components"]),
        "components": found["components"],
    }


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
                "family": family(said),
                "permissive": permissive(said),
                "in": [],
            }
        )
    for name, parts in INSIDE.items():
        if any(e["name"] == name for e in found):
            found += [
                _other(part, version, said, "linked inside", [name, why])
                for part, version, said, why in parts
            ]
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
        "family": family(licence),
        "permissive": permissive(licence),
        "in": where,
    }


def _table(entries: list[dict]) -> str:
    lines = [
        "| Name | Version | What | Licence | Kind of terms | In |",
        "|---|---|---|---|---|---|",
    ]
    for e in entries:
        said = (e["licence"] or "not determined").replace("|", "/")
        lines.append(
            f"| {e['name']} | {e['version']} | {e['kind']} | {said} | {e['family']} |"
            f" {', '.join(e['in'])} |"
        )
    return "\n".join(lines)


def _asked(entries: list[dict]) -> str:
    lines = ["| Kind of terms | Licences | Parts | What it asks |", "|---|---|---|---|"]
    lines += [
        f"| {f['name']} | {f['licences']} | {f['parts']} | {f['asks']} |" for f in families(entries)
    ]
    return "\n".join(lines)


SOURCE = "https://github.com/chipi/recce"


def _terms(version: str | None, package: str | None = PACKAGE) -> str:
    at = f", tag `v{version}`" if version else ""
    if not package:
        return (
            "This build carries no part under the GPL. Recce's own source is MIT:"
            f" {SOURCE}{at}. Each part keeps its own terms; its licence text is in its `.dist-info`"
            " folder or beside its code.\n\n"
            "What you make with it, the models and the measurements, is yours: no licence here"
            " reaches it."
        )
    return (
        "This package is distributed under the GNU General Public License, version 3 or any later"
        " version (`COPYING`). You may use it for any purpose, change it and pass it on, under the"
        " same licence and with its source. It comes with no warranty.\n\n"
        "The reason is one part: pycolmap's compiled module holds parts of SuiteSparse that are"
        " GPL-2.0-or-later, and a package that carries them is passed on under the GPL as a whole."
        " Version 3 is the one that every other part's terms allow.\n\n"
        f"Recce's own source is MIT (`LICENSE-MIT-recce-source.txt`) and stays so: {SOURCE}{at}."
        " The source of every other part is its maker's, at the version this list names,"
        " where it names one. Each"
        " part's licence text is in its `.dist-info` folder or beside its code under `engine/`,"
        " Electron's in `electron-licenses/`, the web UI's in `studio-ui/licenses/`.\n\n"
        "What you make with the app, the models and the measurements, is yours: no licence here"
        " reaches it."
    )


def write(
    out: Path, site: Path, studio: Path | None, electron: str | None, version: str | None = None
) -> dict:
    parts = components(site, studio, electron)
    # A build is passed on under the GPL only where it carries a part that asks for it: a server's
    # build holds none.
    package = PACKAGE if any(e["family"] == "program copyleft" for e in parts) else None
    found = {"package": package, "components": parts}
    out.mkdir(parents=True, exist_ok=True)
    (out / "third-party.json").write_text(json.dumps(found, indent=1))
    (out / "COPYING").unlink(missing_ok=True)
    if package:
        (out / "COPYING").write_bytes(GPL_TEXT.read_bytes())
    exceptions = [e for e in found["components"] if e["permissive"] is not True]
    (out / "THIRD-PARTY.md").write_text(
        "# What Recce Studio carries, and on what terms\n\n"
        f"{_terms(version, package)}\n\n"
        f"## What each kind of licence asks\n\n{_asked(found['components'])}\n\n"
        f"## Not permissive, or not determined\n\n{_table(exceptions)}\n\n"
        f"## Everything\n\n{_table(found['components'])}\n"
    )
    return found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--studio", type=Path)
    ap.add_argument("--electron")
    ap.add_argument("--version", help="the app's version, for the tag its source is at")
    args = ap.parse_args(argv)
    found = write(args.out, _site(), args.studio, args.electron, args.version)
    others = [e for e in found["components"] if e["permissive"] is not True]
    print(f"licences: {len(found['components'])} listed, {len(others)} not permissive or not known")
    for e in others:
        print(f"  {e['name']} {e['version']}: {e['licence'] or 'not determined'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
