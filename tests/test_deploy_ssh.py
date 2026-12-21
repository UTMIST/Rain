from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import patch

import pytest


preflight = runpy.run_path(str(Path(__file__).resolve().parents[1] / "deploy/check-managed-ssh.py"))


def test_verify_existing_members_and_future_logins():
    policy = """authenticationmethods publickey
pubkeyauthentication yes
authorizedkeysfile /var/lib/rain/keys/%u.pub
authorizedkeyscommand none
trustedusercakeys none
"""
    store = Path("/var/lib/rain/keys")
    with (
        patch("pwd.getpwall", return_value=[SimpleNamespace(pw_name="msty-alice")]),
        patch("subprocess.run") as syntax,
        patch("subprocess.check_output", return_value=policy) as effective,
    ):
        preflight["check_policy"](store)
        syntax.assert_called_once_with(["sshd", "-t"], check=True)
        assert {call.args[0][-1].split(",")[0] for call in effective.call_args_list} == {
            "user=msty-alice", "user=msty-deploy-probe"}
        effective.return_value = policy.replace("%u.pub", "%u.pub .ssh/authorized_keys")
        with pytest.raises(ValueError, match="authorizedkeysfile"):
            preflight["check_policy"](store)


def test_reject_unsafe_parent_without_creating_store(tmp_path):
    parent = tmp_path / "member-writable"
    parent.mkdir()
    parent.chmod(0o777)
    store = parent / "keys"
    with pytest.raises(ValueError, match="key directory"):
        preflight["prepare_store"](store)
    assert not store.exists()
