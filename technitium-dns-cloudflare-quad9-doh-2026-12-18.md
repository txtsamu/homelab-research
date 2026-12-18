---
type: how-to
tags: [technitium, dns, doh, forwarders, cloudflare, quad9, adguard, mullvad, performance, cluster, arm1, arm2, arm3, arm4, home]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Switch Technitium DoH forwarders to Cloudflare and Quad9

Request: "Why not use cloudflare DoH?" Follow-up to [[technitium-dns-performance-tuning-2026-12-18]]. Chosen option: **Cloudflare + Quad9**. All 5 Technitium nodes now forward over DoH to Cloudflare (`1.1.1.1`, `1.0.0.1`) and Quad9 (`9.9.9.9`, `149.112.112.112`). The previous AdGuard endpoints were removed.

Base repo commit before this note: `f543359` on `~/code/homelab-research` `master`.

## Time estimate

- Applied change (backups on 5 nodes, config updates, verification, re-benchmark): about 40 s wall clock, measured from backup mtime `13:21:15` to benchmark output `13:21:55` WIB. No long-running steps.
- Provider reachability and latency comparison before the change: under 1 min.

## Why the question came up

There was no documented reason to avoid Cloudflare. The earlier note [[technitium-cloudflare-doh-forwarder]] (2026-09-24) actually configured Cloudflare + Google + Quad9 DoH. The cluster later had AdGuard (`94.140.14.14`, `94.140.15.15`) + Mullvad (`194.242.2.2`) with no recorded change note. Measured from the workstation before switching:

| Provider | IP | ICMP avg RTT | DoH GET code / total |
|---|---|---:|---|
| Cloudflare | `1.1.1.1` | 2.21 ms | 200 / 11-24 ms |
| Cloudflare | `1.0.0.1` | 2.38 ms | 200 / 13-14 ms |
| Quad9 | `9.9.9.9` | n/a | 200 / 24 ms cold |
| Quad9 | `149.112.112.112` | n/a | 200 / 9 ms cold |
| AdGuard | `94.140.14.14` | 15.17 ms | 200 / 48-51 ms |
| AdGuard | `94.140.15.15` | 14.53 ms | 200 / 48-51 ms |
| Mullvad | `194.242.2.2` | n/a | timed out; removed in previous tuning step |

Two additional reasons to move away from AdGuard: it was ~7x higher RTT than Cloudflare from this network, and AdGuard's default `94.140.14.14`/`94.140.15.15` endpoints add upstream ad/tracker filtering on top of Technitium's own blocklists, making local blocking behavior harder to predict and log. Choosing Cloudflare + Quad9 keeps two providers in the concurrent forwarder pool while dropping the filtering overlay and the dead Mullvad endpoint.

## Pre-change backups

Fresh API backups verified with `unzip -tq` before the change:

```bash
DIR=/tmp/opencode/techcluster
for pair in home:192.168.50.200 arm1:192.168.50.40 arm2:192.168.50.41 arm3:192.168.50.42 arm4:192.168.50.43; do
  name=${pair%%:*}; ip=${pair##*:}; tok=$(cat "$DIR/$name.token")
  out="$DIR/backups/technitium-$name-pre-cloudflare-quad9-2026-12-18.zip"
  http=$(curl -sS -H "Authorization: Bearer $tok" -o "$out" -w '%{http_code}' \
    "http://$ip:5380/api/settings/backup?authConfig=true&clusterConfig=true&webServiceSettings=true&dnsSettings=true&logSettings=true&zones=true&allowedZones=true&blockedZones=true&blockLists=true&apps=true&scopes=true")
  printf '%s http=%s size=%s zip_test=' "$name" "$http" "$(stat -c %s "$out" 2>/dev/null)"
  unzip -tq "$out" >/dev/null 2>&1 && echo OK || echo FAIL
done
```

Result: all 5 HTTP 200 and zip test OK (6.16-7.34 MB each).

## Commands run to change settings

Every POST includes `forwarderProtocol=Https` and `cacheMaximumEntries=50000` to preserve the earlier tuning and avoid the protocol-reset gotcha from [[technitium-dns-performance-tuning-2026-12-18]].

```bash
DIR=/tmp/opencode/techcluster
FWD='https://cloudflare-dns.com/dns-query (1.1.1.1),https://cloudflare-dns.com/dns-query (1.0.0.1),https://dns.quad9.net/dns-query (9.9.9.9),https://dns.quad9.net/dns-query (149.112.112.112)'
for pair in home:192.168.50.200 arm1:192.168.50.40 arm2:192.168.50.41 arm3:192.168.50.42 arm4:192.168.50.43; do
  name=${pair%%:*}; ip=${pair##*:}; tok=$(cat "$DIR/$name.token")
  printf '%s ' "$name"
  curl -s -X POST -H "Authorization: Bearer $tok" \
    --data-urlencode "forwarders=$FWD" \
    --data-urlencode 'forwarderProtocol=Https' \
    --data-urlencode 'cacheMaximumEntries=50000' \
    "http://$ip:5380/api/settings/set" \
    | jq -c '{status,errorMessage,forwarders:.response.forwarders,forwarderProtocol:.response.forwarderProtocol,cacheMaximumEntries:.response.cacheMaximumEntries}'
done
```

Verification across all 5 nodes:

```bash
for pair in home:192.168.50.200 arm1:192.168.50.40 arm2:192.168.50.41 arm3:192.168.50.42 arm4:192.168.50.43; do
  name=${pair%%:*}; ip=${pair##*:}; tok=$(cat "$DIR/$name.token")
  printf '%s ' "$name"
  curl -s -H "Authorization: Bearer $tok" "http://$ip:5380/api/settings/get" \
    | jq -c '.response | {forwarders,forwarderProtocol,cacheMaximumEntries,concurrentForwarding,forwarderConcurrency,forwarderRetries,forwarderTimeout,enableCachePrefetch,serveStale,dnssecValidation,recursion,useLocalTime,enableDnsOverHttps,enableBlocking}'
done
```

Final state on all five nodes:

```text
forwarders:
  https://cloudflare-dns.com/dns-query (1.1.1.1)
  https://cloudflare-dns.com/dns-query (1.0.0.1)
  https://dns.quad9.net/dns-query (9.9.9.9)
  https://dns.quad9.net/dns-query (149.112.112.112)
forwarderProtocol=Https
cacheMaximumEntries=50000
concurrentForwarding=true forwarderConcurrency=2 forwarderRetries=3 forwarderTimeout=2000
enableCachePrefetch=true serveStale=true dnssecValidation=true
recursion=AllowOnlyForPrivateNetworks useLocalTime=true enableDnsOverHttps=false enableBlocking=true
```

Cluster state after change: `home` `Primary/Self`, `arm1`-`arm4` `Secondary/Connected`, all `15.6.2`. All 5 nodes returned `status: NOERROR` for `dig @<node> cloudflare.com A`.

## Before/after benchmark

Same probe (`/home/moo/toolchains/tools/probes/dns-performance-2026-12-18/measure.py`, 100 cached + 50 uncached queries per node, run from `192.168.50.20` on the LAN). `results.txt` now contains the post-change run at `2026-12-18 13:21:55 WIB`.

| Node | Kind | n | Errors | min ms | avg ms | p50 ms | p95 ms | max ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `home` | cached | 100 | 0 | 0 | 0.37 | 0 | 1 | 1 |
| `arm1` | cached | 100 | 0 | 1 | 1.25 | 1 | 2 | 11 |
| `arm2` | cached | 100 | 0 | 1 | 1.36 | 1 | 2 | 3 |
| `arm3` | cached | 100 | 0 | 0 | 1.44 | 1 | 2 | 3 |
| `arm4` | cached | 100 | 0 | 1 | 1.43 | 1 | 2 | 2 |
| `home` | uncached | 50 | 0 | 9 | 10.90 | 10 | 13 | 26 |
| `arm1` | uncached | 50 | 0 | 14 | 18.20 | 16 | 26 | 38 |
| `arm2` | uncached | 50 | 0 | 15 | 20.06 | 18 | 31 | 53 |
| `arm3` | uncached | 50 | 0 | 15 | 19.10 | 17 | 27 | 81 |
| `arm4` | uncached | 50 | 0 | 14 | 19.58 | 17 | 26 | 89 |

Comparison with the AdGuard-state run at 13:18:27: uncached p50 dropped from 20-36 ms to 10-18 ms, and p95 dropped from 25-143 ms to 13-31 ms. All 750 probes returned `NOERROR` with 0 errors/timeouts. Cached p50 stayed 0-1 ms (ARM) / 0 ms (`home`).

## Notes and caveats

- Technitium's concurrent forwarding chooses the fastest responders from the pool. With Cloudflare at ~2 ms RTT versus Quad9 mostly for provider diversity, Cloudflare will likely serve most queries while Quad9 remains available as fallback. Which provider answered a given query was not traced per-query.
- Client-facing DoH remains disabled on Technitium as previously agreed.
- The dead `n0.eu` SERVFAIL behavior seen in the earlier check comes from the domain/public resolvers, not the forwarder choice.
- No restart was needed.

## Not verified

- Long-term provider stability and whether Quad9 ever wins the concurrent race.
- Whether the removal of AdGuard upstream filtering changes any specific blocked-domain results; test a few known ad/tracker domains if this matters.
- Wider-client latency beyond the single LAN probe host.

## References

- [Cloudflare 1.1.1.1 DNS over HTTPS docs](https://developers.cloudflare.com/1.1.1.1/encryption/dns-over-https/)
- [AdGuard DNS public servers](https://adguard-dns.io/en/public-dns.html)
- [AdGuard DNS moves to new addresses](https://adguard-dns.io/en/blog/adguard-dns-new-addresses.html)
- [Technitium DNS Server API Documentation](https://github.com/TechnitiumSoftware/DnsServer/blob/master/APIDOCS.md)

## Related

- [[technitium-dns-performance-check-2026-12-18]]
- [[technitium-dns-performance-tuning-2026-12-18]]
- [[technitium-cloudflare-doh-forwarder]]
- [[technitium-native-clustering-execution-2026-12-18]]
