"""Look up, ban and remove compute members on the Rain host."""

import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from types import SimpleNamespace
from uuid import UUID

import rain
from rain import offboard

AUDIT_LOG = Path("/var/lib/rain/audit.log")
SCANCEL = "/usr/bin/scancel"
SACCT = "/usr/bin/sacct"
MISTY = "misty"  # Marks a ban Misty reported, which only Misty lifts.
DURATION = re.compile(r"([1-9][0-9]{0,3})([hdw])")
UNITS = {"h": 3600, "d": 86400, "w": 604800}


def stamp(seconds):
    return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M") if seconds else ""


def marker(person):
    """Return the revocation record, {} for an offboarding marker, or None."""
    try:
        text = (rain.REVOKED_DIR / str(person)).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def offboarded(record):
    """Whether Misty's offboarding of this member has started, with or without a ban on top."""
    return record is not None and (record.get("kind") != "ban" or bool(record.get("offboarding")))


def state(person):
    record = marker(person)
    if record is None:
        return "active"
    if record.get("kind") != "ban":
        return "offboarded"
    banned = f"banned until {stamp(record['until'])}" if record.get("until") else "banned"
    return f"{banned}, offboarded" if offboarded(record) else banned


def members():
    rows = []
    for person, login in sorted(offboard.managed_logins().items(), key=lambda item: item[1]):
        known = rain.read_member(person)
        rows.append({
            "login": login, "person_id": str(person), "state": state(person),
            "email": known.get("email", ""), "name": known.get("name", ""),
            "last_registered": known.get("last_registered"),
            "reason": (marker(person) or {}).get("reason", ""),
        })
    return rows


def find(query):
    """Resolve one member by login, Misty UUID or recorded email."""
    wanted = query.strip().lower()
    matches = [row for row in members()
               if wanted in (row["login"], row["person_id"], row["email"].lower() or None)]
    if len(matches) != 1:
        raise rain.SyncError(f"{len(matches)} managed members match {query!r}")
    return matches[0]


def audit(action, member, actor, **details):
    entry = {"at": int(time.time()), "action": action, "actor": actor,
             "login": member["login"], "person_id": member["person_id"], **details}
    fd = os.open(AUDIT_LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")
        log.flush()
        os.fsync(log.fileno())


def attempt(*args):
    """Run a cleanup or probe command and return its exit code."""
    try:
        return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=60).returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise rain.SyncError(f"could not run {Path(args[0]).name}") from exc


def kick(login):
    """Cancel the member's jobs and end their sessions on this host."""
    if not rain.LABEL.fullmatch(login) or not login.startswith("msty-"):
        raise rain.SyncError("not a managed login")
    rain.run(SCANCEL, "--user", login)
    attempt("/usr/bin/loginctl", "terminate-user", login)
    attempt("/usr/bin/pkill", "-KILL", "-u", login)
    remaining = attempt("/usr/bin/pgrep", "-u", login)
    if remaining == 0:
        raise rain.SyncError(f"{login} still has running processes")
    if remaining != 1:
        raise rain.SyncError(f"could not verify {login} has no running processes")


def ban(member, reason, actor, *, until=None, keys_dir, cluster, now=None):
    person = UUID(member["person_id"])
    record = {"kind": "ban", "reason": reason, "actor": actor,
              "at": int(time.time()) if now is None else now, "until": until}
    if offboarded(marker(person)):
        record["offboarding"] = True  # The ban ending must leave the offboarding in place.
    details = {"reason": reason, "until": until}
    try:
        audit("ban-attempt", member, actor, **details)
    except OSError as exc:
        print(f"Could not audit ban attempt for {member['login']}: {exc}", file=sys.stderr)
    try:
        rain.REVOKED_DIR.mkdir(mode=0o700, exist_ok=True)
        # Block registration before attempting any cleanup.
        rain.write_json(rain.REVOKED_DIR / str(person), record)
        enforce(member, record, keys_dir=keys_dir, cluster=cluster)
    except (OSError, rain.SyncError) as exc:
        try:
            audit("ban-failed", member, actor, error=str(exc), **details)
        except OSError as log_error:
            print(f"Could not audit failed ban for {member['login']}: {log_error}", file=sys.stderr)
        raise
    audit("ban", member, actor, **details)


def enforce(member, record, *, keys_dir, cluster):
    """Carry out a recorded ban. Safe to repeat after a failure."""
    person, login = UUID(member["person_id"]), member["login"]
    access = SimpleNamespace(keys_dir=keys_dir, target={"cluster": cluster})
    offboard.lock_out(access, login)
    # Slurm refuses to remove an association that still has jobs, so cancel them first.
    kick(login)
    offboard.remove_associations(access, login)
    rain.write_json(rain.REVOKED_DIR / str(person), {**record, "enforced": True})


def unban(member, actor, *, force=False):
    """Lift a ban. Return whether the member can register again."""
    person = UUID(member["person_id"])
    record = marker(person)
    if record is None:
        raise rain.SyncError(f"{member['login']} is not banned")
    if record.get("kind") != "ban" and not force:
        raise rain.SyncError(
            f"{member['login']} was offboarded because Misty marked them inactive; "
            "reactivate them in Misty, then repeat with --force"
        )
    if offboarded(record) and not force:
        # Only the ban ends. Leave the offboarding marker, the expired login and the
        # completion record as Misty's offboarding left them.
        rain.write_json(rain.REVOKED_DIR / str(person), {})
        audit("unban", member, actor, offboarded=True)
        return False
    rain.run("/usr/bin/chage", "--expiredate", "-1", "--", member["login"])
    (offboard.STATE / f"{person}.done").unlink(missing_ok=True)
    (rain.REVOKED_DIR / str(person)).unlink()
    audit("unban", member, actor)
    return True


def lift_expired(now=None):
    """End timed suspensions. Runs from the offboarding timer."""
    now = int(time.time()) if now is None else now
    if not rain.REVOKED_DIR.is_dir():
        return
    with rain.provisioning_lock():
        for row in members():
            record = marker(UUID(row["person_id"])) or {}
            if (record.get("kind") == "ban" and record.get("actor") != MISTY
                    and isinstance(record.get("until"), int) and record["until"] <= now):
                unban(row, "rain-offboard.timer")
                print(f"{row['login']}: suspension ended")


def sync_bans(access, *, apply=False):
    """Apply and lift the compute bans Misty reports. Runs from the offboarding timer."""
    failures = []
    with rain.provisioning_lock():
        rows = members()
        # Finish all lookups before acting. An unavailable gateway must change nothing.
        reported = {row["login"]: access.compute_access(row["person_id"]) for row in rows}
        for row in rows:
            theirs, record = reported[row["login"]], marker(UUID(row["person_id"]))
            ours = record is not None and record.get("actor") == MISTY
            until = int(theirs.expires_at.timestamp()) if theirs.expires_at else None
            unfinished = record is not None and record.get("kind") == "ban" and not record.get("enforced")
            # Host bans and offboarding stay as they are, whatever Misty reports.
            if theirs.banned and (record is None or (ours and (
                    unfinished or (record["reason"], record["until"]) != (theirs.reason, until)))):
                change = f"banned by Misty: {theirs.reason}"
            elif theirs.banned and unfinished:
                # A host ban that failed part-way must not shield the member from Misty's.
                # Finish it as the host admin's ban, so only they lift it.
                change = f"unfinished ban by {record['actor']} completed, as Misty reports one too"
            elif ours and not theirs.banned:
                change = "Misty ban lifted"
            else:
                continue
            if not apply:
                print(f"{row['login']}: pending, {change}")
                continue
            try:
                if theirs.banned and not ours and unfinished:
                    enforce(row, record, keys_dir=access.keys_dir, cluster=access.target["cluster"])
                    audit("ban", row, record["actor"], reason=record["reason"], until=record["until"],
                          finished_by=MISTY)
                elif theirs.banned:
                    ban(row, theirs.reason, MISTY, until=until, keys_dir=access.keys_dir,
                        cluster=access.target["cluster"])
                else:
                    unban(row, MISTY)
                print(f"{row['login']}: {change}")
            except (rain.SyncError, OSError) as exc:
                failures.append(f"{row['login']}: {exc}")
    if failures:
        raise rain.SyncError("; ".join(failures))


def usage(since, login=None):
    args = [SACCT, "--allusers", "--allocations", "--noheader", "--parsable2",
            "--starttime", since, "--format", "User,ElapsedRaw,AllocTRES"]
    if login:
        args[1:2] = ["--user", login]
    totals = {}
    for line in rain.run(*args).splitlines():
        user, elapsed, tres = (line.split("|") + ["", ""])[:3]
        if not user or not elapsed.isdigit():
            continue
        counts = dict(part.split("=", 1) for part in tres.split(",") if "=" in part)
        row = totals.setdefault(user, {"jobs": 0, "cpu": 0.0, "gpu": 0.0, "tt": 0.0})
        row["jobs"] += 1
        for column, key in (("cpu", "cpu"), ("gpu", "gres/gpu"), ("tt", "gres/tt")):
            if counts.get(key, "").isdigit():
                row[column] += int(counts[key]) * int(elapsed) / 3600
    return totals


def table(headers, rows):
    widths = [max(len(str(cell)) for cell in column) for column in zip(headers, *rows)]
    for row in (headers, *rows):
        print("  ".join(str(cell).ljust(width) for cell, width in zip(row, widths)).rstrip())


def parse_until(value, now):
    match = DURATION.fullmatch(value)
    if not match:
        raise argparse.ArgumentTypeError("use a length such as 12h, 7d or 2w")
    return now + int(match[1]) * UNITS[match[2]]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="rain", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("members", help="list members, or look one up by login, Misty UUID or email")
    show.add_argument("member", nargs="?")
    show.add_argument("--json", action="store_true")
    used = commands.add_parser("usage", help="jobs and CPU, GPU and Tenstorrent hours per member")
    used.add_argument("member", nargs="?")
    used.add_argument("--since", default="now-30days", help="sacct start time (default: 30 days ago)")
    for name, text in (("ban", "revoke access, cancel jobs and end sessions"),
                       ("unban", "let a banned member register again"),
                       ("kick", "cancel jobs and end sessions without banning")):
        command = commands.add_parser(name, help=text)
        command.add_argument("member", help="login, Misty UUID or email")
        command.add_argument("--by", default=os.environ.get("SUDO_USER") or "root", help="who decided this")
    commands.choices["ban"].add_argument("--reason", required=True)
    commands.choices["ban"].add_argument("--for", dest="length", metavar="LENGTH",
                                         help="lift the ban automatically after e.g. 12h, 7d or 2w")
    commands.choices["unban"].add_argument("--force", action="store_true",
                                           help="also readmit a member offboarded by Misty")
    commands.choices["kick"].add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    if getattr(args, "by", None) == MISTY:
        parser.error(f"--by {MISTY} is reserved for bans Misty reports")
    try:
        if args.command == "members":
            rows = [find(args.member)] if args.member else members()
            if args.json:
                print(json.dumps(rows, indent=2))
            else:
                table(("LOGIN", "STATE", "EMAIL", "NAME", "LAST KEY", "MISTY UUID"),
                      [(r["login"], r["state"], r["email"] or "-", r["name"] or "-",
                        stamp(r["last_registered"]) or "-", r["person_id"]) for r in rows])
        elif args.command == "usage":
            login = find(args.member)["login"] if args.member else None
            totals = usage(args.since, login)
            table(("LOGIN", "JOBS", "CPU-H", "GPU-H", "TT-H"),
                  [(user, t["jobs"], f"{t['cpu']:.1f}", f"{t['gpu']:.1f}", f"{t['tt']:.1f}")
                   for user, t in sorted(totals.items(), key=lambda item: -item[1]["cpu"])])
        else:
            now = int(time.time())
            until = parse_until(args.length, now) if getattr(args, "length", None) else None
            with rain.provisioning_lock():
                member = find(args.member)
                if args.command == "ban":
                    ban(member, args.reason, args.by, until=until, now=now,
                        keys_dir=os.environ.get("RAIN_KEYS_DIR", rain.DEFAULT_KEYS_DIR),
                        cluster=os.environ.get("SLURM_CLUSTER", "rain"))
                    print("Revoke their Tailscale share: Machines → utmist → Share.")
                elif args.command == "unban":
                    if unban(member, args.by, force=args.force):
                        print(f"{member['login']} can register a key again at the portal.")
                    else:
                        print(f"{member['login']}: ban lifted, but Misty offboarded them, so they stay "
                              "locked out. Reactivate them in Misty, then repeat with --force.")
                else:
                    audit("kick", member, args.by, reason=args.reason)
                    kick(member["login"])
                    print(f"{member['login']}: jobs cancelled and sessions ended.")
    except argparse.ArgumentTypeError as exc:
        parser.error(str(exc))
    except (rain.SyncError, OSError, ValueError) as exc:
        print(f"rain {args.command}: {exc}", file=sys.stderr)
        return 1
    return 0
