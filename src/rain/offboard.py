"""Reconcile already-provisioned accounts against authenticated Misty status."""

import argparse
import json
import os
from pathlib import Path
import pwd
import sys
import tempfile
import time
from uuid import UUID

from fastapi import HTTPException

import rain
from rain.broker import configured_registration

STATE = Path("/var/lib/rain/offboarding")
CONFIRM_SECONDS = 300


def managed_logins():
    logins = {}
    for entry in pwd.getpwall():
        if not entry.pw_name.startswith("msty-") or not entry.pw_gecos.startswith("misty-staging="):
            continue
        person = UUID(entry.pw_gecos.removeprefix("misty-staging="))
        if person in logins or not rain.local_user_exists(entry.pw_name, person):
            raise rain.UserConflict("ambiguous managed identity")
        logins[person] = entry.pw_name
    return logins


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        json.dump(data, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(file.name, path)


def lock_out(access, login):
    """Expire the login and remove its keys, so the member cannot come back in."""
    rain.run("/usr/sbin/usermod", "--expiredate", "1970-01-02", "--", login)
    with rain.key_directory(access.keys_dir) as directory:
        try:
            os.unlink(f"{login}.pub", dir_fd=directory)
        except FileNotFoundError:
            pass
        os.fsync(directory)


def remove_associations(access, login):
    """Remove the login's Slurm associations. Slurm refuses while the login has jobs."""
    cluster = access.target["cluster"]
    query = (rain.SACCTMGR, "-nP", "show", "assoc", "where", f"User={login}",
             f"Cluster={cluster}", "format=Account%32")
    accounts = set(rain.run(*query).splitlines())
    if accounts:
        admin = rain.run(rain.SACCTMGR, "-nP", "show", "user", "where", f"Name={login}", "format=Admin").strip()
        if admin.lower() != "none" or not all(rain.LABEL.fullmatch(name) for name in accounts):
            raise rain.UserConflict("review unexpected Slurm privileges or associations")
        for account in sorted(accounts):
            rain.run(rain.SACCTMGR, "-i", "delete", "user", "where", f"Name={login}",
                     f"Cluster={cluster}", f"Account={account}")
        if rain.run(*query).strip():
            raise rain.SyncError("Slurm association removal is incomplete")


def revoke(access, person, login):
    from rain import admin

    # Keep this durable guard through partial failures and subsequent roster syncs.
    path, record = rain.REVOKED_DIR / str(person), admin.marker(person)
    if record and record.get("kind") == "ban":
        # Record the offboarding beside the ban before acting, so the ban ending
        # cannot readmit the member, even if a step below fails.
        rain.write_json(path, {**record, "offboarding": True})
    else:
        path.touch(mode=0o600)
    lock_out(access, login)
    remove_associations(access, login)
    print(f"{login}: login expired, keys removed, compute association absent. Review jobs, sessions and machine share.")


def reconcile(access, *, apply=False, approved=None, now=None):
    now = int(time.time()) if now is None else now
    with rain.provisioning_lock():
        logins = managed_logins()
        if approved and approved not in logins:
            raise rain.SyncError("Misty UUID has no managed local account")
        # Finish all lookups before acting. A missing person, missing issuer,
        # non-boolean result or unavailable gateway must never mean inactive.
        inactive = {person for person in logins if not access.eligibility(person).active}
        if approved and approved not in inactive:
            raise rain.SyncError("Misty still considers this account active")
        print(f"{len(logins)} managed accounts, {len(inactive)} confirmed inactive")
        if not apply:
            for person in sorted(inactive):
                print(person, logins[person])
            return
        STATE.mkdir(mode=0o700, exist_ok=True)
        rain.REVOKED_DIR.mkdir(mode=0o700, exist_ok=True)
        path = STATE / "observations.json"
        old = json.loads(path.read_text()) if path.exists() else {}
        seen = {}
        for person in inactive:
            key = str(person)
            previous = old.get(key, {})
            first = previous["first"] if previous and 0 <= now - previous["last"] <= 3600 else now
            seen[key] = {"first": first, "last": now}
        save(path, seen)
        new = {p for p in inactive if not (STATE / (str(p) + ".done")).exists()}
        if approved:
            new.add(approved)  # An explicit retry also verifies previously completed accounts.
        for person in sorted(new):
            if approved:
                if person != approved:
                    continue
            elif len(new) > 1 or now - seen[str(person)]["first"] < CONFIRM_SECONDS:
                print(f"{logins[person]}: pending second observation or individual bulk approval")
                continue
            revoke(access, person, logins[person])
            (STATE / (str(person) + ".done")).touch(mode=0o600)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="apply confirmed offboarding")
    parser.add_argument("--confirm-person", type=UUID, help="approve one verified inactive identity")
    args = parser.parse_args()
    if args.confirm_person and not args.apply:
        parser.error("--confirm-person requires --apply")
    from rain import admin

    access = configured_registration()
    steps = [lambda: reconcile(access, apply=args.apply, approved=args.confirm_person)]
    if args.apply:
        steps.insert(0, admin.lift_expired)
    if access.bans and not args.confirm_person:
        steps.append(lambda: admin.sync_bans(access, apply=args.apply))
    status = 0
    for step in steps:  # One failing step must not hold back the others.
        try:
            step()
        except (rain.SyncError, OSError, ValueError, HTTPException) as exc:
            print(f"Offboarding incomplete: {exc}", file=sys.stderr)
            status = 1
    return status
