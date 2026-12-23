from datetime import datetime, timezone
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

from fastapi import HTTPException
import pytest

import rain
from rain import admin, offboard

ALICE = UUID("550e8400-e29b-41d4-a716-446655440000")
BOB = UUID("550e8400-e29b-41d4-a716-446655440001")
NOW = 1_800_000_000


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setattr(rain, "REVOKED_DIR", tmp_path / "revoked")
    monkeypatch.setattr(rain, "MEMBERS_DIR", tmp_path / "members")
    monkeypatch.setattr(rain, "PROVISION_LOCK", tmp_path / "provision.lock")
    monkeypatch.setattr(offboard, "STATE", tmp_path / "offboarding")
    monkeypatch.setattr(admin, "AUDIT_LOG", tmp_path / "audit.log")
    (tmp_path / "offboarding").mkdir()
    logins = {ALICE: "msty-alice", BOB: "msty-bob"}
    steps = Mock()  # Records the order of the three enforcement steps.
    with (
        patch.object(offboard, "managed_logins", return_value=logins),
        patch.object(offboard, "lock_out", steps.lock_out),
        patch.object(offboard, "remove_associations", steps.remove_associations),
        patch.object(admin, "kick", steps.kick),
        patch.object(rain, "run", return_value="") as run,
    ):
        rain.record_member(ALICE, "msty-alice", "Alice@Example.org", "Alice A", now=NOW)
        yield SimpleNamespace(path=tmp_path, steps=steps, lock_out=steps.lock_out, kick=steps.kick,
                              remove_associations=steps.remove_associations, run=run)


def audit(host):
    return [json.loads(line) for line in (host.path / "audit.log").read_text().splitlines()]


def test_lookup_by_login_uuid_or_email(host):
    for query in ("msty-alice", str(ALICE), "alice@example.org"):
        assert admin.find(query)["name"] == "Alice A"
    assert admin.find("msty-bob")["email"] == ""
    with pytest.raises(rain.SyncError):
        admin.find("nobody@example.org")


def test_registering_again_keeps_the_known_email(host):
    rain.record_member(ALICE, "msty-alice", None, "", now=NOW + 60)
    record = rain.read_member(ALICE)
    assert (record["email"], record["first_registered"], record["last_registered"]) == (
        "Alice@Example.org", NOW, NOW + 60)


def test_ban_blocks_registration_and_removes_access(host):
    member = admin.find("msty-alice")
    admin.ban(member, "mining", "mod", keys_dir="/keys", cluster="rain", now=NOW)
    assert admin.find("msty-alice")["state"] == "banned"

    entries = audit(host)
    assert [entry["action"] for entry in entries] == ["ban-attempt", "ban"]
    access, login = host.lock_out.call_args.args
    assert (access.keys_dir, access.target, login) == ("/keys", {"cluster": "rain"}, "msty-alice")
    # Slurm keeps an association that still has jobs, so jobs are cancelled before it is removed.
    assert [step[0] for step in host.steps.mock_calls] == ["lock_out", "kick", "remove_associations"]
    host.kick.assert_called_once_with("msty-alice")
    assert audit(host)[-1]["reason"] == "mining"
    with patch.object(rain, "pwd"), pytest.raises(rain.UserConflict, match="revoked"):
        rain.SlurmAccount.provision(SimpleNamespace(), ALICE)


def test_ban_is_recorded_even_if_cleanup_fails(host):
    host.remove_associations.side_effect = rain.SyncError("slurmdbd is down")
    with pytest.raises(rain.SyncError):
        admin.ban(admin.find("msty-alice"), "abuse", "mod", keys_dir="/keys", cluster="rain")
    assert admin.find("msty-alice")["state"] == "banned"
    assert [entry["action"] for entry in audit(host)] == ["ban-attempt", "ban-failed"]
    assert audit(host)[-1]["error"] == "slurmdbd is down"


def test_ban_enforces_even_if_audit_fails(host):
    with patch.object(admin, "audit", side_effect=OSError("disk full")):
        with pytest.raises(OSError, match="disk full"):
            admin.ban(admin.find("msty-alice"), "abuse", "mod",
                      keys_dir="/keys", cluster="rain", now=NOW)
    host.lock_out.assert_called_once()
    host.kick.assert_called_once_with("msty-alice")
    assert admin.marker(ALICE)["enforced"] is True


def test_failed_audit_does_not_repeat_enforced_misty_ban(host):
    access = misty({ALICE: {"reason": "mining"}})
    with patch.object(admin, "audit", side_effect=OSError("disk full")):
        with pytest.raises(rain.SyncError, match="disk full"):
            admin.sync_bans(access, apply=True)
    host.lock_out.assert_called_once()
    host.kick.assert_called_once_with("msty-alice")
    assert admin.marker(ALICE)["enforced"] is True
    admin.sync_bans(access, apply=True)
    host.lock_out.assert_called_once()
    host.kick.assert_called_once_with("msty-alice")


def test_unban_restores_the_login(host):
    admin.ban(admin.find("msty-alice"), "abuse", "mod", keys_dir="/keys", cluster="rain")
    assert admin.unban(admin.find("msty-alice"), "mod") is True
    host.run.assert_called_with("/usr/bin/chage", "--expiredate", "-1", "--", "msty-alice")
    assert admin.find("msty-alice")["state"] == "active"
    assert [entry["action"] for entry in audit(host)] == ["ban-attempt", "ban", "unban"]


def offboard_alice(host):
    """Misty retires Alice and the offboarding run completes."""
    access = misty({})
    access.eligibility.side_effect = lambda person: SimpleNamespace(active=person != ALICE)
    offboard.reconcile(access, apply=True, approved=ALICE, now=NOW)
    assert (host.path / "offboarding" / f"{ALICE}.done").exists()
    host.run.reset_mock()


def assert_still_offboarded(host):
    assert admin.find("msty-alice")["state"] == "offboarded"
    assert (host.path / "offboarding" / f"{ALICE}.done").exists()
    assert not [call for call in host.run.call_args_list if call.args[0] == "/usr/bin/chage"]


def test_a_misty_ban_ending_leaves_an_offboarding_in_place(host):
    admin.sync_bans(misty({ALICE: {"reason": "mining"}}), apply=True)
    offboard_alice(host)
    assert admin.find("msty-alice")["state"] == "banned, offboarded"
    admin.sync_bans(misty({}), apply=True)
    assert_still_offboarded(host)
    admin.sync_bans(misty({}), apply=True)  # The offboarding marker is not Misty's ban to lift again.
    assert_still_offboarded(host)
    assert audit(host)[-1] == {**audit(host)[-1], "action": "unban", "actor": "misty", "offboarded": True}


def test_a_timed_ban_ending_leaves_an_offboarding_in_place(host):
    admin.ban(admin.find("msty-alice"), "cooldown", "mod", until=NOW + 3600, keys_dir="/keys", cluster="rain")
    offboard_alice(host)
    admin.lift_expired(now=NOW + 3600)
    assert_still_offboarded(host)


def test_banning_an_offboarded_member_does_not_let_unban_readmit_them(host, capsys):
    offboard_alice(host)
    assert admin.main(["ban", "msty-alice", "--reason", "abuse", "--by", "mod"]) == 0
    assert admin.main(["unban", "msty-alice", "--by", "mod"]) == 0
    assert "stay locked out" in capsys.readouterr().out
    assert_still_offboarded(host)
    assert admin.main(["unban", "msty-alice", "--by", "mod", "--force"]) == 0
    assert "can register a key again" in capsys.readouterr().out
    assert admin.find("msty-alice")["state"] == "active"
    assert not (host.path / "offboarding" / f"{ALICE}.done").exists()


def fail_to_offboard_alice(host):
    """Misty retires Alice, and the offboarding run fails at the Slurm step."""
    access = misty({})
    access.eligibility.side_effect = lambda person: SimpleNamespace(active=person != ALICE)
    host.remove_associations.side_effect = rain.SyncError("slurmdbd is down")
    with pytest.raises(rain.SyncError):
        offboard.reconcile(access, apply=True, approved=ALICE, now=NOW)
    host.remove_associations.side_effect = None
    assert not (host.path / "offboarding" / f"{ALICE}.done").exists()
    host.run.reset_mock()
    return access


def assert_offboarding_still_pending(host, access):
    assert admin.find("msty-alice")["state"] == "offboarded"
    assert not [call for call in host.run.call_args_list if call.args[0] == "/usr/bin/chage"]
    offboard.reconcile(access, apply=True, approved=ALICE, now=NOW + 300)  # The next run finishes it.
    assert_still_offboarded(host)


def test_an_unfinished_offboarding_survives_an_unban(host, capsys):
    assert admin.main(["ban", "msty-alice", "--reason", "abuse", "--by", "mod"]) == 0
    access = fail_to_offboard_alice(host)
    assert admin.find("msty-alice")["state"] == "banned, offboarded"
    assert admin.main(["unban", "msty-alice", "--by", "mod"]) == 0
    assert "stay locked out" in capsys.readouterr().out
    assert_offboarding_still_pending(host, access)


def test_an_unfinished_offboarding_survives_a_timed_ban_ending(host):
    admin.ban(admin.find("msty-alice"), "cooldown", "mod", until=NOW + 3600, keys_dir="/keys", cluster="rain")
    access = fail_to_offboard_alice(host)
    admin.lift_expired(now=NOW + 3600)
    assert_offboarding_still_pending(host, access)


def test_an_unfinished_offboarding_survives_a_misty_ban_changing_and_ending(host):
    admin.sync_bans(misty({ALICE: {"reason": "mining"}}), apply=True)
    access = fail_to_offboard_alice(host)
    admin.sync_bans(misty({ALICE: {"reason": "mining and sharing"}}), apply=True)
    assert admin.find("msty-alice")["state"] == "banned, offboarded"
    admin.sync_bans(misty({}), apply=True)
    assert_offboarding_still_pending(host, access)


def test_a_ban_over_an_unfinished_offboarding_does_not_let_unban_readmit_them(host):
    access = fail_to_offboard_alice(host)
    admin.ban(admin.find("msty-alice"), "abuse", "mod", keys_dir="/keys", cluster="rain")
    assert admin.unban(admin.find("msty-alice"), "mod") is False
    assert_offboarding_still_pending(host, access)
    assert admin.unban(admin.find("msty-alice"), "mod", force=True) is True
    assert admin.find("msty-alice")["state"] == "active"


def test_unban_does_not_readmit_someone_misty_offboarded(host):
    (host.path / "revoked").mkdir()
    (host.path / "revoked" / str(BOB)).touch()
    member = admin.find("msty-bob")
    assert member["state"] == "offboarded"
    with pytest.raises(rain.SyncError, match="Misty"):
        admin.unban(member, "mod")
    admin.unban(member, "mod", force=True)
    assert admin.find("msty-bob")["state"] == "active"


def test_only_expired_suspensions_are_lifted(host):
    admin.ban(admin.find("msty-alice"), "cooldown", "mod", until=NOW + 3600, keys_dir="/keys", cluster="rain")
    admin.ban(admin.find("msty-bob"), "abuse", "mod", keys_dir="/keys", cluster="rain")
    admin.lift_expired(now=NOW + 3599)
    assert admin.find("msty-alice")["state"].startswith("banned until")
    admin.lift_expired(now=NOW + 3600)
    assert admin.find("msty-alice")["state"] == "active"
    assert admin.find("msty-bob")["state"] == "banned"


def test_kick_cancels_jobs_and_refuses_other_accounts():
    with patch.object(rain, "run") as run, patch.object(admin, "attempt", return_value=1) as attempt:
        admin.kick("msty-alice")
        run.assert_called_once_with(admin.SCANCEL, "--user", "msty-alice")
        assert [call.args[0] for call in attempt.call_args_list] == [
            "/usr/bin/loginctl", "/usr/bin/pkill", "/usr/bin/pgrep"]
        with pytest.raises(rain.SyncError):
            admin.kick("utmist")
    with patch.object(rain, "run"), patch.object(admin, "attempt", return_value=0):
        with pytest.raises(rain.SyncError, match="still has running"):
            admin.kick("msty-alice")
    with patch.object(rain, "run"), patch.object(admin, "attempt", side_effect=[0, 0, 2]):
        with pytest.raises(rain.SyncError, match="could not verify"):
            admin.kick("msty-alice")


def test_usage_totals_hours_per_member():
    lines = "msty-alice|3600|billing=4,cpu=4,gres/gpu=1,mem=8G,node=1\nmsty-alice|1800|cpu=2,mem=4G\n|10|\n"
    with patch.object(rain, "run", return_value=lines):
        assert admin.usage("now-30days") == {"msty-alice": {"jobs": 2, "cpu": 5.0, "gpu": 1.0, "tt": 0.0}}


def test_command_line_reports_unknown_members(host, capsys):
    assert admin.main(["ban", "msty-nobody", "--reason", "x"]) == 1
    assert "0 managed members" in capsys.readouterr().err
    assert admin.main(["members"]) == 0
    assert "msty-alice  active  Alice@Example.org" in capsys.readouterr().out


def misty(bans):
    """A registration whose gateway reports these people as banned."""
    access = Mock(keys_dir="/keys", target={"cluster": "rain"})
    access.compute_access.side_effect = lambda person: SimpleNamespace(
        banned=UUID(person) in bans, **{"reason": None, "expires_at": None, **bans.get(UUID(person), {})})
    return access


def test_misty_bans_are_applied_once_and_lifted_only_by_misty(host, capsys):
    ends = datetime.fromtimestamp(NOW, timezone.utc)
    access = misty({ALICE: {"reason": "mining", "expires_at": ends}})
    admin.sync_bans(access)
    assert "msty-alice: pending, banned by Misty: mining" in capsys.readouterr().out
    assert admin.find("msty-alice")["state"] == "active"
    for _ in range(2):
        admin.sync_bans(access, apply=True)
    host.lock_out.assert_called_once()
    host.kick.assert_called_once_with("msty-alice")
    record = admin.marker(ALICE)
    assert (record["actor"], record["reason"], record["until"], record["enforced"]) == (
        "misty", "mining", NOW, True)
    assert admin.find("msty-bob")["state"] == "active"
    # Misty decides when its ban ends, including one whose expiry has passed here.
    admin.lift_expired(now=NOW + 1)
    assert admin.find("msty-alice")["state"].startswith("banned until")
    admin.sync_bans(misty({ALICE: {"reason": "shared account"}}), apply=True)
    assert admin.find("msty-alice")["reason"] == "shared account"
    admin.sync_bans(misty({}), apply=True)
    assert admin.find("msty-alice")["state"] == "active"
    assert [(entry["action"], entry["actor"]) for entry in audit(host)] == [
        ("ban-attempt", "misty"), ("ban", "misty"), ("ban-attempt", "misty"),
        ("ban", "misty"), ("unban", "misty")]


def test_misty_bans_leave_host_bans_and_offboarding_alone(host):
    admin.ban(admin.find("msty-alice"), "abuse", "mod", keys_dir="/keys", cluster="rain")
    (host.path / "revoked" / str(BOB)).touch()
    for bans in ({}, {ALICE: {"reason": "mining"}, BOB: {"reason": "mining"}}):
        admin.sync_bans(misty(bans), apply=True)
        assert admin.marker(ALICE)["actor"] == "mod"
        assert admin.find("msty-bob")["state"] == "offboarded"
    with pytest.raises(SystemExit):
        admin.main(["ban", "msty-alice", "--reason", "x", "--by", "misty"])


def test_misty_finishes_a_host_ban_that_failed_part_way(host):
    host.remove_associations.side_effect = rain.SyncError("slurmdbd is down")
    assert admin.main(["ban", "msty-alice", "--reason", "abuse", "--by", "mod"]) == 1
    host.remove_associations.side_effect = None
    host.steps.reset_mock()
    # Misty does not report a ban, so the host admin's unfinished ban is theirs to retry.
    admin.sync_bans(misty({}), apply=True)
    assert "enforced" not in admin.marker(ALICE) and not host.steps.mock_calls
    admin.sync_bans(misty({ALICE: {"reason": "mining"}}), apply=True)
    assert [step[0] for step in host.steps.mock_calls] == ["lock_out", "kick", "remove_associations"]
    record = admin.marker(ALICE)
    assert (record["actor"], record["reason"], record["enforced"]) == ("mod", "abuse", True)
    assert audit(host)[-1] == {**audit(host)[-1], "action": "ban", "actor": "mod", "finished_by": "misty"}
    # It stays the host admin's ban: Misty ending its own ban does not lift it.
    host.steps.reset_mock()
    admin.sync_bans(misty({}), apply=True)
    assert admin.find("msty-alice")["state"] == "banned" and not host.steps.mock_calls


def test_an_outage_changes_nothing_and_failed_cleanup_is_retried(host):
    access = misty({ALICE: {"reason": "mining"}, BOB: {"reason": "mining"}})
    access.compute_access.side_effect = [SimpleNamespace(banned=True), HTTPException(503, "unavailable")]
    with pytest.raises(HTTPException):
        admin.sync_bans(access, apply=True)
    assert admin.marker(ALICE) is None
    access = misty({ALICE: {"reason": "mining"}, BOB: {"reason": "mining"}})
    host.kick.side_effect = [rain.SyncError("msty-alice still has running processes"), None, None]
    with pytest.raises(rain.SyncError, match="msty-alice"):
        admin.sync_bans(access, apply=True)
    assert "enforced" not in admin.marker(ALICE) and admin.marker(BOB)["enforced"]
    admin.sync_bans(access, apply=True)
    assert admin.marker(ALICE)["enforced"]
    assert [call.args[0] for call in host.kick.call_args_list] == ["msty-alice", "msty-bob", "msty-alice"]
