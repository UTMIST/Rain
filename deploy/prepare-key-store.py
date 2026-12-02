"""Validate the managed store before OpenSSH starts trusting its contents."""

import fcntl
import os
from pathlib import Path
import stat
import sys


def check_owner_and_mode(path, info):
    if info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise ValueError(f"unsafe owner or permissions on {path}; verify the keys before migration")


def prepare(store, apply):
    if apply:
        store.mkdir(mode=0o755, parents=True, exist_ok=True)
    elif not os.path.lexists(store):
        return

    # The configured parents must already be administrator-controlled.
    directory = os.open(store, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX if apply else fcntl.LOCK_SH)
        check_owner_and_mode(store, os.fstat(directory))
        # Validate the entire store before changing any permissions.
        keys = [name for name in os.listdir(directory) if name.endswith(".pub")]
        for name in keys:
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(f"expected a regular key file with a single link at {store / name}")
            check_owner_and_mode(store / name, info)
        if apply:
            os.fchmod(directory, 0o755)
            for name in keys:
                os.chmod(name, 0o644, dir_fd=directory)
    finally:
        os.close(directory)


if __name__ == "__main__":
    os.umask(0o022)
    try:
        prepare(Path(sys.argv[1]), apply=sys.argv[2] == "apply")
    except (OSError, ValueError) as error:
        sys.exit(f"ERROR: {error}")
