"""No test is lost or run twice when the suite is split (scripts/test_groups.py)."""

import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, path):
    """By its path: more than one folder of tests has a `conftest`."""
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


groups = _load("test_groups", "scripts/test_groups.py")
conftest = _load("root_conftest", "tests/conftest.py")


@pytest.mark.parametrize("count", [1, 5, 8, 400])
def test_every_file_is_in_one_group(count):
    files = groups.test_files()
    assert "tests/test_groups_of_tests.py" in files
    split = groups.split(files, {files[0]: 900.0, "tests/gone.py": 5.0}, count)
    assert len(split) == count and sorted(f for g in split for f in g) == files


def test_the_groups_are_equally_long_and_a_new_file_counts_as_an_average_one():
    times = {"a": 60, "b": 30, "c": 30, "d": 20, "e": 20, "f": 20}
    lengths = [sum(times[f] for f in g) for g in groups.split(list(times), times, 3)]
    assert sum(lengths) == 180 and max(lengths) <= 70
    alone = groups.split(["a", "b", "new"], {"a": 10, "b": 2}, 2)
    assert alone == [["a"], ["b", "new"]]


def _tests_of(name, many):
    return [
        SimpleNamespace(path=ROOT / name, n=n, nodeid=f"{name}::test[{n}]") for n in range(many)
    ]


def test_a_long_files_parts_are_dealt_out_and_hold_each_test_once(monkeypatch):
    name, count = next(iter(groups.PARTS.items()))
    files, times = groups.pieces([name, "tests/a.py"], {name: 90.0})
    assert files == [f"{name}@{k}/{count}" for k in range(1, count + 1)] + ["tests/a.py"]
    assert times[files[0]] == 90 / count
    seen = []
    for part in files[:-1]:
        monkeypatch.setenv("RECCE_TEST_PART", part)
        items = _tests_of(name, 10)
        other = SimpleNamespace(path=ROOT / "tests/a.py", n=-1, nodeid="tests/a.py::t")
        items.append(other)
        conftest._keep_part(ROOT, items)
        assert items.pop() is other
        seen += [i.n for i in items]
    assert sorted(seen) == list(range(10))
    # Two parts in one group are both run.
    monkeypatch.setenv("RECCE_TEST_PART", " ".join(files[:2]))
    both, last = _tests_of(name, 30), _tests_of(name, 30)
    conftest._keep_part(ROOT, both)
    monkeypatch.setenv("RECCE_TEST_PART", files[2])
    conftest._keep_part(ROOT, last)
    assert both and last and sorted(i.n for i in both + last) == list(range(30))


def test_a_group_that_does_not_exist_is_refused():
    with pytest.raises(SystemExit):
        groups.main(["--groups", "3", "--only", "1,4"])


def test_the_jobs_of_ci_run_every_group_once():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    count = int(re.search(r"--groups (\d+)", ci)[1])
    named = re.search(r"groups: \[(.*)\]", ci)[1].replace('"', "").replace(" ", "")
    assert sorted(int(k) for k in named.split(",")) == list(range(1, count + 1))


def test_every_file_pytest_would_collect_is_named_as_the_split_expects():
    names = [p.name for p in (ROOT / "tests").rglob("*_test.py")]
    odd = [n for n in names if not n.startswith("test_")]
    assert odd == []
