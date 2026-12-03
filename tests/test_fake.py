from configparser import ConfigParser
from io import StringIO
from pathlib import Path
import re
from unittest.mock import patch

from fastapi.testclient import TestClient

from rain.fake import FakeCluster, FakeMistyClient
from rain.web import create_app, main

from conftest import PUBLIC_KEY


def _extract_code(cli_output: str) -> str:
    match = re.search(r"Code:\s+([0-9]{6})", cli_output)
    assert match is not None, f"No code printed in:\n{cli_output}"
    return match.group(1)


def _extract_challenge_id(html: str) -> str:
    match = re.search(r'name="challenge_id" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def test_fake_portal_end_to_end_prints_code_and_provisions(tmp_path):
    buf = StringIO()
    misty = FakeMistyClient(out=buf)
    cluster = FakeCluster(keys_dir=tmp_path / "keys", out=buf)
    app = create_app(misty, keys_dir=str(cluster.keys_dir), provisioner=cluster)

    with TestClient(app) as client:
        assert client.get("/api/status").json()["ok"] is True

        step = client.post("/request-code", data={"email": "student@example.org"})
        assert step.status_code == 200
        challenge_id = _extract_challenge_id(step.text)
        code = _extract_code(buf.getvalue())

        wrong = client.post(
            "/verify-code",
            data={"challenge_id": challenge_id, "code": "000000" if code != "000000" else "111111", "ssh_public_key": PUBLIC_KEY},
        )
        assert wrong.status_code == 403
        assert "Invalid verification code" in wrong.text

        done = client.post(
            "/verify-code",
            data={"challenge_id": challenge_id, "code": code, "name": "Grace Hopper", "ssh_public_key": PUBLIC_KEY},
        )
        assert done.status_code == 200
        assert "SSH key registered" in done.text
        assert "msty-ghopper" in done.text

        person_id = re.search(r"Person ID:    ([0-9a-f-]+)", buf.getvalue()).group(1)
        perms = client.post("/api/check-permissions", json={"person_id": person_id, "name": "Grace Hopper"}).json()
        assert perms["active"] is True
        assert perms["slurm_username"] == "msty-ghopper"
        assert perms["ssh_key_configured"] is True

    saved = tmp_path / "keys" / "msty-ghopper.pub"
    assert saved.read_text() == PUBLIC_KEY + "\n"
    assert saved.stat().st_mode & 0o777 == 0o644


def test_fake_error_triggers(tmp_path):
    buf = StringIO()
    misty = FakeMistyClient(out=buf)
    cluster = FakeCluster(keys_dir=tmp_path / "keys", out=buf)
    app = create_app(misty, keys_dir=str(cluster.keys_dir), provisioner=cluster)

    with TestClient(app) as client:
        step = client.post("/request-code", data={"email": "inactive@example.org"})
        cid = _extract_challenge_id(step.text)
        code = _extract_code(buf.getvalue())
        denied = client.post("/verify-code", data={"challenge_id": cid, "code": code, "ssh_public_key": PUBLIC_KEY})
        assert denied.status_code == 403
        assert "not currently active" in denied.text

        buf.truncate(0)
        buf.seek(0)
        step2 = client.post("/request-code", data={"email": "student@example.org"})
        cid2 = _extract_challenge_id(step2.text)
        code2 = _extract_code(buf.getvalue())
        conflict = client.post(
            "/verify-code",
            data={"challenge_id": cid2, "code": code2, "name": "conflict", "ssh_public_key": PUBLIC_KEY},
        )
        assert conflict.status_code == 409
        assert "conflict" in conflict.text.lower()


def test_main_fake_cli_option(tmp_path):
    with patch("rain.web.uvicorn.run") as run_server:
        main(["--fake", "--port", "9090", "--keys-dir", str(tmp_path / "keys")])

    run_server.assert_called_once()
    app, = run_server.call_args.args
    assert run_server.call_args.kwargs == {"host": "127.0.0.1", "port": 9090}
    with TestClient(app) as client:
        assert client.get("/api/status").json()["ok"] is True


def test_shared_portal_uses_private_socket_and_shared_ssh_host(tmp_path, capsys):
    unit = ConfigParser(strict=False, interpolation=None)
    unit.read(Path(__file__).resolve().parents[1] / "deploy/edge/shared-portal.conf")
    args = unit["Service"]["ExecStart"].split()[1:]
    with patch("rain.web.uvicorn.run") as run_server:
        main([*args, "--fake", "--keys-dir", str(tmp_path / "keys")])

    assert run_server.call_args.kwargs == {"uds": "/run/rain-web/portal.sock", "forwarded_allow_ips": "*"}
    assert unit["Service"]["RuntimeDirectoryMode"] == "0700"
    with TestClient(run_server.call_args.args[0]) as client:
        step = client.post("/request-code", data={"email": "student@example.org"})
        done = client.post("/verify-code", data={
            "challenge_id": _extract_challenge_id(step.text),
            "code": _extract_code(capsys.readouterr().err),
            "name": "Grace Hopper",
            "ssh_public_key": PUBLIC_KEY,
        })

    assert done.status_code == 200
    assert "ssh -i ~/.ssh/id_ed25519 msty-ghopper@utmist.tail459b5e.ts.net" in done.text
    assert "HostName utmist.tail459b5e.ts.net" in done.text
    assert "ssh msty-ghopper@compute.utmist.ca" in done.text
