"""One bounded registration request per systemd-accepted Unix connection."""

from ipaddress import ip_address
import json
import logging
import os
import socket
import sys

from fastapi import HTTPException

import rain
from rain.telemetry import RegistrationTelemetry
from rain.web import (
    Approval, Challenge, DEFAULT_ACCOUNT, DEFAULT_CLUSTER, DEFAULT_ENVIRONMENT,
    DEFAULT_GATEWAY_URL, EmailRequest, MistyClient, Registration, Status, Verification,
)

SOCKET = "/run/rain-registration.sock"
MAX_FRAME = 65536


def read_message(stream):
    line = stream.readline(MAX_FRAME + 1)
    if len(line) > MAX_FRAME or not line.endswith(b"\n"):
        raise ValueError("invalid message size")
    message = json.loads(line)
    if not isinstance(message, dict):
        raise ValueError("expected an object")
    return message


def dispatch(access, message):
    operation = message["operation"]
    if operation == "status":
        return access.status()
    address = str(ip_address(message["address"]))
    if operation == "request-code":
        return access.request_code(EmailRequest.model_validate(message["data"]), address)
    if operation == "verify-code":
        return access.verify_code(Verification.model_validate(message["data"]), address)
    raise ValueError("unsupported operation")


def configured_registration(telemetry=None):
    return Registration(
        MistyClient(os.environ.get("MISTY_GATEWAY_URL", DEFAULT_GATEWAY_URL),
                    os.environ.get("MISTY_GATEWAY_API_KEY", ""),
                    os.environ.get("MISTY_ENVIRONMENT", DEFAULT_ENVIRONMENT)),
        os.environ.get("SLURM_CLUSTER", DEFAULT_CLUSTER), os.environ.get("SLURM_ACCOUNT", DEFAULT_ACCOUNT),
        os.environ.get("RAIN_KEYS_DIR", rain.DEFAULT_KEYS_DIR),
        bans=os.environ.get("MISTY_COMPUTE_BANS") == "1",
        telemetry=telemetry,
    )


def serve_one(access, source, target):
    try:
        result = dispatch(access, read_message(source))
        response = {"status": 200, "data": result.model_dump(mode="json")}
    except HTTPException as exc:
        response = {"status": exc.status_code, "detail": exc.detail}
    except (ValueError, KeyError, TypeError, RecursionError):
        response = {"status": 400, "detail": "Invalid registration request."}
    except (OSError, rain.SyncError):
        response = {"status": 503, "detail": "Registration is unavailable."}
    target.write(json.dumps(response).encode() + b"\n")
    target.flush()


class BrokerClient:
    def call(self, operation, model, data=None, address=None):
        request = {"operation": operation, "address": address,
                   "data": data.model_dump(mode="json") if data else None}
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(105)
                conn.connect(SOCKET)
                conn.sendall(json.dumps(request).encode() + b"\n")
                with conn.makefile("rb") as source:
                    response = read_message(source)
            if response["status"] != 200:
                raise HTTPException(response["status"], response["detail"])
            return model.model_validate(response["data"])
        except (OSError, ValueError, KeyError) as exc:
            raise HTTPException(503, "Registration service is unavailable.") from exc

    def status(self):
        return self.call("status", Status)

    def request_code(self, data, address):
        return self.call("request-code", Challenge, data, address)

    def verify_code(self, data, address):
        return self.call("verify-code", Approval, data, address)


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stderr)
    telemetry = None
    if os.environ.get("RAIN_REGISTRATION_TELEMETRY", "1") == "1":
        try:
            telemetry = RegistrationTelemetry()
        except Exception:
            logging.warning("Registration telemetry could not start")
    try:
        serve_one(configured_registration(telemetry), sys.stdin.buffer, sys.stdout.buffer)
    finally:
        if telemetry:
            telemetry.close()
