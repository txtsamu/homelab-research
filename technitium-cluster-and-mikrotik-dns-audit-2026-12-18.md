---
type: investigation
tags: [technitium, dns, clustering, zone-transfer, secondary-zone, mikrotik, dhcp, doh, audit, arm1, arm2, arm3, arm4, home]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Technitium clustering and MikroTik DNS configuration audit

Read-only audit after the v15.6.2 rollout. Two questions: (1) does Technitium's native clustering work, and (2) is the MikroTik DNS/DHCP setup correct. No configuration changes were made in this session.

## Time estimate

- About 5-10 minutes total (estimate): API queries to five Technitium nodes plus a handful of RouterOS `print` commands and `dig` checks. No long-running steps.

## 1. Technitium clustering status: NOT initialized anywhere

Queried `/api/settings/get` and `/api/admin/cluster/state?includeServerIpAddresses=true` on every node (passwords read from their existing sources, not printed here):

| Node | `clusterInitialized` | `dnsServerDomain` | State |
|---|---|---|---|
| `home` `192.168.50.200` | `false` | `dns-warp-vm` | standalone |
| `arm1` `192.168.50.40` | `false` | `dns-arm1` | standalone, `.lan` Secondary |
| `arm2` `192.168.50.41` | `false` | `dns-arm2` | standalone, `.lan` Primary (stale) |
| `arm3` `192.168.50.42` | `false` | `dns-arm3.dnscluster.internal` | standalone, `.lan` Secondary |
| `arm4` `192.168.50.43` | `false` | `dns-arm4.dnscluster.internal` | standalone, `.lan` Primary (stale) |

- No node has a `cluster.config` file on disk.
- `arm3` and `arm4` still carry the old `*.dnscluster.internal` domain name from the abandoned v15.4.0 clustering attempt.
- `arm4` still has a leftover `cluster-catalog.dnscluster.internal` zone, type `SecondaryCatalog`, `soaSerial: 0`, `syncFailed: true`, `isExpired: true`.
- Native Technitium Clustering is therefore **not working / not enabled**. As documented previously, the working HA mechanism is plain Primary/Secondary AXFR zone replication, not the Clustering feature.

### Actual `.lan` replication status

| Node | Zone type | SOA serial | `syncFailed` | Verdict |
|---|---|---|---|---|
| `home` `.200` | Primary | 50 | n/a | source of truth |
| `arm1` `.40` | Secondary | 50 | `false` | in sync, replication working |
| `arm3` `.42` | Secondary | 50 | `false` | in sync, replication working |
| `arm2` `.41` | **Primary** | **15** | n/a | **stale drift** |
| `arm4` `.43` | **Primary** | **15** | n/a | **stale drift** |

Primary `.200` zone options confirmed real replication is configured: `notify=SpecifiedNameServers`, `notifyNameServers=[192.168.50.42, 192.168.50.40, 100.68.54.91]`, `zoneTransfer=UseSpecifiedNetworkACL`, same ACL. The `100.68.54.91` entry is the old `vpz` NetBird IP; `vpz` no longer runs Technitium, so it is a harmless stale entry.

Drift proof: `syncyomi.lan` and `perses.lan` resolve on `.200`, `.42`, `.40`, but return **empty/NXDOMAIN on `.41` and `.43`**. Those two nodes are still independent Primaries frozen at serial 15 (2026-08-30) and are **not** being updated by the primary.

## 2. MikroTik DNS configuration

Checked over SSH with:

```
/ip dns print detail
/ip dns static print detail
/ip dhcp-server network print detail
/ip firewall nat print
/ip firewall address-list print where list=lan-dns
:put [:resolve jellyfin.lan]
:put [:resolve github.com]
```

Observed:

- `/ip dns`: `servers=192.168.50.200,192.168.50.42,192.168.50.40,1.1.1.1,1.0.0.1`, `use-doh-server=https://cloudflare-dns.com/dns-query`, `verify-doh-cert=no`, `allow-remote-requests=no`.
- `/ip dns static`: one rule, `regexp="^.*\\.lan$" type=FWD forward-to=192.168.50.200 ttl=1d`, comment "forward .lan to technitium, bypass DoH".
- DHCP network `192.168.50.0/24`: `dns-server=192.168.50.200,192.168.50.42,192.168.50.40` only (no public DNS).
- `lan-dns` address-list contains exactly `.200`, `.40`, `.42` (matches the three DHCP-advertised resolvers).
- Live router resolution: `jellyfin.lan` -> `192.168.50.200`, `github.com` -> `157.155.223.240` (DoH path works).
- NAT rules redirect hard-coded-DNS clients (Samsung TV `.31`, iQOO `.26`, Redmi `.3`) to `.200`/`.40` as previously configured.

### Verdict: current client-facing DNS config is correct

- DHCP advertises only the three healthy resolvers, with no public fallback that could race `.lan` into NXDOMAIN (matches the 2026-10-19 fix).
- All three advertised resolvers answer `.lan` and public names correctly.
- Router's DoH bypass for `.lan` works, and `allow-remote-requests=no` keeps the router from acting as an open resolver.
- Omitting `arm2`/`arm4` from DHCP and `lan-dns` is actually the right call right now, because their `.lan` zones are stale.

### Issues / caveats found

1. **`arm2` and `arm4` are stale independent Primaries** (serial 15 vs 50). They answer DNS on their LAN IPs but are missing newer records. Either convert them to `Secondary` of `.200`, or stop/disable their Technitium service so nobody queries them accidentally.
2. **Router's own `.lan` lookup has a single point of failure**: the static FWD rule targets only `.200`. LAN clients are unaffected because DHCP gives them `.200`, `.42`, `.40`, but if `.200` is down the router itself cannot resolve `.lan` names. RouterOS `forward-to` accepts one address, so fixing this needs a different approach (e.g. moving the `.lan` forward target/script, or relying on router using multiple servers without DoH).
3. **Clustering remnants** on `arm3`/`arm4` (`dnscluster.internal` domain name, `arm4` stale `cluster-catalog` zone) are dead weight from the old failed cluster attempt. Clean up if desired.
4. **`verify-doh-cert=no`** on the router's DoH client is a minor security hardening gap; enabling cert verification is optional.
5. Public DNS entries `1.1.1.1`/`1.0.0.1` remain in `/ip dns servers`. They are not advertised via DHCP and DoH takes precedence for router traffic, so they are not breaking anything; only relevant as a fallback path if DoH fails.

## Verification commands (re-run)

```bash
# Technitium cluster initialized? (repeat per node; use node's admin password)
TOK=$(curl -s "http://192.168.50.200:5380/api/user/login?user=admin&pass=<PW>" | jq -r .token)
curl -s -H "Authorization: Bearer $TOK" "http://192.168.50.200:5380/api/admin/cluster/state?includeServerIpAddresses=true" | jq
curl -s -H "Authorization: Bearer $TOK" "http://192.168.50.200:5380/api/zones/list" | jq '.response.zones[] | {name,type,soaSerial,syncFailed}'

# Compare .lan serial + a newer record across all nodes
for ip in 192.168.50.200 192.168.50.40 192.168.50.41 192.168.50.42 192.168.50.43; do
  echo "$ip serial=$(dig +short @$ip lan SOA 2>/dev/null | awk '{print $3}') syncyomi=$(dig +short @$ip syncyomi.lan)"
done

# MikroTik check
sshpass -p '<MIKROTIK_PASSWORD>' ssh admin@192.168.50.1 \
  '/ip dns print detail; /ip dns static print detail; /ip dhcp-server network print detail; :put [:resolve jellyfin.lan]'
```

## Not verified / open items

- No record add/delete propagation test was run; relied on matching SOA serial 50 and `syncFailed: false` on `.40`/`.42`.
- Did not touch/convert `arm2`/`arm4` zones, clean up cluster remnants, or change any MikroTik setting.
- Did not enumerate every `.lan` record to quantify the full drift set on `.41`/`.43`; two newer records (`syncyomi.lan`, `perses.lan`) were enough to prove it.

## Related

- [[technitium-dns-3node-cluster-deployment]]
- [[technitium-lan-secondary-zone-real-replication]]
- [[mikrotik-dhcp-public-dns-fallback-lan-nxdomain]]
- [[mikrotik-doh-bypasses-local-dns-for-lan-domains]]
- [[technitium-dns-update-15-6-2-all-hosts-2026-12-18]]

## References

- [Technitium API docs (cluster state endpoint)](https://github.com/TechnitiumSoftware/DnsServer/blob/master/APIDOCS.md)
- [Technitium blog: Understanding Clustering And How To Configure It](https://blog.technitium.com/2025/11/understanding-clustering-and-how-to.html)
- No other external sources; findings derived on-box.
