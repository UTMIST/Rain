import re
from unittest.mock import MagicMock, patch

import pytest

import rain
from rain import portal
from rain.portal import TERMS_VERSION
from rain.web import MistyClient

from conftest import CHALLENGE_ID, PERSON_ID, PUBLIC_KEY

VERIFY = {"accepted_terms": TERMS_VERSION, "challenge_id": str(CHALLENGE_ID), "code": "012345"}


def test_gateway_client():
    client = MistyClient("https://gateway.example.org/", "test-key")
    client.opener = MagicMock()
    response = client.opener.open.return_value.__enter__.return_value
    response.read.return_value = b'{"issuer":"misty:staging"}'

    assert client.request("/v1/auth/issuer") == response.read.return_value
    request = client.opener.open.call_args.args[0]
    assert request.full_url == "https://gateway.example.org/v1/auth/issuer"
    assert request.get_header("X-api-key") == "test-key"


def test_browser_flow(client, gateway, slurm_commands, tmp_path):
    page = client.get("/")
    assert page.status_code == 200
    assert 'href="/static/styles.css"' in page.text
    assert "<style" not in page.text
    assert page.headers["cache-control"] == "no-store"
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/portal.js").status_code == 200
    assert "ssh-keygen -t ed25519" in page.text

    step = client.post("/request-code", data={"email": " User@Example.org "})
    assert step.status_code == 200
    assert f'value="{CHALLENGE_ID}"' in step.text
    assert 'name="ssh_public_key"' in step.text
    assert 'name="ssh_public_key_file"' in step.text
    assert "UTMIST compute terms and conditions" in page.text
    assert "UTMIST compute terms and conditions" in step.text
    assert f'type="checkbox" name="accepted_terms" value="{TERMS_VERSION}" required>' in step.text
    assert 'id="terms"' in step.text
    assert "data-dropzone" in step.text
    assert "ssh-keygen -t ed25519" in step.text
    assert "Set-Clipboard" in step.text
    assert 'src="/static/portal.js"' in step.text
    gateway.request.assert_called_once_with("/v1/auth/email/start", {
        "email": "user@example.org", "client_ip": "127.0.0.1",
    })

    retry = client.post("/verify-code", data={**VERIFY, "code": "bad", "name": "Ada", "ssh_public_key": PUBLIC_KEY})
    assert retry.status_code == 422
    assert f'value="{CHALLENGE_ID}"' in retry.text
    assert 'value="Ada"' in retry.text
    assert PUBLIC_KEY in retry.text
    assert f'value="{TERMS_VERSION}" required checked>' in retry.text

    done = client.post("/verify-code", data={**VERIFY, "ssh_public_key": PUBLIC_KEY})
    assert done.status_code == 200
    assert "SSH key registered" in done.text
    username = rain.username(PERSON_ID)
    assert 'id="identity-path" value=""' in done.text
    assert f'"$HOME/.ssh/YOUR_PRIVATE_KEY"</span> {username}@utmist.tail459b5e.ts.net' in done.text
    assert "Host utmist compute.utmist.ca" in done.text
    assert f"ssh {username}@compute.utmist.ca" in done.text
    assert "HostName utmist.tail459b5e.ts.net" in done.text
    assert f"User {username}" in done.text
    assert 'IdentityFile <span id="config-identity">"~/.ssh/YOUR_PRIVATE_KEY"' in done.text
    assert "ssh-keygen -t ed25519" not in done.text
    assert 'data-needs-identity' in done.text
    assert "IdentitiesOnly yes" in done.text
    assert "sbatch" not in done.text
    slurm_commands.assert_called_with(
        rain.SACCTMGR, "-i", "add", "user", username, "Cluster=rain", "Account=misty-staging",
    )
    assert (tmp_path / "keys" / f"{username}.pub").read_text() == PUBLIC_KEY + "\n"
    owner = rain.read_member(PERSON_ID)
    assert (owner["login"], owner["email"]) == (username, "user@example.org")


def test_browser_flow_with_uploaded_pub_file(client, tmp_path):
    done = client.post(
        "/verify-code",
        data={**VERIFY, "ssh_public_key": ""},
        files={"ssh_public_key_file": ("utmist_key.pub", (PUBLIC_KEY + "\n").encode(), "text/plain")},
    )
    assert done.status_code == 200
    assert "SSH key registered" in done.text
    username = rain.username(PERSON_ID)
    assert f'"$HOME/.ssh/utmist_key"</span> {username}@utmist.tail459b5e.ts.net' in done.text
    assert 'id="identity-path" value="utmist_key"' in done.text
    assert (tmp_path / "keys" / f"{username}.pub").read_text() == PUBLIC_KEY + "\n"


def test_dropped_key_filename_generates_custom_identity_path(client):
    done = client.post(
        "/verify-code",
        data={**VERIFY, "ssh_public_key": PUBLIC_KEY, "ssh_key_name": "../keys/custom_rain.pub"},
    )
    assert done.status_code == 200
    username = rain.username(PERSON_ID)
    assert f'"$HOME/.ssh/custom_rain"</span> {username}@utmist.tail459b5e.ts.net' in done.text
    assert '"~/.ssh/custom_rain"' in done.text


@pytest.mark.parametrize("filename", ["key$(date).pub", "public-key.txt", "key%h.pub", "...pub"])
def test_ambiguous_upload_name_leaves_identity_blank(client, filename):
    done = client.post("/verify-code", data={**VERIFY, "ssh_public_key": PUBLIC_KEY, "ssh_key_name": filename})
    assert done.status_code == 200
    assert 'id="identity-path" value=""' in done.text


def test_uploaded_invalid_or_private_key_files(client, gateway):
    priv = client.post(
        "/verify-code",
        data=VERIFY,
        files={"ssh_public_key_file": ("id_ed25519", b"-----BEGIN OPENSSH PRIVATE KEY-----\nsecret", "text/plain")},
    )
    assert priv.status_code == 400
    assert "Do not upload private keys" in priv.text
    assert "secret" not in priv.text

    binary = client.post(
        "/verify-code",
        data=VERIFY,
        files={"ssh_public_key_file": ("bad.pub", b"\xff\xfe\x00\x01", "application/octet-stream")},
    )
    assert binary.status_code == 400
    assert "UTF-8 text" in binary.text

    large = client.post(
        "/verify-code",
        data=VERIFY,
        files={"ssh_public_key_file": ("big.pub", b"A" * 16385, "text/plain")},
    )
    assert large.status_code == 400
    assert "too large" in large.text
    gateway.request.assert_not_called()


def test_template_escapes_untrusted_input(client):
    xss = '<script>alert("xss")</script>'
    email_err = client.post("/request-code", data={"email": xss})
    assert email_err.status_code == 422
    assert xss not in email_err.text
    assert "&lt;script&gt;" in email_err.text

    code_err = client.post("/verify-code", data={**VERIFY, "code": "bad", "name": xss, "ssh_public_key": PUBLIC_KEY})
    assert code_err.status_code == 422
    assert xss not in code_err.text
    assert "&lt;script&gt;" in code_err.text


def test_api_status_and_read_only_permissions(client, gateway):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/api/status").json() == {
        "ok": True, "environment": "staging", "issuer": "misty:staging",
        "cluster": "rain", "account": "misty-staging", "terms_version": TERMS_VERSION,
    }
    gateway.request.reset_mock()
    assert client.post("/api/check-permissions", json={"person_id": str(PERSON_ID)}).status_code == 404
    gateway.request.assert_not_called()


def test_api_verifies_without_registering_a_key(client, slurm_commands):
    data = {"challenge_id": str(CHALLENGE_ID), "code": "012345", "name": "Ada Lovelace"}
    payload = client.post("/api/verify-code", json=data).json()
    assert payload["person_id"] == str(PERSON_ID)
    assert payload["slurm_username"] == "msty-alovelace"
    assert payload["slurm_associated"] is False
    assert payload["ssh_key_configured"] is False
    slurm_commands.assert_not_called()


@pytest.mark.parametrize("case", ["invalid_code", "wrong_issuer", "inactive", "conflicting_user"])
def test_no_key_written_when_verification_fails(client, gateway, slurm_commands, tmp_path, case):
    data = {**VERIFY, "ssh_public_key": PUBLIC_KEY}
    if case == "invalid_code":
        data["code"] = "123456"
    elif case == "wrong_issuer":
        gateway.issuer = "misty:production"
    elif case == "inactive":
        gateway.active = False
    with patch("rain.local_user_exists", side_effect=rain.UserConflict("conflicting Linux user")) as local:
        response = client.post("/api/verify-code", json=data)
    assert response.status_code == (409 if case == "conflicting_user" else 403)
    assert not list((tmp_path / "keys").iterdir())
    assert not any(args[1:4] == ("-i", "add", "user") for args, _ in slurm_commands.call_args_list)
    assert local.called is (case == "conflicting_user")


def test_association_failure_does_not_install_key(client, slurm_commands, tmp_path):
    slurm_commands.side_effect = ["|\n", "", rain.SyncError("sacctmgr add failed")]
    response = client.post("/api/verify-code", json={**VERIFY, "ssh_public_key": PUBLIC_KEY})
    assert response.status_code == 503
    assert "Could not provision Slurm access" in response.json()["detail"]
    assert not list((tmp_path / "keys").iterdir())


def test_private_key_is_never_forwarded_or_echoed(client, gateway):
    bad_key = "-----BEGIN OPENSSH PRIVATE KEY-----\nsecret"
    response = client.post("/verify-code", data={**VERIFY, "ssh_public_key": bad_key})
    assert response.status_code == 400
    assert "Do not upload private keys" in response.text
    assert "secret" not in response.text
    # The key is checked first, so a form without agreement still gets this warning.
    unticked = client.post("/verify-code", data={**VERIFY, "accepted_terms": "", "ssh_public_key": bad_key})
    assert "Do not upload private keys" in unticked.text
    gateway.request.assert_not_called()


def test_form_requires_terms_before_confirming_code(client, gateway):
    data = {"challenge_id": str(CHALLENGE_ID), "code": "012345", "name": "Ada"}
    response = client.post("/verify-code", data=data, files={"ssh_public_key_file": ("id.pub", PUBLIC_KEY)})
    assert response.status_code == 400
    assert "Agree to the compute terms" in response.text
    assert PUBLIC_KEY in response.text
    assert 'value="Ada"' in response.text
    assert f'value="{CHALLENGE_ID}"' in response.text
    gateway.request.assert_not_called()

    # A form opened before the terms changed is not taken as agreement to the new ones.
    stale = client.post("/verify-code", data={**data, "accepted_terms": "0" * 12, "ssh_public_key": PUBLIC_KEY})
    assert stale.status_code == 400
    assert "terms have changed" in stale.text
    assert f'value="{TERMS_VERSION}" required>' in stale.text
    gateway.request.assert_not_called()

    # The emailed code was never spent, so it still works once the member agrees.
    done = client.post("/verify-code", data={**data, "accepted_terms": TERMS_VERSION, "ssh_public_key": PUBLIC_KEY})
    assert done.status_code == 200
    assert "SSH key registered" in done.text


@pytest.mark.parametrize(("terms", "status"), [({}, 400), ({"accepted_terms": "old"}, 400), ({"accepted_terms": True}, 422)])
def test_api_requires_current_terms_for_keys(client, gateway, slurm_commands, tmp_path, terms, status):
    data = {"challenge_id": str(CHALLENGE_ID), "code": "012345", "ssh_public_key": PUBLIC_KEY}
    response = client.post("/api/verify-code", json={**data, **terms})
    assert response.status_code == status
    gateway.request.assert_not_called()
    slurm_commands.assert_not_called()
    assert not list((tmp_path / "keys").iterdir())


def test_terms_version_follows_the_generated_terms():
    # public-site/build.mjs writes the digest; CI fails if terms.html is stale.
    assert re.fullmatch(r"[0-9a-f]{12}", TERMS_VERSION)
    assert f'terms_version = "{TERMS_VERSION}"' in (portal.TEMPLATES_DIR / "terms.html").read_text(encoding="utf-8")
