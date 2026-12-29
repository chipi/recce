"""Work done on several things at once, its results taken in the order given."""

import threading
import time

import pytest

from recon import side_by_side as sbs


@pytest.mark.parametrize(
    ("cores", "memory_gb", "many"),
    [
        (14, 51.5, 4),  # the upper limit
        (8, 17.2, 2),  # a 16 GiB laptop: memory decides
        (4, 34.4, 2),  # half the cores stay
        (8, 8.6, 1),
        (2, 64.0, 1),
        (1, 4.0, 1),
        (8, 0.0, 1),  # memory that cannot be read
    ],
)
def test_how_many_at_once_follows_cores_and_memory(cores, memory_gb, many):
    assert sbs.how_many(cores, memory_gb) == many


def test_this_machine_is_asked_where_nothing_is_said():
    assert 1 <= sbs.how_many() <= sbs.MOST


class Running:
    """Counts what runs at once, and what started."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.now = self.most = 0
        self.started: list[int] = []

    def __call__(self, item: int, seconds: float = 0.01) -> int:
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
            self.started.append(item)
        try:
            time.sleep(seconds)
            return item * 10
        finally:
            with self.lock:
                self.now -= 1


def test_results_are_taken_in_the_order_given_however_long_each_takes():
    run, taken = Running(), []
    together = threading.Barrier(3, timeout=10)

    def work(item):
        if item < 3:
            together.wait()
        return run(item, 0.05 if item == 0 else 0.001)

    sbs.in_order(range(12), work, lambda item, got: taken.append((item, got)), 3, threading.Event())

    assert taken == [(i, i * 10) for i in range(12)]
    assert run.most <= 3


def test_the_first_error_in_order_ends_it_and_nothing_more_starts_or_runs():
    run, taken, stop = Running(), [], threading.Event()
    later_failed = threading.Event()

    def work(item):
        if item == 2:
            later_failed.set()
            raise ValueError("the later one")
        if item == 1:
            assert later_failed.wait(10)
            raise ValueError("the first one")
        return run(item)

    with pytest.raises(ValueError, match="the first one"):
        sbs.in_order(range(40), work, lambda item, got: taken.append(item), 3, stop)

    assert taken == [0] and stop.is_set() and run.now == 0
    assert max(run.started) < 4


def test_what_the_taker_raises_stops_the_work_and_waits_for_what_runs():
    run, stop = Running(), threading.Event()

    def take(item, got):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        sbs.in_order(range(40), run, take, 4, stop)

    assert stop.is_set() and run.now == 0 and len(run.started) <= 5
