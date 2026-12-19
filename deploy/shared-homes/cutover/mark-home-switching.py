#!/usr/bin/python3
"""Atomically commit to cutover only after checksum and inventory verification."""

import fcntl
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

ROOT = Path("/var/lib/rain-home-migration")
STATE = ROOT / "maintenance.json"
MANIFEST = ROOT / "manifest.json"
RECEIPT = ROOT / "verification.json"
LOCK = ROOT / "cutover.lock"
BACKUP = Path("/home/.rain-controller-before-shared-20261212")
HOME_ROOT = Path("/home")


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main():
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(STATE.read_text())
        receipt = json.loads(RECEIPT.read_text())
        if state.get("phase") != "quiesced" or receipt.get("verified") is not True:
            raise RuntimeError("maintenance or verification state is not ready")
        if os.path.lexists(BACKUP):
            raise RuntimeError("controller home switch already began")
        if digest(MANIFEST) != receipt.get("manifest_sha256"):
            raise RuntimeError("manifest changed since verification")
        for key, filename in (
            ("final_log_sha256", "direct-final-20261212.log"),
            ("verify_log_sha256", "direct-verify-20261212.log"),
            ("controller_inventory_sha256", "inventory-controller.json"),
            ("tt_inventory_sha256", "inventory-tt.json"),
            ("durability_sha256", "durability.json"),
        ):
            if digest(ROOT / filename) != receipt.get(key):
                raise RuntimeError("verification evidence changed: " + key)
        rows = json.loads(MANIFEST.read_text())
        if not isinstance(rows, list) or not rows:
            raise RuntimeError("empty migration manifest")
        for row in rows:
            name, uid, gid = row["name"], int(row["uid"]), int(row["gid"])
            if not re.fullmatch(r"msty-[a-z0-9_-]{1,25}", name):
                raise RuntimeError("invalid managed identity")
            entry = pwd.getpwnam(name)
            info = os.lstat(HOME_ROOT / name)
            if (
                (entry.pw_uid, entry.pw_gid) != (uid, gid)
                or not stat.S_ISDIR(info.st_mode)
                or (info.st_uid, info.st_gid) != (uid, gid)
            ):
                raise RuntimeError("source home changed since verification")
        jobs = subprocess.run(
            ["/usr/bin/squeue", "-a", "-h"], check=True, capture_output=True, text=True, timeout=15,
        ).stdout
        if jobs.strip():
            raise RuntimeError("Slurm jobs appeared during maintenance")
        state["phase"] = "switching"
        state["manifest_sha256"] = receipt["manifest_sha256"]
        descriptor, temporary = tempfile.mkstemp(prefix=".maintenance-", dir=ROOT)
        try:
            with os.fdopen(descriptor, "w") as file:
                json.dump(state, file, sort_keys=True)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, STATE)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        print("Verification evidence is intact; home cutover is committed.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Cannot commit home cutover: " + str(exc), file=sys.stderr)
        sys.exit(1)
