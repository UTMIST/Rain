# UTMIST Compute Platform Slurm Setup

[(this) Github repo](https://github.com/UTMIST/rain)

## Get compute access

Follow the [three-step member guide](public-site/ACCESS.md) to join Tailscale, register your key and SSH into `compute.utmist.ca`.

Before the hostname switch, use the [old registration portal](http://utmist.tail459b5e.ts.net:8081/) and SSH to `utmist.tail459b5e.ts.net`.

## Build and test

```sh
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

```
./deploy/deploy.sh <user@slurmserverurl>
```

And then enter the admin password a bunch of times.

- [Compute host and Tailscale DNS](deploy/edge/README.md)
- [Public guide on Vercel](public-site/README.md)
