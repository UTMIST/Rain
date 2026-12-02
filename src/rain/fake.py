"""In-memory fake Misty Gateway and Slurm/POSIX backend for local UI testing."""

from dataclasses import dataclass, field
import json
from pathlib import Path
import secrets
import sys
import tempfile
import time
from typing import Any, TextIO
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import HTTPException

import rain


@dataclass
class FakeChallenge:
    challenge_id: UUID
    person_id: UUID
    email: str
    code: str
    expires_at: float
    attempts: int = 0


class FakeMistyClient:
    """Drop-in replacement for MistyClient that prints verification codes to the CLI."""

    def __init__(
        self,
        environment: str = "staging",
        *,
        ttl_seconds: int = 600,
        out: TextIO | None = None,
    ):
        self.url = "fake://misty-gateway"
        self.api_key = "fake-local-key"
        self.environment = environment
        self.ttl_seconds = ttl_seconds
        self.out = out or sys.stderr
        self.challenges: dict[str, FakeChallenge] = {}
        self.people: dict[UUID, dict[str, Any]] = {}

    @property
    def issuer(self) -> str:
        return f"misty:{self.environment}"

    def _emit(self, text: str) -> None:
        print(text, file=self.out, flush=True)

    def _person_for_email(self, email: str) -> tuple[UUID, bool]:
        normalized = email.strip().lower()
        person_id = uuid5(NAMESPACE_URL, f"rain-fake:{normalized}")
        local_part = normalized.partition("@")[0]
        active = not (local_part == "inactive" or local_part.endswith("+inactive"))
        self.people[person_id] = {"email": normalized, "active": active}
        return person_id, active

    def request(self, path: str, data: dict[str, Any] | None = None) -> bytes:
        if path == "/v1/auth/issuer":
            return json.dumps({"issuer": self.issuer}).encode()

        if path == "/v1/auth/email/start":
            email = str((data or {}).get("email", "")).strip().lower()
            person_id, active = self._person_for_email(email)
            challenge_id = uuid4()
            code = f"{secrets.randbelow(1_000_000):06d}"
            self.challenges[str(challenge_id)] = FakeChallenge(
                challenge_id=challenge_id,
                person_id=person_id,
                email=email,
                code=code,
                expires_at=time.monotonic() + self.ttl_seconds,
            )
            status_note = "active" if active else "inactive (simulated)"
            self._emit(
                "\n"
                + "=" * 60
                + "\n"
                + "[FAKE MISTY] Verification code requested\n"
                + f"  Email:        {email} ({status_note})\n"
                + f"  Person ID:    {person_id}\n"
                + f"  Challenge ID: {challenge_id}\n"
                + f"  Code:         {code}\n"
                + "=" * 60
            )
            return json.dumps({
                "issuer": self.issuer,
                "challenge_id": str(challenge_id),
                "message": "Verification code printed to server CLI.",
                "expires_in": self.ttl_seconds,
            }).encode()

        if path == "/v1/auth/email/confirm":
            payload = data or {}
            cid = str(payload.get("challenge_id", ""))
            submitted_code = str(payload.get("code", "")).strip()
            challenge = self.challenges.get(cid)
            if challenge is None or time.monotonic() > challenge.expires_at:
                self.challenges.pop(cid, None)
                raise HTTPException(403, "Verification challenge expired or unknown.")
            challenge.attempts += 1
            if submitted_code != challenge.code:
                self._emit(
                    f"[FAKE MISTY] Rejected code {submitted_code!r} for {challenge.email} "
                    f"(expected {challenge.code})"
                )
                if challenge.attempts >= 5:
                    self.challenges.pop(cid, None)
                raise HTTPException(403, "Invalid verification code.")

            self.challenges.pop(cid, None)
            self._emit(f"[FAKE MISTY] Confirmed email {challenge.email} -> {challenge.person_id}")
            return json.dumps({
                "issuer": self.issuer,
                "person_id": str(challenge.person_id),
                "email": challenge.email,
            }).encode()

        if path.startswith("/v1/auth/people/") and path.endswith("/status"):
            raw_id = path.removeprefix("/v1/auth/people/").removesuffix("/status")
            try:
                person_id = UUID(raw_id)
            except ValueError as exc:
                raise HTTPException(404, "Person not found.") from exc
            person = self.people.get(person_id)
            active = person["active"] if person is not None else True
            return json.dumps({"issuer": self.issuer, "active": active}).encode()

        raise HTTPException(404, f"Unknown fake Misty path: {path}")


@dataclass
class FakeCluster:
    """In-memory stand-in for Linux useradd, sacctmgr, and ~/.ssh/authorized_keys."""

    keys_dir: Path = field(default_factory=lambda: Path(tempfile.mkdtemp(prefix="rain-fake-keys-")))
    out: TextIO = field(default_factory=lambda: sys.stderr)
    person_logins: dict[UUID, str] = field(default_factory=dict)
    associations: set[tuple[str, str, str]] = field(default_factory=set)
    authorized_keys: dict[str, list[str]] = field(default_factory=dict)

    def _emit(self, text: str) -> None:
        print(text, file=self.out, flush=True)

    def username(self, person_id: UUID, name: str = "") -> str:
        if person_id in self.person_logins:
            return self.person_logins[person_id]
        return rain.username(person_id, name=name)

    def provision_login(self, person_id: UUID, name: str, cluster: str, account: str) -> str:
        if name.strip().lower() == "conflict":
            raise rain.UserConflict("Simulated Linux/Slurm user conflict for testing.")
        if not rain.LABEL.fullmatch(cluster) or not rain.LABEL.fullmatch(account):
            raise rain.SyncError("invalid Slurm cluster or account name")

        login = self.username(person_id, name=name)
        is_new_user = person_id not in self.person_logins
        self.person_logins[person_id] = login

        assoc = (login, cluster, account)
        is_new_assoc = assoc not in self.associations
        self.associations.add(assoc)

        if is_new_user:
            self._emit(f"[FAKE SYSTEM] useradd -m -s /bin/bash -c 'misty-staging={person_id}' {login}")
        if is_new_assoc:
            self._emit(f"[FAKE SLURM]  sacctmgr -i add user {login} Cluster={cluster} Account={account}")
        return login

    def save_ssh_key(self, username: str, key_line: str, keys_dir: str | Path | None = None) -> Path:
        target_dir = Path(keys_dir) if keys_dir is not None else self.keys_dir
        path = rain.save_ssh_key(username, key_line, keys_dir=str(target_dir))
        self._emit(f"[FAKE KEYS]   Saved {path}")
        return path

    def install_authorized_key(self, username: str, key_line: str) -> bool:
        sanitized = key_line.strip()
        keys = self.authorized_keys.setdefault(username, [])
        if sanitized not in keys:
            keys.append(sanitized)
        self._emit(f"[FAKE SSH]    Installed authorized_keys entry for /home/{username}/.ssh/authorized_keys")
        return True

    def get_ssh_key_info(self, username: str, keys_dir: str | Path | None = None) -> dict[str, str] | None:
        target_dir = Path(keys_dir) if keys_dir is not None else self.keys_dir
        key_path = target_dir / f"{username}.pub"
        if key_path.is_file():
            valid, _, sanitized, fp = rain.validate_ssh_public_key(key_path.read_text(encoding="utf-8"))
            if valid:
                return {"key": sanitized, "fingerprint": fp}
        for line in self.authorized_keys.get(username, []):
            valid, _, sanitized, fp = rain.validate_ssh_public_key(line)
            if valid:
                return {"key": sanitized, "fingerprint": fp}
        return None
