import os
from pathlib import Path
import subprocess
import venv

import pytest


MIGRATE_SCRIPT = Path(__file__).resolve().parent.parent / "deploy" / "migrate-managed-ssh-keys.sh"
DEPLOY_SCRIPT = Path(__file__).resolve().parent.parent / "deploy" / "deploy.sh"


def _write_fake_sshd(bin_dir: Path, *, fail_validate: bool = False, wrong_effective: bool = False) -> Path:
    sshd = bin_dir / "sshd"
    sshd.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
if [[ "${{1:-}}" == "-t" ]]; then
  if [[ "{1 if fail_validate else 0}" == "1" ]]; then
    echo "simulated sshd syntax error" >&2
    exit 1
  fi
  exit 0
fi
if [[ "${{1:-}}" == "-T" ]]; then
  if [[ "{1 if wrong_effective else 0}" == "1" ]]; then
    echo "authorizedkeysfile .ssh/authorized_keys"
  else
    echo "authorizedkeysfile ${{FAKE_EXPECTED_AUTH_FILE}}"
  fi
  exit 0
fi
exit 0
""",
        encoding="utf-8",
    )
    sshd.chmod(0o755)
    return sshd


def _base_env(tmp_path: Path, sshd_bin: Path, keys_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "INSTALL_DIR": str(tmp_path / "install"),
            "CONFIG_DIR": str(tmp_path / "config"),
            "STATE_DIR": str(tmp_path / "state"),
            "KEYS_DIR": str(keys_dir),
            "SSHD_CONFIG": str(tmp_path / "sshd_config"),
            "SSHD_BIN": str(sshd_bin),
            "NO_SSHD_RELOAD": "1",
            "PASSWD_FILE": str(tmp_path / "passwd"),
            "HOME_BASE": str(tmp_path / "home"),
            "FAKE_EXPECTED_AUTH_FILE": f"{keys_dir}/%u.pub",
        }
    )
    return env


def test_migration_runs_once_and_is_idempotent(tmp_path):
    sshd = _write_fake_sshd(tmp_path)
    keys_dir = tmp_path / "keys"
    keys_dir.mkdir(mode=0o700)
    existing_pub = keys_dir / "msty-alice.pub"
    existing_pub.write_text("ssh-ed25519 AAAA alice@laptop\n", encoding="utf-8")
    existing_pub.chmod(0o600)

    sshd_config = tmp_path / "sshd_config"
    sshd_config.write_text("Port 22\nPubkeyAuthentication yes\n", encoding="utf-8")

    passwd = tmp_path / "passwd"
    passwd.write_text("msty-bob:x:30001:30001:misty-staging=1:/home/msty-bob:/bin/bash\n", encoding="utf-8")
    bob_ssh = tmp_path / "home" / "msty-bob" / ".ssh"
    bob_ssh.mkdir(parents=True)
    (bob_ssh / "authorized_keys").write_text("ssh-ed25519 AAAA bob@laptop\n", encoding="utf-8")

    # Older Rain kept the most recent public key centrally and both at home.
    with passwd.open("a") as logins:
        logins.write("msty-alice:x:30002:30002::/home/msty-alice:/bin/bash\n")
    alice_ssh = tmp_path / "home" / "msty-alice" / ".ssh"
    alice_ssh.mkdir(parents=True)
    alice_ssh.joinpath("authorized_keys").write_text(
        existing_pub.read_text() + "ssh-ed25519 BBBB alice@desktop\n"
    )

    env = _base_env(tmp_path, sshd, keys_dir)

    # Initially --check reports migration needed (exit 10).
    check1 = subprocess.run(["bash", str(MIGRATE_SCRIPT), "--check"], env=env, capture_output=True, text=True)
    assert check1.returncode == 10

    # First --apply performs migration, normalizes permissions, warns about home-only user, writes marker.
    apply1 = subprocess.run(["bash", str(MIGRATE_SCRIPT), "--apply"], env=env, capture_output=True, text=True)
    assert apply1.returncode == 0, apply1.stderr
    assert "WARNING: msty-bob has" in apply1.stderr
    assert "WARNING: msty-alice has" in apply1.stderr
    assert existing_pub.read_text() == "ssh-ed25519 AAAA alice@laptop\n"
    assert not (keys_dir / "msty-bob.pub").exists()  # Never bulk-import home files
    assert (keys_dir.stat().st_mode & 0o777) == 0o755
    assert (existing_pub.stat().st_mode & 0o777) == 0o644

    updated_cfg = sshd_config.read_text(encoding="utf-8")
    assert updated_cfg.count("# BEGIN rain managed-ssh-keys") == 1
    assert f"AuthorizedKeysFile {keys_dir}/%u.pub" in updated_cfg
    backups = list(tmp_path.glob("sshd_config.bak.rain-*"))
    assert len(backups) == 1

    # Now --check reports up-to-date (exit 0).
    check2 = subprocess.run(["bash", str(MIGRATE_SCRIPT), "--check"], env=env, capture_output=True, text=True)
    assert check2.returncode == 0

    # Second --apply is a complete no-op: no duplicate Match blocks, no extra backups.
    apply2 = subprocess.run(["bash", str(MIGRATE_SCRIPT), "--apply"], env=env, capture_output=True, text=True)
    assert apply2.returncode == 0
    assert "already applied" in apply2.stdout
    assert sshd_config.read_text(encoding="utf-8") == updated_cfg
    assert len(list(tmp_path.glob("sshd_config.bak.rain-*"))) == 1


@pytest.mark.parametrize("unsafe_path", ["directory", "key"])
def test_migration_refuses_untrusted_store_before_changing_permissions(tmp_path, unsafe_path):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "msty-alice.pub"
    key.write_text("ssh-ed25519 AAAA laptop\n")
    key.chmod(0o600)
    path, mode = (keys, 0o777) if unsafe_path == "directory" else (key, 0o660)
    path.chmod(mode)
    config = tmp_path / "sshd_config"
    config.write_text("Port 22\n")
    env = _base_env(tmp_path, _write_fake_sshd(tmp_path), keys)
    for action in ("--check", "--apply"):
        result = subprocess.run(["bash", MIGRATE_SCRIPT, action], env=env, capture_output=True, text=True)
        assert result.returncode == 1
        assert "unsafe owner or permissions" in result.stderr
        assert path.stat().st_mode & 0o777 == mode
        assert config.read_text() == "Port 22\n"
        assert not (tmp_path / "state" / "migrations").exists()


def test_preconfigured_sshd_records_marker_without_duplicating_block(tmp_path):
    sshd = _write_fake_sshd(tmp_path)
    keys_dir = tmp_path / "keys"
    sshd_config = tmp_path / "sshd_config"
    original = (
        "Port 22\n"
        "Match User msty-*\n"
        "    PubkeyAuthentication yes\n"
        f"    AuthorizedKeysFile {keys_dir}/%u.pub\n"
    )
    sshd_config.write_text(original, encoding="utf-8")
    env = _base_env(tmp_path, sshd, keys_dir)

    res = subprocess.run(["bash", str(MIGRATE_SCRIPT), "--apply"], env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert sshd_config.read_text(encoding="utf-8") == original
    assert (tmp_path / "state" / "migrations" / "001-managed-ssh-keys.done").is_file()


def test_conflicting_match_block_aborts_without_modifying_sshd_config(tmp_path):
    sshd = _write_fake_sshd(tmp_path)
    keys_dir = tmp_path / "keys"
    sshd_config = tmp_path / "sshd_config"
    original = "Match User msty-*\n    AuthorizedKeysFile /some/other/path/%u\n"
    sshd_config.write_text(original, encoding="utf-8")
    env = _base_env(tmp_path, sshd, keys_dir)

    res = subprocess.run(["bash", str(MIGRATE_SCRIPT), "--apply"], env=env, capture_output=True, text=True)
    assert res.returncode != 0
    assert "already contains a 'Match User msty-*' block" in res.stderr
    assert sshd_config.read_text(encoding="utf-8") == original


def test_rollback_when_effective_sshd_check_fails(tmp_path):
    sshd = _write_fake_sshd(tmp_path, wrong_effective=True)
    keys_dir = tmp_path / "keys"
    sshd_config = tmp_path / "sshd_config"
    original = "Port 22\n"
    sshd_config.write_text(original, encoding="utf-8")
    env = _base_env(tmp_path, sshd, keys_dir)

    res = subprocess.run(["bash", str(MIGRATE_SCRIPT), "--apply"], env=env, capture_output=True, text=True)
    assert res.returncode != 0
    assert "restoring" in res.stderr
    assert sshd_config.read_text(encoding="utf-8") == original
    assert not (tmp_path / "state" / "migrations" / "001-managed-ssh-keys.done").exists()


def test_legacy_installed_rain_triggers_check_exit_10(tmp_path):
    sshd = _write_fake_sshd(tmp_path)
    keys_dir = tmp_path / "keys"
    keys_dir.mkdir(mode=0o755)
    sshd_config = tmp_path / "sshd_config"
    sshd_config.write_text("# BEGIN rain managed-ssh-keys\n", encoding="utf-8")
    marker_dir = tmp_path / "state" / "migrations"
    marker_dir.mkdir(parents=True)
    (marker_dir / "001-managed-ssh-keys.done").write_text("migration=001-managed-ssh-keys\n", encoding="utf-8")

    install_venv = tmp_path / "install" / "venv"
    venv.EnvBuilder(symlinks=True).create(install_venv)
    python = install_venv / "bin" / "python"
    site_pkg = Path(subprocess.check_output(
        [python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"], text=True
    ).strip())
    (site_pkg / "rain").mkdir()
    (site_pkg / "rain" / "__init__.py").write_text("def install_authorized_key(): pass\n")

    env = _base_env(tmp_path, sshd, keys_dir)
    check_legacy = subprocess.run(["bash", str(MIGRATE_SCRIPT), "--check"], env=env, capture_output=True, text=True)
    assert check_legacy.returncode == 10

    # Replace legacy rain package with new version without install_authorized_key.
    (site_pkg / "rain" / "__init__.py").write_text("def save_ssh_key(): pass\n", encoding="utf-8")
    check_new = subprocess.run(["bash", str(MIGRATE_SCRIPT), "--check"], env=env, capture_output=True, text=True)
    assert check_new.returncode == 0


def test_deploy_and_migration_scripts_pass_bash_syntax_check():
    for script in (DEPLOY_SCRIPT, MIGRATE_SCRIPT):
        res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
