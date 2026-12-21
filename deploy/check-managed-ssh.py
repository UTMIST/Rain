"""Refuse activation unless OpenSSH trusts only the managed member key store."""

import fcntl
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys


def prepare_store(store):
    if not store.is_absolute() or ".." in store.parts or store == Path("/"):
        raise ValueError("expected an absolute managed key directory")
    # Check each existing parent before creating anything beneath it. Never
    # repair permissions: doing so could bless keys planted before deployment.
    for path in (*reversed(store.parents), store):
        try:
            info = path.lstat()
        except FileNotFoundError:
            path.mkdir(mode=0o755)
            info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0
                or info.st_mode & 0o022 or not info.st_mode & stat.S_IXOTH):
            raise ValueError(f"unsafe or non-traversable key directory: {path}")
    fd = os.open(store, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
        for name in os.listdir(fd):
            if not name.endswith(".pub"):
                continue
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o644):
                raise ValueError(f"unsafe managed key: {store / name}")
    finally:
        os.close(fd)


def check_policy(store):
    required = {
        "authenticationmethods": "publickey",
        "pubkeyauthentication": "yes",
        "authorizedkeysfile": f"{store}/%u.pub",
        "authorizedkeyscommand": "none",
        "trustedusercakeys": "none",
    }
    subprocess.run(["sshd", "-t"], check=True)
    users = {p.pw_name for p in pwd.getpwall() if p.pw_name.startswith("msty-")}
    for login in sorted(users | {"msty-deploy-probe"}):
        output = subprocess.check_output(
            ["sshd", "-T", "-C", f"user={login},host=localhost,addr=127.0.0.1"], text=True)
        settings = dict(line.split(" ", 1) for line in output.splitlines() if " " in line)
        for option, expected in required.items():
            if settings.get(option) != expected:
                raise ValueError(f"{login}: expected sshd {option} {expected}")


if __name__ == "__main__":
    store = Path(sys.argv[1])
    try:
        check_policy(store)
        prepare_store(store)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Managed SSH preflight failed: {exc}")
