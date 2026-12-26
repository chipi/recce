#!/usr/bin/env python3
"""Copy the three.js modules the share viewer imports from the Studio's installed copy.

Run after `npm ci` in apps/studio, and again when the Studio's three.js version changes. It starts
from the imports of viewer.js, follows theirs, and records the version beside the files. The
layout is flat (no `build/` folder, which git and the wheel ignore); `addons/` mirrors
`examples/jsm/`, so the files' own relative imports resolve unchanged.
"""

from __future__ import annotations

import json
import posixpath
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THREE = ROOT / "apps" / "studio" / "node_modules" / "three"
VIEWER = ROOT / "src" / "recon" / "share" / "viewer"
OUT = VIEWER / "vendor" / "three"
# `import ... from "x"` and `export ... from "x"`; comment lines of the sources start with `*`.
_IMPORT = re.compile(r"""^(?:import|export|\})[^'"\n]*?\bfrom\s*['"]([^'"]+)['"]""", re.M)


def vendored_name(specifier: str, importer: str) -> str:
    """Where an import of `importer` (a name under OUT) resolves to, under OUT."""
    if specifier == "three":
        return "three.module.js"
    if specifier.startswith("three/addons/"):
        return "addons/" + specifier.removeprefix("three/addons/")
    if specifier.startswith("."):
        return posixpath.normpath(posixpath.join(posixpath.dirname(importer), specifier))
    raise SystemExit(f"{importer} imports {specifier!r}: not a file of three.js")


def source_of(name: str) -> Path:
    if name.startswith("addons/"):
        return THREE / "examples" / "jsm" / name.removeprefix("addons/")
    return THREE / "build" / name


def imports(source: str) -> list[str]:
    return _IMPORT.findall(source)


def main() -> None:
    viewer = (VIEWER / "viewer.js").read_text(encoding="utf-8")
    wanted = [vendored_name(s, "viewer.js") for s in imports(viewer)]
    found: list[str] = []
    while wanted:
        name = wanted.pop()
        if name not in found:
            found.append(name)
            source = source_of(name).read_text(encoding="utf-8")
            wanted += [vendored_name(s, name) for s in imports(source)]
    version = json.loads((THREE / "package.json").read_text(encoding="utf-8"))["version"]
    shutil.rmtree(OUT, ignore_errors=True)
    for name in sorted(found):
        (OUT / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_of(name), OUT / name)
        print(name)
    shutil.copyfile(THREE / "LICENSE", OUT / "LICENSE")
    (OUT / "VERSION").write_text(version + "\n", encoding="utf-8")
    print(f"three.js {version} in {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
