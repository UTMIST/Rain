# What runs on the compute host

`deploy.sh` installs the Rain package, its six systemd units and the managed
SSH key store. Everything else below was installed by hand on
`utmist-z1OPA08` and is tracked here so the repository matches the host.
`deploy.sh` does not install or remove these files.

Copied from the host on 2026-12-14. When you change one on the host, change it
here too.

## Shared homes and the Tenstorrent node

Background and status commands: [shared-homes/README.md](shared-homes/README.md).

| File | Path on `utmist-z1OPA08` |
| --- | --- |
| `slurm.conf` | `/etc/slurm/slurm.conf` (identical copy on `utmist-tt`) |
| `slurmctld-tt-network.conf` | `/etc/systemd/system/slurmctld.service.d/rain-tt-network.conf` |
| `shared-homes/sync.py` | `/usr/local/lib/rain-directory/sync.py` |
| `shared-homes/create-home.py` | `/usr/local/lib/rain-directory/create-home.py` |
| `shared-homes/test-live-provision.py` | `/usr/local/lib/rain-directory/test-live-provision.py` |
| `shared-homes/rain-directory-sync.service`, `.timer` | `/etc/systemd/system/` |
| `shared-homes/shared-homes.conf` | `/etc/systemd/system/rain.service.d/` and `rain-registration@.service.d/` |
| `rain-maintenance.conf` | `/etc/systemd/system/rain.service.d/00-maintenance.conf` |

`rain.ensure_shared_home` runs `create-home.py` for every registration, so a
host without the NFS mount, the `rain-homes` group (GID 64031) and that script
cannot provision members. `sync.py` runs from its own virtualenv at
`/opt/rain-directory/venv` (it needs `ldap3`) and reads
`/etc/rain-directory/admin.password` and `ca.crt`, which are not tracked.

`test-live-provision.py` loads the Rain module from
`/usr/local/lib/rain-directory/rain-init-candidate.py`. Copy
`src/rain/__init__.py` there before running it.

Not tracked yet: the `utmist-tt` side (slapd, SSSD, the NFS export, the
cache-refresh timer and the reservation guard).

## Telemetry

| File | Path on `utmist-z1OPA08` |
| --- | --- |
| `telemetry/slurm_otel.py` | `/usr/local/lib/rain-otel/slurm_otel.py` |
| `telemetry/rain-slurm-otel.service` | `/etc/systemd/system/` |
| `telemetry/rain-slurm-prolog`, `-epilog`, `-task-prolog` | `/usr/local/bin/` |
| `telemetry/otelcol-config.yaml` | `/etc/otelcol-contrib/config.yaml` |

The collector reads its Lighthouse token from
`/etc/otelcol-contrib/lighthouse-token`, which is not tracked.

The registration broker also sends best-effort OTLP/HTTP logs to the local
collector at `127.0.0.1:4318/v1/logs`, using its existing Lighthouse exporter
and token. It records independent `start` and `end` events for
`registration.request_code`, `registration.verify_code`,
`registration.validate_key`, `registration.provision`, `misty.email_start`,
`misty.email_confirm`, `misty.eligibility`, and, when enabled,
`misty.compute_access`. Terminal outcomes are `success`, `rejected` (HTTP 4xx),
or `error`. Provisioning events mean key registration was attempted; only a
successful end confirms it, and repeats are not distinguished from first-time
signups. A successful keyless verification is not a signup. Requests and
verifications have separate random trace IDs, and events have random IDs. They contain no
email, name, IP address, person or challenge ID, code, key, fingerprint, or
error message. Validation rejected before the broker is not recorded.

Delivery is asynchronous and bounded per broker process. The collector handles
downstream retries; records can be lost if the local collector is unavailable,
the queue fills, or the process exits. Delivery failures and shutdown drops are
logged to the registration journal, not retried across broker processes. Missing
events do not establish that an operation did not happen. To disable these
events, set `RAIN_REGISTRATION_TELEMETRY=0` in
`/etc/misty-slurm-sync/sync.env`; new broker instances read the setting. They
are not sent to Misty and fake-mode registrations do not emit them.

## Member firewall

| File | Path on `utmist-z1OPA08` |
| --- | --- |
| `ingress/rain-ingress` | `/usr/local/sbin/rain-ingress` |
| `ingress/rain-ingress.service` | `/etc/systemd/system/` |
| `ingress/rain-ingress.nft` | `/etc/rain-ingress.nft` |
