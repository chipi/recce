import os
import subprocess

import pytest

from recon.project import mounts

MOUNTINFO = r"""22 1 259:2 / / rw,relatime shared:1 - ext4 /dev/nvme0n1p2 rw
23 22 0:21 / /proc rw,nosuid shared:5 - proc proc rw
40 22 8:1 / /mnt/My\040Disk rw,relatime shared:9 master:2 - exfat /dev/sda1 rw
41 22 0:50 / /mnt/nas rw,relatime - nfs4 nas.local:/export/photo\040shoots rw,vers=4.2
42 22 0:51 / /mnt/win rw - cifs //nas/share rw
43 22 0:52 / /home/u/remote rw - fuse.sshfs u@host: rw
44 22 0:53 / /mnt/cloud rw - fuse.rclone remote: rw
45 22 0:54 / /mnt/fuse rw - fuse.mergerfs a:b rw
46 40 8:2 / /mnt/My\040Disk/inner rw - ext4 /dev/sdb1 rw
a line that is not one
"""

MAC = """/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)
devfs on /dev (devfs, local, nobrowse)
map auto_home on /System/Volumes/Data/home (autofs, automounted, nobrowse)
/dev/disk5s1 on /Volumes/My Disk (exfat, local, nodev, nosuid, noowners)
//me@nas.local/Photo%20Shoots on /Volumes/Photo Shoots (2023) (smbfs, nodev, nosuid, mounted by me)
nas.local:/export on /Volumes/export (nfs, nodev, nosuid)
"""


@pytest.mark.parametrize(
    ("path", "point", "fs_type", "local"),
    [
        ("/etc", "/", "ext4", True),
        ("/mnt/My Disk/a b", "/mnt/My Disk", "exfat", True),
        ("/mnt/My Disk/inner/x", "/mnt/My Disk/inner", "ext4", True),
        ("/mnt/My Diskette", "/", "ext4", True),
        ("/mnt/nas", "/mnt/nas", "nfs4", False),
        ("/mnt/win/x", "/mnt/win", "cifs", False),
        ("/home/u/remote/x", "/home/u/remote", "fuse.sshfs", False),
        ("/mnt/cloud", "/mnt/cloud", "fuse.rclone", False),
        ("/mnt/fuse", "/mnt/fuse", "fuse.mergerfs", None),
    ],
)
def test_linux_mounts(path, point, fs_type, local):
    found = mounts.match_mount(path, mounts.parse_mountinfo(MOUNTINFO))
    assert (found["mount_point"], found["fs_type"], found["local"]) == (point, fs_type, local)


def test_linux_escapes_and_names():
    table = mounts.parse_mountinfo(MOUNTINFO)
    found = mounts.match_mount("/mnt/nas/a", table)
    assert found["source"] == "nas.local:/export/photo shoots"
    assert found["name"] == "nas"
    assert mounts.match_mount("/", table)["name"] == "/"


@pytest.mark.parametrize(
    ("path", "point", "fs_type", "local"),
    [
        ("/Users/me", "/", "apfs", True),
        ("/Volumes/My Disk/x", "/Volumes/My Disk", "exfat", True),
        ("/Volumes/Photo Shoots (2023)/x", "/Volumes/Photo Shoots (2023)", "smbfs", False),
        ("/Volumes/export", "/Volumes/export", "nfs", False),
        ("/System/Volumes/Data/home/x", "/System/Volumes/Data/home", "autofs", None),
    ],
)
def test_mac_mounts(path, point, fs_type, local):
    found = mounts.match_mount(path, mounts.parse_mac_mount(MAC))
    assert (found["mount_point"], found["fs_type"], found["local"]) == (point, fs_type, local)


def test_nothing_known():
    assert mounts.match_mount("/x", [])["local"] is None
    assert mounts.parse_mac_mount("garbage") == []


def test_a_mount_command_that_fails_means_unknown(monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.TimeoutExpired("mount", 10)

    monkeypatch.setattr(mounts.sys, "platform", "darwin")
    monkeypatch.setattr(mounts.subprocess, "run", fail)
    assert mounts.mount_of("/")["local"] is None


def test_this_computer(tmp_path):
    assert mounts.device_of(tmp_path) == os.stat(tmp_path).st_dev
    assert mounts.same_device(tmp_path, tmp_path)
    room = mounts.disk(tmp_path / "not" / "there")
    assert 0 < room["free_bytes"] <= room["total_bytes"]
    assert mounts.mount_of(tmp_path)["local"] is not False
