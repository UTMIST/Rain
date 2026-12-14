#!/usr/bin/python3
"""Record verification only when checksum logs and both inventories agree."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path("/var/lib/rain-home-migration")
STATE = ROOT / "maintenance.json"
MANIFEST = ROOT / "manifest.json"
OUTPUT = ROOT / "verification.json"
SHARE_ID = "9b34b8a5-18d5-4df6-82b9-753423b8131f"


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def log_headers(path, phase, names, strict=False):
    found = []
    for line in path.read_text(errors="replace").splitlines():
        match = re.fullmatch(r"== " + phase + r" (msty-[a-z0-9_-]{1,25}) ==", line)
        if match:
            found.append(match.group(1))
        elif strict and line.strip():
            raise RuntimeError("checksum verification reported differences or warnings")
        elif re.search(r"(?i)^(rsync:|error:|warning:)", line):
            raise RuntimeError("copy log contains an rsync error or warning")
    if len(found) != len(names) or set(found) != names:
        raise RuntimeError("copy log does not cover exactly the managed homes")


def main():
    state = json.loads(STATE.read_text())
    if state.get("phase") != "quiesced":
        raise RuntimeError("maintenance is no longer quiesced")
    rows = json.loads(MANIFEST.read_text())
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("invalid migration manifest")
    names = {row["name"] for row in rows}
    if len(names) != len(rows) or any(not re.fullmatch(r"msty-[a-z0-9_-]{1,25}", n) for n in names):
        raise RuntimeError("invalid managed names in manifest")
    controller = json.loads((ROOT / "inventory-controller.json").read_text())
    tt = json.loads((ROOT / "inventory-tt.json").read_text())
    if controller != tt or set(controller) != names:
        raise RuntimeError("controller and TT path/metadata inventories differ")
    for value in controller.values():
        if (
            not isinstance(value.get("entries"), int) or value["entries"] < 0
            or not re.fullmatch(r"[0-9a-f]{64}", value.get("sha256", ""))
        ):
            raise RuntimeError("invalid inventory result")
    final = ROOT / "direct-final-20261212.log"
    verify = ROOT / "direct-verify-20261212.log"
    durability_path = ROOT / "durability.json"
    durability = json.loads(durability_path.read_text())
    if (
        durability.get("flushed") is not True
        or durability.get("filesystem_uuid") != SHARE_ID
        or durability.get("manifest_sha256") != digest(MANIFEST)
        or not isinstance(durability.get("reserved_bytes"), int)
        or durability["reserved_bytes"] < 1099511627776
    ):
        raise RuntimeError("shared-home durability evidence is incomplete")
    log_headers(final, "final", names)
    log_headers(verify, "verify", names, strict=True)
    receipt = {
        "verified": True,
        "manifest_sha256": digest(MANIFEST),
        "final_log_sha256": digest(final),
        "verify_log_sha256": digest(verify),
        "controller_inventory_sha256": digest(ROOT / "inventory-controller.json"),
        "tt_inventory_sha256": digest(ROOT / "inventory-tt.json"),
        "durability_sha256": digest(durability_path),
    }
    fd = os.open(OUTPUT, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(receipt, file, sort_keys=True)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    print(f"Verification receipt created for {len(names)} homes.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Home verification receipt failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
