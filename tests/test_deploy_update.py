"""Exercise the installer against temporary files and simulated host commands."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


DEPLOY = Path(__file__).resolve().parents[1] / "deploy"


def test_update_source_health_and_rollback(tmp_path):
    checkout = tmp_path / "reviewed checkout"
    shutil.copytree(DEPLOY, checkout / "deploy")
    (checkout / ".git").mkdir()
    # Redirect the installer's absolute host paths for this unprivileged test.
    script = (DEPLOY / "deploy.sh").read_text()
    for prefix in ("/etc/", "/usr/local/", "/var/lib/", "/run/"):
        script = script.replace(prefix, str(tmp_path) + prefix)
    script = script.replace("/nix/var/nix/profiles/default/bin:", "")
    script = script.replace("/usr/bin/python3 -I", "check-ssh")
    installer = checkout / "deploy/deploy.sh"
    installer.write_text(script)
    for directory in ("etc/systemd/system", "usr/local/bin", "run", "out", "bin"):
        (tmp_path / directory).mkdir(parents=True)

    commands = {
        "id": "echo 0",
        "getent": "exit 0",
        "hostname": "echo rain-test",
        "check-ssh": 'test ! -e "$HOST/unsafe-ssh"; printf "%s\\n" "$2" > "$HOST/checked-store"',
        "systemd-run": 'printf "%s\\n" "$@"',
        "git": """
            [[ "$1" == -C && "$2" == "$HOST/reviewed checkout" ]]
            shift 2
            case "$1" in
              remote) cat "$HOST/origin" ;;
              fetch) [[ "$3" == refs/heads/reviewed ]]; touch "$HOST/fetched" ;;
              checkout) [[ "$4" == reviewed ]] ;;
              rev-parse) cat "$HOST/revision" ;;
              *) exit 2 ;;
            esac""",
        "nix": 'cp "$HOST/revision" "$HOST/out/rain_test.raw"; echo "$HOST/out"',
        "portablectl": """
            case "$1" in
              is-attached)
                if [[ -e "$HOST/attachment-state" ]]; then
                  state=$(cat "$HOST/attachment-state")
                elif [[ -e "$HOST/attached" ]]; then
                  state=running
                else
                  state=detached
                fi
                echo "$state"
                [[ "$state" != detached ]] ;;
              detach)
                test -e "$HOST/attached"
                rm -f "$HOST/attached" "$HOST/active" ;;
              attach)
                touch "$HOST/attached"
                if grep -qx interrupt "$HOST/var/lib/portables/rain.raw"; then
                  kill -KILL "$PPID"
                fi ;;
              *) exit 2 ;;
            esac""",
        "systemctl": """
            case "$1" in
              start)
                if [[ "$2" == rain-offboard.timer ]]; then
                  if grep -qx bad "$HOST/var/lib/portables/rain.raw"; then exit 1; fi
                  touch "$HOST/active"
                fi ;;
              is-active) test -e "$HOST/active" ;;
              is-enabled) test -e "$HOST/etc/systemd/system/rain-deploy.timer" ;;
              enable|disable|stop|daemon-reload) ;;
              *) exit 2 ;;
            esac""",
    }
    for command, body in commands.items():
        stub = tmp_path / "bin" / command
        stub.write_text(f"#!{shutil.which('bash')}\nset -eu\n" + body + "\n")
        stub.chmod(0o755)

    source = "https://reviewed.example/rain.git"
    config = tmp_path / "etc/rain-deploy.conf"
    image = tmp_path / "var/lib/portables/rain.raw"
    marker = tmp_path / "var/lib/rain/deployed-commit"
    config_env = tmp_path / "etc/misty-slurm-sync/sync.env"
    key_store_config = tmp_path / "var/lib/rain/portable-key-store"
    image_keys_dir = tmp_path / "var/lib/rain/keys"
    offboard_host = tmp_path / "usr/local/bin/rain-offboard"
    drop_ins = [tmp_path / f"etc/systemd/system/{unit}.d/50-{unit}-key-store.conf"
                for unit in ("rain-registration@.service", "rain-offboard.service")]
    installed = tmp_path / "usr/local/bin/rain-deploy"
    origin = tmp_path / "origin"
    revision = tmp_path / "revision"
    active = tmp_path / "active"
    origin.write_text(source)
    revision.write_text("old\n")

    def run(*args, **env):
        return subprocess.run(
            ["bash", *args], capture_output=True, text=True,
            env={**os.environ, "HOST": str(tmp_path),
                 "PATH": f"{tmp_path}/bin:{os.environ['PATH']}", **env})

    result = run(installer, REPO_URL=source, REPO_BRANCH="reviewed", SRC_DIR=str(checkout))
    assert result.returncode == 0, result.stderr
    assert config.stat().st_mode & 0o777 == 0o600
    assert os.access(tmp_path / "usr/local/bin/rain", os.X_OK)
    assert image_keys_dir.is_dir()
    assert key_store_config.read_text().strip() == str(image_keys_dir)
    assert all("BindPaths=" not in drop_in.read_text() for drop_in in drop_ins)

    # A detached image has a nonzero is-attached exit status, but is recoverable.
    (tmp_path / "attached").unlink()
    active.unlink()
    result = run(installed, "--auto")
    assert result.returncode == 0, result.stderr
    assert active.exists()

    # Every attached state should take the up-to-date fast path.
    for state in ("attached", "attached-runtime", "enabled", "enabled-runtime", "running", "running-runtime"):
        (tmp_path / "attachment-state").write_text(state)
        result = run(installed, "--auto")
        assert result.returncode == 0, result.stderr
        assert "nothing to do" in result.stdout
    (tmp_path / "attachment-state").unlink()

    keys_dir = tmp_path / "srv/rain-keys"
    config_env.write_text(f'RAIN_KEYS_DIR="{keys_dir}/"\n')
    revision.write_text("bad\n")
    result = run(installed, "--auto")
    assert result.returncode != 0 and "Restoring" in result.stderr
    assert image.read_text() == marker.read_text() == "old\n"
    assert active.exists()
    assert key_store_config.read_text().strip() == str(image_keys_dir)
    assert all("BindPaths=" not in drop_in.read_text() for drop_in in drop_ins)

    revision.write_text("new\n")
    (tmp_path / "unsafe-ssh").touch()
    assert run(installed, "--auto").returncode != 0
    assert image.read_text() == "old\n" and active.exists()
    (tmp_path / "unsafe-ssh").unlink()
    result = run(installed, "--auto")
    assert result.returncode == 0, result.stderr
    assert image.read_text() == marker.read_text() == "new\n"
    assert (tmp_path / "checked-store").read_text().strip() == str(keys_dir)
    assert key_store_config.read_text().strip() == str(keys_dir)
    binding = f"BindPaths={keys_dir}:{image_keys_dir}:norbind"
    for drop_in in drop_ins:
        assert drop_in.read_text().splitlines() == [
            "[Unit]", f"RequiresMountsFor={keys_dir}", "[Service]",
            "UnsetEnvironment=RAIN_KEYS_DIR", binding,
        ]
    wrapper = offboard_host.read_text().replace("/var/lib/", f"{tmp_path}/var/lib/")
    result = run("-c", wrapper)
    assert result.returncode == 0, result.stderr
    assert binding in result.stdout.splitlines()
    assert "UnsetEnvironment=RAIN_KEYS_DIR" in result.stdout.splitlines()

    active.unlink()
    result = run(installed, "--auto")
    assert result.returncode == 0, result.stderr
    assert active.exists()

    config_env.write_text("")
    revision.write_text("interrupt\n")
    assert run(installed, "--auto").returncode < 0
    assert key_store_config.read_text().strip() == str(image_keys_dir)
    origin.write_text("https://different.example/rain.git")
    (tmp_path / "fetched").unlink()
    assert run(installed, "--auto").returncode != 0
    assert not (tmp_path / "fetched").exists()
    assert image.read_text() == marker.read_text() == "new\n"
    assert active.exists()
    assert key_store_config.read_text().strip() == str(keys_dir)
    assert all(binding in drop_in.read_text().splitlines() for drop_in in drop_ins)


@pytest.mark.parametrize(("state", "status", "expected"), [
    ("attached", 0, "attached"),
    ("attached-runtime", 0, "attached"),
    ("enabled", 0, "attached"),
    ("enabled-runtime", 0, "attached"),
    ("running", 0, "attached"),
    ("running-runtime", 0, "attached"),
    ("detached", 1, "detached"),
    ("detached", 0, None),
    ("running", 1, None),
    ("unknown", 0, None),
    ("", 1, None),
])
def test_attachment_state_checks_output_and_exit_status(tmp_path, state, status, expected):
    script = (DEPLOY / "deploy.sh").read_text()
    function = script.split("attachment_state() {", 1)[1].split("\ndetach_image() {", 1)[0]
    portablectl = tmp_path / "portablectl"
    portablectl.write_text(f"#!{shutil.which('bash')}\nprintf '%s\\n' \"$STATE\"\nexit \"$STATUS\"\n")
    portablectl.chmod(0o755)
    result = subprocess.run(
        ["bash", "-c", f'IMAGE_TARGET=/image.raw\nattachment_state() {{{function}\nattachment_state'],
        capture_output=True, text=True,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "STATE": state, "STATUS": str(status)},
    )
    if expected is None:
        assert result.returncode != 0
        assert "Could not determine attachment state" in result.stderr
    else:
        assert result.returncode == 0
        assert result.stdout.strip() == expected


def test_host_rain_command_runs_only_member_commands(tmp_path):
    stub = tmp_path / "systemd-run"
    stub.write_text(f"#!{shutil.which('bash')}\n"
                    'if [[ "$1" == --help ]]; then echo "$SYSTEMD_HELP"; exit; fi\n'
                    "printf '%s\\n' \"$@\" > \"$CALLED\"\n")
    stub.chmod(0o755)
    called = tmp_path / "called"
    store = tmp_path / "var/lib/rain/portable-key-store"
    store.parent.mkdir(parents=True)
    store.write_text("/var/lib/rain/keys\n")
    wrapper = (DEPLOY / "rain-admin-host").read_text().replace(
        "KEY_STORE_CONFIG=/var/lib/", f"KEY_STORE_CONFIG={tmp_path}/var/lib/")

    def run(*args, help_text="  --pipe  Use pipes"):
        return subprocess.run(
            ["bash", "-c", wrapper, "rain", *args], capture_output=True, text=True,
            env={**os.environ, "CALLED": str(called), "SUDO_USER": "mod", "SYSTEMD_HELP": help_text,
                 "PATH": f"{tmp_path}:{os.environ['PATH']}"})

    result = run("ban", "msty-alice", "--reason", "two words")
    assert result.returncode == 0, result.stderr
    args = called.read_text().splitlines()
    assert args[-5:] == ["/opt/rain/bin/rain-sync", "ban", "msty-alice", "--reason", "two words"]
    assert "--setenv=SUDO_USER=mod" in args
    assert "UnsetEnvironment=RAIN_KEYS_DIR" in args
    assert not any(arg.startswith("BindPaths=") and "keys" in arg for arg in args)

    # systemd would expand these from sync.env. Older systemd needs each $ doubled.
    reason = "ran ${XMRIG}; used $KEY and $"
    assert run("ban", "msty-alice", "--reason", reason).returncode == 0
    args = called.read_text().splitlines()
    assert args[-1] == "ran $${XMRIG}; used $$KEY and $$" and "--expand-environment=no" not in args
    newer = "  --expand-environment=BOOL  Control expansion"
    assert run("ban", "msty-alice", "--reason", reason, help_text=newer).returncode == 0
    args = called.read_text().splitlines()
    assert args[-1] == reason and "--expand-environment=no" in args

    # A custom store is mounted where the image expects the keys.
    store.write_text("/srv/rain-keys\n")
    assert run("unban", "msty-alice").returncode == 0
    assert "BindPaths=/srv/rain-keys:/var/lib/rain/keys:norbind" in called.read_text().splitlines()
    store.write_text("/srv/rain keys; echo\n")
    called.unlink()
    assert run("kick", "msty-alice", "--reason", "x").returncode == 1

    # Without a member command the image's entry point is the sync daemon.
    for args in ((), ("--once",), ("web",)):
        result = run(*args)
        assert result.returncode == 2 and "usage: rain" in result.stderr
    assert not called.exists()
