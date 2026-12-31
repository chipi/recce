"""Whether a node should work just now (ADR-0039, ADR-0045): on battery only what no other node
can do, not while a laptop is short of memory; and, while it works, not let it fall asleep from
idleness."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable

from ..limits import ON_BATTERY, SHORT_OF_MEMORY
from . import capabilities

log = logging.getLogger("recon.agent")

# On battery a task is taken and goes on down to this charge. A choice, not a measurement.
HAND_BACK_PERCENT = 40
# After battery, mains power has to hold this long before new work: a loose plug would have a task
# taken and handed back without end.
STEADY_S = 60.0
# New work waits while less memory than this is free, and starts again only at the second mark,
# so that it does not flap. Shares of the machine's memory, up to a size. Choices, not measured.
_SHORT_SHARE, _SHORT_MAX_GB = 0.15, 4.0
_AGAIN_SHARE, _AGAIN_MAX_GB = 0.25, 6.0


class Conditions:
    def __init__(
        self,
        total_gb: float,
        on_battery_allowed: bool = False,
        clock: Callable[[], float] = time.monotonic,
        battery_when_alone: bool = True,
    ) -> None:
        self._clock = clock
        self._last_on_battery = float("-inf")
        self._low = False
        self.on_battery_allowed = on_battery_allowed
        self.battery_when_alone = battery_when_alone
        # The last `resting` found nothing but the battery against a task no other node can do.
        self.if_alone = False
        self.short_below = min(total_gb * _SHORT_SHARE, _SHORT_MAX_GB)
        self.again_at = min(total_gb * _AGAIN_SHARE, _AGAIN_MAX_GB)
        self._short = False

    def resting(self) -> str | None:
        """Why no new task is to be taken; None when one may be."""
        power = self._power()
        self.if_alone = False
        steady = self._clock() - self._last_on_battery >= STEADY_S
        if not self.on_battery_allowed and (power.on_battery or not steady):
            charged = power.percent is not None and power.percent >= HAND_BACK_PERCENT
            if self.battery_when_alone and charged:
                # Named for the memory, or a person would plug in and go on waiting.
                if self._short_of_memory(power):
                    return SHORT_OF_MEMORY
                self.if_alone = True
            return ON_BATTERY
        return SHORT_OF_MEMORY if self._short_of_memory(power) else None

    def _short_of_memory(self, power: capabilities.Power) -> bool:
        # Short of memory because of a person's programs passes. A machine without a battery may
        # be a server whose memory is held for good, and its node would never work again.
        if not power.battery:
            return False
        free = capabilities.available_memory_gb()
        mark = self.again_at if self._short else self.short_below
        self._short = free is not None and free < mark
        return self._short

    def must_hand_back(self) -> bool:
        """Whether a running task is to be given back now: at the second low reading in a row."""
        if self.on_battery_allowed:
            return False
        found = self._power()
        before, self._low = (
            self._low,
            bool(
                found.on_battery and found.percent is not None and found.percent < HAND_BACK_PERCENT
            ),
        )
        return before and self._low

    def on_mains(self) -> bool:
        return not self._power().on_battery

    def _power(self) -> capabilities.Power:
        found = capabilities.power()
        if found.on_battery:
            self._last_on_battery = self._clock()
        return found

    def keep_awake(self) -> Callable[[], None] | None:
        return sleep_block()


def sleep_block() -> Callable[[], None] | None:
    """Keep the system from sleeping from idleness until the answer is called or this process
    ends; the screen may still go dark, and a closed lid may still put it to sleep. None where
    there is nothing to do it with."""
    stdin = None
    if sys.platform == "darwin" and (program := shutil.which("caffeinate")):
        command = [program, "-i", "-w", str(os.getpid())]
    elif sys.platform == "linux" and (program := shutil.which("systemd-inhibit")):
        command = [program, "--what=idle", "--who=Recce", "--why=a render task", "--mode=block",
                   "cat"]  # fmt: skip
        stdin = subprocess.PIPE  # `cat` ends when this process does, and the block with it
    else:
        return None
    try:
        held = subprocess.Popen(  # noqa: S603 - a fixed argument list, no shell
            command, stdin=stdin, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except OSError as exc:
        log.warning("the machine may fall asleep during the task: %s", exc)
        return None

    def release() -> None:
        if held.stdin is not None:
            held.stdin.close()
        held.terminate()
        try:
            held.wait(timeout=5)
        except subprocess.TimeoutExpired:
            held.kill()

    return release
