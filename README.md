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

## Deploy the private compute endpoint

The [operator guide](deploy/edge/README.md) shows where the hostname points
before and after the switch, how to install the endpoint on a Slurm node, and
which setting a Tailscale administrator changes to go live.
