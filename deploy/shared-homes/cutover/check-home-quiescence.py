#!/usr/bin/python3
"""Refuse home cutover while managed processes or open home files remain."""

import os
import re
import subprocess
import sys

PREFIXES = ("/home/msty-", "/srv/rain-homes/msty-")


def main():
    result = subprocess.run(
        ["/usr/bin/ps", "-eo", "uid=,pid=,comm="],
        check=True, capture_output=True, text=True, timeout=20,
    )
    managed = []
    for line in result.stdout.splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3 and fields[0].isdigit() and 30000 <= int(fields[0]) <= 39999:
            managed.append((fields[1], fields[2]))
    held = set()
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) == os.getpid():
            continue
        base = "/proc/" + name
        links = [base + "/cwd", base + "/root", base + "/exe"]
        try:
            links.extend(base + "/fd/" + fd for fd in os.listdir(base + "/fd"))
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError as exc:
            raise RuntimeError("cannot inspect process file descriptors: " + name) from exc
        for link in links:
            try:
                target = os.readlink(link)
            except PermissionError as exc:
                raise RuntimeError("cannot inspect a process home path: " + name) from exc
            except OSError:
                continue
            if target.startswith(PREFIXES):
                held.add(name)
                break
    if managed or held:
        if managed:
            print("Managed processes remain:", managed, file=sys.stderr)
        if held:
            print("Processes still have home paths open:", sorted(held), file=sys.stderr)
        raise RuntimeError("home filesystem is not quiescent")
    print("No managed processes or open managed-home paths detected.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Home quiescence check failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
