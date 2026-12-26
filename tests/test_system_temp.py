"""The engine writes its temporary files in folders it names, never in the system's.

Which folder the system hands out depends on the machine (macOS sets TMPDIR, CI's Linux does not,
and there /tmp can be a small RAM disk), and the Studio points Python's own at the open catalog's
disk. Read from the source, so that a new use fails here on the machine that writes it.
"""

from __future__ import annotations

import ast
import tempfile
from pathlib import Path

import pytest

from recon import decode

ENGINE = Path(__file__).resolve().parents[1] / "src" / "recon"

# (file under src/recon, enclosing function) -> why this use is right. None today.
ALLOWED: dict[tuple[str, str], str] = {}

_MAKERS = frozenset(
    {
        "mkstemp",
        "mkdtemp",
        "NamedTemporaryFile",
        "TemporaryFile",
        "TemporaryDirectory",
        "SpooledTemporaryFile",
    }
)
_ALWAYS = frozenset({"gettempdir", "gettempdirb", "mktemp"})
_VARIABLES = frozenset({"TMPDIR", "TEMP", "TMP"})
_FOLDERS = ("/tmp", "/var/tmp", "/private/tmp", "/var/folders")  # noqa: S108


class _Uses(ast.NodeVisitor):
    def __init__(self, tree: ast.Module) -> None:
        self.found: list[tuple[int, str, str]] = []  # line, enclosing function, what
        self.scope: list[str] = []
        self.modules: set[str] = set()
        self.names: dict[str, str] = {}
        self.prose: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                self.modules |= {a.asname or a.name for a in node.names if a.name == "tempfile"}
            elif isinstance(node, ast.ImportFrom) and node.module == "tempfile":
                self.names |= {a.asname or a.name: a.name for a in node.names}
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                self.prose.add(id(node.value))  # a docstring
        self.visit(tree)

    def _add(self, node: ast.expr, what: str) -> None:
        self.found.append((node.lineno, ".".join(self.scope) or "<module>", what))

    def generic_visit(self, node: ast.AST) -> None:
        named = isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        if named:
            self.scope.append(node.name)
        super().generic_visit(node)
        if named:
            self.scope.pop()

    def _called(self, func: ast.expr) -> str | None:
        if isinstance(func, ast.Name):
            return self.names.get(func.id)
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            return func.attr if func.value.id in self.modules else None
        return None

    def visit_Call(self, node: ast.Call) -> None:
        name = self._called(node.func)
        if name in _ALWAYS:
            self._add(node, f"tempfile.{name}()")
        elif name in _MAKERS:
            folder = next((k.value for k in node.keywords if k.arg == "dir"), None)
            if folder is None:
                self._add(node, f"tempfile.{name} without dir=")
            elif any(
                (isinstance(n, ast.Constant) and n.value is None)
                or (isinstance(n, ast.Attribute) and n.attr == "tempdir")
                for n in ast.walk(folder)
            ):
                self._add(node, f"tempfile.{name} with a dir= that can be the system's")
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        said = node.value.decode(errors="replace") if isinstance(node.value, bytes) else node.value
        if not isinstance(said, str) or id(node) in self.prose:
            return
        if said in _VARIABLES:
            self._add(node, f"reads or sets {said}")
        elif any(said == f or said.startswith(f"{f}/") for f in _FOLDERS):
            self._add(node, f"the folder {said!r}")


def uses(source: str) -> list[tuple[int, str, str]]:
    return _Uses(ast.parse(source)).found


def test_engine_code_names_the_folder_of_every_temporary_file():
    offenders, allowed = [], set()
    for path in sorted(ENGINE.rglob("*.py")):
        name = path.relative_to(ENGINE).as_posix()
        for line, function, what in uses(path.read_text(encoding="utf-8")):
            if (name, function) in ALLOWED:
                allowed.add((name, function))
            else:
                offenders.append(f"src/recon/{name}:{line} in {function}: {what}")
    assert not offenders, "the system's temporary folder is used:\n" + "\n".join(offenders)
    assert allowed == set(ALLOWED), "an exception no longer matches anything"


def test_the_check_sees_each_way_of_reaching_the_system_folder():
    source = """
import os
import tempfile as t
from tempfile import mkdtemp as make

def f(folder):
    "/tmp in prose is not a use"
    t.mkstemp()
    t.TemporaryDirectory(prefix="a")
    t.NamedTemporaryFile(dir=None)
    make(dir=folder or None)
    t.TemporaryFile(dir=t.tempdir)
    t.gettempdir()
    os.environ["TMPDIR"]
    os.getenv("TEMP")
    "/tmp/x".strip()
    t.mkdtemp(dir=folder)
"""
    assert [line for line, _, _ in uses(source)] == [8, 9, 10, 11, 12, 13, 14, 15, 16]


def test_the_decoder_without_a_scratch_folder_works_in_the_data_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "gone"))
    decode.isolate()
    folder = decode._workdir()
    assert folder.parent == tmp_path / "data" / "decode" and folder.is_dir()
    (tmp_path / "file").write_text("")
    decode.isolate(scratch=tmp_path / "file" / "under-a-file")  # cannot be made
    assert decode._workdir().parent == tmp_path / "data" / "decode"


@pytest.mark.parametrize("isolated", [False, True])
def test_a_heic_held_in_memory_goes_to_no_temporary_folder(tmp_path, monkeypatch, isolated):
    """A process that is not split needs no file at all; a split one writes it in its own folder."""
    read: list[Path | None] = []

    def header(source):
        held = Path(source) if isinstance(source, str | Path) else None
        read.append(held)
        data = held.read_bytes() if held else source.read()
        return {"size": [len(data), 1], "exif": ""}

    monkeypatch.setattr(decode, "heif_header", header)
    monkeypatch.setattr(decode, "call", lambda fn, path: fn(str(path)))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "gone"))
    if isolated:
        decode.isolate()
    assert decode.header_of(b"abc")["size"] == [3, 1]
    [held] = read
    assert (held.parent == tmp_path / "data" / "decode") if isolated else held is None
