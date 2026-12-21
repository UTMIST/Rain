#!/opt/rain-directory/venv/bin/python
"""Mirror Rain-managed POSIX identities into the dedicated LDAP directory."""

import argparse
import fcntl
import grp
import hashlib
import json
import os
import pwd
import re
import secrets
import spwd
import ssl
import sys
import time
import uuid
from pathlib import Path

from ldap3 import BASE as LDAP_BASE, Connection, LEVEL, MODIFY_REPLACE, Server, Tls
from ldap3.utils.dn import escape_rdn

BASE = "dc=rain,dc=internal"
PEOPLE = "ou=people," + BASE
GROUPS = "ou=groups," + BASE
MARKER = "rain-managed-v1"
USER_RE = re.compile(r"msty-[a-z0-9_-]{1,25}\Z")
GROUP_RE = re.compile(r"[a-z_][a-z0-9_.-]{0,30}\Z")
REVOKED = Path("/var/lib/rain/revoked")
LOCK = "/var/lib/rain/provision.lock"
DIRTY = "/var/lib/rain/directory-sync-dirty"
STATE_DN = "cn=sync-state," + BASE


def snapshot():
    """Read and validate the complete local Rain identity source."""
    group = grp.getgrnam("rain-homes")
    if group.gr_gid != 64031:
        raise RuntimeError("rain-homes group has unexpected GID")
    today = int(time.time() // 86400)
    users = []
    managed_count = 0
    seen_uids, seen_gids = set(), set()
    for entry in pwd.getpwall():
        if not entry.pw_name.startswith("msty-"):
            continue
        managed_count += 1
        if not USER_RE.fullmatch(entry.pw_name):
            raise RuntimeError("invalid managed username")
        marker, sep, person = entry.pw_gecos.partition("=")
        if marker != "misty-staging" or not sep or str(uuid.UUID(person)) != person:
            raise RuntimeError("invalid managed identity marker")
        if not (30000 <= entry.pw_uid <= 39999 and 30000 <= entry.pw_gid <= 39999):
            raise RuntimeError("managed identity outside reserved UID/GID range")
        if entry.pw_dir != "/home/" + entry.pw_name:
            raise RuntimeError("managed home path is unexpected")
        if grp.getgrgid(entry.pw_gid).gr_name != entry.pw_name:
            raise RuntimeError("managed private group is inconsistent")
        if entry.pw_uid in seen_uids or entry.pw_gid in seen_gids:
            raise RuntimeError("duplicate managed UID or GID")
        seen_uids.add(entry.pw_uid)
        seen_gids.add(entry.pw_gid)
        shadow = spwd.getspnam(entry.pw_name)
        expired = shadow.sp_expire is not None and shadow.sp_expire >= 0 and shadow.sp_expire <= today
        if expired or (REVOKED / person).exists():
            continue
        users.append(entry)
    if managed_count == 0:
        raise RuntimeError("no managed source identities found; refusing destructive sync")
    names = {entry.pw_name for entry in users}
    for member in group.gr_mem:
        if not USER_RE.fullmatch(member):
            raise RuntimeError("rain-homes has a non-managed member")
    members = sorted(names.intersection(group.gr_mem))
    desired = {}
    managed_groups = {}
    for entry in users:
        name = entry.pw_name
        user_dn = f"uid={escape_rdn(name)},{PEOPLE}"
        desired[user_dn.lower()] = (user_dn, {
            "objectClass": ["top", "person", "organizationalPerson", "inetOrgPerson", "posixAccount"],
            "uid": [name], "cn": [name], "sn": [name],
            "uidNumber": [str(entry.pw_uid)], "gidNumber": [str(entry.pw_gid)],
            "homeDirectory": [entry.pw_dir], "loginShell": [entry.pw_shell],
            "description": [MARKER],
        })
        managed_groups[entry.pw_gid] = (name, {name})
    for item in grp.getgrall():
        extra_members = names.intersection(item.gr_mem)
        if not extra_members or item.gr_name == "rain-homes":
            continue
        if not (30000 <= item.gr_gid <= 39999):
            print(
                f"Rain LDAP: unmanaged supplementary group {item.gr_name} is not mirrored",
                file=sys.stderr,
            )
            continue
        if not GROUP_RE.fullmatch(item.gr_name):
            raise RuntimeError("invalid managed supplementary group name")
        existing = managed_groups.get(item.gr_gid)
        if existing and existing[0] != item.gr_name:
            raise RuntimeError("conflicting managed supplementary group GID")
        if not existing:
            managed_groups[item.gr_gid] = (item.gr_name, set())
        managed_groups[item.gr_gid][1].update(extra_members)
    seen_group_names = set()
    for gid, (name, group_members) in managed_groups.items():
        if name in seen_group_names:
            raise RuntimeError("duplicate managed supplementary group name")
        seen_group_names.add(name)
        group_dn = f"cn={escape_rdn(name)},{GROUPS}"
        desired[group_dn.lower()] = (group_dn, {
            "objectClass": ["top", "posixGroup"], "cn": [name],
            "gidNumber": [str(gid)], "memberUid": sorted(group_members),
            "description": [MARKER],
        })
    shared_dn = f"cn=rain-homes,{GROUPS}"
    desired[shared_dn.lower()] = (shared_dn, {
        "objectClass": ["top", "posixGroup"], "cn": ["rain-homes"],
        "gidNumber": ["64031"], "memberUid": members, "description": [MARKER],
    })
    return desired, len(users), len(members)


def existing_entries(connection):
    found = {}
    fields = [
        "objectClass", "uid", "cn", "sn", "uidNumber", "gidNumber",
        "homeDirectory", "loginShell", "memberUid", "description",
    ]
    for base in (PEOPLE, GROUPS):
        records = list(connection.extend.standard.paged_search(
            base, "(objectClass=*)", search_scope=LEVEL, attributes=fields,
            paged_size=200, generator=True,
        ))
        if connection.result.get("result") != 0:
            raise RuntimeError("LDAP listing failed")
        for record in records:
            if record.get("type") != "searchResEntry":
                raise RuntimeError("unexpected LDAP search response")
            dn = record["dn"]
            attrs = record["attributes"]
            descriptions = attrs.get("description") or []
            if descriptions != [MARKER]:
                raise RuntimeError("unexpected entry in dedicated Rain LDAP subtree")
            if dn.lower() in found:
                raise RuntimeError("duplicate LDAP entry")
            found[dn.lower()] = (dn, attrs)
    return found


def reconcile(connection, desired, existing):
    changes = 0
    # Create/update first. Delete stale entries only after all upserts succeed.
    for key, (dn, attrs) in desired.items():
        if key not in existing:
            nonempty = {name: values for name, values in attrs.items() if values}
            if not connection.add(dn, attributes=nonempty):
                raise RuntimeError("LDAP add failed: " + str(connection.result))
            changes += 1
            continue
        old = existing[key][1]
        old_classes = {str(v).lower() for v in (old.get("objectClass") or [])}
        if not {v.lower() for v in attrs["objectClass"]}.issubset(old_classes):
            raise RuntimeError("unexpected LDAP object classes")
        updates = {}
        for name, values in attrs.items():
            if name == "objectClass":
                continue
            old_values = old.get(name)
            if old_values is None:
                old_values = []
            elif not isinstance(old_values, (list, tuple, set)):
                old_values = [old_values]
            if sorted(str(v) for v in old_values) != sorted(str(v) for v in values):
                updates[name] = [(MODIFY_REPLACE, values)]
        if updates:
            if not connection.modify(dn, updates):
                raise RuntimeError("LDAP modify failed: " + str(connection.result))
            changes += 1
    for key, (dn, _attrs) in existing.items():
        if key not in desired:
            if not connection.delete(dn):
                raise RuntimeError("LDAP delete failed: " + str(connection.result))
            changes += 1
    return changes


def source_fingerprint(desired):
    normalized = [
        (key, [(name, sorted(str(v) for v in values)) for name, values in sorted(attrs.items())])
        for key, (_dn, attrs) in sorted(desired.items())
    ]
    payload = json.dumps(normalized, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(payload).hexdigest()


def state_revision(connection):
    if not connection.search(STATE_DN, "(objectClass=*)", search_scope=LDAP_BASE, attributes=["description"]):
        raise RuntimeError("LDAP sync-state entry is unavailable")
    if len(connection.entries) != 1:
        raise RuntimeError("unexpected LDAP sync-state result")
    descriptions = connection.entries[0].description.values
    if len(descriptions) != 1 or not str(descriptions[0]).startswith("ready:"):
        raise RuntimeError("invalid LDAP sync-state revision")
    return str(descriptions[0])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="validate without changing LDAP")
    args = parser.parse_args()
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        desired, user_count, member_count = snapshot()
        tls = Tls(validate=ssl.CERT_REQUIRED, ca_certs_file="/etc/rain-directory/ca.crt")
        server = Server("100.95.175.37", port=636, use_ssl=True, tls=tls, connect_timeout=5)
        password = Path("/etc/rain-directory/admin.password").read_text().strip()
        with Connection(
            server, user="cn=admin," + BASE, password=password,
            auto_bind=True, receive_timeout=10, raise_exceptions=True,
        ) as connection:
            existing = existing_entries(connection)
            previous = state_revision(connection)
            changes = 0
            if not args.check:
                was_dirty = os.path.lexists(DIRTY)
                dirty = os.open(DIRTY, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                try:
                    os.fsync(dirty)
                finally:
                    os.close(dirty)
                changes = reconcile(connection, desired, existing)
                fingerprint = source_fingerprint(desired)
                if changes or was_dirty or previous.split(":")[1] != fingerprint:
                    revision = f"ready:{fingerprint}:{secrets.token_hex(8)}"
                    if not connection.modify(STATE_DN, {"description": [(MODIFY_REPLACE, [revision])]}):
                        raise RuntimeError("could not publish LDAP sync revision")
                os.unlink(DIRTY)
        print(
            f"Rain LDAP: {user_count} active users, {member_count} home-group members, "
            f"{len(existing)} existing entries, {changes} changes"
        )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Rain LDAP sync failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
