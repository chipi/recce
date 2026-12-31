"""Fetching and installing a listed program (ADR-0044), against a stand-in on this machine."""

from __future__ import annotations

import ctypes
import fcntl
import hashlib
import io
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import threading
import zipfile
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from recon import tools
from recon.tools import installer, unpack

HOST = "github.com"
ASSETS = "release-assets.githubusercontent.com"
PLATFORM = "linux-x86_64"


class Standin(httpx.HTTPTransport):
    """Every https request goes to a server on this machine, with its host name kept."""

    def __init__(self):
        super().__init__()
        self.routes: dict[tuple[str, str], dict] = {}
        self.seen: list[httpx.Request] = []
        standin = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                standin.answer(self)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        self.thread.start()

    def answer(self, handler):
        route = self.routes.get((handler.headers["Host"], handler.path), {"status": 404})
        body = route.get("body", b"")
        status = route.get("status", 200)
        headers = {}
        if "location" in route:
            status, headers["Location"] = 302, route["location"]
        asked = handler.headers.get("Range")
        if asked and status == 200 and not route.get("ignore_range"):
            start = int(asked.removeprefix("bytes=").removesuffix("-"))
            if start >= len(body):
                status, body = 416, b""
            else:
                total = len(body)
                status = 206
                headers["Content-Range"] = route.get(
                    "content_range", f"bytes {start}-{total - 1}/{total}"
                )
                body = body[start:]
        handler.send_response(status)
        for name, value in headers.items():
            handler.send_header(name, value)
        if not route.get("no_length"):
            handler.send_header("Content-Length", str(route.get("length", len(body))))
        handler.send_header("Connection", "close")
        handler.end_headers()
        handler.wfile.write(body[: route.get("cut", len(body))])
        handler.close_connection = True

    def handle_request(self, request):
        self.seen.append(request)
        local = request.url.copy_with(scheme="http", host="127.0.0.1", port=self.server.server_port)
        return super().handle_request(
            httpx.Request("GET", local, headers=request.headers, extensions=request.extensions)
        )

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def standin():
    made = Standin()
    yield made
    made.stop()


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "studio"


FILES = {"bin/first": b"#!/bin/sh\n" + os.urandom(3000), "bin/second": b"two", "README": b"read"}


def zip_of(files, extra=()) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
        for info, data in extra:
            z.writestr(info, data)
    return out.getvalue()


def tar_of(files, extra=()) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:xz") as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        for info, data in extra:
            t.addfile(info, io.BytesIO(data) if data is not None else None)
    return out.getvalue()


def listed(standin, body=None, *, version="1.0.0", fmt="zip", unpacked=None, **route):
    """A list naming one program, `demo`, and the stand-in serving it as GitHub does."""
    if body is None:
        body = (zip_of if fmt == "zip" else tar_of)(FILES)
    path = f"/maker/demo/releases/download/v{version}/demo.{fmt}"
    standin.routes[(HOST, path)] = {"location": f"https://{ASSETS}/{version}?key=1"}
    standin.routes[(ASSETS, f"/{version}?key=1")] = {"body": body, **route}
    download = tools.Download(
        url=f"https://{HOST}{path}",
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
        format=fmt,
        executables=("bin/first",),
        bin="bin",
        unpacked_size=unpacked or sum(len(v) for v in FILES.values()),
    )
    return {
        "demo": tools.Program(
            name="demo",
            title="Demo",
            version=version,
            licence="MIT",
            page=f"https://{HOST}/maker/demo/releases/tag/v{version}",
            platforms={PLATFORM: download},
        )
    }


def asset(standin, version="1.0.0") -> dict:
    return standin.routes[(ASSETS, f"/{version}?key=1")]


def install(standin, programs, home, **more):
    return tools.install(
        "demo", home, programs=programs, platform=PLATFORM, transport=standin, **more
    )


def installed(programs, home) -> bool:
    return tools.state(home, programs=programs, platform=PLATFORM)["demo"].installed


def leftovers(home) -> list[str]:
    folder = home / "tools" / "demo"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def parts(home) -> list[Path]:
    return sorted((home / "tools" / "demo").glob("*.part"))


# -- the ordinary case


@pytest.mark.parametrize("fmt", ["zip", "tar.xz"])
def test_a_program_is_fetched_checked_and_unpacked(standin, home, fmt):
    programs = listed(standin, fmt=fmt)
    phases = []
    found = install(standin, programs, home, progress=lambda *a: phases.append(a))
    assert found == home / "tools" / "demo" / "1.0.0" / "bin"
    assert (found / "first").read_bytes() == FILES["bin/first"]
    assert installed(programs, home)
    assert tools.bin_dir("demo", home, programs=programs, platform=PLATFORM) == found
    size = programs["demo"].platforms[PLATFORM].size
    assert [p for p, _, _ in phases if p] and ("downloading", size, size) in phases
    assert [p for p, _, _ in phases].index("checking") < [p for p, _, _ in phases].index(
        "installing"
    )
    record = json.loads((found.parent / "installed.json").read_text())
    assert record["program"] == "demo" and record["version"] == "1.0.0"
    assert record["sha256"] == programs["demo"].platforms[PLATFORM].sha256
    assert set(record["files"]) == set(FILES)
    assert leftovers(home) == ["1.0.0"]


@pytest.mark.skipif(os.name == "nt", reason="Windows has no execute bit")
def test_only_the_listed_programs_may_be_run(standin, home):
    folder = install(standin, listed(standin), home).parent
    modes = {n: stat.S_IMODE((folder / n).stat().st_mode) for n in FILES}
    assert modes == {"bin/first": 0o755, "bin/second": 0o644, "README": 0o644}


def test_the_request_says_nothing_about_the_person_or_the_computer(standin, home):
    install(standin, listed(standin), home)
    assert [r.url.host for r in standin.seen] == [HOST, ASSETS]
    for request in standin.seen:
        assert request.headers["User-Agent"] == "recce"
        assert set(request.headers) <= {
            "host", "user-agent", "accept", "accept-encoding", "connection", "range"
        }  # fmt: skip


def test_installed_again_asks_nothing(standin, home):
    programs = listed(standin)
    install(standin, programs, home)
    standin.seen.clear()
    install(standin, programs, home)
    assert standin.seen == []


# -- source


@pytest.mark.parametrize(
    "where",
    [
        "https://example.com/x",
        f"http://{ASSETS}/x",
        f"https://me@{ASSETS}/x",
        f"https://{ASSETS}:8443/x",
    ],
)
def test_a_redirect_elsewhere_is_not_followed(standin, home, where):
    programs = listed(standin)
    path = httpx.URL(programs["demo"].platforms[PLATFORM].url).path
    standin.routes[(HOST, path)] = {"location": where}
    with pytest.raises(tools.UntrustedAddressError):
        install(standin, programs, home)
    assert len(standin.seen) == 1 and not installed(programs, home)


def test_redirects_end(standin, home):
    programs = listed(standin)
    asset(standin).update(location=f"https://{ASSETS}/1.0.0?key=1")
    with pytest.raises(tools.UntrustedAddressError):
        install(standin, programs, home)
    assert len(standin.seen) < 10


@pytest.mark.parametrize("status", [404, 410])
def test_the_maker_no_longer_offers_the_file(standin, home, status):
    programs = listed(standin)
    asset(standin)["status"] = status
    with pytest.raises(tools.FileGoneError) as caught:
        install(standin, programs, home)
    assert str(caught.value) == "The maker no longer offers this file. Update Recce."


@pytest.mark.parametrize("status", [403, 429, 500, 503])
def test_the_host_does_not_hand_it_out_just_now(standin, home, status):
    programs = listed(standin)
    asset(standin)["status"] = status
    with pytest.raises(tools.NotServedError):
        install(standin, programs, home)


def test_no_network(home, standin):
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
    standin.server.server_port = port
    with pytest.raises(tools.NoNetworkError) as caught:
        install(standin, listed(standin), home)
    assert str(caught.value) == "Could not reach GitHub. Check the connection and try again."


def test_no_network_with_a_part_left_keeps_it(standin, home):
    programs = listed(standin)
    _half(standin, home, programs)
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
    real, standin.server.server_port = standin.server.server_port, port
    with pytest.raises(tools.NoNetworkError):
        install(standin, programs, home)
    standin.server.server_port = real
    assert parts(home)[0].stat().st_size == 1000


def test_a_redirect_that_is_no_address(standin, home):
    programs = listed(standin)
    path = httpx.URL(programs["demo"].platforms[PLATFORM].url).path
    standin.routes[(HOST, path)] = {"location": "https://[nonsense"}
    with pytest.raises(tools.UntrustedAddressError):
        install(standin, programs, home)


# -- space


def test_too_little_room_is_said_before_anything_is_fetched(standin, home, monkeypatch):
    monkeypatch.setattr(
        installer.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 9, 1000)
    )
    with pytest.raises(tools.NotEnoughSpaceError, match=r"about .* MB is needed"):
        install(standin, listed(standin), home)
    assert standin.seen == []


def test_a_disk_that_fills_while_writing(standin, home, monkeypatch):
    def full(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(unpack, "_write", full)
    programs = listed(standin)
    with pytest.raises(tools.NotEnoughSpaceError):
        install(standin, programs, home)
    assert not installed(programs, home) and leftovers(home) == [parts(home)[0].name]


# -- interruption


def test_an_interrupted_download_goes_on_where_it_stopped(standin, home):
    programs = listed(standin, cut=1000)
    with pytest.raises(tools.InterruptedDownloadError):
        install(standin, programs, home)
    [part] = parts(home)
    assert part.stat().st_size == 1000 and not installed(programs, home)
    assert tools.state(home, programs=programs, platform=PLATFORM)["demo"].partial == 1000
    del asset(standin)["cut"]
    standin.seen.clear()
    seen = []
    install(standin, programs, home, progress=lambda *a: seen.append(a))
    assert standin.seen[-1].headers["Range"] == "bytes=1000-"
    assert seen[0][1] >= 1000 and installed(programs, home) and not parts(home)


def _half(standin, home, programs):
    asset(standin)["cut"] = 1000
    with pytest.raises(tools.InterruptedDownloadError):
        install(standin, programs, home)
    del asset(standin)["cut"]


def test_a_server_that_ignores_the_range(standin, home):
    programs = listed(standin)
    _half(standin, home, programs)
    asset(standin)["ignore_range"] = True
    install(standin, programs, home)
    assert installed(programs, home)


def test_a_range_answered_from_elsewhere_starts_over(standin, home):
    programs = listed(standin)
    _half(standin, home, programs)
    asset(standin)["content_range"] = "bytes 0-9/10"
    install(standin, programs, home)
    assert installed(programs, home)


def test_a_part_that_holds_other_bytes_is_fetched_whole_once_more(standin, home):
    programs = listed(standin)
    _half(standin, home, programs)
    parts(home)[0].write_bytes(b"x" * 1000)
    install(standin, programs, home)
    assert installed(programs, home)
    assert "Range" not in standin.seen[-1].headers


def test_a_file_that_became_shorter_meanwhile(standin, home):
    programs = listed(standin)
    _half(standin, home, programs)
    asset(standin)["body"] = asset(standin)["body"][:500]
    with pytest.raises(tools.WrongFileError):
        install(standin, programs, home)
    assert not parts(home)


def test_a_part_longer_than_the_file_is_thrown_away(standin, home):
    programs = listed(standin)
    _half(standin, home, programs)
    parts(home)[0].write_bytes(b"x" * (programs["demo"].platforms[PLATFORM].size + 1))
    install(standin, programs, home)
    assert installed(programs, home)


def test_a_whole_part_is_used_without_asking(standin, home):
    programs = listed(standin)
    body = asset(standin)["body"]
    _half(standin, home, programs)
    parts(home)[0].write_bytes(body)
    standin.seen.clear()
    install(standin, programs, home)
    assert standin.seen == [] and installed(programs, home)


# -- wrong size or hash


@pytest.mark.parametrize(
    "route",
    [
        {"body_more": True},
        {"body_more": True, "no_length": True},
        {"body_other": True},
    ],
)
def test_another_file_than_the_listed_one(standin, home, route, monkeypatch):
    programs = listed(standin)
    served = asset(standin)
    if route.pop("body_more", False):
        served["body"] += b"tail"
    if route.pop("body_other", False):
        served["body"] = bytes(len(served["body"]))
    served.update(route)
    unpacked = []
    monkeypatch.setattr(installer, "unpack_into", lambda *a, **k: unpacked.append(a))
    with pytest.raises(tools.WrongFileError) as caught:
        install(standin, programs, home)
    assert str(caught.value) == (
        "The file is not the one Recce knows, so it was deleted and nothing was installed."
    )
    assert leftovers(home) == [] and unpacked == []


def test_nothing_is_written_past_the_listed_size(standin, home):
    programs = listed(standin)
    size = programs["demo"].platforms[PLATFORM].size
    asset(standin).update(body=b"x" * (size + 100_000), no_length=True)
    seen = []
    with pytest.raises(tools.WrongFileError):
        install(standin, programs, home, progress=lambda *a: seen.append(a[1]))
    assert max(seen, default=0) <= size


# -- paths, links, devices, limits


def _zip_link(name, target):
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    return info, target


def _zip_special(name, kind):
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = (kind | 0o666) << 16
    return info, b""


def _tar(name, kind, target=""):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, target
    return info, None


def _tar_file(name, data=b"x"):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    return info, data


ESCAPES = {
    "zip absolute": ("zip", [("/abs", b"x")]),
    "zip above": ("zip", [("../above", b"x")]),
    "zip above from inside": ("zip", [("bin/../../above", b"x")]),
    "zip backslash": ("zip", [("..\\above", b"x")]),
    "zip drive": ("zip", [("c:/above", b"x")]),
    "zip symlink": ("zip", [_zip_link("bin/out", "../../..")]),
    "zip absolute symlink": ("zip", [_zip_link("out", "/etc")]),
    "zip device": ("zip", [_zip_special("dev", stat.S_IFCHR)]),
    "zip pipe": ("zip", [_zip_special("fifo", stat.S_IFIFO)]),
    "zip twice": ("zip", [("bin/first", b"other")]),
    "tar absolute": ("tar.xz", [_tar_file("/abs")]),
    "tar above": ("tar.xz", [_tar_file("../above")]),
    "tar symlink": ("tar.xz", [_tar("out", tarfile.SYMTYPE, "../..")]),
    "tar hard link": ("tar.xz", [_tar("out", tarfile.LNKTYPE, "/etc/hosts")]),
    "tar character device": ("tar.xz", [_tar("dev", tarfile.CHRTYPE)]),
    "tar block device": ("tar.xz", [_tar("dev", tarfile.BLKTYPE)]),
    "tar pipe": ("tar.xz", [_tar("fifo", tarfile.FIFOTYPE)]),
    "tar twice": ("tar.xz", [_tar_file("bin/first")]),
}


@pytest.mark.filterwarnings("ignore:Duplicate name")
@pytest.mark.parametrize("how", ESCAPES)
def test_an_archive_that_tries_to_leave_its_folder(standin, home, tmp_path, how):
    fmt, extra = ESCAPES[how]
    if fmt == "zip":
        made = [e if isinstance(e[0], zipfile.ZipInfo) else (zipfile.ZipInfo(e[0]), e[1])
                for e in extra]  # fmt: skip
        body = zip_of(FILES, made)
    else:
        body = tar_of(FILES, extra)
    programs = listed(standin, body, fmt=fmt, unpacked=10_000)
    with pytest.raises(tools.BadArchiveError):
        install(standin, programs, home)
    assert not installed(programs, home) and leftovers(home) == []
    assert not (tmp_path / "above").exists() and not (home / "tools" / "above").exists()


@pytest.mark.parametrize("fmt", ["zip", "tar.xz"])
def test_more_bytes_than_listed(standin, home, fmt):
    programs = listed(standin, fmt=fmt, unpacked=100)
    with pytest.raises(tools.BadArchiveError):
        install(standin, programs, home)
    assert leftovers(home) == []


@pytest.mark.parametrize("fmt", ["zip", "tar.xz"])
def test_more_entries_than_a_program_has(standin, home, fmt, monkeypatch):
    monkeypatch.setattr(unpack, "MAX_ENTRIES", 2)
    with pytest.raises(tools.BadArchiveError):
        install(standin, listed(standin, fmt=fmt), home)


def test_a_listed_program_that_is_not_in_the_archive(standin, home):
    programs = listed(standin, zip_of({"bin/second": b"two"}))
    with pytest.raises(tools.BadArchiveError):
        install(standin, programs, home)


@pytest.mark.parametrize("fmt", ["zip", "tar.xz"])
def test_bytes_that_are_no_archive(standin, home, fmt):
    with pytest.raises(tools.BadArchiveError):
        install(standin, listed(standin, b"nonsense" * 100, fmt=fmt), home)


# -- quarantine


@pytest.mark.skipif(sys.platform != "darwin", reason="the mark is macOS's")
def test_the_quarantine_mark_is_cleared(standin, home, monkeypatch):
    write = unpack._write

    def marked(source, target, *args):
        written = write(source, target, *args)
        _mark(target)
        return written

    monkeypatch.setattr(unpack, "_write", marked)
    folder = install(standin, listed(standin), home).parent
    libc = ctypes.CDLL(None, use_errno=True)
    libc.getxattr.restype = ctypes.c_ssize_t
    for name in FILES:
        path = os.fsencode(folder / name)
        assert libc.getxattr(path, b"com.apple.quarantine", None, ctypes.c_size_t(0), 0, 0) == -1


def _mark(path):
    value = b"0081;00000000;test;"
    libc = ctypes.CDLL(None, use_errno=True)
    assert not libc.setxattr(
        os.fsencode(path), b"com.apple.quarantine", value, ctypes.c_size_t(len(value)), 0, 0
    )


# -- atomicity, crashes, cancel, two at once


class Crash(BaseException):
    """The program ends here: no handler meant for errors may swallow it."""


def _crash(*args, **kwargs):
    raise Crash


@pytest.mark.parametrize("where", ["unpack._write", "installer.os.rename", "installer._record"])
def test_a_crash_leaves_nothing_that_counts_as_installed(standin, home, monkeypatch, where):
    programs = listed(standin)
    module, *names = where.split(".")
    target = {"unpack": unpack, "installer": installer}[module]
    for name in names[:-1]:
        target = getattr(target, name)
    with monkeypatch.context() as patch:
        patch.setattr(target, names[-1], _crash)
        with pytest.raises(Crash):
            install(standin, programs, home)
    assert not installed(programs, home)
    assert tools.bin_dir("demo", home, programs=programs, platform=PLATFORM) is None
    install(standin, programs, home)
    assert installed(programs, home) and leftovers(home) == ["1.0.0"]


@pytest.mark.parametrize("phase", ["downloading", "checking", "installing"])
def test_cancel_at_any_moment(standin, home, phase):
    programs = listed(standin)
    cancel = threading.Event()

    def progress(now, done, total):
        if now == phase:
            cancel.set()

    with pytest.raises(tools.InstallCancelledError):
        install(standin, programs, home, progress=progress, cancel=cancel)
    assert not installed(programs, home)
    assert not [n for n in leftovers(home) if not n.endswith(".part")]
    cancel.clear()
    install(standin, programs, home, cancel=cancel)
    assert installed(programs, home)


def test_cancelled_before_it_began(standin, home):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(tools.InstallCancelledError):
        install(standin, listed(standin), home, cancel=cancel)
    assert standin.seen == []


def test_two_installs_at_once(standin, home):
    programs = listed(standin)
    inside, release = threading.Event(), threading.Event()

    def wait(*args):
        inside.set()
        assert release.wait(10)

    first = threading.Thread(target=install, args=(standin, programs, home), kwargs={
        "progress": wait})  # fmt: skip
    first.start()
    try:
        assert inside.wait(10)
        with pytest.raises(tools.AlreadyInstallingError):
            install(standin, programs, home)
        with pytest.raises(tools.AlreadyInstallingError):
            tools.remove("demo", home)
    finally:
        release.set()
        first.join(10)
    assert installed(programs, home)


# -- versions, state, remove


def test_the_newest_earlier_version_is_kept(standin, home):
    for version in ("1.0.0", "1.2.0", "1.10.0"):
        install(standin, listed(standin, version=version), home)
    assert leftovers(home) == ["1.10.0", "1.2.0"]


def test_a_newer_version_than_this_builds_is_left(standin, home):
    install(standin, listed(standin, version="2.0.0"), home)
    install(standin, listed(standin, version="1.0.0"), home)
    assert leftovers(home) == ["1.0.0", "2.0.0"]


def test_a_version_this_build_does_not_list_is_not_installed(standin, home):
    install(standin, listed(standin, version="1.0.0"), home)
    newer = listed(standin, version="1.1.0")
    state = tools.state(home, programs=newer, platform=PLATFORM)["demo"]
    assert not state.installed and state.version == "1.1.0" and state.others == ("1.0.0",)
    assert tools.bin_dir("demo", home, programs=newer, platform=PLATFORM) is None


def test_the_same_version_of_another_file_is_not_installed(standin, home):
    programs = listed(standin)
    install(standin, programs, home)
    program = programs["demo"]
    other = {PLATFORM: replace(program.platforms[PLATFORM], sha256="0" * 64)}
    assert not installed({"demo": replace(program, platforms=other)}, home)


@pytest.mark.parametrize(
    "damage",
    [
        lambda v: (v / "installed.json").unlink(),
        lambda v: (v / "installed.json").write_text("{"),
        lambda v: (v / "installed.json").write_text("[]"),
        lambda v: (v / "bin" / "first").unlink(),
        lambda v: (v / "bin" / "second").write_bytes(b""),
    ],
)
def test_a_damaged_install_is_not_installed_and_is_made_again(standin, home, damage):
    programs = listed(standin)
    folder = install(standin, programs, home).parent
    damage(folder)
    assert not installed(programs, home)
    install(standin, programs, home)
    assert installed(programs, home)


def test_the_state_of_a_computer_with_no_entry(home):
    states = tools.state(home, platform="linux-aarch64")
    assert [s.offered for s in states.values()] == [False, False]
    assert not any(s.installed for s in states.values())
    assert states["brush"].note == "Recce has no download of Brush for Linux on ARM."


def test_remove_takes_only_what_recce_put_there(standin, home):
    programs = listed(standin)
    install(standin, programs, home)
    mine = home / "tools" / "demo" / "bin"
    mine.mkdir()
    tools.remove("demo", home)
    assert leftovers(home) == ["bin"] and not installed(programs, home)
    mine.rmdir()
    tools.remove("demo", home)
    assert not (home / "tools" / "demo").exists()


def test_remove_of_what_was_never_there_and_of_a_path(home):
    tools.remove("openmvs", home)
    with pytest.raises(tools.NotOfferedError):
        tools.remove("../..", home)


def test_importing_needs_no_posix_only_module():
    code = (
        "import sys\n"
        "for m in ('fcntl', 'resource', 'pwd', 'grp', 'termios'): sys.modules[m] = None\n"
        "import httpx, recon.safe\n"
        "for m in ('fcntl', 'resource', 'pwd', 'grp', 'termios'): sys.modules[m] = None\n"
        "import recon.tools\n"
    )
    src = Path(__file__).resolve().parents[1] / "src"
    subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], check=True, env={**os.environ, "PYTHONPATH": str(src)}
    )


def test_the_lock_is_free_while_a_copy_of_its_file_is_open(home, monkeypatch):
    """What a program being started holds for a moment."""
    copies = []
    flock = fcntl.flock

    def copied(held, how):
        if how & fcntl.LOCK_EX:
            copies.append(os.dup(held.fileno()))
        return flock(held, how)

    monkeypatch.setattr(fcntl, "flock", copied)
    try:
        for _ in range(2):
            with installer._locked("openmvs", home):
                pass
    finally:
        for copy in copies:
            os.close(copy)


def _moved(standin, home, where) -> dict:
    """The maker's repository was renamed: the listed address answers with another on its host."""
    programs = listed(standin)
    path = httpx.URL(programs["demo"].platforms[PLATFORM].url).path
    standin.routes[(HOST, "/renamed/demo.zip")] = standin.routes[(HOST, path)]
    standin.routes[(HOST, path)] = {"location": where}
    return programs


@pytest.mark.parametrize("where", [f"https://{HOST}/renamed/demo.zip", "/renamed/demo.zip"])
def test_a_redirect_on_the_listed_host_is_followed(standin, home, where):
    programs = _moved(standin, home, where)
    install(standin, programs, home)
    assert installed(programs, home)
    assert [r.url.host for r in standin.seen] == [HOST, HOST, ASSETS]


@pytest.mark.parametrize(
    "where", [f"http://{HOST}/x", f"https://me@{HOST}/x", f"https://{HOST}:8443/x"]
)
def test_a_redirect_on_the_listed_host_keeps_the_rules(standin, home, where):
    programs = _moved(standin, home, where)
    with pytest.raises(tools.UntrustedAddressError):
        install(standin, programs, home)
    assert len(standin.seen) == 1 and not installed(programs, home)


def test_redirects_on_the_listed_host_end(standin, home):
    programs = listed(standin)
    url = programs["demo"].platforms[PLATFORM].url
    standin.routes[(HOST, httpx.URL(url).path)] = {"location": url}
    with pytest.raises(tools.UntrustedAddressError) as refused:
        install(standin, programs, home)
    assert refused.value.detail == "too many redirects" and len(standin.seen) == 6
