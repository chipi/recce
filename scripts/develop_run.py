"""Develop a folder of photographs into renditions, as the develop step will (experiment).

    python scripts/develop_run.py <folder of RAW or JPEG files> <output folder> [--long-side 3200]

One recipe for the whole folder (one light group): the preset, one white balance (RAW) and one
exposure for the group. Writes JPEGs and `recipe.json`, and prints the time per photograph. Runs
stay in the cache, never in git.
"""

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from recon import develop


def one(job: tuple[str, str, dict, int | None]) -> float:
    src, dst, recipe, long_side = job
    t0 = time.perf_counter()
    image = develop.develop(Path(src), develop.Recipe.from_dict(recipe), long_side)
    image.save(dst, quality=95)
    return time.perf_counter() - t0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("folder", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--preset", default="neutral", choices=sorted(develop.PRESETS))
    ap.add_argument("--long-side", type=int, help="reduce to this; default: full size")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args(argv)
    suffixes = (*develop.RAW_SUFFIXES, ".jpg", ".jpeg", ".png", ".heic")
    paths = sorted(p for p in args.folder.expanduser().iterdir() if p.suffix.lower() in suffixes)
    if not paths:
        print("no photographs", file=sys.stderr)
        return 1
    out = args.out.expanduser()
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    recipe = develop.group_recipe(paths, develop.PRESETS[args.preset])
    t_recipe = time.perf_counter() - t0
    (out / "recipe.json").write_text(json.dumps(recipe.to_dict(), indent=1))
    jobs = [(str(p), str(out / (p.stem + ".jpg")), recipe.to_dict(), args.long_side) for p in paths]
    t1 = time.perf_counter()
    with ProcessPoolExecutor(args.workers) as pool:
        each = list(pool.map(one, jobs))
    wall = time.perf_counter() - t1
    size = sum((out / (p.stem + ".jpg")).stat().st_size for p in paths)
    print(json.dumps({
        "photographs": len(paths), "recipe": recipe.to_dict(), "recipe_s": round(t_recipe, 2),
        "wall_s": round(wall, 2), "per_photograph_s": round(wall / len(paths), 3),
        "cpu_per_photograph_s": round(sum(each) / len(each), 2), "workers": args.workers,
        "originals_mb": round(sum(p.stat().st_size for p in paths) / 1e6),
        "renditions_mb": round(size / 1e6),
    }))  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
