"""Which photographs `recon.sfm.build_from_images` matches with which.

Every pair (exhaustive) while its estimated time fits the job's budget; beyond it each photograph
with the next ones in capture order and with the ones that look most like it, found by a
vocabulary tree built from the set's own SIFT descriptors (`pycolmap.VisualIndex`), so that nothing
is shipped or fetched.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pycolmap

# Thread-seconds to match (guided) and verify one pair at 8,000 features on the CPU, and the share
# of each added thread that shortens the wall time. Measured on 560 pairs of 149 photographs on a
# 14-core Apple laptop at a load average of 110: 0.13 CPU-seconds a pair; wall per pair 0.018 s on 4
# threads, 0.015 on 8, 0.017 on 14. Rounded up, so an idle node has time to spare. A node with a
# CUDA matcher is far faster; the CPU figure is kept there.
PAIR_THREAD_SECONDS = 0.15
THREAD_EFFICIENCY = 0.5
MATCH_MINUTES = 30
# What `strategy` is asked with on every node, so that a task is matched the same way wherever it
# runs: its own size decides, not the node's threads.
NOMINAL_THREADS = 8
# Never exhaustive beyond this whatever the budget says: the database alone grows with the pairs.
MAX_EXHAUSTIVE_PAIRS = 200_000

SEQUENTIAL_OVERLAP = 20
RETRIEVAL_NEIGHBOURS = 40
# A tree of the largest-scale features of each photograph, built from a sample of them.
RETRIEVAL_FEATURES = 1500
VOCABULARY_SAMPLE = 100_000
MAX_VISUAL_WORDS = 16_384
_POINTS_PER_WORD = 40
_EMBEDDING_BITS = 64


def matching_seconds(pairs: int, threads: int, features: int) -> float:
    """The estimated wall time of matching `pairs` pairs."""
    used = 1 + THREAD_EFFICIENCY * (max(threads, 1) - 1)
    return pairs * PAIR_THREAD_SECONDS * (features / 8000) / used


def strategy(photos: int, threads: int, features: int, minutes: float = MATCH_MINUTES) -> str:
    """`exhaustive` or `retrieval` (sequential plus loop closure by retrieval)."""
    pairs = photos * (photos - 1) // 2
    affordable = matching_seconds(pairs, threads, features) <= minutes * 60
    return "exhaustive" if affordable and pairs <= MAX_EXHAUSTIVE_PAIRS else "retrieval"


def capture_order(times: Sequence[str | None]) -> list[int]:
    """The photographs' places in the order they were taken; those that say no time come last, in
    the order given. `times` are EXIF's `YYYY:MM:DD HH:MM:SS[.fff]`, which sort as text."""
    return sorted(range(len(times)), key=lambda i: (times[i] is None, times[i] or "", i))


def sequential_pairs(count: int, overlap: int | None = None) -> set[tuple[int, int]]:
    """COLMAP's sequential pairs: the next `overlap` and those 1, 2, 4, ... places on."""
    overlap = overlap or SEQUENTIAL_OVERLAP
    steps = set(range(1, overlap + 1)) | {1 << k for k in range(overlap)}
    return {(i, i + d) for i in range(count) for d in steps if i + d < count}


def build_vocabulary(database: Path, tree: Path, threads: int = 1) -> bool:
    """A vocabulary tree of the database's own descriptors at `tree`; False when there are too few
    to make words of. Descriptors are read one photograph at a time: a large set's do not fit."""
    rng = np.random.default_rng(0)
    sample = []
    db = pycolmap.Database.open(database)
    try:
        ids = [i.image_id for i in db.read_all_images()]
        share = max(1, VOCABULARY_SAMPLE // max(len(ids), 1))
        for image_id in sorted(ids):
            if not db.exists_descriptors(image_id):
                continue
            d = db.read_descriptors(image_id).data
            sample.append(np.array(d[rng.permutation(len(d))[:share]], dtype=np.float32))
    finally:
        db.close()
    every = np.concatenate(sample) if sample else np.zeros((0, 128), np.float32)
    if len(every) < 16 * _POINTS_PER_WORD:
        return False
    index = pycolmap.VisualIndex.create(128, _EMBEDDING_BITS)
    build = pycolmap.VisualIndex.BuildOptions()
    build.num_visual_words = min(MAX_VISUAL_WORDS, len(every) // _POINTS_PER_WORD)
    build.num_iterations, build.num_rounds, build.num_threads = 10, 1, threads
    index.build(build, pycolmap.FeatureDescriptorsFloat(pycolmap.FeatureExtractorType.SIFT, every))
    index.write(tree)
    return True


def retrieval_pairs(
    database: Path, tree: Path, neighbours: int | None = None, threads: int = 1
) -> set[tuple[str, str]]:
    """Each photograph in `database` with the `neighbours` that look most like it, by name."""
    neighbours = neighbours or RETRIEVAL_NEIGHBOURS
    db = pycolmap.Database.open(database)
    try:
        names = {i.image_id: i.name for i in db.read_all_images()}
        options = pycolmap.VocabTreePairingOptions()
        options.vocab_tree_path = str(tree)
        options.num_images = neighbours + 1  # itself among them
        options.max_num_features = RETRIEVAL_FEATURES
        options.num_threads = threads
        found = pycolmap.VocabTreePairGenerator(options, db).all_pairs()
    finally:
        db.close()
    return {tuple(sorted((names[a], names[b]))) for a, b in found if a != b}
