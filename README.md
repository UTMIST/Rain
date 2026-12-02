# UTMIST Compute Platform Slurm Setup

## Obtaining Access

Open [compute.utmist.ca](https://compute.utmist.ca/) for the public access
guide. After the private endpoint is enabled, the same address opens the Rain
registration portal on the UTMIST Tailscale network. Use the SSH username shown
after verifying your Misty email and registering your public key.

During the transition, the existing [tailnet portal](http://utmist.tail459b5e.ts.net:8081/)
is available until the compute team retires the old listener. The
[public site deployment guide](public-site/README.md) covers the Vercel cutover.

## Build and test

```sh
uv sync --locked
uv run --locked pytest
uv run --locked rain --help
uv run --locked rain web --help
uv build
```

## Deploy on Slurm 

Configure [managed OpenSSH keys](deploy/ssh/README.md) during the first deployment or migration.
Follow the [private endpoint rollout](deploy/edge/README.md) to stage DNS, HTTPS and firewall changes.

Use the automated deploy script [`deploy/deploy.sh`](deploy/deploy.sh):

```sh
# Or deploy to a remote Slurm node over SSH:
./deploy/deploy.sh <user@slurm-host>
```
