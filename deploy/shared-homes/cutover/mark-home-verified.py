#!/usr/bin/python3
"""Record the completed shared-home integration checks before releasing users."""

import fcntl
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path("/var/lib/rain-home-migration")
STATE = ROOT / "maintenance.json"
MANIFEST = ROOT / "manifest.json"
RECEIPT = ROOT / "verification.json"
LOCK = ROOT / "cutover.lock"
RAIN_MODULE = Path("/usr/local/lib/misty-slurm-sync/venv/lib/python3.10/site-packages/rain/__init__.py")
CANDIDATE = Path("/usr/local/lib/rain-directory/rain-init-candidate.py")
SYNTHETIC = ROOT / "synthetic-identity-complete.json"


def main():
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(STATE.read_text())
        receipt = json.loads(RECEIPT.read_text())
        synthetic = json.loads(SYNTHETIC.read_text())
        manifest_hash = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
        if state.get("phase") != "switching" or receipt.get("verified") is not True:
            raise RuntimeError("cutover or verification state is not ready")
        if receipt.get("manifest_sha256") != manifest_hash:
            raise RuntimeError("verified manifest changed")
        if synthetic.get("phase") != "complete":
            raise RuntimeError("future-user provisioning test did not complete")
        if RAIN_MODULE.read_bytes() != CANDIDATE.read_bytes():
            raise RuntimeError("Rain shared-home integration changed")
        jobs = subprocess.run(
            ["/usr/bin/squeue", "-a", "-h"], check=True, capture_output=True, text=True, timeout=15,
        ).stdout
        if jobs.strip():
            raise RuntimeError("Slurm jobs remain during maintenance")
        spec = importlib.util.spec_from_file_location(
            "rain_home_release", "/usr/local/lib/rain-directory/release-home-maintenance.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for name in state["drained"]:
            if module.partition_state(name) != "DRAIN":
                raise RuntimeError("Slurm partition is not in maintenance")
        state["phase"] = "verified"
        state["manifest_sha256"] = manifest_hash
        state["integration_tests"] = [
            "nfs_bidirectional_and_isolation",
            "cpu_and_tt_slurm",
            "tt_matrix_multiplication",
            "future_user_and_revocation",
        ]
        module.preflight(state)
        module.write_state(state)
    print("Shared-home and centralized-identity integration checks recorded.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Cannot verify shared-home cutover: " + str(exc), file=sys.stderr)
        sys.exit(1)
