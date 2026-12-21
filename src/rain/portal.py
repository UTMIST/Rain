"""Server-rendered Jinja2 views for Rain's compute access portal."""

from pathlib import Path
import re

from fastapi import Request
from fastapi.templating import Jinja2Templates

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = PACKAGE_DIR / "templates"
STATIC_DIR = PACKAGE_DIR / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
# terms.html is generated from the member guide with a digest of its text. Registering a key
# requires that digest, so agreement always names the terms the member was shown.
TERMS_VERSION = templates.get_template("terms.html").module.terms_version


def private_key_name(public_filename: str) -> str:
    """Suggest the companion filename only when a .pub file was selected."""
    base = Path(public_filename.replace("\\", "/")).name
    if not base.endswith(".pub"):
        return ""
    name = base[:-4]
    if not name.strip() or name in {".", ".."} or not re.fullmatch(r"[\w .,@+'()-]+", name):
        return ""
    return name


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
    accepted_terms: str = "",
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
            "terms_version": TERMS_VERSION,
            "terms_accepted": accepted_terms == TERMS_VERSION,
        },
        status_code=status,
    )


def approved(
    request: Request,
    result,
    hostname: str,
    *,
    key_name: str,
):
    return templates.TemplateResponse(
        request,
        "approved.html",
        {
            "step": 3,
            "result": result,
            "hostname": hostname,
            "key_name": key_name,
        },
    )
