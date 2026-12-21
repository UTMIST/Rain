#!/usr/bin/python3
"""Switch validated Rain home directories to the shared filesystem."""

import argparse
import json
import os
import re
import secrets
import stat
import subprocess
import sys
from pathlib import Path

HOME_ROOT = "/home"
SHARED_ROOT = "/srv/rain-homes"
SHARE_ID = "9b34b8a5-18d5-4df6-82b9-753423b8131f"


def mount_paths():
    paths = []
    with open("/proc/self/mountinfo", encoding="utf-8") as file:
        for line in file:
            fields = line.split()
            if len(fields) > 4:
                path = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), fields[4])
                paths.append(path)
    return paths


def verify_mount(side):
    output = subprocess.run(
        ["/usr/bin/findmnt", "-n", "-M", SHARED_ROOT, "-o",
         "SOURCE,FSTYPE" if side == "controller" else "UUID,FSTYPE"],
        check=True, capture_output=True, text=True, timeout=10,
    ).stdout
    mounts = [line.split() for line in output.splitlines()]
    expected = (
        ["192.168.240.2:/srv/rain-homes", "nfs4"]
        if side == "controller" else [SHARE_ID, "ext4"]
    )
    if not mounts or mounts[-1] != expected:
        raise RuntimeError("unexpected shared-home mount")
    if side == "controller" and any(line != ["systemd-1", "autofs"] for line in mounts[:-1]):
        raise RuntimeError("unexpected shared-home mount stack")
    marker = Path(SHARED_ROOT) / ".rain-homes-id"
    info = marker.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or marker.read_text().strip() != SHARE_ID:
        raise RuntimeError("shared-home marker is invalid")


def preflight(side, rows):
    verify_mount(side)
    backup = Path(HOME_ROOT) / (
        ".rain-controller-before-shared-20261212"
        if side == "controller" else ".rain-tt-before-shared-20261212"
    )
    if os.path.lexists(backup):
        raise RuntimeError("home backup directory already exists: " + str(backup))
    names = set()
    mounts = mount_paths()
    local_dirs = []
    for row in rows:
        name, uid, gid = row["name"], int(row["uid"]), int(row["gid"])
        if (
            not re.fullmatch(r"msty-[a-z0-9_-]{1,25}", name)
            or not (30000 <= uid <= 39999 and 30000 <= gid <= 39999)
            or name in names
        ):
            raise RuntimeError("invalid or duplicate managed identity")
        names.add(name)
        shared = Path(SHARED_ROOT) / name
        info = shared.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != uid or info.st_gid != gid
            or info.st_mode & 0o007
        ):
            raise RuntimeError("shared home has unexpected metadata: " + name)
        local = Path(HOME_ROOT) / name
        try:
            info = local.lstat()
        except FileNotFoundError:
            if side == "controller":
                raise RuntimeError("controller home missing: " + name)
            continue
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_gid != gid:
            raise RuntimeError("local home has unexpected metadata: " + name)
        if any(path == str(local) or path.startswith(str(local) + "/") for path in mounts):
            raise RuntimeError("local home contains a mount: " + name)
        local_dirs.append((name, uid, gid))
    if not names:
        raise RuntimeError("empty migration manifest")
    return backup, local_dirs


def switch(side, rows, apply=False):
    backup, local_dirs = preflight(side, rows)
    if not apply:
        print(f"{side}: preflight passed for {len(rows)} homes, {len(local_dirs)} local directories.")
        return
    if side == "tt":
        for name, uid, gid in local_dirs:
            target = Path(SHARED_ROOT) / name
            sidecar = target / (".rain-tt-local-before-shared-" + secrets.token_hex(6))
            os.mkdir(sidecar, 0o700)
            os.chown(sidecar, uid, gid)
            subprocess.run(
                ["/usr/bin/rsync", "-aHAXS", "--numeric-ids",
                 str(Path(HOME_ROOT) / name) + "/", str(sidecar) + "/"],
                check=True,
            )
            print(f"{name}: preserved prior TT-local files in {sidecar.name}", flush=True)
    os.mkdir(backup, 0o700)
    made_links, moved_dirs = [], []
    try:
        local_names = {name for name, _uid, _gid in local_dirs}
        for row in rows:
            name = row["name"]
            local = Path(HOME_ROOT) / name
            target = str(Path(SHARED_ROOT) / name)
            if name in local_names:
                os.rename(local, backup / name)
                moved_dirs.append(name)
            os.symlink(target, local)
            made_links.append(name)
    except Exception:
        for name in reversed(made_links):
            local = Path(HOME_ROOT) / name
            expected = str(Path(SHARED_ROOT) / name)
            if local.is_symlink() and os.readlink(local) == expected:
                os.unlink(local)
            else:
                raise RuntimeError("rollback stopped: shared-home link changed unexpectedly")
        for name in reversed(moved_dirs):
            local = Path(HOME_ROOT) / name
            if os.path.lexists(local):
                raise RuntimeError("rollback stopped: local home changed unexpectedly")
            os.rename(backup / name, local)
        raise
    print(f"{side}: switched {len(rows)} homes; original local directories retained in {backup}.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--side", choices=("controller", "tt"), required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with open(args.manifest, encoding="utf-8") as file:
        rows = json.load(file)
    if not isinstance(rows, list):
        raise RuntimeError("manifest is not a list")
    switch(args.side, rows, apply=args.apply)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Home switch failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
