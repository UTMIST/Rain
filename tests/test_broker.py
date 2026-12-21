from io import BytesIO
import json
from unittest.mock import Mock

from fastapi.testclient import TestClient

from conftest import CHALLENGE_ID, PUBLIC_KEY
from rain.broker import MAX_FRAME, serve_one
from rain.fake import FakeCluster
from rain.portal import TERMS_VERSION
from rain.web import Registration, create_app


def exchange(access, message):
    reply = BytesIO()
    serve_one(access, BytesIO(json.dumps(message).encode() + b"\n"), reply)
    return json.loads(reply.getvalue())


def test_broker_requires_confirmation_and_eligibility(gateway, tmp_path):
    backend = FakeCluster(keys_dir=tmp_path)
    access = Registration(gateway, "rain", "misty-staging", tmp_path, backend)
    request = {"operation": "verify-code", "address": "127.0.0.1",
               "data": {"challenge_id": str(CHALLENGE_ID), "code": "012345", "ssh_public_key": PUBLIC_KEY}}
    assert exchange(access, request)["status"] == 400
    gateway.request.assert_not_called()
    assert not backend.person_logins
    request["data"].update(code="000000", accepted_terms=TERMS_VERSION)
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
    request["data"]["accepted_terms"] = TERMS_VERSION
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
