# UTMIST Compute Platform Slurm Setup

## Get compute access

Start with the [first login guide](public-site/ACCESS.md). It walks you through
getting a Tailscale invite, registering your laptop, and signing in with SSH.
Keep the guide open while you use [the compute portal](https://compute.utmist.ca/).

Before the private hostname cutover, members use the [original tailnet portal](http://utmist.tail459b5e.ts.net:8081/)
and SSH host `utmist.tail459b5e.ts.net`. After cutover, use `compute.utmist.ca`
for both. To update the public instructions, [edit and preview the guide](public-site/README.md).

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
