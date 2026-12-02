# Install the private endpoint on the compute host

Use a Debian or Ubuntu compute node. Keep an administrator console open.

## Prepare a fresh endpoint

| Needed | Check |
| --- | --- |
| Slurm cluster and accounting | `sinfo`, `sacctmgr show cluster`, `sacctmgr show account`. For a new cluster, see the [Slurm setup guide](https://slurm.schedmd.com/quickstart_admin.html) and [UTMIST config](../slurm.conf). |
| UTMIST Tailscale | [Install Tailscale](https://tailscale.com/docs/install/linux), run `sudo tailscale up` and check `tailscale status`. Member keys use OpenSSH. Confirm console access before disabling Tailscale SSH. |
| Host tools | OpenSSH server, nginx ≥ 1.19.4, dnsmasq-base, nftables, Python ≥ 3.10 with venv, uv, and lego v4. Check `/usr/bin/lego dnshelp -c vercel`. |
| Admin access | UTMIST Tailscale policy and DNS, the public DNS zone for certificate issuance, and a Misty gateway credential and roster source. |

**Upgrading?** Record existing listeners, firewall rules, nginx sites, Tailscale Serve/Funnel mappings and port forwards. Retire old Rain listeners on 8080/8081 as you switch to the socket.

## Install Rain and its SSH key policy

1. On upgrades, stop `rain-web` and `rain`. From a clean release checkout, run `uv build --wheel` then `sudo env NO_RESTART=1 ./deploy/deploy.sh`.
2. Set the gateway URL, environment, API key, roster source, Slurm cluster and account in root-only `/etc/misty-slurm-sync/sync.env`. [Example settings](../sync.env.example) default to staging.
3. Apply or verify the [managed SSH key policy](../ssh/README.md). Check for leftover keys before reusing a username. On an empty host, skip the key inventory.
4. Check effective SSH settings for a member and an administrator before reloading OpenSSH. Start Rain after installing the socket below.

## Start private DNS and the portal

From the checkout, use one root shell for these commands and the certificate setup.

```sh
cd deploy/edge
ts_ip=$(tailscale ip -4)
test -n "$ts_ip" || exit 1
install -d -m 0755 /etc/rain-edge /usr/local/libexec
install -d /etc/systemd/system/rain-web.service.d /etc/systemd/system/nginx.service.d
install -m 0644 portal-proxy.conf /etc/systemd/system/rain-web.service.d/
install -m 0644 nginx-tailnet.conf /etc/systemd/system/nginx.service.d/
sed "s/TAILNET_IPV4/$ts_ip/g" dnsmasq.conf.in > /etc/rain-edge/dnsmasq.conf
dnsmasq --test --conf-file=/etc/rain-edge/dnsmasq.conf
install -m 0644 rain-dns.service rain-certificate.service rain-certificate.timer /etc/systemd/system/
install -m 0755 rain-certificate /usr/local/libexec/rain-certificate
systemctl daemon-reload
systemctl enable --now rain-dns rain rain-web
curl --fail --unix-socket /run/rain-web/portal.sock http://localhost/health
```

Expect `{"status":"ok"}`. Verify Rain listens only on the socket. Limit its parent directory to root and the trusted nginx group (`www-data` in the supplied config).

## Issue the HTTPS certificate

Use a DNS-01 challenge so public web traffic can stay on Vercel. Create these root-owned files with mode `0600`.

| File | Contents |
| --- | --- |
| `/etc/rain-edge/acme.env` | `ACME_EMAIL` and `VERCEL_TEAM_ID` |
| `/etc/rain-edge/vercel-token` | DNS token from your secret manager |

Use the narrowest DNS credential available. If it grants excessive access, delegate `_acme-challenge.compute.utmist.ca` to a separate zone and configure lego for that provider.

```sh
systemctl start rain-certificate
sed "s/TAILNET_IPV4/$ts_ip/g" nginx.conf.in > /etc/nginx/conf.d/rain.conf
nginx -t && systemctl enable --now nginx && systemctl reload nginx
systemctl enable --now rain-certificate.timer
systemctl list-timers rain-certificate.timer
```

Check `nginx -T` for competing listeners. Monitor certificate expiry and failed
issuance. Test renewal with the ACME staging directory in a separate state path.

## Restrict network access

In the Tailscale access policy, add the following grant to the existing
`grants` list after adding `"tag:rain": ["autogroup:admin"]` to `tagOwners`. Use the member group
approved by your team. This example allows all tailnet members.

```json
{
  "src": ["autogroup:member"],
  "dst": ["tag:rain"],
  "ip": ["tcp:22", "tcp:443", "udp:53", "tcp:53"]
}
```

On the node, validate `nft -c -f rain-ingress.nft` from `deploy/edge`, then
integrate [the table](rain-ingress.nft) using the host’s persistent firewall
manager. It restricts host-bound SSH, DNS and web traffic to Tailscale and
closes direct Rain TCP access. Preserve existing firewall tables. If K3s or
another service forwards traffic, review its published ports separately.

Continue with the [Tailscale DNS switch](README.md#deploy-in-this-order).

## Check the live host

- On a member device, confirm a trusted HTTPS certificate and the SSH host fingerprint. An unregistered key must fail SSH. An inactive Misty member must be unable to register.
- Disconnect Tailscale, including on the campus LAN. Check that the node’s LAN and public IPv4/IPv6 addresses cannot reach the private services or the legacy portal port.
- If K3s runs on the host, check that its ingress has not taken port 443. Check broader grants and device sharing for unintended access.
- If a member still sees Vercel, check Tailscale DNS and the browser’s system resolver. The private resolver returns an A record and empty AAAA/HTTPS answers. Include exit-node clients in the restricted nameserver setting if needed.
- With console access, reboot and repeat the member checks. Verify firewall persistence, service startup and the certificate renewal timer.
