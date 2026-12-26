"""Work on a disk, made on its own thread and waited for only so long: a large or sleeping disk
never holds an answer up."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Hashable

log = logging.getLogger("recon.service")


class Background:
    """One thread at most per key. The last outcome stands while the next is made."""

    def __init__(self, name: str) -> None:
        self._name = name
        self._lock = threading.Lock()
        # (when it was made, the answer, what it raised)
        self._held: dict[Hashable, tuple[float, object, Exception | None]] = {}
        # (the thread, when it began)
        self._working: dict[Hashable, tuple[threading.Thread, float]] = {}
        self._changes = 0

    def get(self, key: Hashable, work: Callable[[], object], deadline: float, ttl: float = 0.0):
        """The answer of `work`, made anew when older than `ttl`; None while the first one still
        runs. What `work` raised is raised here."""
        return self.result(key, self.begin(key, work, ttl), deadline)

    def begin(
        self, key: Hashable, work: Callable[[], object], ttl: float = 0.0
    ) -> threading.Thread | None:
        """Starts the work unless it runs or its answer is fresh: several are begun before any
        is waited for, so that a slow one costs the others nothing."""
        with self._lock:
            held = self._held.get(key)
            if held and time.monotonic() - held[0] < ttl:
                return None
            found = self._working.get(key)
            if found is None:
                thread = threading.Thread(
                    target=self._run, args=(key, work), name=self._name, daemon=True
                )
                found = self._working[key] = (thread, time.monotonic())
                thread.start()
            return found[0]

    def result(self, key: Hashable, thread: threading.Thread | None, deadline: float):
        if thread is not None:
            thread.join(max(0.0, deadline - time.monotonic()))
        with self._lock:
            held = self._held.get(key)
        return self._said(held) if held else None

    def running_for(self, key: Hashable) -> float:
        """How long the work on `key` has been at it; 0 when none is."""
        with self._lock:
            found = self._working.get(key)
        return time.monotonic() - found[1] if found else 0.0

    def clear(self) -> None:
        """After a change: nothing made or begun before it is answered again. A thread still at
        work is not doubled: it walks once more when it is done."""
        with self._lock:
            self._held.clear()
            self._changes += 1

    @staticmethod
    def _said(held: tuple[float, object, Exception | None]):
        if held[2] is not None:
            raise held[2]
        return held[1]

    def _run(self, key: Hashable, work: Callable[[], object]) -> None:
        while True:
            answer, failed, changes = None, None, self._changes
            try:
                answer = work()
            except Exception as exc:
                log.warning("%s of %s failed", self._name, key, exc_info=True)
                failed = exc
            with self._lock:
                if changes != self._changes:
                    continue
                del self._working[key]
                self._held[key] = (time.monotonic(), answer, failed)
                return
