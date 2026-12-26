"""Still-image decoders in a limited child (RFC-0022 section 8, the Studio's side).

A RAW file, or a picture no project has accepted yet, is a file from outside and its decoder is
native code: a crash or a hang there must not take the Studio with it. `call(fn, *args)` runs a
module-level function in a worker process that `recon.stages.child.run` starts and watches, under
a time and a memory limit. A worker lives on for the next call, because starting Python for every
file would take longer than reading it, and is replaced when it dies or is stopped.

Only a process that asks for this (`isolate()`, which the Studio does) is split; elsewhere, and
inside a worker or a stage, `call` is a plain function call. Arguments are JSON with paths as
strings; a function returns JSON, bytes or a numpy array. Nothing from the worker is unpickled.
"""

from __future__ import annotations

import atexit
import contextlib
import importlib
import io
import json
import logging
import os
import secrets
import shutil
import socket
import struct
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from recon import limits
from recon.stages import child

log = logging.getLogger("recon.decode")

WORKERS = 3
# Of them, how many may do what a person is looking at; the rest are an import's.
INTERACTIVE = 2
IDLE_S = 60.0
_START_S = 60.0
# A worker's whole life: each call has its own limit, this one only ends a forgotten worker.
_LIFE_S = 7 * 24 * 3600.0
_MAX_HEADER = 1 << 20
_MAX_PAYLOAD = 4 << 30


class DecodeError(ValueError):
    """The decoder could not read the file; the message says why."""


class DecodeTimeoutError(DecodeError):
    pass


class DecodeCrashError(DecodeError):
    pass


class DecodeUnavailableError(RuntimeError):
    """No worker could be started: this says nothing about the file, which is read again later.
    Not a DecodeError, so that nothing calls the file unreadable for it."""


_isolated = False
_scratch: Path | None = None


def isolate(on: bool = True, scratch: Path | None = None) -> None:
    """`scratch` is where a worker's folder is made: the Studio's home. Never a catalog, whose
    caches a move carries off and whose disk may be away."""
    global _isolated, _scratch
    _isolated, _scratch = on, scratch


def _own_folder() -> Path:
    """`scratch`; without one, or when it cannot be made, a folder in the data directory. Never
    the system's temporary folder, and never Python's: the Studio points that at the open
    catalog's disk."""
    if _scratch is not None:
        try:
            _scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
            return _scratch
        except OSError:
            log.warning("no folder for the decoder under %s", _scratch, exc_info=True)
    folder = Path(os.environ.get("RECCE_DATA_DIR", "~/.cache/recce")).expanduser() / "decode"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def _workdir() -> Path:
    """A new folder for one worker, its base made if it is not there: asked at each start, so
    that a folder removed since the last one stops nothing."""
    return Path(tempfile.mkdtemp(prefix="recce-decode-", dir=_own_folder()))


# the wire


def _send(sock: socket.socket, header: dict, payload: bytes | memoryview = b"") -> None:
    said = json.dumps({**header, "payload": len(payload)}).encode()
    sock.sendall(struct.pack(">I", len(said)) + said)
    if len(payload):
        sock.sendall(payload)


def _exactly(sock: socket.socket, size: int) -> bytearray:
    out = bytearray(size)
    view, got = memoryview(out), 0
    while got < size:
        n = sock.recv_into(view[got:])
        if not n:
            raise ConnectionError("the other end is gone")
        got += n
    return out


def _receive(sock: socket.socket) -> tuple[dict, bytearray]:
    size = struct.unpack(">I", _exactly(sock, 4))[0]
    if size > _MAX_HEADER:
        raise ConnectionError("a reply's header is too large")
    header = json.loads(bytes(_exactly(sock, size)))
    size = header.get("payload", 0)
    if not isinstance(size, int) or not 0 <= size <= _MAX_PAYLOAD:
        raise ConnectionError("a reply is too large")
    return header, _exactly(sock, size)


# the worker's side


def _answer(sock: socket.socket, request: dict) -> None:
    module, _, name = request["fn"].partition(":")
    try:
        result = getattr(importlib.import_module(module), name)(*request["args"])
        if isinstance(result, bytes | bytearray):
            _send(sock, {"kind": "bytes"}, result)
        elif hasattr(result, "__array_interface__"):
            import numpy as np

            array = np.ascontiguousarray(result)
            shape = {"kind": "array", "shape": array.shape, "dtype": array.dtype.str}
            _send(sock, shape, memoryview(array).cast("B"))
        else:
            _send(sock, {"kind": "json", "value": result})
    except Exception as exc:  # a decoder's errors have no common base
        kind = type(exc).__name__
        if isinstance(exc, OSError):
            kind = "OSError"
        _send(sock, {"kind": "error", "type": kind, "message": str(exc)[:1000]})


def serve(inputs: dict, params: dict, workdir: Path) -> dict:
    """The stage `child.run` starts: answers calls until the Studio hangs up."""
    with socket.create_connection(("127.0.0.1", params["port"]), timeout=_START_S) as sock:
        sock.settimeout(None)
        _send(sock, {"token": params["token"]})
        while True:
            try:
                request, _ = _receive(sock)
            except (ConnectionError, OSError):
                return {}
            _answer(sock, request)


# the Studio's side


class _Worker:
    def __init__(self) -> None:
        self.stop = threading.Event()
        self.failure = ""
        self.since = 0.0
        self.calls = 0
        token = secrets.token_hex(16)
        workdir = self.workdir = _workdir()
        with socket.create_server(("127.0.0.1", 0)) as server:
            server.settimeout(0.2)
            params = {"port": server.getsockname()[1], "token": token}
            self.thread = threading.Thread(
                target=self._run, args=(params, workdir), name="decode-worker", daemon=True
            )
            self.thread.start()
            self.sock = self._accept(server, token)

    def _run(self, params: dict, workdir: Path) -> None:
        try:
            child.run(
                "decode",
                {},
                params,
                workdir,
                memory_gb=limits.DECODE_MEMORY_GB,
                time_s=_LIFE_S,
                stop=self.stop,
                entry="recon.decode:serve",
            )
        except child.StageMemoryError:
            self.failure = "reading it needed more memory than the decoder may use"
        except Exception as exc:  # it says why; the caller sees the closed connection
            self.failure = str(exc)[:300]
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _accept(self, server: socket.socket, token: str) -> socket.socket:
        deadline = time.monotonic() + _START_S
        while time.monotonic() < deadline and self.thread.is_alive():
            try:
                sock, _ = server.accept()
            except TimeoutError:
                continue
            sock.settimeout(_START_S)
            if _receive(sock)[0].get("token") == token:
                return sock
            sock.close()
        self.close()
        raise DecodeCrashError(f"the decoder did not start: {self.failure or 'no answer'}")

    def ask(self, fn: str, args: list, time_s: float):
        self.sock.settimeout(time_s)
        try:
            _send(self.sock, {"fn": fn, "args": args})
            header, payload = _receive(self.sock)
        except TimeoutError:
            self.close()
            raise DecodeTimeoutError(f"took too long to read (over {time_s:g} s)") from None
        except (ConnectionError, OSError, ValueError):
            self.thread.join(5.0)
            why = self.failure if "memory" in self.failure else "the decoder crashed reading it"
            self.close()
            raise DecodeCrashError(why) from None
        return header, payload

    @property
    def alive(self) -> bool:
        running = not self.stop.is_set() and self.thread.is_alive()
        return running and self.workdir.is_dir()

    def close(self) -> None:
        self.stop.set()
        sock = getattr(self, "sock", None)
        if sock is not None:
            sock.close()
        self.thread.join(5.0)


_lock = threading.Lock()
_idle: list[_Worker] = []
_slots = threading.BoundedSemaphore(WORKERS)
_interactive = threading.BoundedSemaphore(INTERACTIVE)
_context = threading.local()
_reaper: threading.Thread | None = None


@contextlib.contextmanager
def for_import():
    """Calls made here are an import's: browsing and developing never hold all the workers."""
    before = getattr(_context, "importing", False)
    _context.importing = True
    try:
        yield
    finally:
        _context.importing = before


def _start() -> _Worker:
    try:
        return _Worker()
    except (DecodeError, OSError, RuntimeError) as exc:
        raise DecodeUnavailableError(str(exc)) from exc


def _take(fresh: bool) -> _Worker:
    while not fresh:
        with _lock:
            if not _idle:
                break
            worker = _idle.pop()
        if worker.alive:
            return worker
        worker.close()  # died, or its folder went: another is started
    try:
        return _start()
    except DecodeUnavailableError:
        return _start()


def _give(worker: _Worker) -> None:
    global _reaper
    if not worker.alive:
        return
    worker.since = time.monotonic()
    with _lock:
        _idle.append(worker)
        if _reaper is None:  # one for the process, however many calls it serves
            _reaper = threading.Thread(target=_reap, name="decode-reaper", daemon=True)
            _reaper.start()


def _reap() -> None:
    while True:
        time.sleep(IDLE_S / 2)
        _retire()


def _retire() -> None:
    with _lock:
        old = [w for w in _idle if time.monotonic() - w.since >= IDLE_S]
        for worker in old:
            _idle.remove(worker)
    for worker in old:
        worker.close()


def shutdown() -> None:
    with _lock:
        workers, _idle[:] = list(_idle), []
    for worker in workers:
        worker.close()


atexit.register(shutdown)


def _asked(name: str, args: list, time_s: float):
    """One call, tried once more on a new worker when the first one died: a worker the system
    killed while idle, or one that was dying, is not the file's doing. A file that takes too long
    is not tried again."""
    for retry in (False, True):
        worker = _take(retry)
        try:
            answer = worker.ask(name, args, time_s)
        except DecodeCrashError:
            if retry:
                raise
            continue
        worker.calls += 1
        _give(worker)
        return answer
    raise AssertionError("unreachable")


def _plain(value):
    return str(value) if isinstance(value, Path) else value


def _raised(kind: str, message: str) -> Exception:
    if kind == "OSError":
        return OSError(message)
    if kind == "LimitError":
        return limits.LimitError(message)
    return DecodeError(message or kind)


def call(fn: Callable, *args, time_s: float | None = None):
    """`fn(*args)`, in a worker when this process is split. Raises DecodeError for what the
    decoder could not do, its subclasses for a crash and a timeout; OSError stays OSError."""
    if not _isolated:
        return fn(*args)
    name = f"{fn.__module__}:{fn.__qualname__}"
    mine = contextlib.nullcontext() if getattr(_context, "importing", False) else _interactive
    with mine, _slots:
        header, payload = _asked(
            name, [_plain(a) for a in args], limits.DECODE_S if time_s is None else time_s
        )
    if header["kind"] == "error":
        raise _raised(header.get("type", ""), header.get("message", ""))
    if header["kind"] == "bytes":
        return bytes(payload)
    if header["kind"] == "array":
        import numpy as np

        return np.frombuffer(payload, dtype=np.dtype(header["dtype"])).reshape(header["shape"])
    return header["value"]


# the RAW reads


def raw_sizes(path: str) -> dict:
    """From the header alone: nothing is unpacked."""
    import rawpy

    with rawpy.RawPy() as raw:
        raw.open_file(str(path))
        sizes = raw.sizes
        return {
            "raw_width": sizes.raw_width,
            "raw_height": sizes.raw_height,
            "width": sizes.width,
            "height": sizes.height,
            "flip": sizes.flip,
        }


def raw_thumbnail(path: str) -> bytes | None:
    """The JPEG a RAW file carries, or None."""
    import rawpy

    try:
        with rawpy.RawPy() as raw:
            raw.open_file(str(path))
            thumb = raw.extract_thumb()
    except (rawpy.LibRawError, OSError):
        return None
    return bytes(thumb.data) if thumb.format == rawpy.ThumbFormat.JPEG else None


def raw_colour(path: str) -> dict:
    """The colour matrix, one row per camera channel, and the camera's white balance."""
    import rawpy

    with rawpy.imread(str(path)) as raw:
        return {
            "matrix": [[float(v) for v in row] for row in raw.rgb_xyz_matrix[:3]],
            "wb": [float(v) for v in raw.camera_whitebalance],
        }


def raw_white_balance(path: str) -> list[float]:
    import rawpy

    with rawpy.imread(str(path)) as raw:
        return [float(v) for v in raw.camera_whitebalance]


def raw_develop(path: str, options: dict):
    """`rawpy`'s postprocess, with `output_color` by name."""
    import rawpy

    options = dict(options)
    if space := options.get("output_color"):
        options["output_color"] = getattr(rawpy.ColorSpace, space)
    if "gamma" in options:
        options["gamma"] = tuple(options["gamma"])
    with rawpy.imread(str(path)) as raw:
        return raw.postprocess(**options)


def heif_rgb(path: str, upright: bool):
    """A HEIC file's pixels as an RGB array."""
    import numpy as np
    from PIL import Image, ImageOps

    limits.register_heif()
    with Image.open(str(path)) as im:
        return np.asarray((ImageOps.exif_transpose(im) if upright else im).convert("RGB"))


def heif_header(path: str) -> dict:
    """A HEIC file's size, as stored, and its EXIF block, in hex."""
    from PIL import Image

    limits.register_heif()
    with Image.open(path if isinstance(path, io.BytesIO) else str(path)) as im:
        return {"size": [im.width, im.height], "exif": im.getexif().tobytes().hex()}


def header_of(source: str | Path | bytes) -> dict:
    """`heif_header` of a file or of bytes, in the worker."""
    if not isinstance(source, bytes | bytearray | memoryview):
        return call(heif_header, source)
    if not _isolated:
        return heif_header(io.BytesIO(source))
    with tempfile.NamedTemporaryFile(suffix=".heic", dir=_own_folder(), delete=False) as held:
        held.write(source)
    try:
        return call(heif_header, Path(held.name))
    finally:
        os.unlink(held.name)


def exif_of(source: str | Path | bytes):
    """A HEIC file's EXIF tags, read from the block the worker hands over: a TIFF structure that
    Python alone parses."""
    from PIL import Image

    exif = Image.Exif()
    exif.load(bytes.fromhex(header_of(source)["exif"]))
    return exif


def open_still(path: Path):
    """A photograph as a Pillow image, for a `with`: a JPEG or PNG opened here, a HEIC decoded
    by the worker."""
    from PIL import Image

    if limits.is_heif(path):
        return Image.fromarray(call(heif_rgb, path, False))
    return Image.open(path, formats=limits.IN_PROCESS_FORMATS)


def heif_orientation(path: str) -> int | None:
    from PIL import Image

    limits.register_heif()
    with Image.open(str(path)) as im:
        return im.getexif().get(0x0112)
