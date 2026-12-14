# Rain shared homes and Tenstorrent compute

Misty-managed users log in to the NVIDIA host and can request TT interactively:

```sh
srun -p tt --gres=tt:1 -c 2 --mem=4G --time=01:00:00 --pty bash
source /opt/rain-tt-runtime/ttnn-0.66.0/bin/activate
```

`exit` releases the allocation. The `tt` partition is not the default. It
offers 28 schedulable logical CPUs, 480000 MiB of memory and four N300 boards.
Slurm restricts jobs to the requested boards and sets `TT_VISIBLE_DEVICES`.
Processes outside Slurm are not subject to Slurm's device isolation.

Managed `/home/msty-*` directories resolve to `/srv/rain-homes/msty-*` on
both nodes. TT hosts the NFSv4 filesystem, backed by the dedicated, physically
reserved 1 TiB `/srv/rain-homes-volume.img`. The NVIDIA host automounts it
over the private link. The export is restricted to that host and uses
`root_squash`; normal user data access is governed by matching numeric
UIDs/GIDs and directory permissions. This is AUTH_SYS NFS, not encrypted NFS.

The original NVIDIA home directories are retained in
`/home/.rain-controller-before-shared-20261212`. Original TT-local directories
are retained in `/home/.rain-tt-before-shared-20261212`; copies of their
contents are also in `.rain-tt-local-before-shared-*` within the shared home.
`.rain-rsync-overwritten-*` directories preserve earlier destination versions;
`.rain-rsync-partial-*` directories are retained transfer artifacts. Do not
remove backups or artifacts without a separate verification and approval.

Rain/Misty on NVIDIA remains the account and offboarding authority. Its
managed UID/GID range is 30000–39999; automatic local allocations on both
hosts are limited below that range. `rain-directory-sync.timer` mirrors active
managed users and safe managed groups over TLS into LDAP on TT. TT SSSD
provides POSIX lookup; it does not provide password authentication. The TT SSH
configuration denies direct `msty-*` logins. The cache-refresh timer
invalidates SSSD and NFS group caches when the committed directory revision
changes. Unmanaged supplementary groups are not mirrored and are rejected for
TT jobs.

The dedicated NFS mount and LDAP/SSSD are dependencies for shared homes and
new account provisioning. The controller home mountpoint is inaccessible when
the mount is unavailable, preventing silent writes to a local fallback.
The installed Rain package was updated to create shared homes; preserve that
integration and its tests when upgrading Rain.
`rain-homes-reservation-guard.service` disables discard on the dedicated loop
device so a trim cannot silently release its physical reservation. The existing
scheduled fstrim job also does not select this systemd-only mount.

Useful status commands:

```sh
systemctl status 'srv-rain\x2dhomes.mount'
systemctl status rain-directory-sync.timer        # NVIDIA
systemctl status slapd sssd nfs-server            # TT
systemctl status rain-directory-cache-refresh.timer # TT
```

Node and TT allocation metrics, chip metrics, and bounded-retry job traces
continue to be sent to Lighthouse. Both hosts need matching
`/etc/slurm/slurm.conf` files; Slurm uses Tailscale and shared MUNGE trust.
