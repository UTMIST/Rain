#!/usr/bin/python3
"""Create or verify one Rain home using a root-squashed NFS identity."""

import os
import re
import shutil
import stat
import sys
from pathlib import Path

ROOT = "/srv/rain-homes"
SHARE_ID = "9b34b8a5-18d5-4df6-82b9-753423b8131f"


def main():
    if len(sys.argv) != 4:
        raise ValueError("expected username, UID and primary GID")
    name = sys.argv[1]
    uid, gid = int(sys.argv[2]), int(sys.argv[3])
    if (
        not re.fullmatch(r"msty-[a-z0-9_-]{1,25}", name)
        or not (30000 <= uid <= 39999 and 30000 <= gid <= 39999)
        or os.getuid() != uid
        or os.getgid() != 64031
    ):
        raise ValueError("invalid home provisioning identity")
    parent = os.open(ROOT, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        marker = os.open(".rain-homes-id", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            info = os.fstat(marker)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0:
                raise RuntimeError("invalid home share marker")
            if os.read(marker, 128).decode().strip() != SHARE_ID:
                raise RuntimeError("wrong home filesystem")
        finally:
            os.close(marker)
        created = False
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
            created = True
        except FileExistsError:
            pass
        home = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            info = os.fstat(home)
            if info.st_uid != uid or info.st_gid not in (gid, 64031):
                raise RuntimeError("home has an unexpected owner or group")
            if info.st_mode & 0o007 or (info.st_gid == 64031 and info.st_mode & 0o070):
                raise RuntimeError("home permissions are too broad")
            if created:
                try:
                    os.fchown(home, -1, gid)
                except PermissionError:
                    # The LDAP cache may not know a just-created user yet.
                    # The home remains mode 0700 and owned by that user.
                    pass
                skel = Path("/etc/skel")
                if skel.is_dir():
                    for item in skel.iterdir():
                        dest = Path(ROOT) / name / item.name
                        if item.is_symlink():
                            os.symlink(os.readlink(item), dest)
                        elif item.is_dir():
                            shutil.copytree(item, dest, symlinks=True)
                        elif item.is_file():
                            shutil.copy2(item, dest)
                os.fchmod(home, 0o700)
        finally:
            os.close(home)
    finally:
        os.close(parent)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Rain shared-home provisioning failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
