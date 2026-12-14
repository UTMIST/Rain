#!/usr/bin/python3
"""Copy Rain homes to the staged NFS filesystem without deleting data."""

import argparse
import json
import os
import pwd
import re
import spwd
import stat
import subprocess
import sys
import time
from pathlib import Path

TARGET = "/srv/rain-homes"
SOURCE = "192.168.240.2:/srv/rain-homes"
MARKER = "9b34b8a5-18d5-4df6-82b9-753423b8131f"
COPY_NAMES = Path("/var/lib/rain-home-migration/copy-names.json")


def accounts():
    today = int(time.time() // 86400)
    result = []
    for user in pwd.getpwall():
        name = user.pw_name
        if not name.startswith("msty-"):
            continue
        if not re.fullmatch(r"msty-[a-z0-9_-]{1,25}", name):
            raise RuntimeError("unexpected managed username")
        if not (30000 <= user.pw_uid <= 39999 and 30000 <= user.pw_gid <= 39999):
            raise RuntimeError("unexpected managed UID/GID")
        if user.pw_dir != "/home/" + name:
            raise RuntimeError("unexpected managed home path")
        info = os.lstat(user.pw_dir)
        if not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (user.pw_uid, user.pw_gid):
            raise RuntimeError("source home conflict for " + name)
        kind, sep, person = user.pw_gecos.partition("=")
        if kind != "misty-staging" or not sep:
            raise RuntimeError("unexpected managed identity marker")
        expiry = spwd.getspnam(name).sp_expire
        inactive = (
            (expiry is not None and expiry >= 0 and expiry <= today)
            or (Path("/var/lib/rain/revoked") / person).exists()
        )
        result.append((name, user.pw_uid, user.pw_gid, inactive))
    if not result:
        raise RuntimeError("no managed homes found")
    return sorted(result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("precopy", "final", "verify", "audit"), required=True)
    parser.add_argument("--only", help="copy one named managed home")
    parser.add_argument("--log", required=True, help="root-owned output log")
    args = parser.parse_args()
    result = subprocess.run(
        ["/usr/bin/findmnt", "-n", "-M", TARGET, "-o", "SOURCE,FSTYPE"],
        check=True, capture_output=True, text=True, timeout=10,
    )
    mounts = [line.split() for line in result.stdout.splitlines()]
    if (
        not mounts
        or mounts[-1] != [SOURCE, "nfs4"]
        or any(line != ["systemd-1", "autofs"] for line in mounts[:-1])
    ):
        raise RuntimeError("expected NFS home filesystem is not mounted")
    users = accounts()
    if args.only:
        users = [row for row in users if row[0] == args.only]
        if not users:
            raise RuntimeError("requested managed account is absent")
    flags = ["-aHAXS", "--numeric-ids", "--bwlimit=300000"]
    if args.phase == "verify":
        flags.extend(["--dry-run", "--checksum", "--itemize-changes"])
    elif args.phase == "audit":
        # Detect destination-only paths without deleting or modifying them.
        names = json.loads(COPY_NAMES.read_text())
        partial, backup = names["partial"], names["backup"]
        if not re.fullmatch(r"\.rain-rsync-partial-[0-9a-f]{12}", partial):
            raise RuntimeError("invalid migration partial directory")
        if not re.fullmatch(r"\.rain-rsync-overwritten-[0-9a-f]{12}", backup):
            raise RuntimeError("invalid migration backup directory")
        flags.extend(["--exclude=/" + partial, "--exclude=/" + backup])
        flags.extend(["--dry-run", "--delete", "--itemize-changes"])
    else:
        flags.append("--stats")
        if args.phase == "final":
            flags.append("--checksum")
    errors = 0
    with open(args.log, "x", encoding="utf-8") as log:
        os.chmod(args.log, 0o600)
        for name, uid, gid, inactive in users:
            prefix = [
                "/usr/bin/setpriv", f"--reuid={uid}", f"--regid={gid}",
                "--groups=64031",
            ]
            check = subprocess.run(
                prefix + ["/usr/bin/cat", TARGET + "/.rain-homes-id"],
                capture_output=True, text=True,
            )
            if check.returncode or check.stdout.strip() != MARKER:
                raise RuntimeError("share marker is inaccessible or invalid for " + name)
            command = prefix + ["/usr/bin/rsync"] + flags
            command.extend(["/home/" + name + "/", TARGET + "/" + name + "/"])
            print("==", args.phase, name, "==", file=log, flush=True)
            if args.phase in ("verify", "audit"):
                copy = subprocess.run(command, capture_output=True, text=True)
                log.write(copy.stdout)
                log.write(copy.stderr)
                has_differences = bool(copy.stdout.strip())
            else:
                copy = subprocess.run(command, stdout=log, stderr=log)
                has_differences = False
            acceptable = copy.returncode == 0 or (args.phase == "precopy" and copy.returncode == 24)
            print(name, "exit", copy.returncode, "(inactive)" if inactive else "",
                  "(differences)" if has_differences else "", flush=True)
            if not acceptable or has_differences:
                errors += 1
    if errors:
        raise RuntimeError(f"{errors} home copy operations failed; see {args.log}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Home migration failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
