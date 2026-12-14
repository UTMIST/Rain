#!/usr/bin/python3
"""Release Rain maintenance only after shared-home verification."""

import hashlib
import json
import os
import pwd
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

STATE = Path("/var/lib/rain-home-migration/maintenance.json")
MANIFEST = Path("/var/lib/rain-home-migration/manifest.json")
SHARE = Path("/srv/rain-homes")
HOME_ROOT = Path("/home")
BACKUP = Path("/home/.rain-controller-before-shared-20261212")
TOKEN = "rain-shared-homes-20261212\n"
PORTAL = Path("/etc/rain-maintenance")
BROKER = Path("/var/lib/rain/maintenance")
SSH = Path("/etc/ssh/sshd_config.d/00-rain-home-maintenance.conf")
SSH_TEXT = "DenyUsers msty-*\n"
SHARE_ID = "9b34b8a5-18d5-4df6-82b9-753423b8131f"


def run(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=45)
    if result.returncode:
        raise RuntimeError(args[0] + " failed: " + result.stderr.strip()[:500])
    return result.stdout


def check_marker(path, text):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or path.read_text() != text:
        raise RuntimeError("maintenance marker changed unexpectedly: " + str(path))


def partition_state(name):
    text = run("/usr/bin/scontrol", "-o", "show", "partition", name)
    match = re.search(r"(?:^|\s)State=(\S+)", text)
    if not match:
        raise RuntimeError("cannot determine partition state: " + name)
    return match.group(1)


def write_state(state):
    fd, temporary = tempfile.mkstemp(prefix=".maintenance-", dir=STATE.parent)
    try:
        with os.fdopen(fd, "w") as file:
            json.dump(state, file, sort_keys=True)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, STATE)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def preflight(state):
    if state.get("phase") != "verified":
        raise RuntimeError("shared-home migration has not been marked verified")
    raw = MANIFEST.read_bytes()
    if hashlib.sha256(raw).hexdigest() != state.get("manifest_sha256"):
        raise RuntimeError("migration manifest does not match the verification receipt")
    rows = json.loads(raw)
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("invalid migration manifest")
    mounts = [line.split() for line in run(
        "/usr/bin/findmnt", "-n", "-M", str(SHARE), "-o", "SOURCE,FSTYPE"
    ).splitlines()]
    if (
        not mounts or mounts[-1] != ["192.168.240.2:/srv/rain-homes", "nfs4"]
        or any(line != ["systemd-1", "autofs"] for line in mounts[:-1])
    ):
        raise RuntimeError("the expected shared-home mount is unavailable")
    marker = SHARE / ".rain-homes-id"
    if marker.read_text().strip() != SHARE_ID:
        raise RuntimeError("shared-home marker does not match")
    if not BACKUP.is_dir() or BACKUP.stat().st_uid != 0:
        raise RuntimeError("controller home backups are unavailable")
    names = set()
    for row in rows:
        name, uid, gid = row["name"], int(row["uid"]), int(row["gid"])
        if not re.fullmatch(r"msty-[a-z0-9_-]{1,25}", name) or name in names:
            raise RuntimeError("invalid managed user in manifest")
        names.add(name)
        entry = pwd.getpwnam(name)
        if (entry.pw_uid, entry.pw_gid) != (uid, gid):
            raise RuntimeError("managed account changed during migration")
        local = HOME_ROOT / name
        if not local.is_symlink() or os.readlink(local) != str(SHARE / name):
            raise RuntimeError("managed home link is not shared: " + name)
        info = (SHARE / name).lstat()
        if not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (uid, gid):
            raise RuntimeError("shared home ownership mismatch: " + name)
    check_marker(PORTAL, TOKEN)
    check_marker(BROKER, TOKEN)
    check_marker(SSH, SSH_TEXT)


def main():
    state = json.loads(STATE.read_text())
    preflight(state)
    # The Rain service is conditioned on the broker marker being absent.
    # SSH and the portal remain blocked until all services and partitions pass.
    BROKER.unlink()
    try:
        for unit, was_active in state["services"].items():
            if was_active:
                run("/bin/systemctl", "start", unit)
                run("/bin/systemctl", "is-active", "--quiet", unit)
        for name in state["drained"]:
            current = partition_state(name)
            if current == "DRAIN":
                run("/usr/bin/scontrol", "update", "PartitionName=" + name, "State=UP")
            elif current != "UP":
                raise RuntimeError("partition state changed unexpectedly: " + name)
        SSH.unlink()
        run("/usr/sbin/sshd", "-t")
        run("/bin/systemctl", "reload", "ssh.service")
        PORTAL.unlink()
    except Exception:
        if not os.path.lexists(BROKER):
            fd = os.open(BROKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w") as file:
                file.write(TOKEN)
        if not os.path.lexists(SSH):
            fd = os.open(SSH, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
            with os.fdopen(fd, "w") as file:
                file.write(SSH_TEXT)
            subprocess.run(["/bin/systemctl", "reload", "ssh.service"], capture_output=True, timeout=45)
        raise
    state["phase"] = "complete"
    write_state(state)
    print("Rain services, Slurm partitions, managed SSH and portal access restored.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Could not release home maintenance: " + str(exc), file=sys.stderr)
        sys.exit(1)
