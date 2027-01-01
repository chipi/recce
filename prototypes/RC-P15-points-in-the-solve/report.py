"""The tables of RC-P15 from `results/*.jsonl`. Errors are millimetres at check points; a run's
figure is the median over its 20, unless a column says otherwise."""

import json
from pathlib import Path

import numpy as np
import run_on_model as model

RESULTS = Path(__file__).parent / "results"
FIGURE = "median"
# Worse or better: by more than this share and this much.
SHARE, ABSOLUTE_MM = 0.05, 0.5
RATIOS = (1.0, 0.9, 0.8, 0.7, 0.5)


def rows(part):
    out = []
    for path in sorted(RESULTS.glob(f"{part}-*.jsonl")):
        out += [json.loads(line) for line in path.read_text().splitlines() if line]
    return [r for r in out if not r.get("unplaced")]


def worse(before, after):
    return after > before * (1 + SHARE) and after - before > ABSOLUTE_MM


def better(before, after):
    return worse(after, before)


def summary(found):
    before = np.array([r["before"][FIGURE] for r in found])
    after = np.array([r["after"][FIGURE] for r in found])
    bad = [(a - b, b, a) for b, a in zip(before, after, strict=True) if worse(b, a)]
    text = (
        f"{len(found):5d} runs  before {np.median(before):6.1f}  after {np.median(after):6.1f}"
        f"  worst largest {max(r['before']['largest'] for r in found):6.1f} ->"
        f" {max(r['after']['largest'] for r in found):6.1f}"
        f"  better {np.mean([better(b, a) for b, a in zip(before, after, strict=True)]):4.0%}"
        f"  worse {len(bad) / len(found):4.0%}"
    )
    if bad:
        _, b, a = max(bad)
        text += f" (most: {b:.1f} -> {a:.1f})"
    return text


def group(found, *keys):
    out = {}
    for r in found:
        out.setdefault(tuple(r[k] for k in keys), []).append(r)
    return out.items()


def kept(record, ratio):
    return model.keeps(record, ratio)


def keep_table(found, title):
    print(f"\n## Keep rule, {title}")
    for ratio in RATIOS:
        keeps = [kept(r, ratio) for r in found]
        pairs = [(r["before"][FIGURE], r["after"][FIGURE]) for r in found]
        bad_keep = [
            (a - b, b, a) for k, (b, a) in zip(keeps, pairs, strict=True) if k and worse(b, a)
        ]
        missed = sum(not k and better(b, a) for k, (b, a) in zip(keeps, pairs, strict=True))
        chosen = [a if k else b for k, (b, a) in zip(keeps, pairs, strict=True)]
        text = (
            f"ratio {ratio:.1f}: kept {np.mean(keeps):4.0%}  kept and worse"
            f" {len(bad_keep) / len(found):5.1%}  refused though better {missed / len(found):5.1%}"
            f"  median check {np.median(chosen):5.1f}"
            f"  (never {np.median([b for b, _ in pairs]):.1f},"
            f" always {np.median([a for _, a in pairs]):.1f})"
        )
        if bad_keep:
            _, b, a = max(bad_keep)
            text += f"  worst kept: {b:.1f} -> {a:.1f}"
        print(text)


def other_rules(found):
    """Rules that were tried instead of the ratio, each from control points and photographs."""

    def left(r, name):
        return model.rms(r[name].values()) if r[name] else float("inf")

    rules = {
        "always keep": lambda r: True,
        "never keep": lambda r: False,
        "leave one out, ratio 1.0": lambda r: kept(r, 1.0),
        "similarity's control misfit > 1 sigma": lambda r: r["chi_before"] > 1,
        "adjusted control misfit < 1 sigma": lambda r: r["chi"] < 1,
        "misfit > 1 sigma and ratio 1.0": lambda r: r["chi_before"] > 1 and kept(r, 1.0),
        "ratio 1.3": lambda r: left(r, "left_after") <= 1.3 * left(r, "left_before"),
    }
    print("\n## Other rules, all runs")
    pairs = [(r["before"][FIGURE], r["after"][FIGURE]) for r in found]
    for name, rule in rules.items():
        keeps = [rule(r) for r in found]
        bad = np.mean([k and worse(b, a) for k, (b, a) in zip(keeps, pairs, strict=True)])
        missed = np.mean([not k and better(b, a) for k, (b, a) in zip(keeps, pairs, strict=True)])
        chosen = [a if k else b for k, (b, a) in zip(keeps, pairs, strict=True)]
        print(
            f"{name:40} kept {np.mean(keeps):4.0%}  kept and worse {bad:5.1%}"
            f"  refused though better {missed:5.1%}  wrong {bad + missed:5.1%}"
            f"  median check {np.median(chosen):5.1f}  mean {np.mean(chosen):5.1f}"
        )
    by = [a - b for b, a in pairs if worse(b, a)]
    gain = [b - a for b, a in pairs if better(b, a)]
    print(
        f"adjusted: worse in {len(by)} runs by a median of {np.median(by):.1f} mm"
        f" (9 in 10 under {np.percentile(by, 90):.1f}, most {max(by):.1f}); better in {len(gain)}"
        f" by a median of {np.median(gain):.1f} mm (most {max(gain):.1f})"
    )
    print("\n## By control points and their place")
    for (count, place), mine in group(found, "count", "place"):
        print(f"{count:2d} {place:6} {summary(mine)}")


def wrong_table():
    found, clean = rows("wrong"), rows("grid")
    if not found:
        return
    print("\n## One control point 10 cm off: the naming rule (seeds 0-3 choose, 4-7 judge)")
    for suspect in (1.0, 1.5, 2.0):
        for drop in (0.5, 0.65, 0.8):
            line = f"suspect {suspect}, drop {drop}:"
            for name, low, high in (("choose", 0, 4), ("judge", 4, 99)):
                mine = [r for r in found if low <= r["seed"] < high and r["count"] >= 6]
                named = [model.wrong_point(r, suspect, drop) for r in mine]
                right = np.mean([n == r["bad"] for n, r in zip(named, mine, strict=True)])
                other = np.mean(
                    [n not in (None, r["bad"]) for n, r in zip(named, mine, strict=True)]
                )
                calm = [r for r in clean if low <= r["seed"] < high and r["count"] >= 6]
                false = np.mean([model.wrong_point(r, suspect, drop) is not None for r in calm])
                line += f"  {name}: found {right:4.0%} other {other:4.0%} false {false:5.1%};"
            print(line)
    print("\n## Found, by control points, sigma and mark noise (the rule as set)")
    for (count, sigma, mark), mine in group(found, "count", "sigma", "mark"):
        right = np.mean([model.wrong_point(r) == r["bad"] for r in mine])
        print(f"{count:2d} control, sigma {1000 * sigma:3.0f} mm, mark {mark} px: {right:4.0%}")
    print("\n## Check error with one point 10 cm off (median over runs; 6 and 10 control points)")
    for (sigma,), mine in group([r for r in found if r["count"] >= 6], "sigma"):

        def med(values):
            return np.median(list(values))

        def ruled(r):
            named = model.wrong_point(r)
            use = r["dropped"] if named == r["bad"] and r["dropped"] else r
            return use["after"][FIGURE] if kept(use, model.KEEP_RATIO) else use["before"][FIGURE]

        print(
            f"sigma {1000 * sigma:3.0f} mm: clean {med(r['clean'][FIGURE] for r in mine):5.1f};"
            f" wrong point: similarity {med(r['before'][FIGURE] for r in mine):5.1f},"
            f" adjusted {med(r['after'][FIGURE] for r in mine):5.1f},"
            f" named, dropped, keep rule {med(ruled(r) for r in mine):5.1f};"
            f" set aside by hand {med(r['dropped']['after'][FIGURE] for r in mine):5.1f}"
        )


def methods_table():
    found = rows("methods")
    if found:
        print("## Methods and weighting (6 control points on the edge, mark 0.3 px)")
        for (name, sigma), _ in group(found, "method", "sigma"):
            print(f"\n{name}, sigma {1000 * sigma:.0f} mm")
            for scene in ("lens", "dome", "corridor", "orbit"):
                mine = [
                    r
                    for r in found
                    if (r["method"], r["sigma"], r["scene"]) == (name, sigma, scene)
                ]
                print(f"  {scene:8} {summary(mine)}")


def main():
    methods_table()
    found = rows("grid")
    if not found:
        return
    for key in ("scene", "count", "sigma", "mark", "place"):
        print(f"\n## Adjusted always, by {key}")
        for (value,), mine in group(found, key):
            print(f"{value!s:9} {summary(mine)}")
    print("\n## By scene and sigma")
    for (scene, sigma), mine in group(found, "scene", "sigma"):
        print(f"{scene:8} {1000 * sigma:3.0f} mm {summary(mine)}")
    keep_table(found, "all runs")
    for (scene,), mine in group(found, "scene"):
        keep_table(mine, scene)
    for (count,), mine in group(found, "count"):
        keep_table(mine, f"{count} control points")
    chosen = [
        {"before": r["before"], "after": r["after"] if kept(r, model.KEEP_RATIO) else r["before"]}
        | {"scene": r["scene"], "sigma": r["sigma"]}
        for r in found
    ]
    print(f"\n## With the keep rule (ratio {model.KEEP_RATIO}), by scene and sigma")
    for (scene, sigma), mine in group(chosen, "scene", "sigma"):
        print(f"{scene:8} {1000 * sigma:3.0f} mm {summary(mine)}")
    other_rules(found)
    wrong_table()


if __name__ == "__main__":
    main()
