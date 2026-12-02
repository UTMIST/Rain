# Give the public guide and private compute host the same name

Before this rollout, public DNS points `compute.utmist.ca` to Vercel. The
documented member workflow uses `utmist.tail459b5e.ts.net:8081` for registration
and `utmist.tail459b5e.ts.net` for SSH. Check those listeners on the host before
making changes.

After rollout, a member can type the same address as a first-time visitor and
reach a different machine. This is **split DNS**.

| Who opens `compute.utmist.ca`? | Who answers DNS? | Where does the connection go? |
| --- | --- | --- |
| A visitor outside UTMIST Tailscale | Their public resolver | Vercel serves the public website. PR #3 publishes the joining guide there. |
| A connected member using Tailscale DNS | **The compute machine itself**, running dnsmasq | HTTPS opens Rain registration. SSH connects to OpenSSH on the same machine. |

Tailscale tells member devices which DNS server to ask for this one name.
The compute host returns its Tailscale IP. nginx accepts HTTPS there and passes
requests to Rain through a local socket. Tailscale access rules and the host
firewall restrict who can connect. Changing a DNS answer alone grants no access.

## Deploy in this order

1. **Prepare the compute host.** You need a Linux administrator account with console access, a working Slurm cluster, a Misty gateway credential, and access to the public DNS zone for certificate issuance. Follow the [host installation steps](install.md) for a fresh endpoint or an upgrade. Record the address from `tailscale ip -4`.
2. **Grant member access in Tailscale.** A UTMIST tailnet administrator must sign in to the [admin console](https://login.tailscale.com/admin). Under **Access controls**, give administrators ownership of `tag:rain` and grant the intended members access to that tag on TCP 22 and 443 and **both UDP and TCP 53**. Under **Machines**, apply the tag to the compute host. Review broader grants and shares because permissions add together. [Example policy and host firewall](install.md#restrict-network-access)
3. **Test before changing DNS.** On an authorized member device, substitute the node’s Tailscale IPv4 for `NODE_IP` below. Both DNS queries must return that IP. HTTPS must return Rain’s `{"status":"ok"}` with a trusted certificate. If the node also runs K3s, confirm its ingress has not claimed port 443.

   ```sh
   dig @NODE_IP compute.utmist.ca A +short
   dig +tcp @NODE_IP compute.utmist.ca A +short
   curl --fail --resolve compute.utmist.ca:443:NODE_IP https://compute.utmist.ca/health
   ```

4. **Switch the hostname.** In [Tailscale DNS](https://login.tailscale.com/admin/dns), select **Nameservers → Add nameserver → Custom**. Enter the compute node’s Tailscale IP, enable **Restrict to domain**, enter exactly `compute.utmist.ca`, and save. Include exit-node clients if your members use them. Leave the public Vercel DNS record in place.

## Verify the switch

| Test | Expected result |
| --- | --- |
| Connected member with Tailscale DNS enabled | Open `https://compute.utmist.ca` normally. Verify your Misty email, register a public key, and SSH with the assigned username. Confirm the host fingerprint with the compute team. |
| Key or member without approval | An unregistered key fails SSH. An inactive Misty member cannot register a key. |
| Disconnected device, including on the campus LAN | The same URL opens Vercel. Private registration and compute SSH are unreachable, including via the node’s LAN or public IPv4 and IPv6 addresses and the legacy portal port. |
| Controlled host reboot with console access | Member DNS, HTTPS and SSH still work. Check the firewall and certificate renewal timer. |

If a connected browser still shows Vercel, confirm the device accepts Tailscale
DNS and the browser uses the system resolver. The private server answers A
queries with the node IP and returns empty AAAA and HTTPS answers. Other
`utmist.ca` names continue to use their usual DNS.

**Roll back the switch** by removing only the restricted `compute.utmist.ca`
nameserver in Tailscale. As DNS caches expire, members reach Vercel again.
Keep the firewall and managed keys in place while repairing the private endpoint.
