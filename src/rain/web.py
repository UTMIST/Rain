"""Rain's FastAPI access portal and JSON API."""

import argparse
from contextlib import nullcontext
from ipaddress import ip_address
import json
import os
from pathlib import Path
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request as GatewayRequest, build_opener
from uuid import UUID, uuid4

from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import AwareDatetime, BaseModel, StrictBool, StringConstraints, ValidationError
import uvicorn

import rain
from rain import portal

DEFAULT_GATEWAY_URL = "https://gateway-staging-dac4.up.railway.app"
DEFAULT_ENVIRONMENT = "staging"
DEFAULT_CLUSTER = "rain"
DEFAULT_ACCOUNT = "misty-staging"
DEFAULT_SSH_HOST = "utmist.tail459b5e.ts.net"


class MistyClient:
    def __init__(self, gateway_url=DEFAULT_GATEWAY_URL, api_key="", environment=DEFAULT_ENVIRONMENT):
        self.url = gateway_url.rstrip("/")
        self.api_key = api_key
        self.environment = environment
        self.opener = build_opener(rain.NoRedirect())

    def request(self, path, data=None):
        if not self.api_key:
            raise HTTPException(503, "Misty Gateway API key is not configured.")
        request = GatewayRequest(
            self.url + path,
            data=json.dumps(data).encode() if data is not None else None,
            headers={
                "X-API-Key": self.api_key,
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with self.opener.open(request, timeout=15) as response:
                payload = response.read(65537)
                if len(payload) > 65536:
                    raise HTTPException(502, "Invalid response from Misty Gateway.")
                return payload
        except HTTPError as exc:
            exc.close()
            status = {400: 400, 401: 403, 403: 403, 404: 404, 409: 409, 422: 400, 429: 429}.get(exc.code, 502)
            raise HTTPException(status, f"Misty Gateway rejected the request (HTTP {exc.code}).") from exc
        except (URLError, OSError) as exc:
            raise HTTPException(503, "Misty Gateway is unavailable.") from exc


def gateway_data(model, payload):
    try:
        return model.model_validate_json(payload)
    except ValidationError as exc:
        raise HTTPException(502, "Invalid response from Misty Gateway.") from exc


def client_ip(request):
    try:
        addr = ip_address(request.client.host if request.client else "127.0.0.1")
        return str(getattr(addr, "ipv4_mapped", None) or addr)
    except ValueError:
        return "127.0.0.1"


class EmailRequest(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]


class Verification(BaseModel):
    challenge_id: UUID
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6}$")]
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    ssh_public_key: Annotated[str, StringConstraints(max_length=8192)] | None = None


class Issuer(BaseModel):
    issuer: str


class Challenge(Issuer):
    ok: Literal[True] = True
    challenge_id: UUID
    message: str | None = None
    expires_in: int = 600


class Confirmation(Issuer):
    person_id: UUID
    email: str | None = None


class Eligibility(Issuer):
    active: StrictBool


class ComputeAccess(Eligibility):
    banned: StrictBool
    reason: str | None = None
    expires_at: AwareDatetime | None = None


class Cluster(BaseModel):
    cluster: str
    account: str


class Status(Cluster):
    ok: bool
    environment: str
    issuer: str | None = None
    error: str | None = None


class Approval(Cluster, Confirmation):
    ok: Literal[True] = True
    status: Literal["approved"] = "approved"
    slurm_username: str
    slurm_associated: bool
    ssh_key_configured: bool
    ssh_key_fingerprint: str | None


class Error(BaseModel):
    detail: str


class Registration:
    """Perform each gateway and identity check inside the provisioning boundary."""

    def __init__(self, misty, cluster, account, keys_dir, provisioner=None, bans=False, telemetry=None):
        self.misty = misty
        self.target = {"cluster": cluster, "account": account}
        self.keys_dir = keys_dir
        self.provisioner = provisioner
        self.bans = bans  # Whether this gateway and key report Misty's compute bans.
        self.telemetry = telemetry

    def observe(self, operation, trace):
        return self.telemetry.operation(operation, trace) if self.telemetry else nullcontext()

    def status(self) -> Status:
        try:
            issuer = gateway_data(Issuer, self.misty.request("/v1/auth/issuer"))
            return Status(ok=True, issuer=issuer.issuer, environment=self.misty.environment, **self.target)
        except HTTPException as exc:
            return Status(ok=False, error=exc.detail, environment=self.misty.environment, **self.target)

    def request_code(self, data: EmailRequest, address: str) -> Challenge:
        trace = uuid4().hex
        with self.observe("registration.request_code", trace):
            with self.observe("misty.email_start", trace):
                return gateway_data(Challenge, self.misty.request("/v1/auth/email/start", {
                    "email": data.email.lower(), "client_ip": address,
                }))

    def lookup(self, model, person_id, resource):
        result = gateway_data(model, self.misty.request(f"/v1/auth/people/{person_id}/{resource}"))
        if result.issuer != f"misty:{self.misty.environment}":
            raise HTTPException(403, "Unexpected eligibility issuer.")
        return result

    def eligibility(self, person_id):
        return self.lookup(Eligibility, person_id, "status")

    def compute_access(self, person_id):
        return self.lookup(ComputeAccess, person_id, "compute-access")

    def verify_code(self, data: Verification, address: str) -> Approval:
        trace = uuid4().hex
        with self.observe("registration.verify_code", trace):
            return self._verify_code(data, address, trace)

    def _verify_code(self, data: Verification, address: str, trace: str) -> Approval:
        key = fingerprint = None
        if data.ssh_public_key is not None:
            with self.observe("registration.validate_key", trace):
                valid, error, key, fingerprint = rain.validate_ssh_public_key(data.ssh_public_key)
                if not valid:
                    raise HTTPException(400, error)
        with self.observe("misty.email_confirm", trace):
            person = gateway_data(Confirmation, self.misty.request("/v1/auth/email/confirm", {
                "challenge_id": str(data.challenge_id), "code": data.code, "client_ip": address,
            }))
            if person.issuer != f"misty:{self.misty.environment}":
                raise HTTPException(403, "Unexpected authentication issuer.")
        with self.observe("misty.eligibility", trace):
            if not self.eligibility(person.person_id).active:
                raise HTTPException(403, "Misty account is not currently active.")
        if self.bans:
            with self.observe("misty.compute_access", trace):
                if self.compute_access(person.person_id).banned:
                    raise HTTPException(403, "Your compute access is suspended. Contact a UTMIST admin.")
        if key:
            with self.observe("registration.provision", trace):
                try:
                    backend = self.provisioner or rain
                    username = backend.register_key(
                        person.person_id, data.name, key=key, keys_dir=self.keys_dir, email=person.email, **self.target,
                    )
                except rain.UserConflict as exc:
                    raise HTTPException(409, str(exc)) from exc
                except (OSError, rain.SyncError) as exc:
                    rain.LOG.error("Could not provision access for %s: %s", person.person_id, exc)
                    raise HTTPException(503, "Could not provision Slurm access. Request a new code to retry.") from exc
        else:
            backend = self.provisioner or rain
            username = backend.provisioned_username(person.person_id, name=data.name)
        return Approval(
            **person.model_dump(), **self.target, slurm_username=username,
            slurm_associated=bool(key), ssh_key_configured=bool(key), ssh_key_fingerprint=fingerprint,
        )


def create_app(
    misty: MistyClient | None = None,
    *,
    cluster=DEFAULT_CLUSTER,
    account=DEFAULT_ACCOUNT,
    keys_dir=rain.DEFAULT_KEYS_DIR,
    ssh_host=DEFAULT_SSH_HOST,
    provisioner=None,
    access=None,
    maintenance_file=Path("/etc/rain-maintenance"),
):
    app = FastAPI(title="Rain access portal", docs_url=None, redoc_url=None)
    api = APIRouter(responses={code: {"model": Error} for code in (400, 403, 404, 409, 429, 502, 503)})
    if access is None:
        if misty is None:
            raise ValueError("A registration backend is required")
        access = Registration(misty, cluster, account, keys_dir, provisioner)

    @app.middleware("http")
    async def no_cache(request, call_next):
        path = request.url.path
        if maintenance_file.exists() and path in {"/", "/index.html", "/request-code", "/verify-code",
                                                   "/api/status", "/api/request-code", "/api/verify-code"}:
            if path.startswith("/api/"):
                response = JSONResponse({"detail": "Compute is under maintenance."}, status_code=503)
            else:
                response = portal.templates.TemplateResponse(request, "maintenance.html", {}, status_code=503)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    @api.get("/api/status", response_model_exclude_none=True)
    def status() -> Status:
        return access.status()

    @api.post("/api/request-code")
    def request_code(data: EmailRequest, request: Request) -> Challenge:
        return access.request_code(data, client_ip(request))

    @api.post("/api/verify-code")
    def verify_code(data: Verification, request: Request) -> Approval:
        return access.verify_code(data, client_ip(request))

    app.include_router(api)
    app.mount("/static", StaticFiles(directory=str(portal.STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    def home(request: Request):
        return portal.email_form(request)

    @app.get("/ultrasonic-cleaner.png", include_in_schema=False)
    def home_image():
        return FileResponse(Path(__file__).with_name("ultrasonic-cleaner.png"))

    @app.post("/request-code", include_in_schema=False)
    def request_form(request: Request, email: Annotated[str, Form()] = ""):
        try:
            challenge = request_code(EmailRequest(email=email), request)
            return portal.code_form(request, challenge.challenge_id)
        except ValidationError:
            return portal.email_form(request, "Enter a valid email address.", 422, email=email)
        except HTTPException as exc:
            return portal.email_form(request, exc.detail, exc.status_code, email=email)

    @app.post("/verify-code", include_in_schema=False)
    async def verify_form(
        request: Request,
        challenge_id: Annotated[str, Form()] = "",
        code: Annotated[str, Form()] = "",
        name: Annotated[str, Form()] = "",
        ssh_public_key: Annotated[str, Form()] = "",
        ssh_key_name: Annotated[str, Form()] = "",
        ssh_public_key_file: Annotated[UploadFile | None, File()] = None,
    ):
        try:
            challenge = UUID(challenge_id)
        except ValueError:
            return portal.email_form(request, "Request a new verification code.", 422)

        key_text = ssh_public_key
        key_filename = ssh_key_name
        if not key_text.strip() and ssh_public_key_file is not None and ssh_public_key_file.filename:
            if not key_filename:
                key_filename = ssh_public_key_file.filename
            raw_bytes = await ssh_public_key_file.read(16385)
            if len(raw_bytes) > 16384:
                return portal.code_form(
                    request, challenge, "SSH public key file is too large (maximum 16 KB).", 400, name=name
                )
            try:
                key_text = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                return portal.code_form(
                    request, challenge, "SSH public key file must be UTF-8 text.", 400, name=name
                )

        try:
            result = await run_in_threadpool(
                verify_code, Verification(challenge_id=challenge, code=code, name=name, ssh_public_key=key_text),
                request,
            )
        except ValidationError:
            return portal.code_form(
                request,
                challenge,
                "Check the code, name, and public key lengths.",
                422,
                name=name,
                ssh_public_key=key_text,
                ssh_key_name=key_filename,
            )
        except HTTPException as exc:
            return portal.code_form(
                request,
                challenge,
                exc.detail,
                exc.status_code,
                name=name,
                ssh_public_key=key_text,
                ssh_key_name=key_filename,
            )
        return portal.approved(request, result, ssh_host, key_name=portal.private_key_name(key_filename))

    return app


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=None)
    parser.add_argument("--uds", help="Serve on a Unix socket in a proxy-only directory")
    parser.add_argument("--port", type=int, default=int(os.getenv("RAIN_WEB_PORT", os.getenv("PORT", "8080"))))
    parser.add_argument("--environment", default=os.getenv("MISTY_ENVIRONMENT", DEFAULT_ENVIRONMENT))
    parser.add_argument("--cluster", default=os.getenv("SLURM_CLUSTER", DEFAULT_CLUSTER))
    parser.add_argument("--account", default=os.getenv("SLURM_ACCOUNT", DEFAULT_ACCOUNT))
    parser.add_argument("--ssh-host", default=os.getenv("RAIN_SSH_HOST", DEFAULT_SSH_HOST))
    parser.add_argument("--keys-dir", default=None)
    parser.add_argument(
        "--fake",
        "--dev",
        action="store_true",
        help="use in-memory fake Misty, Slurm, and SSH backends and print verification codes to the CLI",
    )
    options = parser.parse_args(args)

    access = None
    if options.fake:
        from rain.fake import FakeCluster, FakeMistyClient

        host = options.host or os.getenv("RAIN_WEB_HOST", os.getenv("HOST", "127.0.0.1"))
        explicit_keys_dir = options.keys_dir or os.getenv("RAIN_KEYS_DIR")
        fake_cluster = FakeCluster(keys_dir=Path(explicit_keys_dir)) if explicit_keys_dir else FakeCluster()
        misty = FakeMistyClient(environment=options.environment)
        keys_dir = str(fake_cluster.keys_dir)
        provisioner = fake_cluster
        print(
            "\n"
            + "=" * 60
            + "\n"
            + "Rain local fake mode enabled (no real Misty, Slurm, or OS changes)\n"
            + f"  Portal URL:  http://{host}:{options.port}/\n"
            + f"  Keys dir:    {keys_dir}\n"
            + "  Tips:        Verification codes print here when requested.\n"
            + "               Use email 'inactive@example.org' to test inactive-account error.\n"
            + "               Use full name 'conflict' to test user-conflict error.\n"
            + "=" * 60,
            flush=True,
        )
    else:
        host = options.host or os.getenv("RAIN_WEB_HOST", os.getenv("HOST", "127.0.0.1"))
        keys_dir = options.keys_dir or os.getenv("RAIN_KEYS_DIR", rain.DEFAULT_KEYS_DIR)
        from rain.broker import BrokerClient

        access = BrokerClient()
        misty = None
        provisioner = None

    app = create_app(
        misty,
        cluster=options.cluster,
        account=options.account,
        keys_dir=keys_dir,
        ssh_host=options.ssh_host,
        provisioner=provisioner,
        access=access,
    )
    if options.uds:
        # Only the reverse proxy can traverse the socket's runtime directory.
        uvicorn.run(app, uds=options.uds, forwarded_allow_ips="*")
    else:
        uvicorn.run(app, host=host, port=options.port)


if __name__ == "__main__":
    main()
