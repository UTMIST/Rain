# Install the private endpoint on the compute host

Use this procedure to add Rain, a DNS server and HTTPS to a Debian or Ubuntu
compute node. Keep a working console open throughout setup.

## Prepare a fresh endpoint

- **Slurm and Misty.** Start with a working Slurm controller, accounting database, cluster and account. Check `sinfo`, `sacctmgr show cluster`, and `sacctmgr show account`. For a bare machine, start with the [Slurm administrator guide](https://slurm.schedmd.com/quickstart_admin.html). The [UTMIST Slurm configuration](../slurm.conf) describes the existing hardware. Obtain the intended gateway URL, environment, dedicated consumer key and roster source from the Misty administrator.
- **Tailscale.** [Install the Linux client](https://tailscale.com/docs/install/linux), run `sudo tailscale up`, and sign the node into UTMIST’s network. Verify `tailscale status` and record `tailscale ip -4`. Member logins use ordinary OpenSSH. If Tailscale SSH is active, confirm independent admin access before turning that feature off.
- **Host tools.** Install OpenSSH server, nginx 1.19.4 or later, dnsmasq-base, nftables, Python 3.10 or later with venv, uv and lego v4 with the Vercel DNS provider. Verify `/usr/bin/lego dnshelp -c vercel`. The sample nginx worker group is `www-data`. Only trusted proxy processes should belong to it.

On an existing node, inventory its DNS, firewall, active listeners, nginx sites,
Tailscale Serve and Funnel mappings, and any NAT or Kubernetes ingress. Retire old
paths to Rain, including ports 8080 and 8081, when switching the portal to its socket.

## Install Rain and its SSH key policy

1. From a clean checkout of the reviewed endpoint release, run `uv build --wheel`. If upgrading, stop `rain-web` and `rain` before the switch. Run the local installer on the compute host with `sudo env NO_RESTART=1 ./deploy/deploy.sh`.
2. Edit the installed root-only `/etc/misty-slurm-sync/sync.env`. Set the Misty gateway URL, environment, API key, roster source, Slurm cluster and account. The [example settings](../sync.env.example) use staging. Keep secrets on the host.
3. If the host already uses PR #1, verify its SSH settings. Otherwise follow the backup, key inventory and OpenSSH configuration steps in the [managed key guide](../ssh/README.md). With no members and an empty key store, skip the existing-device inventory. When reusing a login, check for leftover managed keys. Validate the effective SSH settings for a member login and an administrator before reloading OpenSSH.
4. Keep Rain stopped until the socket configuration below is installed.

## Start private DNS and the portal

Run the following in one root shell from the reviewed checkout. The node IP is
used for both DNS and nginx.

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

Expect `{"status":"ok"}`. Rain should now listen only on the socket, whose
parent directory restricts access to root and the trusted proxy group.

## Issue the HTTPS certificate

DNS-01 proves control of the hostname with a temporary public DNS challenge.
It lets the private server get a trusted certificate while public web traffic
continues to go to Vercel.

1. Create `/etc/rain-edge/acme.env` with `ACME_EMAIL` and `VERCEL_TEAM_ID`. Use your secret manager to write the Vercel DNS token to `/etc/rain-edge/vercel-token`. Both files must be owned by root with mode `0600`. Use the narrowest permissions available. If the credential would grant excessive access, delegate `_acme-challenge.compute.utmist.ca` to a separate challenge zone and configure lego for that provider.
2. In the same root shell, issue the certificate before installing the nginx site.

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

Return to [Deploy in this order](README.md#deploy-in-this-order) for the member
checks and the Tailscale DNS switch.
