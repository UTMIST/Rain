# Optional UTMIST tailnet split DNS

Production uses [machine sharing](sharing.md). The steps below apply only to a deployment where users join the UTMIST tailnet.

Public DNS points to Vercel.

After the switch, **the compute host runs a DNS server for this one name**.

| Where you connect from | Where `compute.utmist.ca` takes you |
| --- | --- |
| Public internet | Vercel’s joining guide (PR #3) |
| UTMIST Tailscale with Tailscale DNS enabled | Rain registration on HTTPS, or OpenSSH on port 22 |

## Deploy in this order

1. **On the compute host:** [Install the endpoint](install.md). Save the address from `tailscale ip -4`.
2. **In [Tailscale admin](https://login.tailscale.com/admin):** Tag the machine `tag:rain`. Grant members TCP 22 and 443 plus TCP and UDP 53. [Access policy and firewall](install.md#restrict-network-access)
3. **On a member’s device:** Run the checks below with the node’s Tailscale IP in place of `NODE_IP`. Expect that IP twice, then `{"status":"ok"}` over trusted HTTPS.
4. **In [Tailscale DNS](https://login.tailscale.com/admin/dns):** Add a custom nameserver at the node’s IP. Turn on **Restrict to domain** and enter exactly `compute.utmist.ca`. Keep public DNS on Vercel.

```sh
dig @NODE_IP compute.utmist.ca A +short
dig +tcp @NODE_IP compute.utmist.ca A +short
curl --fail --resolve compute.utmist.ca:443:NODE_IP https://compute.utmist.ca/health
```

<details>
<summary>Run the step 3 checks from Windows PowerShell</summary>

```powershell
Resolve-DnsName compute.utmist.ca -Type A -Server NODE_IP -DnsOnly
Resolve-DnsName compute.utmist.ca -Type A -Server NODE_IP -DnsOnly -TcpOnly
curl.exe --fail --resolve compute.utmist.ca:443:NODE_IP https://compute.utmist.ca/health
```

</details>

## Verify the switch

- **On Tailscale:** Register a key at `https://compute.utmist.ca` and run `ssh YOUR_LOGIN@compute.utmist.ca`.
- **Off Tailscale:** Open the public page. Confirm private registration and compute SSH are unreachable. [Full host checks](install.md#check-the-live-host)
- **Rollback:** Remove the restricted nameserver in Tailscale. Members return to Vercel as DNS caches expire.
