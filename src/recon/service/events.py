"""Per-project event fan-out to server-sent-event connections.

Publishers run on worker threads; each subscriber is an asyncio queue owned by one request's
event loop, so a publish hops loops with `call_soon_threadsafe`.
"""

import asyncio
import json
import threading
from collections import defaultdict


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = defaultdict(
            set
        )

    def subscribe(self, project_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        with self._lock:
            self._subs[project_id].add((asyncio.get_running_loop(), queue))
        return queue

    def unsubscribe(self, project_id: str, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subs[project_id] = {s for s in self._subs[project_id] if s[1] is not queue}

    def publish(self, project_id: str, event_type: str, data: dict) -> None:
        frame = f"event: {event_type}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"
        with self._lock:
            subs = list(self._subs[project_id])
        for loop, queue in subs:
            try:
                loop.call_soon_threadsafe(self._put, queue, frame)
            except RuntimeError:  # that connection's loop is already closed
                self.unsubscribe(project_id, queue)

    @staticmethod
    def _put(queue: asyncio.Queue, frame: str) -> None:
        try:
            queue.put_nowait(frame)
        except asyncio.QueueFull:
            pass  # a client that stopped reading loses events; it refetches /preview
