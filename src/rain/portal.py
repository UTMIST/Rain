"""Server-rendered Jinja2 views for Rain's compute access portal."""

from pathlib import Path
import re

from fastapi import Request
from fastapi.templating import Jinja2Templates

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = PACKAGE_DIR / "templates"
STATIC_DIR = PACKAGE_DIR / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

_KEY_TYPE_DEFAULTS = {
    "ssh-ed25519": "~/.ssh/id_ed25519",
    "ssh-rsa": "~/.ssh/id_rsa",
    "ecdsa-sha2-nistp256": "~/.ssh/id_ecdsa",
    "ecdsa-sha2-nistp384": "~/.ssh/id_ecdsa",
    "ecdsa-sha2-nistp521": "~/.ssh/id_ecdsa",
    "sk-ssh-ed25519@openssh.com": "~/.ssh/id_ed25519_sk",
    "sk-ecdsa-sha2-nistp256@openssh.com": "~/.ssh/id_ecdsa_sk",
}


def ssh_identity_path(key_text: str, key_filename: str = "") -> str:
    """Best-effort ~/.ssh/<private-key> path hint from a dropped .pub filename or key type."""
    if key_filename:
        base = Path(key_filename.replace("\\", "/")).name
        if base.endswith(".pub"):
            base = base[:-4]
        safe = re.sub(r"[^A-Za-z0-9._-]", "", base)
        if safe and safe not in {".", ".."}:
            return f"~/.ssh/{safe}"
    first_token = key_text.strip().split(None, 1)[0] if key_text.strip() else ""
    return _KEY_TYPE_DEFAULTS.get(first_token, "~/.ssh/id_ed25519")


def email_form(request: Request, error: str = "", status: int = 200, *, email: str = ""):
    return templates.TemplateResponse(
        request,
        "email_form.html",
        {"step": 1, "error": error, "email": email},
        status_code=status,
    )


def code_form(
    request: Request,
    challenge_id,
    error: str = "",
    status: int = 200,
    *,
    name: str = "",
    ssh_public_key: str = "",
    ssh_key_name: str = "",
):
    safe_key = "" if "PRIVATE KEY" in ssh_public_key.upper() else ssh_public_key
    return templates.TemplateResponse(
        request,
        "code_form.html",
        {
            "step": 2,
            "challenge_id": challenge_id,
            "error": error,
            "name": name,
            "ssh_public_key": safe_key,
            "ssh_key_name": ssh_key_name if safe_key else "",
        },
        status_code=status,
    )


def approved(
    request: Request,
    result,
    hostname: str,
    *,
    identity_file: str = "~/.ssh/id_ed25519",
):
    return templates.TemplateResponse(
        request,
        "approved.html",
        {
            "step": 3,
            "result": result,
            "hostname": hostname,
            "identity_file": identity_file,
        },
    )
