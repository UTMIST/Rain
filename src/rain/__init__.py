"""Add batch identities for active people in the Misty staging directory."""

import argparse
import base64
from contextlib import contextmanager, nullcontext
from fcntl import LOCK_EX, flock
import grp
import hashlib
import json
import logging
import os
from pathlib import Path
import pwd
import re
import secrets
import stat
import subprocess
import sys
import time
from typing import Dict, Optional, Tuple
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID

LOG = logging.getLogger("rain")
MAX_ROSTER_BYTES = 8 * 1024 * 1024
LOGIN_SHELL = "/bin/bash"
NOLOGIN = "/usr/sbin/nologin"
UID_MIN, UID_MAX = 30000, 39999
LABEL = re.compile(r"[a-z][a-z0-9_-]{0,30}")
KEY = re.compile(r"[!-~]{16,256}")
DEFAULT_KEYS_DIR = os.environ.get("RAIN_KEYS_DIR", "/var/lib/rain/keys")

SUPPORTED_SSH_KEY_TYPES = {
    "ssh-ed25519",
    "ssh-rsa",
    "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com",
    "sk-ecdsa-sha2-nistp256@openssh.com",
}


class Person(UUID):
    """Misty person UUID with optional name and email metadata."""

    __slots__ = ("name", "email")

    def __init__(self, val, name=None, email=None):
        super().__init__(str(val))
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "email", email)


class SyncError(Exception):
    pass


class UserConflict(SyncError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_roster(raw):
    if len(raw) > MAX_ROSTER_BYTES:
        raise SyncError("staging roster exceeds size limit")
    try:
        rows = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise SyncError("staging roster is not valid JSON") from exc
    if not isinstance(rows, list):
        raise SyncError("staging roster must be a JSON array")
    people = set()
    active = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("active"), bool):
            raise SyncError("invalid staging person (expected boolean active)")
        value = row.get("id")
        display_name = row.get("display_name") or row.get("name")
        primary_email = row.get("primary_email") or row.get("email")
        try:
            person = (
                Person(value, name=display_name, email=primary_email)
                if isinstance(value, str)
                else None
            )
        except ValueError:
            person = None
        if person is None or str(person) != value or person.int == 0:
            raise SyncError("invalid staging person ID (expected canonical UUID)")
        if person in people:
            raise SyncError("duplicate staging person ID")
        people.add(person)
        if row["active"]:
            active.add(person)
    return sorted(active)


def staging_url(value):
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError as exc:
        raise SyncError("invalid MISTY_STAGING_URL") from exc
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or port == 0
        or any(c.isspace() or ord(c) < 32 for c in value)
    ):
        raise SyncError(
            "MISTY_STAGING_URL must be an HTTPS base URL without credentials"
        )
    return value.rstrip("/") + "/people?active_only=true"


def fetch_roster(url):
    credentials = os.environ.get("CREDENTIALS_DIRECTORY")
    if not credentials:
        raise SyncError(
            "load the Misty staging key as systemd credential staging-api-key"
        )
    try:
        key = (
            (Path(credentials) / "staging-api-key").read_text(encoding="ascii").strip()
        )
    except (OSError, UnicodeError) as exc:
        raise SyncError("cannot read systemd credential staging-api-key") from exc
    if not KEY.fullmatch(key) or key.startswith("tt_"):
        raise SyncError(
            "expected a dedicated roster reader key, not an internal Misty key"
        )
    opener = build_opener(NoRedirect(), ProxyHandler({}))
    request = Request(url, headers={"Accept": "application/json", "X-API-Key": key})
    try:
        with opener.open(request, timeout=20) as response:
            return response.read(MAX_ROSTER_BYTES + 1)
    except HTTPError as exc:
        exc.close()
        raise SyncError(f"staging roster request returned HTTP {exc.code}") from exc
    except (URLError, OSError, ValueError) as exc:
        raise SyncError("could not read the staging roster over HTTPS") from exc


def read_export(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            info = os.fstat(file.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != 0
                or info.st_mode & 0o077
            ):
                raise SyncError(
                    "roster export must be a root-owned private regular file"
                )
            return file.read(MAX_ROSTER_BYTES + 1)
    except OSError as exc:
        raise SyncError("could not read the staging roster export") from exc


def slugify_name(name: str) -> str:
    """Convert a person's display name or email into a POSIX username slug."""
    if not name or not isinstance(name, str):
        return ""
    normalized = unicodedata.normalize("NFKD", name)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower().strip()
    if "@" in ascii_text:
        ascii_text = ascii_text.split("@", 1)[0]
    parts = [p for p in re.split(r"[^a-z0-9]+", ascii_text) if p]
    if not parts:
        return ""
    if len(parts) == 1:
        slug = parts[0]
    else:
        first_initial = parts[0][0]
        last_name = parts[-1]
        slug = f"{first_initial}{last_name}"
    return re.sub(r"[^a-z0-9]", "", slug)[:20]


def username(person=None, name=None) -> str:
    """Generate a Slurm username related to the person's name with msty- prefix."""
    slug = None
    if name:
        slug = slugify_name(name)
    elif isinstance(person, str):
        try:
            u = UUID(person)
            person = u
        except ValueError:
            slug = slugify_name(person)

    if not slug and person is not None:
        if isinstance(person, dict):
            raw_name = (
                person.get("display_name")
                or person.get("name")
                or person.get("primary_email")
                or person.get("email")
            )
            if raw_name:
                slug = slugify_name(raw_name)
        elif hasattr(person, "name") and person.name:
            slug = slugify_name(person.name)
        elif hasattr(person, "email") and person.email:
            slug = slugify_name(person.email)

    if slug:
        return f"msty-{slug}"

    if isinstance(person, UUID):
        digest = hashlib.sha256(person.bytes).digest()
        return "msty-" + base64.b32encode(digest[:5]).decode("ascii").lower()

    return "msty-user"


def validate_ssh_public_key(raw_key: str) -> Tuple[bool, str, str, str]:
    """Validate OpenSSH public key format and compute SHA256 fingerprint.

    Returns:
        (is_valid, error_message, sanitized_key, fingerprint)
    """
    if not isinstance(raw_key, str):
        return False, "SSH public key must be a string.", "", ""
    text = raw_key.strip()
    if "PRIVATE KEY" in text:
        return (
            False,
            "Do not upload private keys. Please provide your OpenSSH public key (e.g. ~/.ssh/id_ed25519.pub).",
            "",
            "",
        )
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return False, "SSH public key cannot be empty.", "", ""
    if len(lines) > 1:
        return False, "Please provide a single SSH public key line.", "", ""
    line = lines[0]
    if len(line) > 4096:
        return False, "SSH public key is too long (maximum 4096 characters).", "", ""
    parts = line.split()
    if len(parts) < 2:
        return (
            False,
            "Invalid SSH public key format. Expected: <key-type> <base64-key> [comment].",
            "",
            "",
        )
    key_type, key_b64 = parts[0], parts[1]
    if key_type not in SUPPORTED_SSH_KEY_TYPES:
        return (
            False,
            f"Unsupported SSH key type '{key_type}'. Supported: {', '.join(sorted(SUPPORTED_SSH_KEY_TYPES))}.",
            "",
            "",
        )
    try:
        key_bytes = base64.b64decode(key_b64, validate=True)
        if len(key_bytes) < 16:
            return False, "SSH public key data is too short.", "", ""
    except Exception:
        return False, "Invalid base64 payload in SSH public key.", "", ""
    comment = " ".join(parts[2:]) if len(parts) > 2 else ""
    comment = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", comment)[:100].strip()
    sanitized = f"{key_type} {key_b64}" + (f" {comment}" if comment else "")
    fp_digest = hashlib.sha256(key_bytes).digest()
    fp = "SHA256:" + base64.b64encode(fp_digest).decode("ascii").rstrip("=")
    return True, "", sanitized, fp


@contextmanager
def key_directory(keys_dir):
    """Open the administrator-configured store. Its parents must be trusted."""
    fd = os.open(keys_dir, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise SyncError("SSH key directory has unsafe ownership or permissions")
        yield fd
    finally:
        os.close(fd)


def read_keys(directory, filename):
    try:
        fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return []
    with os.fdopen(fd, encoding="utf-8") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise SyncError("SSH key file has unsafe ownership or permissions")
        return source.read().splitlines()


def save_ssh_key(name: str, key_line: str, keys_dir: str = DEFAULT_KEYS_DIR) -> Path:
    """Atomically register a key in the managed OpenSSH store."""
    if not LABEL.fullmatch(name):
        raise SyncError("invalid SSH username")
    valid, error, key, _ = validate_ssh_public_key(key_line)
    if not valid:
        raise SyncError(error)
    filename = f"{name}.pub"
    with key_directory(keys_dir) as directory:
        flock(directory, LOCK_EX)
        lines = read_keys(directory, filename)
        # Preserve other devices, including keys registered concurrently.
        material = key.split()[:2]
        keys = [key] + [line for line in lines if line.split()[:2] != material]
        temporary = f".key-{secrets.token_hex(16)}"
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as target:
                target.write("\n".join(keys) + "\n")
                target.flush()
                os.fchmod(target.fileno(), 0o644)
                os.fsync(target.fileno())
            os.replace(temporary, filename, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
    return Path(keys_dir) / filename


def get_ssh_key_info(name: str, keys_dir: str = DEFAULT_KEYS_DIR) -> Optional[Dict[str, str]]:
    if not LABEL.fullmatch(name):
        raise SyncError("invalid SSH username")
    try:
        with key_directory(keys_dir) as directory:
            lines = read_keys(directory, f"{name}.pub")
    except FileNotFoundError:
        return None
    for line in lines:
        valid, _, key, fingerprint = validate_ssh_public_key(line)
        if valid:
            return {"key": key, "fingerprint": fingerprint}
    return None


def run(*args):
    environment = {**os.environ, "LC_ALL": "C"}
    if Path(args[0]).name == "systemctl":
        environment["SYSTEMD_IGNORE_CHROOT"] = "1"
    try:
        result = subprocess.run(
            args,
            check=True,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            env=environment,
        )
    except subprocess.CalledProcessError as exc:
        raise SyncError(
            f"{Path(args[0]).name} {args[1]} failed (exit {exc.returncode})"
        ) from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SyncError(f"could not run {Path(args[0]).name} {args[1]}") from exc
    return result.stdout


SACCTMGR = "/usr/bin/sacctmgr"
REVOKED_DIR = Path("/var/lib/rain/revoked")
PROVISION_LOCK = "/var/lib/rain/provision.lock"
MEMBERS_DIR = Path("/var/lib/rain/members")


@contextmanager
def provisioning_lock():
    """Serialize identity creation across the portal and roster sync."""
    try:
        fd = os.open(PROVISION_LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+") as lock:
            flock(lock, LOCK_EX)
            yield
    except OSError as exc:
        raise SyncError("could not lock account provisioning") from exc


def provisioned_username(person, name=None):
    """Reuse the login tied to this Misty UUID even if the supplied name changed."""
    marker = f"misty-staging={person}"
    matches = [
        entry.pw_name for entry in pwd.getpwall()
        if entry.pw_gecos == marker and entry.pw_name.startswith("msty-")
    ]
    if len(matches) > 1:
        raise UserConflict("multiple Linux users match this Misty identity")
    return matches[0] if matches else username(person, name=name)


def local_user_exists(name, person):
    try:
        entry = pwd.getpwnam(name)
    except KeyError:
        return False
    try:
        private_group = grp.getgrgid(entry.pw_gid).gr_name == name
    except KeyError:
        private_group = False
    if (
        not private_group
        or not UID_MIN <= entry.pw_uid <= UID_MAX
        or entry.pw_gecos != f"misty-staging={person}"
        or entry.pw_shell != LOGIN_SHELL
        or entry.pw_dir != f"/home/{name}"
    ):
        raise UserConflict("refusing to reuse a conflicting Linux user")
    return True


def add_local_user(name, person):
    run(
        "/usr/sbin/useradd",
        "-M",
        "-U",
        "-l",
        "-d",
        f"/home/{name}",
        "-s",
        LOGIN_SHELL,
        "-c",
        f"misty-staging={person}",
        "-K",
        f"UID_MIN={UID_MIN}",
        "-K",
        f"UID_MAX={UID_MAX}",
        "-K",
        f"GID_MIN={UID_MIN}",
        "-K",
        f"GID_MAX={UID_MAX}",
        "--",
        name,
    )


def ensure_shared_home(name):
    """Create or verify a managed NFS home without granting NFS root access."""
    entry = pwd.getpwnam(name)
    group = grp.getgrnam("rain-homes")
    if group.gr_gid != 64031:
        raise UserConflict("shared-home provisioning group is inconsistent")
    run(
        "/usr/bin/setpriv", f"--reuid={entry.pw_uid}", "--regid=64031",
        f"--groups={entry.pw_gid}", "/usr/bin/python3",
        "/usr/local/lib/rain-directory/create-home.py",
        name, str(entry.pw_uid), str(entry.pw_gid),
    )
    mounts = [
        line.split() for line in run(
            "/usr/bin/findmnt", "-n", "-M", "/srv/rain-homes", "-o", "SOURCE,FSTYPE"
        ).splitlines()
    ]
    if (
        not mounts
        or mounts[-1] != ["192.168.240.2:/srv/rain-homes", "nfs4"]
        or any(line != ["systemd-1", "autofs"] for line in mounts[:-1])
    ):
        raise SyncError("the expected shared-home NFS mount is unavailable")
    home = Path("/home") / name
    target = "/srv/rain-homes/" + name
    try:
        info = os.lstat(home)
    except FileNotFoundError:
        try:
            os.symlink(target, home)
        except OSError as exc:
            raise SyncError("could not link shared home") from exc
    else:
        if not stat.S_ISLNK(info.st_mode) or os.readlink(home) != target:
            raise UserConflict("managed home is not the expected shared-home link")


def ensure_login_slice(login):
    generator = Path("/usr/local/lib/systemd/system-generators/rain-member-slices")
    if generator.exists():
        uid = pwd.getpwnam(login).pw_uid
        limits = Path(f"/run/systemd/generator/user-{uid}.slice.d/50-rain-login.conf")
        if not limits.is_file():
            run("/usr/bin/systemctl", "daemon-reload")
            if not limits.is_file():
                raise SyncError("member login limits are unavailable")


class SlurmAccount:
    """Provision ordinary members of an existing Slurm account."""

    def __init__(self, cluster, account):
        if not LABEL.fullmatch(cluster) or not LABEL.fullmatch(account):
            raise SyncError("invalid Slurm cluster or account name")
        self.cluster = cluster
        self.account = account
        accounts = run(
            SACCTMGR, "-nP", "show", "assoc", "where", f"Cluster={cluster}",
            f"Account={account}", "format=User%32,Partition%32",
        )
        self.associations = {tuple(line.split("|")) for line in accounts.splitlines()}
        if ("", "") not in self.associations:
            raise SyncError(
                f"Slurm account {account} is not registered on cluster {cluster}"
            )
        self.users = dict(
            line.split("|", 1)
            for line in run(
                SACCTMGR, "-nP", "show", "user", "format=User%32,Admin"
            ).splitlines()
            if "|" in line
        )

    def provision(self, person, name=None, *, dry_run=False):
        if (REVOKED_DIR / str(UUID(str(person)))).exists():
            raise UserConflict("access was revoked; contact a compute administrator")
        login = provisioned_username(person, name)
        if not LABEL.fullmatch(login):
            raise UserConflict("invalid Linux username for this Misty identity")
        local_exists = local_user_exists(login, person)
        if login in self.users and (not local_exists or self.users[login].lower() != "none"):
            raise UserConflict("refusing to reuse a conflicting Slurm user")
        needs_assoc = (login, "") not in self.associations
        if not dry_run:
            if not local_exists:
                add_local_user(login, person)
            ensure_shared_home(login)
            ensure_login_slice(login)
            if needs_assoc:
                run(
                    SACCTMGR, "-i", "add", "user", login,
                    f"Cluster={self.cluster}", f"Account={self.account}",
                )
                self.associations.add((login, ""))
                self.users[login] = "None"
        return login, not local_exists or needs_assoc


def provision_login(person, name, cluster, account):
    with provisioning_lock():
        login, _ = SlurmAccount(cluster, account).provision(person, name)
        return login


def write_json(path, data):
    """Replace a root-only state file atomically."""
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as target:
            json.dump(data, target)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def read_member(person):
    try:
        record = json.loads((MEMBERS_DIR / str(UUID(str(person)))).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def record_member(person, login, email=None, name=None, now=None):
    """Remember who a login belongs to. Blank values keep what is already known."""
    now = int(time.time()) if now is None else now
    MEMBERS_DIR.mkdir(mode=0o700, exist_ok=True)
    record = read_member(person)
    record.update(person_id=str(UUID(str(person))), login=login)
    for field, value in (("email", email), ("name", name)):
        if value:
            record[field] = str(value)[:320]
    record.setdefault("first_registered", now)
    record["last_registered"] = now
    write_json(MEMBERS_DIR / record["person_id"], record)
    return record


def register_key(person, name, cluster, account, key, keys_dir, email=None):
    with provisioning_lock():
        login, _ = SlurmAccount(cluster, account).provision(person, name)
        save_ssh_key(login, key, keys_dir=keys_dir)
        try:
            record_member(person, login, email, name)
        except OSError as exc:
            # The login works without the record; it can be recorded on a later key registration.
            LOG.error("could not record the owner of %s: %s", login, exc)
        LOG.info("registered a key for %s (%s)", login, person)
        return login


def reconcile(people, cluster, account, dry_run=False):
    ok = True
    changes = 0
    with nullcontext() if dry_run else provisioning_lock():
        target = SlurmAccount(cluster, account)
        for person in people:
            try:
                name, changed = target.provision(person, dry_run=dry_run)
                if changed:
                    changes += 1
                    LOG.info("%s %s", "would provision" if dry_run else "provisioned", name)
            except SyncError as exc:
                LOG.error("%s: %s", person, exc)
                ok = False
    LOG.info(
        "staging roster: %d active, %d needing changes, %s",
        len(people),
        changes,
        "complete" if ok else "incomplete",
    )
    return ok


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "web":
        from rain import web

        return web.main(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] in {"members", "usage", "ban", "unban", "kick"}:
        from rain import admin

        return admin.main(sys.argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="run one sync and exit")
    parser.add_argument(
        "--dry-run", action="store_true", help="preview one sync without writes"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    once = args.once or args.dry_run
    url = os.environ.get("MISTY_STAGING_URL")
    export = os.environ.get("MISTY_STAGING_ROSTER")
    cluster = os.environ.get("SLURM_CLUSTER", "rain")
    account = os.environ.get("SLURM_ACCOUNT", "misty-staging")
    interval = os.environ.get("MISTY_SYNC_INTERVAL", "300")
    try:
        if not LABEL.fullmatch(cluster) or not LABEL.fullmatch(account):
            raise SyncError("invalid Slurm cluster or account name")
        if (
            not re.fullmatch(r"[0-9]{1,5}", interval)
            or not 30 <= int(interval) <= 86400
        ):
            raise SyncError("sync interval must be 30–86400 seconds")
        if url and export:
            raise SyncError("configure exactly one staging roster source")
        if url:
            endpoint = staging_url(url)

            def read():
                return fetch_roster(endpoint)
        elif export:
            if not Path(export).is_absolute():
                raise SyncError("roster export path must be absolute")

            def read():
                return read_export(export)
        else:
            if once:
                raise SyncError("no Misty staging source configured")
            LOG.warning(
                "waiting for a Misty staging URL or roster export; no users will be created"
            )
            while True:
                time.sleep(3600)
    except SyncError as exc:
        LOG.error("configuration: %s", exc)
        return 2

    while True:
        try:
            ok = reconcile(parse_roster(read()), cluster, account, dry_run=args.dry_run)
        except SyncError as exc:
            LOG.error("sync failed: %s", exc)
            ok = False
        if once:
            return 0 if ok else 1
        time.sleep(int(interval))
