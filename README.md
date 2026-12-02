# UTMIST Compute Platform Slurm Setup

[(this) Github repo](https://github.com/UTMIST/rain)

## Obtaining Access

current compute platform access instructions:

1. install [tailscale](https://tailscale.com/download) and ask someone on the compute team (currently Lucas or Andrei on discord) for an invite link to our Tailnet
2. Create a public ssh key for yourself (if you don't have one). Use `ssh-keygen -t ed25519` or [here are more thorough instructions on how to do it](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/generating-a-new-ssh-key-and-adding-it-to-the-ssh-agent) the keys will be in `~/.ssh/` on MacOS / Linux.
3. Turn Tailscale connection on, and navigate to http://utmist.tail459b5e.ts.net:8081/ follow the instructions there.
4. ssh into compute platform `ssh <username_you_picked>@utmist.tail459b5e.ts.net` (if that doesn't work try `ssh -i <path to your ssh key> <username_you_picked>@utmist.tail459b5e.ts.net`)
5. the machine is running "[slurm](https://slurm.schedmd.com/overview.html)" for managing jobs. The exact setup and instructions are not ready yet, but you can ask llms for help on how to do things. Here are decent [docs](https://hpc-docs.cubi.bihealth.org/slurm/cheat-sheet/) (not for our machines though)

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

## Deploy on Slurm 

Configure [managed OpenSSH keys](deploy/ssh/README.md) during the first deployment or migration.

Use the automated deploy script [`deploy/deploy.sh`](deploy/deploy.sh):

```sh
# Or deploy to a remote Slurm node over SSH:
./deploy/deploy.sh <user@slurm-host>
```
