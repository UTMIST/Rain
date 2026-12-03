# Member login and job limits

Members can SSH to submit a job before receiving an allocation. The login
slice permits two CPU equivalents, 2 GiB RAM and 256 tasks. GPU access belongs
to Slurm jobs. Administrators keep their existing login policy.

Use the checked-in Slurm configuration on a supported cgroup v2 release.
After draining the node, install `cgroup.conf` alongside `slurm.conf`. Install
the login files as root and reload systemd:

```sh
install -D -m 0755 rain-member-slices /usr/local/lib/systemd/system-generators/rain-member-slices
install -D -m 0644 member-login.conf /usr/local/lib/rain/member-login.conf
systemctl daemon-reload
```

For an existing member, inspect `systemctl cat user-UID.slice`. In a fresh SSH
session, check `cat /proc/self/cgroup` and that GPU access is denied.
Submit a CPU-only job and two simultaneous one-GPU jobs. Check the effective
CPU set, memory limit and GPU device access inside each allocation. Leave
registration and member SSH paused until these checks pass.
