"""One file over https into a `.part` beside its place, never longer than the list says."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import httpx

from recon.tools.catalog import Download
from recon.tools.errors import (
    FileGoneError,
    InterruptedDownloadError,
    NoNetworkError,
    NotServedError,
    UntrustedAddressError,
    WrongFileError,
)

log = logging.getLogger("recon.tools")

# Where a listed host sends the download itself.
ASSET_HOSTS = {
    "github.com": ("release-assets.githubusercontent.com", "objects.githubusercontent.com"),
}
_REDIRECTS = (301, 302, 303, 307, 308)
_MOST_REDIRECTS = 5
# A cancel is seen between two reads, so a silent connection holds it this long at most.
_TIMEOUT = httpx.Timeout(20.0, connect=15.0)
_CHUNK = 1 << 20


class _StartOverError(Exception):
    pass


def sha256_of(path: Path, check: Callable[[], None]) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as held:
        while chunk := held.read(_CHUNK):
            check()
            digest.update(chunk)
    return digest.hexdigest()


def fetch(
    download: Download,
    part: Path,
    check: Callable[[], None],
    report: Callable[[str, int, int], None],
    transport: httpx.BaseTransport | None = None,
) -> None:
    """Leave in `part` the listed file, whole and with the listed hash. What an earlier try left
    is gone on from; a part that turns out to hold something else is fetched again from the start,
    once."""
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have > download.size:
            part.unlink()
            have = 0
        resumed = have > 0
        if have < download.size:
            with httpx.Client(
                follow_redirects=False,
                timeout=_TIMEOUT,
                transport=transport,
                headers={"User-Agent": "recce", "Accept-Encoding": "identity"},
            ) as client:
                try:
                    _transfer(client, download, part, have, check, report)
                except _StartOverError:
                    part.unlink(missing_ok=True)
                    continue
                except WrongFileError:
                    part.unlink(missing_ok=True)
                    raise
        report("checking", 0, download.size)
        if sha256_of(part, check) == download.sha256:
            return
        part.unlink()
        if not resumed:
            raise WrongFileError(f"{download.url}: another sha256")
        log.info("the resumed download is not the listed file, fetching it whole")


def _transfer(client, download, part, have, check, report) -> None:
    received = False
    try:
        with closing(_open(client, download.url, have)) as response:
            start = _start(response, have, download.size)
            with part.open("ab" if start else "wb") as held:
                done = start
                report("downloading", done, download.size)
                for chunk in response.iter_raw():
                    check()
                    if done + len(chunk) > download.size:
                        raise WrongFileError(f"{download.url}: longer than {download.size}")
                    held.write(chunk)
                    received = True
                    done += len(chunk)
                    report("downloading", done, download.size)
    except httpx.InvalidURL as exc:
        raise UntrustedAddressError(str(exc)) from exc
    except httpx.HTTPError as exc:
        if received:
            raise InterruptedDownloadError(str(exc)) from exc
        raise NoNetworkError(str(exc)) from exc
    if done < download.size:
        raise InterruptedDownloadError(f"{done} of {download.size}")


def _open(client: httpx.Client, address: str, have: int) -> httpx.Response:
    """The answer that carries the file, having followed the listed host only to itself, as for a
    renamed repository, or to its asset host."""
    url = httpx.URL(address)
    allowed = (url.host, *ASSET_HOSTS.get(url.host, ()))
    headers = {"Range": f"bytes={have}-"} if have else {}
    for _ in range(_MOST_REDIRECTS + 1):
        response = client.send(client.build_request("GET", url, headers=headers), stream=True)
        if response.status_code not in _REDIRECTS:
            return response
        response.close()
        url = url.join(response.headers.get("Location", ""))
        if url.scheme != "https" or url.host not in allowed or url.port is not None or url.userinfo:
            raise UntrustedAddressError(f"redirected to {url.scheme}://{url.host}")
    raise UntrustedAddressError("too many redirects")


def _start(response: httpx.Response, have: int, size: int) -> int:
    """Where in the file the answer begins."""
    status = response.status_code
    if status == 416 and have:
        raise _StartOverError
    if status in (404, 410, 451):
        raise FileGoneError(f"status {status}")
    if status == 206 and have:
        said = response.headers.get("Content-Range", "")
        if said != f"bytes {have}-{size - 1}/{size}":
            raise _StartOverError
        return have
    if status != 200:
        raise NotServedError(f"status {status}")
    length = response.headers.get("Content-Length")
    if length is not None and length != str(size):
        raise WrongFileError(f"the server offers {length} bytes, the list says {size}")
    return 0
