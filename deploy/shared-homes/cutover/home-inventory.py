#!/usr/bin/python3
"""Hash managed-home paths and symlink targets without exposing filenames."""

import argparse
import hashlib
import json
import os
import re
import stat
import struct
import sys
from pathlib import Path

MANIFEST = Path("/var/lib/rain-home-migration/manifest.json")
CONTROLLER_NAMES = Path("/var/lib/rain-home-migration/copy-names.json")
TT_NAMES = Path("/run/rain-home-rsyncd/copy-names.json")


def update_bytes(digest, data):
    digest.update(struct.pack(">Q", len(data)))
    digest.update(data)


def inventory(home, partial, backup, target):
    root = os.fsencode(home)
    root_info = os.lstat(root)
    if not stat.S_ISDIR(root_info.st_mode):
        raise RuntimeError("home is not a directory")
    digest = hashlib.sha256()
    count = 0
    stack = [(root, b"")]
    while stack:
        directory, relative = stack.pop()
        with os.scandir(directory) as iterator:
            entries = sorted(iterator, key=lambda entry: entry.name)
        descend = []
        for entry in entries:
            name = entry.name
            info = entry.stat(follow_symlinks=False)
            if target and stat.S_ISDIR(info.st_mode):
                if name == os.fsencode(partial):
                    continue
                if relative == b"" and name == os.fsencode(backup):
                    continue
            path = relative + (b"/" if relative else b"") + name
            kind = stat.S_IFMT(info.st_mode)
            update_bytes(digest, path)
            digest.update(struct.pack(">I", kind))
            digest.update(struct.pack(">IQQ", stat.S_IMODE(info.st_mode), info.st_uid, info.st_gid))
            if stat.S_ISREG(info.st_mode):
                digest.update(struct.pack(">Q", info.st_size))
            if stat.S_ISLNK(info.st_mode):
                update_bytes(digest, os.readlink(entry.path))
            if stat.S_ISDIR(info.st_mode):
                if info.st_dev != root_info.st_dev:
                    raise RuntimeError("nested mount in managed home")
                descend.append((entry.path, path))
            count += 1
        stack.extend(reversed(descend))
    return {"entries": count, "sha256": digest.hexdigest()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--side", choices=("controller", "tt"), required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    rows = json.loads(MANIFEST.read_text())
    names = json.loads((CONTROLLER_NAMES if args.side == "controller" else TT_NAMES).read_text())
    partial, backup = names["partial"], names["backup"]
    if not re.fullmatch(r"\.rain-rsync-partial-[0-9a-f]{12}", partial):
        raise RuntimeError("invalid partial directory name")
    if not re.fullmatch(r"\.rain-rsync-overwritten-[0-9a-f]{12}", backup):
        raise RuntimeError("invalid backup directory name")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("invalid migration manifest")
    parent = Path("/home" if args.side == "controller" else "/srv/rain-homes")
    output = {}
    for row in rows:
        name, uid, gid = row["name"], int(row["uid"]), int(row["gid"])
        if not re.fullmatch(r"msty-[a-z0-9_-]{1,25}", name) or name in output:
            raise RuntimeError("invalid or duplicate managed username")
        home = parent / name
        info = home.lstat()
        if not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (uid, gid):
            raise RuntimeError("managed home metadata mismatch: " + name)
        output[name] = inventory(home, partial, backup, args.side == "tt")
        print("Inventoried", name, output[name]["entries"], "entries", flush=True)
    descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(output, file, sort_keys=True)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Home inventory failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
