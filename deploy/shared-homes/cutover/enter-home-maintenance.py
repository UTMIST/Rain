#!/usr/bin/python3
"""Quiesce managed Rain sessions and provisioning for shared-home cutover."""

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

STATE = Path("/var/lib/rain-home-migration/maintenance.json")
TOKEN = "rain-shared-homes-20261212\n"
PORTAL_MARKER = Path("/etc/rain-maintenance")
BROKER_MARKER = Path("/var/lib/rain/maintenance")
SSH_MARKER = Path("/etc/ssh/sshd_config.d/00-rain-home-maintenance.conf")
MARKERS = {
    PORTAL_MARKER: TOKEN,
    BROKER_MARKER: TOKEN,
    SSH_MARKER: "DenyUsers msty-*\n",
}
SERVICES = ("rain-registration.socket", "rain.service", "rain-offboard.timer", "rain-web.service")
PARTITIONS = ("cpu", "tt")


def command(*args, check=True):
    result = subprocess.run(args, capture_output=True, text=True, timeout=45)
    if check and result.returncode:
        raise RuntimeError(args[0] + " failed: " + result.stderr.strip()[:500])
    return result


def active(unit):
    return command("/bin/systemctl", "is-active", "--quiet", unit, check=False).returncode == 0


def partition_state(name):
    text = command("/usr/bin/scontrol", "-o", "show", "partition", name).stdout
    match = re.search(r"(?:^|\s)State=(\S+)", text)
    if not match:
        raise RuntimeError("cannot determine partition state: " + name)
    return match.group(1)


def save(state):
    fd, temporary = tempfile.mkstemp(prefix=".maintenance-", dir=STATE.parent)
    try:
        with os.fdopen(fd, "w") as file:
            json.dump(state, file, sort_keys=True)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, STATE)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def create_marker(path, text, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "w") as file:
        file.write(text)


def remove_own_marker(path, expected):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or path.read_text() != expected:
        raise RuntimeError("maintenance file changed unexpectedly: " + str(path))
    path.unlink()


def rollback(state):
    errors = []
    # rain.service has ConditionPathExists=!/var/lib/rain/maintenance.
    # Keep the portal and SSH maintenance guards in place while restarting it.
    try:
        remove_own_marker(BROKER_MARKER, MARKERS[BROKER_MARKER])
    except Exception as exc:
        errors.append(str(exc))
    for unit, was_active in state["services"].items():
        if was_active:
            result = command("/bin/systemctl", "start", unit, check=False)
            if result.returncode:
                errors.append("could not restart " + unit)
    for name in reversed(state["drained"]):
        try:
            if partition_state(name) == "DRAIN":
                command("/usr/bin/scontrol", "update", "PartitionName=" + name, "State=UP")
            else:
                errors.append("partition state changed unexpectedly: " + name)
        except Exception as exc:
            errors.append(str(exc))
    for path in (SSH_MARKER, PORTAL_MARKER):
        try:
            remove_own_marker(path, MARKERS[path])
        except Exception as exc:
            errors.append(str(exc))
    if state["ssh_reload_attempted"]:
        if command("/usr/sbin/sshd", "-t", check=False).returncode == 0:
            if command("/bin/systemctl", "reload", "ssh.service", check=False).returncode:
                errors.append("could not reload SSH after rollback")
        else:
            errors.append("SSH configuration invalid after rollback")
    state["phase"] = "rollback-incomplete" if errors else "aborted"
    state["rollback_errors"] = errors
    save(state)
    if errors:
        print("; ".join(errors), file=sys.stderr)


def main():
    if STATE.exists() or any(os.path.lexists(path) for path in MARKERS):
        raise RuntimeError("maintenance state or marker already exists")
    for name in PARTITIONS:
        if partition_state(name) != "UP":
            raise RuntimeError("partition is not initially UP: " + name)
    services = {unit: active(unit) for unit in SERVICES}
    state = {
        "phase": "entering", "services": services, "drained": [],
        "ssh_reload_attempted": False, "terminated_users": [],
    }
    save(state)
    try:
        create_marker(PORTAL_MARKER, TOKEN, 0o644)
        create_marker(BROKER_MARKER, TOKEN, 0o600)
        create_marker(SSH_MARKER, MARKERS[SSH_MARKER], 0o644)
        command("/usr/sbin/sshd", "-t")
        state["ssh_reload_attempted"] = True
        save(state)
        command("/bin/systemctl", "reload", "ssh.service")
        for name in PARTITIONS:
            command("/usr/bin/scontrol", "update", "PartitionName=" + name, "State=DRAIN")
            state["drained"].append(name)
            save(state)
        jobs = command("/usr/bin/squeue", "-a", "-h", "-o", "%T").stdout.splitlines()
        if any(value.strip() for value in jobs):
            raise RuntimeError("Slurm jobs exist; they were not canceled or modified")
        for unit, was_active in services.items():
            if was_active:
                command("/bin/systemctl", "stop", unit)
        active_registrations = command(
            "/bin/systemctl", "list-units", "rain-registration@*.service",
            "--state=running", "--no-legend", "--no-pager",
        ).stdout.strip()
        if active_registrations:
            raise RuntimeError("an account registration is still running")
        users = command("/usr/bin/loginctl", "list-users", "--no-legend", "--no-pager").stdout.splitlines()
        for line in users:
            fields = line.split()
            if len(fields) >= 2 and fields[0].isdigit() and re.fullmatch(r"msty-[a-z0-9_-]{1,25}", fields[1]):
                command("/usr/bin/loginctl", "terminate-user", fields[0])
                state["terminated_users"].append(fields[1])
                save(state)
        state["phase"] = "quiesced"
        save(state)
        print("Managed login blocked, partitions drained, provisioning paused, and managed sessions terminated.")
    except Exception:
        rollback(state)
        raise


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Could not enter home maintenance: " + str(exc), file=sys.stderr)
        sys.exit(1)
