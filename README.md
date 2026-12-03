# UTMIST Compute Platform Slurm Setup

[(this) Github repo](https://github.com/UTMIST/rain)

## Get compute access

Follow the [three-step member guide](public-site/ACCESS.md) to accept the compute machine share, register your key and SSH into `compute.utmist.ca`.

[Log in with Misty](https://utmist.tail459b5e.ts.net/) while connected to Tailscale.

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

```
./deploy/deploy.sh <user@slurmserverurl>
```

And then enter the admin password a bunch of times.

- [Private registration on the shared compute host](deploy/edge/sharing.md)
- [Public guide on Vercel](public-site/README.md)
