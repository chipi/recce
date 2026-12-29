"""Work done on several photographs at once, its results taken in the order given."""

from __future__ import annotations

import os
import threading
from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor

# Past four the disk and the connection to the server set the pace, and a render node may be
# working on the same machine.
MOST = 4
# A decode worker may take 6 GB (limits.DECODE_MEMORY_GB), and the Studio's own arrays come on top.
GB_EACH = 8
THREADS = "side-by-side"


def how_many(cores: int | None = None, memory_gb: float | None = None) -> int:
    """How many to do at once here: half the cores, one for each `GB_EACH` of memory, `MOST`."""
    if cores is None:
        cores = os.cpu_count() or 1
    if memory_gb is None:
        from recon.agent.capabilities import total_memory_gb

        memory_gb = total_memory_gb()
    return max(1, min(MOST, cores // 2, int(memory_gb // GB_EACH)))


def _failed(done: Future) -> bool:
    return done.done() and done.exception() is not None


def in_order(
    items: Iterable,
    work: Callable,
    take: Callable[[object, object], None],
    side: int,
    stop: threading.Event,
) -> None:
    """`take(item, work(item))` for every item, `take` here and in order, `work` on `side`
    threads. What is raised is the first item's error in order; nothing more starts after a
    failure, and nothing is left running. `stop` is set then, for work to end early."""
    todo = iter(items)
    waiting: deque[tuple[object, Future]] = deque()
    with ThreadPoolExecutor(side, thread_name_prefix=THREADS) as pool:
        try:
            while True:
                while len(waiting) < side and not any(_failed(f) for _, f in waiting):
                    if (item := next(todo, todo)) is todo:
                        break
                    waiting.append((item, pool.submit(work, item)))
                if not waiting:
                    return
                item, future = waiting.popleft()
                take(item, future.result())
        finally:
            stop.set()
            for _, future in waiting:
                future.cancel()
