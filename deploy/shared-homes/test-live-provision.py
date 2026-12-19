#!/usr/bin/python3
"""Exercise and remove one uniquely named, unassociated test identity."""

import fcntl
import grp
import importlib.util
import os
import pwd
import secrets
import stat
import subprocess
import sys
import uuid


def main():
    name = "msty-raincheck-" + secrets.token_hex(4)
    home = "/home/" + name
    target = "/srv/rain-homes/" + name
    try:
        pwd.getpwnam(name)
        raise RuntimeError("generated test identity already exists")
    except KeyError:
        pass
    if os.path.lexists(home):
        raise RuntimeError("generated test home already exists")
    spec = importlib.util.spec_from_file_location(
        "rain_shared_candidate", "/usr/local/lib/rain-directory/rain-init-candidate.py"
    )
    rain = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rain)
    lockfd = os.open("/var/lib/rain/provision.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    created_user = False
    created_target = False
    uid = gid = None
    with os.fdopen(lockfd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            rain.add_local_user(name, uuid.uuid4())
            created_user = True
            entry = pwd.getpwnam(name)
            uid, gid = entry.pw_uid, entry.pw_gid
            check = subprocess.run(
                [
                    "/usr/bin/setpriv", f"--reuid={uid}", "--regid=64031", f"--groups={gid}",
                    "/usr/bin/python3", "-c",
                    "import os,sys;sys.exit(1 if os.path.lexists(sys.argv[1]) else 0)", target,
                ],
                capture_output=True, timeout=20,
            )
            if check.returncode:
                raise RuntimeError("generated test target already exists or is inaccessible")
            # Mark ownership before the call so a partial helper failure is cleaned up.
            created_target = True
            rain.ensure_shared_home(name)
            if not os.path.islink(home) or os.readlink(home) != target:
                raise RuntimeError("new shared home link is wrong")
            check = subprocess.run(
                [
                    "/usr/bin/setpriv", f"--reuid={uid}", f"--regid={gid}", "--clear-groups",
                    "/usr/bin/python3", "-c",
                    "import os,sys; s=os.stat(sys.argv[1]); sys.exit(0 if s.st_uid==os.getuid() else 1)", home,
                ],
                capture_output=True, timeout=20,
            )
            if check.returncode:
                raise RuntimeError("new user cannot access its shared home")
            print("Future-user account and root-squashed home provisioning passed.")
        finally:
            if os.path.lexists(home):
                info = os.lstat(home)
                if not stat.S_ISLNK(info.st_mode) or os.readlink(home) != target:
                    raise RuntimeError("refusing to remove an unexpected test home")
                os.unlink(home)
            if created_target:
                cleanup = subprocess.run(
                    [
                        "/usr/bin/setpriv", f"--reuid={uid}", "--regid=64031", f"--groups={gid}",
                        "/usr/bin/python3", "-c",
                        "import os,shutil,sys; p=sys.argv[1]; "
                        "s=os.lstat(p) if os.path.lexists(p) else None; "
                        "assert s is None or s.st_uid==os.getuid(); "
                        "shutil.rmtree(p) if s is not None else None",
                        target,
                    ],
                    capture_output=True, timeout=30,
                )
                if cleanup.returncode:
                    raise RuntimeError("could not safely remove the isolated test home")
            if created_user:
                subprocess.run(["/usr/sbin/userdel", "--", name], check=True, capture_output=True, timeout=30)
                try:
                    group = grp.getgrnam(name)
                except KeyError:
                    group = None
                if group:
                    if group.gr_gid != gid or group.gr_mem:
                        raise RuntimeError("refusing to remove an unexpected test group")
                    subprocess.run(["/usr/sbin/groupdel", "--", name], check=True, capture_output=True, timeout=30)
            print("Removed only the isolated test account and home.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Provisioning test failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
