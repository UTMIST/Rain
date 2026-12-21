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
| `shared-homes/cutover/` | `/usr/local/lib/rain-directory/` |

`rain.ensure_shared_home` runs `create-home.py` for every registration, so a
host without the NFS mount, the `rain-homes` group (GID 64031) and that script
cannot provision members. `sync.py` runs from its own virtualenv at
`/opt/rain-directory/venv` (it needs `ldap3`) and reads
`/etc/rain-directory/admin.password` and `ca.crt`, which are not tracked.

`test-live-provision.py` loads the Rain module from
`/usr/local/lib/rain-directory/rain-init-candidate.py`. Copy
`src/rain/__init__.py` there before running it.

The scripts in `shared-homes/cutover/` moved the existing homes onto the share
on 2026-12-12. They are kept as a record of that one-time change.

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

## Member firewall

| File | Path on `utmist-z1OPA08` |
| --- | --- |
| `ingress/rain-ingress` | `/usr/local/sbin/rain-ingress` |
| `ingress/rain-ingress.service` | `/etc/systemd/system/` |
| `ingress/rain-ingress.nft` | `/etc/rain-ingress.nft` |
