from unittest.mock import Mock
from uuid import uuid4

from fastapi import HTTPException
import pytest

import rain
from rain import admin, offboard


@pytest.fixture
def accounts(tmp_path, monkeypatch):
    people = {uuid4(): "msty-test", uuid4(): "msty-other"}
    monkeypatch.setattr(offboard, "managed_logins", lambda: people)
    monkeypatch.setattr(offboard, "STATE", tmp_path / "observations")
    monkeypatch.setattr(rain, "REVOKED_DIR", tmp_path / "revoked")
    monkeypatch.setattr(rain, "PROVISION_LOCK", tmp_path / "lock")
    revoke = Mock()
    monkeypatch.setattr(offboard, "revoke", revoke)
    return people, revoke


def test_requires_two_fresh_observations_and_is_idempotent(accounts):
    people, revoke = accounts
    person = next(iter(people))
    access = Mock()
    access.eligibility.side_effect = lambda p: Mock(active=p != person)
    for moment in [100, 101, 399]:
        offboard.reconcile(access, apply=True, now=moment)
        revoke.assert_not_called()
    for moment in [400, 800]:
        offboard.reconcile(access, apply=True, now=moment)
    revoke.assert_called_once_with(access, person, people[person])


def test_outages_and_mass_changes_do_not_disable_members(accounts):
    people, revoke = accounts
    access = Mock()
    access.eligibility.return_value.active = False
    for moment in [100, 500]:
        offboard.reconcile(access, apply=True, now=moment)
    revoke.assert_not_called()
    access.eligibility.side_effect = [Mock(active=False), HTTPException(503, "unavailable")]
    with pytest.raises(HTTPException):
        offboard.reconcile(access, apply=True, now=1000)
    revoke.assert_not_called()
    access.eligibility.side_effect = None
    person = next(iter(people))
    offboard.reconcile(access, apply=True, approved=person)
    revoke.assert_called_once_with(access, person, people[person])


def test_revoke_removes_legacy_accounts_on_the_same_cluster(tmp_path, monkeypatch):
    monkeypatch.setattr(rain, "REVOKED_DIR", tmp_path)
    access = Mock(keys_dir=tmp_path, target={"account": "prod", "cluster": "rain"})
    key = tmp_path / "msty-test.pub"
    key.write_text("example")
    command = Mock(side_effect=["", "prod\nstaging\n", "None\n", "", "", ""])
    monkeypatch.setattr(rain, "run", command)
    offboard.revoke(access, uuid4(), "msty-test")
    removed = [args for args, _ in command.call_args_list if "delete" in args]
    assert [args[-1] for args in removed] == ["Account=prod", "Account=staging"]
    assert all("Name=msty-test" in args and "Cluster=rain" in args for args in removed)
    assert not key.exists()


def test_a_failing_step_does_not_hold_back_the_others(monkeypatch, capsys):
    access = Mock(bans=True)
    lift, sync = Mock(), Mock()
    monkeypatch.setattr(offboard, "configured_registration", lambda: access)
    monkeypatch.setattr(offboard, "reconcile", Mock(side_effect=rain.SyncError("slurmdbd is down")))
    monkeypatch.setattr(admin, "lift_expired", lift)
    monkeypatch.setattr(admin, "sync_bans", sync)
    monkeypatch.setattr("sys.argv", ["rain-offboard", "--apply"])
    assert offboard.main() == 1
    assert "slurmdbd is down" in capsys.readouterr().err
    lift.assert_called_once_with()
    sync.assert_called_once_with(access, apply=True)
    # Without --apply the ban sync only reports. Without bans enabled it never runs.
    monkeypatch.setattr("sys.argv", ["rain-offboard"])
    offboard.main()
    sync.assert_called_with(access, apply=False)
    access.bans = False
    offboard.main()
    assert sync.call_count == 2 and lift.call_count == 1
