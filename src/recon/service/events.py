"""Per-project event fan-out to server-sent-event connections.

Publishers run on worker threads; each subscriber is an asyncio queue owned by one request's
event loop, so a publish hops loops with `call_soon_threadsafe`.
"""

import asyncio
import json
import threading
from collections import defaultdict
from contextlib import suppress


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = defaultdict(
            set
        )
        self._seq: dict[str, int] = defaultdict(int)
        self._closed = False

    def subscribe(self, project_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        with self._lock:
            self._subs[project_id].add((asyncio.get_running_loop(), queue))
            if self._closed:
                queue.put_nowait(None)
        return queue

    def unsubscribe(self, project_id: str, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subs[project_id] = {s for s in self._subs[project_id] if s[1] is not queue}

    def close(self) -> None:
        """Ends every stream, now and to come: a None is the last thing a queue gets."""
        with self._lock:
            self._closed = True
            for loop, queue in [s for subs in self._subs.values() for s in subs]:
                with suppress(RuntimeError):  # that connection's loop is already closed
                    loop.call_soon_threadsafe(self._last, queue)

    def last_seq(self, project_id: str) -> int:
        with self._lock:
            return self._seq[project_id]

    def publish(self, project_id: str, event_type: str, data: dict) -> None:
        body = json.dumps(data, separators=(",", ":"))
        dead = []
        with self._lock:
            # Numbered and queued under one lock, so every queue sees ids in order.
            self._seq[project_id] += 1
            frame = f"id: {self._seq[project_id]}\nevent: {event_type}\ndata: {body}\n\n"
            for loop, queue in self._subs[project_id]:
                try:
                    loop.call_soon_threadsafe(self._put, queue, frame)
                except RuntimeError:  # that connection's loop is already closed
                    dead.append(queue)
        for queue in dead:
            self.unsubscribe(project_id, queue)

    @staticmethod
    def _last(queue: asyncio.Queue) -> None:
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(None)

    @staticmethod
    def _put(queue: asyncio.Queue, frame: str) -> None:
        try:
            queue.put_nowait(frame)
        except asyncio.QueueFull:
            pass  # a client that stopped reading loses events; it refetches /preview
