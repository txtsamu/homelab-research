---
type: how-to
tags: [technitium, dns, performance, tuning, cache, doh, forwarders, adguard, mullvad, cluster, arm1, arm2, arm3, arm4, home]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Technitium DNS performance tuning

Request: "Can we improve the dns server performance?" Follow-up to [[technitium-dns-performance-check-2026-12-18]] (read-only check at 13:10-13:12 WIB). Two low-risk changes were applied to all five Technitium nodes: removed an unreachable Mullvad DoH forwarder and raised the in-memory DNS cache cap from 10,000 to 50,000 entries. No restart was required.

Later same day (13:21 WIB): the AdGuard forwarders were replaced with Cloudflare + Quad9 DoH; see [[technitium-dns-cloudflare-quad9-doh-2026-12-18]] for the current forwarder state. Keep `cacheMaximumEntries=50000`.

Base repo commit before this note: `a676175` on `~/code/homelab-research` `master`.

## Time estimate

- Applied tuning (fresh API backups on 5 nodes, config changes, verification, re-benchmark): about 1 min 4 s wall clock, measured from backup file mtime `13:17:23` to benchmark output `13:18:27` WIB. No long-running steps.
- Earlier diagnostic probing of DoH endpoints and TLS handshake latency: about 2 min (13:15-13:17 WIB).

## Findings that drove the changes

1. **Dead Mullvad DoH forwarder.** All 5 nodes had three DoH forwarders: Mullvad (`https://dns.mullvad.net/dns-query (194.242.2.2)`) and two AdGuard endpoints (`94.140.14.14`, `94.140.15.15`). `curl` to `194.242.2.2:443` timed out from every node (`connect=0.000000`, max-time hit at 2-5 s), while both AdGuard endpoints returned HTTP 200. Keeping a dead forwarder in the concurrent pool adds retry/timeout risk for no benefit.
2. **Cache cap close to full.** `cacheMaximumEntries` was `10000` on all nodes, and `home` was at 8,299 cached entries (83% full) in the last-hour stats. Raising the cap avoids early eviction of useful records.
3. **ARM nodes have slow cold TLS handshakes.** Direct HTTPS requests from ARM nodes took about 0.25-0.44 s to complete the TLS handshake versus about 0.03-0.06 s from `home`, while ICMP RTT to the same upstream was identical (~15 ms). This explains occasional uncached tail latency on ARM nodes when a DoH connection re-handshakes; cached answers are unaffected.

## Pre-change backups

Fresh API zip backups were written and verified before any setting change:

```bash
DIR=/tmp/opencode/techcluster
mkdir -p "$DIR/backups"
for pair in home:192.168.50.200 arm1:192.168.50.40 arm2:192.168.50.41 arm3:192.168.50.42 arm4:192.168.50.43; do
  name=${pair%%:*}; ip=${pair##*:}; tok=$(cat "$DIR/$name.token")
  out="$DIR/backups/technitium-$name-pre-perf-2026-12-18.zip"
  http=$(curl -sS -H "Authorization: Bearer $tok" -o "$out" -w '%{http_code}' \
    "http://$ip:5380/api/settings/backup?authConfig=true&clusterConfig=true&webServiceSettings=true&dnsSettings=true&logSettings=true&zones=true&allowedZones=true&blockedZones=true&blockLists=true&apps=true&scopes=true")
  printf '%s http=%s size=%s zip_test=' "$name" "$http" "$(stat -c %s "$out" 2>/dev/null)"
  unzip -tq "$out" >/dev/null 2>&1 && echo OK || echo FAIL
done
```

Result: all 5 returned HTTP 200 and `unzip -tq` OK (6.16-7.34 MB each).

## Commands run to change settings

Every `POST /api/settings/set` includes both `forwarders` and `forwarderProtocol=Https`. Omitting `forwarderProtocol` caused a gotcha (see below). Tokens were read from `/tmp/opencode/techcluster/<node>.token` and never printed.

Applied on `home` first, then all four ARM nodes. `cacheMaximumEntries` did not propagate from the Primary to the Secondaries, so it was set explicitly on each node.

```bash
DIR=/tmp/opencode/techcluster
for pair in home:192.168.50.200 arm1:192.168.50.40 arm2:192.168.50.41 arm3:192.168.50.42 arm4:192.168.50.43; do
  name=${pair%%:*}; ip=${pair##*:}; tok=$(cat "$DIR/$name.token")
  printf '%s ' "$name"
  curl -s -X POST -H "Authorization: Bearer $tok" \
    --data-urlencode 'forwarders=https://dns.adguard-dns.com/dns-query (94.140.14.14),https://dns.adguard-dns.com/dns-query (94.140.15.15)' \
    --data-urlencode 'forwarderProtocol=Https' \
    --data-urlencode 'cacheMaximumEntries=50000' \
    "http://$ip:5380/api/settings/set" \
    | jq -c '{status,errorMessage,forwarders:.response.forwarders,forwarderProtocol:.response.forwarderProtocol,cacheMaximumEntries:.response.cacheMaximumEntries}'
done
```

Verification:

```bash
for pair in home:192.168.50.200 arm1:192.168.50.40 arm2:192.168.50.41 arm3:192.168.50.42 arm4:192.168.50.43; do
  name=${pair%%:*}; ip=${pair##*:}; tok=$(cat "$DIR/$name.token")
  printf '%s ' "$name"
  curl -s -H "Authorization: Bearer $tok" "http://$ip:5380/api/settings/get" \
    | jq -c '.response | {cacheMaximumEntries,forwarders,forwarderProtocol}'
done
```

Final setting state on all 5 nodes:

```text
home {"cacheMaximumEntries":50000,"forwarders":["https://dns.adguard-dns.com/dns-query (94.140.14.14)","https://dns.adguard-dns.com/dns-query (94.140.15.15)"],"forwarderProtocol":"Https"}
arm1 {"cacheMaximumEntries":50000,"forwarders":["https://dns.adguard-dns.com/dns-query (94.140.14.14)","https://dns.adguard-dns.com/dns-query (94.140.15.15)"],"forwarderProtocol":"Https"}
arm2 {"cacheMaximumEntries":50000,"forwarders":["https://dns.adguard-dns.com/dns-query (94.140.14.14)","https://dns.adguard-dns.com/dns-query (94.140.15.15)"],"forwarderProtocol":"Https"}
arm3 {"cacheMaximumEntries":50000,"forwarders":["https://dns.adguard-dns.com/dns-query (94.140.14.14)","https://dns.adguard-dns.com/dns-query (94.140.15.15)"],"forwarderProtocol":"Https"}
arm4 {"cacheMaximumEntries":50000,"forwarders":["https://dns.adguard-dns.com/dns-query (94.140.14.14)","https://dns.adguard-dns.com/dns-query (94.140.15.15)"],"forwarderProtocol":"Https"}
```

Also re-checked `concurrentForwarding=true`, `forwarderConcurrency=2`, `forwarderRetries=3`, `forwarderTimeout=2000`, `enableCachePrefetch=true`, `serveStale=true`, `dnssecValidation=true`, `recursion=AllowOnlyForPrivateNetworks`, `useLocalTime=true`, `enableDnsOverHttps=false`, `enableBlocking=true` on all nodes. Only `logQueries` differs by design (`true` on `home`, `false` on arms).

Post-change smoke test and cluster state:

```bash
for pair in home:192.168.50.200 arm1:192.168.50.40 arm2:192.168.50.41 arm3:192.168.50.42 arm4:192.168.50.43; do
  name=${pair%%:*}; ip=${pair##*:}
  printf '%s ' "$name"
  dig @$ip cloudflare.com A +time=3 +tries=1 +noall +comments | awk '/status:/{printf "%s ",$0} /Query time:/{print $0}'
done
```

All 5 nodes returned `status: NOERROR`. Cluster state remained `Primary/Self` on `home` and `Secondary/Connected` on all 4 arms, all `15.6.2`.

## Post-change benchmark

Re-ran the existing probe from [[technitium-dns-performance-check-2026-12-18]]:

```bash
python3 /home/moo/toolchains/tools/probes/dns-performance-2026-12-18/measure.py
```

Results at `2026-12-18 13:18:27 WIB` (`results.txt` overwritten with this post-change run):

| Node | Kind | n | Errors | min ms | avg ms | p50 ms | p95 ms | max ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `home` | cached | 100 | 0 | 0 | 0.56 | 1 | 1 | 3 |
| `arm1` | cached | 100 | 0 | 1 | 1.55 | 2 | 2 | 4 |
| `arm2` | cached | 100 | 0 | 1 | 1.50 | 1 | 2 | 3 |
| `arm3` | cached | 100 | 0 | 1 | 1.47 | 1 | 2 | 2 |
| `arm4` | cached | 100 | 0 | 1 | 1.49 | 1 | 2 | 2 |
| `home` | uncached | 50 | 0 | 19 | 20.96 | 20 | 25 | 27 |
| `arm1` | uncached | 50 | 0 | 26 | 30.06 | 29 | 38 | 39 |
| `arm2` | uncached | 50 | 0 | 28 | 45.26 | 35 | 143 | 159 |
| `arm3` | uncached | 50 | 0 | 27 | 49.90 | 36 | 131 | 152 |
| `arm4` | uncached | 50 | 0 | 26 | 34.08 | 35 | 40 | 47 |

All 750 probes returned `NOERROR` with 0 errors/timeouts. The high uncached tail moved from `arm4` (before) to `arm2`/`arm3` (after), which suggests the tail is intermittent DoH connection re-handshake on the ARM nodes rather than a node-specific fault. Cached answers stayed at p50 1-2 ms and p95 1-2 ms. At the observed ~1-2 q/s aggregate load, latency is already dominated by upstream DoH and TLS setup, not by Technitium CPU.

## Gotcha found during the change

Calling `POST /api/settings/set` with only `forwarders=...` reset `forwarderProtocol` to its default `Udp` and stripped the `https://` URL form, and cluster config sync then applied that `Udp` state to all Secondaries. This was caught immediately in the response and fixed by re-posting both `forwarders` and `forwarderProtocol=Https` on `home` and explicitly on all four arms. Always include `forwarderProtocol=Https` alongside `forwarders`, and verify `forwarderProtocol` on every node afterward. `cacheMaximumEntries` is not a cluster-synced parameter; set it per node.

## What was not changed / further options

- Client-facing DoH remains disabled (`enableDnsOverHttps=false`) on all nodes, per the earlier decision.
- Query logging remains enabled on `home` (`logQueries=true`). Disabling it would reduce disk writes slightly, but at ~1.2 q/s the cost is negligible and the logs were useful for the SERVFAIL check.
- `enableUdpSocketPool` remains `false` (default-like current config); not tested because UDP throughput is not a bottleneck here.
- DHCP still advertises all 5 Technitium nodes, while `home` handles about 76% of queries. Rebalancing clients across arms is possible but not a performance win at current load, and ARM nodes have slower cold TLS handshakes.

## Verification status

- Verified on all 5 nodes via `settings/get`, `dig`, and cluster `state`.
- Benchmark verified cached and uncached latency and 0 errors/timeouts after the change.
- Not verified over hours/days: whether the larger 50,000-entry cache cap measurably improves hit ratio over longer windows; monitor `cachedEntries` and cache hit share in the dashboard.

## References

- [Technitium DNS Server API Documentation](https://github.com/TechnitiumSoftware/DnsServer/blob/master/APIDOCS.md)
- [Confusion over forwarders configuration (Technitium DnsServer issue #1175)](https://github.com/TechnitiumSoftware/DnsServer/issues/1175)
- [Forwarders & Server Failures (Technitium DnsServer discussion #1055)](https://github.com/TechnitiumSoftware/DnsServer/discussions/1055)

## Related

- [[technitium-dns-cloudflare-quad9-doh-2026-12-18]]
- [[technitium-dns-performance-check-2026-12-18]]
- [[technitium-native-clustering-execution-2026-12-18]]
- [[technitium-dns-local-time-asia-jakarta-2026-12-18]]
- [[technitium-cloudflare-doh-forwarder]]
