#!/usr/bin/python3
"""Capture validated local Rain account/home metadata for the cutover."""

import json
import os
import pwd
import re
import stat
import sys

OUTPUT = "/var/lib/rain-home-migration/manifest.json"


def main():
    rows = []
    seen_uids, seen_gids = set(), set()
    for entry in pwd.getpwall():
        name = entry.pw_name
        if not name.startswith("msty-"):
            continue
        if (
            not re.fullmatch(r"msty-[a-z0-9_-]{1,25}", name)
            or not (30000 <= entry.pw_uid <= 39999 and 30000 <= entry.pw_gid <= 39999)
            or entry.pw_dir != "/home/" + name
            or entry.pw_uid in seen_uids or entry.pw_gid in seen_gids
        ):
            raise RuntimeError("invalid or conflicting managed identity")
        seen_uids.add(entry.pw_uid)
        seen_gids.add(entry.pw_gid)
        info = os.lstat(entry.pw_dir)
        if (
            not stat.S_ISDIR(info.st_mode)
            or (info.st_uid, info.st_gid) != (entry.pw_uid, entry.pw_gid)
            or info.st_mode & 0o007
        ):
            raise RuntimeError("unexpected local home metadata: " + name)
        rows.append({
            "name": name, "uid": entry.pw_uid, "gid": entry.pw_gid,
            "mode": stat.S_IMODE(info.st_mode),
        })
    if not rows:
        raise RuntimeError("no managed identities found")
    rows.sort(key=lambda row: row["name"])
    descriptor = os.open(OUTPUT, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(rows, file, sort_keys=True)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    print(f"Captured {len(rows)} managed home identities.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Home manifest failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
