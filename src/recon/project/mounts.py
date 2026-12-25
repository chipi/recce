"""Which disk a path is on, and whether that disk is in this computer (ADR-0004)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

_MOUNTINFO = Path("/proc/self/mountinfo")
_NETWORK = ("cifs", "sshfs", "fuse.sshfs", "9p", "ceph", "davfs", "glusterfs", "fuse.rclone")
_LOCAL = (
    "apfs", "bcachefs", "btrfs", "exfat", "ext2", "ext3", "ext4", "f2fs", "hfs", "jfs",
    "msdos", "ntfs", "ntfs3", "overlay", "ramfs", "reiserfs", "tmpfs", "vfat", "xfs", "zfs",
)  # fmt: skip
_MAC_LINE = re.compile(r"^(?P<source>.*?) on (?P<point>/.*) \((?P<flags>[^()]*)\)$")
_ESCAPE = re.compile(r"\\([0-7]{3})")


def _existing(path: str | Path) -> Path:
    """The path, or the nearest folder above it that is there."""
    found = Path(os.path.realpath(path))
    while not found.exists() and found != found.parent:
        found = found.parent
    return found


def device_of(path: str | Path) -> int:
    return os.stat(path).st_dev


def same_device(a: str | Path, b: str | Path) -> bool:
    return device_of(a) == device_of(b)


def disk(path: str | Path) -> dict:
    usage = shutil.disk_usage(_existing(path))
    return {"free_bytes": usage.free, "total_bytes": usage.total}


def linux_local(fs_type: str) -> bool | None:
    if fs_type.startswith(("nfs", "smb")) or fs_type in _NETWORK:
        return False
    return True if fs_type in _LOCAL else None


def _unescape(text: str) -> str:
    return _ESCAPE.sub(lambda m: chr(int(m[1], 8)), text)


def parse_mountinfo(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        head, separator, tail = line.partition(" - ")
        fields, after = head.split(), tail.split()
        if not separator or len(fields) < 5 or len(after) < 2:
            continue
        out.append(
            {
                "mount_point": _unescape(fields[4]),
                "fs_type": after[0],
                "source": _unescape(after[1]),
                "local": linux_local(after[0]),
            }
        )
    return out


def parse_mac_mount(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        found = _MAC_LINE.match(line)
        if not found:
            continue
        flags = [f.strip() for f in found["flags"].split(",")]
        fs_type = flags[0]
        # An automounter's placeholder says nothing about what will be mounted there.
        local = None if fs_type == "autofs" else "local" in flags
        out.append(
            {
                "mount_point": found["point"],
                "fs_type": fs_type,
                "source": found["source"],
                "local": local,
            }
        )
    return out


def match_mount(path: str, table: list[dict]) -> dict:
    """The mount that holds `path`: the longest mount point above it, the latest of equals."""
    best = None
    for entry in table:
        point = entry["mount_point"]
        if path == point or path.startswith(point.rstrip("/") + "/"):
            if best is None or len(point) >= len(best["mount_point"]):
                best = entry
    if best is None:
        return {
            "mount_point": None,
            "fs_type": None,
            "source": None,
            "local": None,
            "name": None,
        }
    return {**best, "name": os.path.basename(best["mount_point"]) or "/"}


def mount_table() -> list[dict]:
    try:
        if sys.platform.startswith("linux"):
            return parse_mountinfo(_MOUNTINFO.read_text(errors="surrogateescape"))
        if sys.platform == "darwin":
            done = subprocess.run(["/sbin/mount"], capture_output=True, timeout=10, check=True)
            return parse_mac_mount(done.stdout.decode(errors="surrogateescape"))
    except (OSError, subprocess.SubprocessError):
        return []
    return []


def mount_of(path: str | Path) -> dict:
    return match_mount(os.path.realpath(path), mount_table())
