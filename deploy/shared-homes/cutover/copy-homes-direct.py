#!/usr/bin/python3
"""Copy staged Rain homes through the restricted migration receiver."""

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

MANIFEST = Path("/run/rain-home-rsyncd/manifest.json")
NAMES = Path("/var/lib/rain-home-migration/copy-names.json")
HOME_ROOT = Path("/home")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("precopy", "final", "verify"), required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--only", help="copy one named managed home")
    args = parser.parse_args()
    rows = json.loads(MANIFEST.read_text())
    names = json.loads(NAMES.read_text())
    partial, backup = names["partial"], names["backup"]
    if not re.fullmatch(r"\.rain-rsync-partial-[0-9a-f]{12}", partial):
        raise RuntimeError("invalid temporary-copy directory name")
    if not re.fullmatch(r"\.rain-rsync-overwritten-[0-9a-f]{12}", backup):
        raise RuntimeError("invalid preserved-overwrite directory name")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("empty migration manifest")
    if args.only:
        rows = [row for row in rows if row["name"] == args.only]
        if not rows:
            raise RuntimeError("requested managed user is absent from the manifest")
    failures = 0
    def fail_walk(exc):
        raise exc
    with open(args.log, "x", encoding="utf-8") as log:
        os.chmod(args.log, 0o600)
        for row in rows:
            name, uid, gid = row["name"], int(row["uid"]), int(row["gid"])
            if not re.fullmatch(r"msty-[a-z0-9_-]{1,25}", name):
                raise RuntimeError("invalid migration username")
            source = HOME_ROOT / name
            info = source.lstat()
            if not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (uid, gid):
                raise RuntimeError("source home changed: " + name)
            device = info.st_dev
            for directory, dirs, files in os.walk(source, followlinks=False, onerror=fail_walk):
                if partial in dirs or partial in files or backup in dirs or backup in files:
                    raise RuntimeError("migration directory name conflicts with source: " + name)
                subdirectories = []
                directory_names = set(dirs)
                for child in dirs + files:
                    path = os.path.join(directory, child)
                    item = os.lstat(path)
                    kind = stat.S_IFMT(item.st_mode)
                    if args.phase in ("final", "verify") and (
                        (item.st_uid, item.st_gid) != (uid, gid)
                        or kind not in (stat.S_IFDIR, stat.S_IFREG, stat.S_IFLNK)
                    ):
                        raise RuntimeError("source ownership or file type needs review: " + name)
                    if child in directory_names and kind == stat.S_IFDIR:
                        if item.st_dev != device:
                            raise RuntimeError("nested source mount needs review: " + name)
                        subdirectories.append(child)
                dirs[:] = subdirectories
            command = [
                "/usr/bin/ionice", "-c", "2", "-n", "7",
                "/usr/bin/rsync", "-aHAXS", "--numeric-ids", "--bwlimit=300000",
                "--password-file=/run/rain-home-rsyncd/password",
            ]
            if args.phase == "verify":
                command.extend(["--checksum", "--dry-run", "--itemize-changes"])
            else:
                command.extend([
                    "--backup", "--backup-dir=" + backup, "--partial-dir=" + partial, "--stats",
                ])
            if args.phase == "final":
                command.append("--checksum")
            command.extend([
                str(source) + "/",
                "rsync://rain-copy@192.168.240.2:18730/" + name + "/",
            ])
            print("==", args.phase, name, "==", file=log, flush=True)
            if args.phase == "verify":
                result = subprocess.run(command, capture_output=True, text=True)
                log.write(result.stdout)
                log.write(result.stderr)
                differences = bool(result.stdout.strip())
            else:
                result = subprocess.run(command, stdout=log, stderr=log)
                differences = False
            acceptable = result.returncode == 0 or (
                args.phase == "precopy" and result.returncode == 24
            )
            print(name, "exit", result.returncode, "(differences)" if differences else "", flush=True)
            if not acceptable or differences:
                failures += 1
    if failures:
        raise RuntimeError(f"{failures} direct-copy operations failed; see {args.log}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Direct home copy failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
