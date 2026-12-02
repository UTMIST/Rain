# Private Rain endpoint at compute.utmist.ca

Public DNS continues to serve the static Vercel guide. UTMIST clients using
Tailscale DNS send queries for **compute.utmist.ca** to the compute node. Its
dedicated DNS listener returns the node's Tailscale IPv4 address. The same
address hosts OpenSSH and an HTTPS proxy to Rain. A dedicated DNS zone also
keeps AAAA and HTTPS record lookups from falling through to public Vercel.

These examples target a Debian/Ubuntu node running systemd, kernel-mode
Tailscale, OpenSSH, nginx 1.19.4+, dnsmasq-base, nftables and lego v4 with the
Vercel DNS provider. Install the distribution packages or a verified upstream
build and check the executable paths in the units. Use an administrator console
or a second verified tailnet SSH session when changing ingress.

## Prepare the host

1. Complete the [managed-key migration](../ssh/README.md). Record the current
   DNS, access policy, firewall and listeners. Review existing nginx sites,
   Tailscale Serve and Funnel mappings, routing through other proxies, and any
   NAT/port forwarding. Retire old paths serving Rain, including port 8081.
   Use ordinary OpenSSH on the tailnet address. If Tailscale SSH is active,
   switch it off only after confirming independent administrator access.
2. Confirm the intended Misty environment, gateway URL and its dedicated
   consumer key in sync.env. Rain defaults to staging. Check the installed
   nginx worker group (www-data in the example). Only trusted proxy processes
   should belong to this group. The portal socket's parent is root-owned and
   inaccessible to other users.
3. As root, from the reviewed repo, install the files below. Confirm the
   address from `tailscale ip -4` is this compute node's address. Install the
   nginx site after the first certificate is issued. If nginx serves other
   sites, review its effective listeners with `nginx -T`. The compute service
   needs a dedicated tailnet listener.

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
systemctl enable --now rain-dns
systemctl restart rain-web
```

Confirm the Rain service owns /run/rain-web/portal.sock and no longer listens on
TCP. A successful `curl --unix-socket /run/rain-web/portal.sock http://localhost/health`
from the administrator session verifies this step.

## HTTPS and renewal

Use public DNS-01 so the public Vercel site and the private nginx endpoint
can each have a trusted certificate for the same hostname. The certificate
service only needs access to manage DNS challenges. Scope the credential to
the UTMIST team and the narrowest permissions available. If the team cannot
issue an acceptably scoped token, delegate the public _acme-challenge record to
a separately managed challenge zone and configure its ACME provider instead.

Create /etc/rain-edge/acme.env (root, 0600) with ACME_EMAIL and VERCEL_TEAM_ID.
Write the Vercel token directly to /etc/rain-edge/vercel-token (root, 0600)
using your secret manager. Keep values out of Git, command history and chat.
Systemd passes the credential file to lego. Use the public recursive resolver
for DNS-01 propagation checks. Confirm `lego --version` and
`lego dnshelp -c vercel` on the installed v4 release.

```sh
systemctl start rain-certificate
sed "s/TAILNET_IPV4/$ts_ip/g" nginx.conf.in > /etc/nginx/conf.d/rain.conf
nginx -t && systemctl reload nginx
systemctl enable --now rain-certificate.timer
systemctl list-timers rain-certificate.timer
```

Start nginx if this is its first installation. Monitor certificate expiry
and failed rain-certificate units. The initial issue checks the DNS credential;
exercise renewal against the ACME staging directory in a separate state path
before relying on unattended renewal.

## Restrict reachability

Merge a server tag (for example tag:rain) and a member grant into the existing
tailnet policy. Give tag ownership to tailnet administrators and tag the compute
node. The grant on that node is:

```json
{
  "src": ["autogroup:member"],
  "dst": ["tag:rain"],
  "ip": ["tcp:22", "tcp:443", "udp:53", "tcp:53"]
}
```

Review broader grants, ACLs and device sharing because permissions are additive.
Test using an ordinary member account. In the host's persistent firewall,
integrate rain-ingress.nft (IPv4 and IPv6). It expects a dedicated compute
node: it closes off-tailnet SSH, HTTP(S) and DNS and retires direct portal TCP
access. Review other services before applying. Validate with
`nft -c -f rain-ingress.nft`, then load using the host's firewall manager.
Keep the separate admin session while testing. Avoid flushing other tables.

In the Tailscale admin console's **DNS → Nameservers**, add a custom nameserver
at the compute node's Tailscale IPv4 address. Restrict it to the exact domain
**compute.utmist.ca**. Keep the parent utmist.ca on its normal public resolver.
Enable the nameserver for exit-node clients if those clients need access.
Members must accept Tailscale DNS and use the system resolver in their browser.
If a browser still shows the public guide, reopen it after DNS cache expiry and
check for a custom secure DNS resolver overriding the OS.

## Acceptance and rollback

- On an ordinary member device, check the name using the OS resolver. It should
  resolve to the compute node. Direct queries to its private resolver should
  return the tailnet A record, an empty AAAA/HTTPS answer, and handle DNS over
  TCP. The public parent domain should resolve as before.
- Open https://compute.utmist.ca, verify the certificate name and issuer,
  request a code, register a public key, and open a new SSH session with that
  key. Confirm the host key fingerprint with the compute administrator. An
  unregistered key should fail. A member with inactive Misty eligibility
  should be unable to register.
- From an off-tailnet device and from the campus LAN with Tailscale disconnected,
  load the public guide. Confirm the private registration routes are absent,
  SSH cannot reach the compute node, and the node's LAN/public IPv4 and IPv6
  addresses cannot reach the private listeners or the legacy portal port.
- Reboot with console access and repeat member DNS, HTTPS and SSH checks.
  Check the timer, firewall persistence, and service logs.

To roll back private discovery, remove only the exact restricted nameserver.
Clients will return to the public guide as DNS caches expire. Retain the
firewall, managed SSH keys and administrator access. Restore the last working
private proxy/DNS configuration if needed. Public Vercel DNS stays in place.
