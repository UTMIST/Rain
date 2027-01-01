from io import BytesIO
import json
from unittest.mock import MagicMock, Mock, patch

import pytest
from fastapi.testclient import TestClient

from conftest import CHALLENGE_ID, PUBLIC_KEY
import rain
from rain import broker
from rain.broker import MAX_FRAME, serve_one
from rain.fake import FakeCluster
from rain.telemetry import RegistrationTelemetry
from rain.web import Registration, create_app


def exchange(access, message):
    reply = BytesIO()
    serve_one(access, BytesIO(json.dumps(message).encode() + b"\n"), reply)
    return json.loads(reply.getvalue())


def test_broker_requires_confirmation_and_eligibility(gateway, tmp_path):
    backend = FakeCluster(keys_dir=tmp_path)
    access = Registration(gateway, "rain", "misty-staging", tmp_path, backend)
    request = {"operation": "verify-code", "address": "127.0.0.1",
               "data": {"challenge_id": str(CHALLENGE_ID), "code": "000000", "ssh_public_key": PUBLIC_KEY}}
    assert exchange(access, request)["status"] == 403
    request["data"]["code"] = "012345"
    gateway.active = False
    assert exchange(access, request)["status"] == 403
    assert not backend.person_logins
    gateway.active = True
    assert exchange(access, request)["status"] == 200
    assert len(list(tmp_path.glob("*.pub"))) == 1


def test_a_compute_ban_blocks_registration_where_the_gateway_reports_bans(gateway, tmp_path):
    backend = FakeCluster(keys_dir=tmp_path)
    request = {"operation": "verify-code", "address": "127.0.0.1",
               "data": {"challenge_id": str(CHALLENGE_ID), "code": "012345", "ssh_public_key": PUBLIC_KEY}}
    gateway.banned = True
    reply = exchange(Registration(gateway, "rain", "misty-staging", tmp_path, backend, bans=True), request)
    assert reply["status"] == 403 and "suspended" in reply["detail"]
    assert not backend.person_logins
    # A gateway or key without compute bans is never asked for them.
    assert exchange(Registration(gateway, "rain", "misty-staging", tmp_path, backend), request)["status"] == 200
    assert [call.args[0].endswith("/compute-access") for call in gateway.request.call_args_list].count(True) == 1


def test_broker_rejects_unknown_and_oversized_operations():
    access = Mock()
    assert exchange(access, {"operation": "register-key", "address": "::1"})["status"] == 400
    assert exchange(access, {"operation": "status", "padding": "x" * MAX_FRAME})["status"] == 400
    assert not access.mock_calls


def test_maintenance_pauses_both_registration_paths(tmp_path):
    marker = tmp_path / "maintenance"
    marker.touch()
    access = Mock()
    with TestClient(create_app(access=access, maintenance_file=marker)) as client:
        assert client.get("/").status_code == 503
        assert client.post("/request-code").status_code == 503
        assert client.post("/api/verify-code").status_code == 503
        assert client.get("/health").status_code == 200
        marker.unlink()
        assert client.get("/").status_code == 200
    assert not access.mock_calls


def telemetry_events(opener):
    events = []
    for call in opener.open.call_args_list:
        body = json.loads(call.args[0].data)
        record = body["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]
        fields = {item["key"]: item["value"]["stringValue"] for item in record["attributes"]}
        events.append((record["traceId"], fields))
    return events


def test_registration_emits_misty_and_provisioning_events(gateway, tmp_path):
    opener = MagicMock()
    with patch("rain.telemetry.build_opener", return_value=opener):
        telemetry = RegistrationTelemetry()
        access = Registration(gateway, "rain", "misty-staging", tmp_path,
                              FakeCluster(keys_dir=tmp_path), bans=True, telemetry=telemetry)
        start = {"operation": "request-code", "address": "192.0.2.42",
                 "data": {"email": "user@example.org"}}
        verify = {"operation": "verify-code", "address": "192.0.2.42",
                  "data": {"challenge_id": str(CHALLENGE_ID), "code": "012345",
                           "name": "Alice", "ssh_public_key": PUBLIC_KEY}}
        assert exchange(access, start)["status"] == 200
        assert exchange(access, verify)["status"] == 200
        telemetry.close()

    events = telemetry_events(opener)
    assert [(fields["operation"], fields["event_name"]) for _, fields in events] == [
        ("registration.request_code", "start"), ("misty.email_start", "start"),
        ("misty.email_start", "end"), ("registration.request_code", "end"),
        ("registration.verify_code", "start"), ("registration.validate_key", "start"),
        ("registration.validate_key", "end"), ("misty.email_confirm", "start"),
        ("misty.email_confirm", "end"), ("misty.eligibility", "start"),
        ("misty.eligibility", "end"), ("misty.compute_access", "start"),
        ("misty.compute_access", "end"), ("registration.provision", "start"),
        ("registration.provision", "end"), ("registration.verify_code", "end"),
    ]
    assert len({trace for trace, _ in events[:4]}) == 1
    assert len({trace for trace, _ in events[4:]}) == 1
    assert events[0][0] != events[4][0]
    assert all(fields.get("outcome") == "success" for _, fields in events if fields["event_name"] == "end")
    exported = str(events)
    for private in ("user@example.org", "192.0.2.42", str(CHALLENGE_ID), "Alice", PUBLIC_KEY):
        assert private not in exported
    assert all(value != "012345" for _, fields in events for value in fields.values())


def test_rejection_and_no_key_are_not_reported_as_provisioned(gateway, tmp_path):
    opener = MagicMock()
    with patch("rain.telemetry.build_opener", return_value=opener):
        telemetry = RegistrationTelemetry()
        access = Registration(gateway, "rain", "misty-staging", tmp_path,
                              FakeCluster(keys_dir=tmp_path), telemetry=telemetry)
        request = {"operation": "verify-code", "address": "::1",
                   "data": {"challenge_id": str(CHALLENGE_ID), "code": "000000"}}
        assert exchange(access, request)["status"] == 403
        request["data"]["code"] = "012345"
        assert exchange(access, request)["status"] == 200
        telemetry.close()
    events = [fields for _, fields in telemetry_events(opener)]
    assert any(row["operation"] == "misty.email_confirm" and row.get("outcome") == "rejected" for row in events)
    assert any(row["operation"] == "registration.verify_code" and row.get("outcome") == "success" for row in events)
    assert not any(row["operation"] == "registration.provision" for row in events)


def test_unavailable_telemetry_does_not_block_registration(gateway, tmp_path):
    opener = MagicMock()
    opener.open.side_effect = OSError("collector unavailable")
    with patch("rain.telemetry.build_opener", return_value=opener):
        telemetry = RegistrationTelemetry()
        access = Registration(gateway, "rain", "misty-staging", tmp_path,
                              FakeCluster(keys_dir=tmp_path), telemetry=telemetry)
        request = {"operation": "verify-code", "address": "::1",
                   "data": {"challenge_id": str(CHALLENGE_ID), "code": "012345", "ssh_public_key": PUBLIC_KEY}}
        assert exchange(access, request)["status"] == 200
        telemetry.close()


def test_provisioning_failure_is_reported_as_error(gateway, tmp_path):
    opener = MagicMock()
    backend = FakeCluster(keys_dir=tmp_path)
    backend.register_key = Mock(side_effect=rain.SyncError("private failure"))
    with patch("rain.telemetry.build_opener", return_value=opener):
        telemetry = RegistrationTelemetry()
        access = Registration(gateway, "rain", "misty-staging", tmp_path, backend, telemetry=telemetry)
        request = {"operation": "verify-code", "address": "::1",
                   "data": {"challenge_id": str(CHALLENGE_ID), "code": "012345", "ssh_public_key": PUBLIC_KEY}}
        assert exchange(access, request)["status"] == 503
        telemetry.close()
    events = [fields for _, fields in telemetry_events(opener)]
    assert any(row["operation"] == "registration.provision" and row.get("outcome") == "error" for row in events)
    assert any(row["operation"] == "registration.verify_code" and row.get("outcome") == "error" for row in events)
    assert "private failure" not in str(events)


@pytest.mark.parametrize(("setting", "enabled"), [(None, True), ("0", False), ("1", True)])
def test_broker_telemetry_configuration(monkeypatch, setting, enabled):
    if setting is None:
        monkeypatch.delenv("RAIN_REGISTRATION_TELEMETRY", raising=False)
    else:
        monkeypatch.setenv("RAIN_REGISTRATION_TELEMETRY", setting)
    with (patch("rain.broker.RegistrationTelemetry") as factory,
          patch("rain.broker.configured_registration") as configured,
          patch("rain.broker.serve_one")):
        broker.main()
    assert factory.called is enabled
    configured.assert_called_once_with(factory.return_value if enabled else None)
    assert factory.return_value.close.called is enabled


def test_registration_continues_if_telemetry_cannot_start(monkeypatch, caplog):
    monkeypatch.delenv("RAIN_REGISTRATION_TELEMETRY", raising=False)
    with (patch("rain.broker.RegistrationTelemetry", side_effect=RuntimeError("private failure")),
          patch("rain.broker.configured_registration") as configured,
          patch("rain.broker.serve_one") as serve):
        broker.main()
    configured.assert_called_once_with(None)
    assert serve.called
    assert "telemetry could not start" in caplog.text
    assert "private failure" not in caplog.text
