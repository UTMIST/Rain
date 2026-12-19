#!/usr/bin/python3
"""Restore access if shared-home cutover has not begun within the time limit."""

import fcntl
import importlib.util
import json
import os
import stat
import sys
import time
from pathlib import Path

ROOT = Path("/var/lib/rain-home-migration")
STATE = ROOT / "maintenance.json"
MANIFEST = ROOT / "manifest.json"
LOCK = ROOT / "cutover.lock"
BACKUP = Path("/home/.rain-controller-before-shared-20261212")
HOME_ROOT = Path("/home")


def main():
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not STATE.exists():
            print("No active home maintenance.")
            return
        state = json.loads(STATE.read_text())
        if state.get("phase") != "quiesced":
            print("Home switch has begun or maintenance is not quiesced; no automatic changes.")
            return
        if os.path.lexists(BACKUP):
            raise RuntimeError("controller backup path exists; refusing automatic restoration")
        if MANIFEST.exists():
            for row in json.loads(MANIFEST.read_text()):
                name = row["name"]
                if not name.startswith("msty-") or "/" in name:
                    raise RuntimeError("invalid managed home in manifest")
                info = os.lstat(HOME_ROOT / name)
                if not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (int(row["uid"]), int(row["gid"])):
                    raise RuntimeError("a managed home has already changed; refusing restoration")
        spec = importlib.util.spec_from_file_location(
            "rain_home_maintenance", "/usr/local/lib/rain-directory/enter-home-maintenance.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.rollback(state)
        if state.get("phase") != "aborted":
            raise RuntimeError("automatic access restoration was incomplete")
        archive = ROOT / ("maintenance-timeout-" + str(int(time.time())) + ".json")
        if os.path.lexists(archive):
            raise RuntimeError("maintenance archive already exists")
        os.rename(STATE, archive)
        print("Restored access because no home switch had begun.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Maintenance safety check failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
