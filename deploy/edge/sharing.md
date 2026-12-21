# Registration on the shared compute machine

| Address | Where it goes |
| --- | --- |
| `https://compute.utmist.ca` | Public guide on Vercel |
| `https://utmist.tail459b5e.ts.net` | Tailscale Serve → Rain's private Unix socket |
| `ssh YOUR_LOGIN@compute.utmist.ca` | OpenSSH on the shared machine, using the [client config](../../public-site/ACCESS.md) |

## Set up the host

1. Start with a working Slurm cluster and OpenSSH on the host. From a trusted Rain checkout, install Rain and verify the [managed SSH keys](../ssh/README.md#set-up-managed-ssh-keys). Keep an administrator session open. Configure the production Misty gateway, credential, environment, Slurm cluster and account in `/etc/misty-slurm-sync/sync.env`. The [example environment](../sync.env.example) defaults to staging.
2. In UTMIST's Tailscale admin console, enable MagicDNS and HTTPS certificates. Issuing the certificate publishes the machine's `.ts.net` name in certificate transparency logs.
3. Check `tailscale serve status` and back up existing routes and service overrides. From this directory, run as root:

```sh
install -D -m 0644 shared-portal.conf /etc/systemd/system.attached/rain-web.service.d/shared-portal.conf
systemctl daemon-reload
systemctl enable rain-web
systemctl restart rain-web
curl --fail --unix-socket /run/rain-web/portal.sock http://localhost/health
tailscale serve --bg --https=443 unix:/run/rain-web/portal.sock
```

On the existing host, also point the previous private registration link at the socket so old bookmarks keep working:

```sh
tailscale serve --bg --http=8081 unix:/run/rain-web/portal.sock
```

Use **Machines → utmist → Share** to invite recipients. The tailnet access policy must allow those recipients TCP 443 for Rain and TCP 22 for OpenSSH. Keep public DNS pointing to Vercel. This setup uses Tailscale's certificate for the shared hostname.

## Check the rollout

- On the host, confirm `tailscale serve status` shows **tailnet only** and `ss -lntp 'sport = :8080'` shows no listener. The socket directory must be owned by the dedicated rain-web service account with mode 0700.
- On a personal tailnet that accepted the share, open the public guide and follow **Log in with Misty**. At `https://utmist.tail459b5e.ts.net/api/status`, check for `"ok":true` and the intended environment. Test SSH with the registered key and compare the server fingerprint with the host's.
- From outside Tailscale, verify the guide loads and private registration is unreachable.

To roll back the guide, restore the previous production deployment in Vercel. To withdraw the new HTTPS route, run `tailscale serve --https=443 off`. The existing port 8081 route can continue serving the socket.
