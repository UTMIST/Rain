# UTMIST Compute Platform Slurm Setup

[(this) Github repo](https://github.com/UTMIST/rain)

## Get compute access

Follow the [three-step member guide](public-site/ACCESS.md) to accept the compute machine share, register your key and SSH into `compute.utmist.ca`.

[Log in with Misty](https://utmist.tail459b5e.ts.net/) while connected to Tailscale.

### Compute terms and conditions

The [compute terms](public-site/ACCESS.md#utmist-compute-terms-and-conditions) are part of step two of the member guide, at <https://compute.utmist.ca/#terms>. The private portal shows the same text and refuses to register a key until the member agrees to it. That includes adding a device and registering the same key again. Existing SSH logins keep working, and Rain keeps no record of who agreed.

An API client sends the `terms_version` from `GET /api/status` as `accepted_terms` in `POST /api/verify-code` once the member has agreed. A key without the current version gets HTTP 400 and the emailed code stays valid. Verifying an email without a key needs no agreement.

## Build and test

```sh
npm --prefix public-site ci
npm --prefix public-site run build:all
uv sync --locked
uv run --locked pytest
uv run --locked rain --help
uv run --locked rain web --help
uv build
```

### Development

```sh
uv run --locked rain web --fake # for testing webui
```

## Deploy

Rain ships as a systemd portable service image built with Nix. The Slurm host
needs Nix with flakes enabled, `git`, and `portablectl` (systemd 239+).
Deployment pulls `main` from GitHub, installs one immutable image in
`/var/lib/portables/rain.raw`, attaches its units, and keeps configuration and
state on the host. Configure and reload [the managed SSH key policy](deploy/ssh/README.md#set-up-managed-ssh-keys)
first. Deployment refuses activation if the effective member policy or existing
key store fails validation. Provisioning also requires the host's
[shared-home mount](deploy/shared-homes/README.md).

```sh
sudo ./deploy/deploy.sh
```

The first deployment installs `/usr/local/bin/rain-deploy` and enables
`rain-deploy.timer`, which checks the selected branch every five minutes. A
manual deployment saves its repository, branch and checkout path in root-only
`/etc/rain-deploy.conf`; the timer refuses a checkout with a different origin.
An update checks that `rain-offboard.timer` is active before recording the
commit. A failed switch restores the previous image and profile; an interrupted
switch is recovered on the next invocation, before contacting Git.
View updates with `journalctl -u rain-deploy.service`, or
disable automatic updates with `sudo systemctl disable --now rain-deploy.timer`.

The optional reverse-proxy drop-in still lives under `deploy/`; everything else
runs from the image.

- [Private registration on the shared compute host](deploy/edge/sharing.md)
- [Public guide on Vercel](public-site/README.md)
