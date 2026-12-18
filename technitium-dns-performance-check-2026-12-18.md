---
type: investigation
tags: [technitium, dns, performance, benchmarking, cache, dig, cluster, doh, arm1, arm2, arm3, arm4, home]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Technitium DNS cluster performance check

Request: "check DNS server performance". Read-only check of the 5-node Technitium cluster (`home` Primary plus `arm1`-`arm4` Secondaries, all on `15.6.2`, cluster domain `techcluster.internal`). No settings were changed.

Base repo commit before this note: `5b8624c` on `~/code/homelab-research` `master`.

## Time estimate

- API/cluster stats and host resource checks: about 25 s (13:10:32-13:10:58 WIB, measured from command timestamps).
- Latency benchmark initial run: 16 s (13:10:58-13:11:14), failed to parse `dig` timings because `+noall` came after `+stats`.
- Fixed benchmark run: 22 s (13:11:46-13:12:08). Total investigation about 1 min 36 s wall clock. No long-running steps.

## Summary

- Cluster healthy: `home` is `Primary`/`Self`, all 4 ARM nodes are `Secondary`/`Connected`, all `15.6.2`.
- Query load is light: 4,461 queries in the last hour (about 74/min or 1.24 q/s aggregate), 19 clients.
- Cached responses are fast: p50 0-2 ms, p95 1-2 ms across all 5 nodes, 0 errors in 100 queries per node.
- Uncached forwarded queries: p50 20-36 ms, p95 23-39 ms on 4 nodes; `arm4` had a high tail (p95 188 ms, max 217 ms, average 65.22 ms) across 50 random uncached queries. No timeouts or errors.
- Host load and memory are healthy on all 5 nodes. `home` DnsServerApp used about 1.9% CPU and 632,692 KB RSS; ARM containers used about 443-501 MB each with low host load.
- The 40 `ServerFailure` responses in the last-hour aggregate (0.9%) were inspected in the `home` log and were for `n0.eu`; `dig @1.1.1.1 n0.eu` also returned `SERVFAIL`, so this is a domain/upstream issue, not a Technitium fault.

## Commands run and output

### 1. Cluster state and LastHour stats

Tokens were already present in `/tmp/opencode/techcluster/<node>.token` and were not printed. API calls used each node's own token.

```bash
DIR=/tmp/opencode/techcluster
tok=$(cat "$DIR/home.token")
curl -s -H "Authorization: Bearer $tok" \
  "http://192.168.50.200:5380/api/admin/cluster/state?includeServerIpAddresses=true" \
  | jq -c '[.response.clusterNodes[] | {name,type,state,version}]'

curl -s -H "Authorization: Bearer $tok" \
  "http://192.168.50.200:5380/api/dashboard/stats/get?node=cluster&type=LastHour&utc=true" \
  | jq -c '.response.stats'

for pair in home:192.168.50.200 arm1:192.168.50.40 arm2:192.168.50.41 arm3:192.168.50.42 arm4:192.168.50.43; do
  name=${pair%%:*}; ip=${pair##*:}
  tok=$(cat "$DIR/$name.token")
  printf '%s ' "$name"
  curl -s -H "Authorization: Bearer $tok" \
    "http://$ip:5380/api/dashboard/stats/get?type=LastHour&utc=true" \
    | jq -c '.response.stats // {error:.errorMessage}'
done
```

Cluster node states:

```text
[{"name":"dns-arm1.techcluster.internal","type":"Secondary","state":"Connected","version":"15.6.2"},
 {"name":"dns-arm2.techcluster.internal","type":"Secondary","state":"Connected","version":"15.6.2"},
 {"name":"dns-arm3.techcluster.internal","type":"Secondary","state":"Connected","version":"15.6.2"},
 {"name":"dns-arm4.techcluster.internal","type":"Secondary","state":"Connected","version":"15.6.2"},
 {"name":"dns-warp-vm.techcluster.internal","type":"Primary","state":"Self","version":"15.6.2"}]
```

Cluster aggregate (`LastHour`):

```text
{"totalQueries":4461,"totalNoError":4264,"totalServerFailure":40,"totalNxDomain":152,
 "totalRefused":0,"totalAuthoritative":404,"totalRecursive":1977,"totalCached":1599,
 "totalBlocked":510,"totalDropped":0,"totalClients":19,"zones":4,"cachedEntries":8138,
 "allowedZones":3,"blockedZones":0,"allowListZones":1,"blockListZones":1127044}
```

Derived shares: cached 35.8%, recursive/forwarded 44.3%, blocked 11.4%, authoritative 9.1%, `ServerFailure` 0.9%. Responses served locally without recursion (cached + blocked + authoritative) were 56.3%.

Per-node `LastHour` breakdown:

| Node | Total | Cached | Recursive | Auth | Blocked | ServerFailure | Cached entries |
|---|---:|---:|---:|---:|---:|---:|---:|
| `home` `.200` | 3379 | 1077 | 1625 | 210 | 496 | 12 | 8162 |
| `arm1` `.40` | 355 | 148 | 160 | 45 | 2 | 12 | 200 |
| `arm2` `.41` | 70 | 1 | 7 | 60 | 2 | 4 | 24 |
| `arm3` `.42` | 364 | 151 | 164 | 41 | 8 | 12 | 2325 |
| `arm4` `.43` | 293 | 222 | 21 | 48 | 2 | 0 | 25 |

`home` carries about 76% of queries and holds most of the cache (8,162 entries); `arm3` holds 2,325 cache entries, while `arm1`/`arm2`/`arm4` each hold fewer than 250.

### 2. Host resource check

```bash
ssh home 'uptime; free -m | head -2; ps -C DnsServerApp -o pid,%cpu,%mem,rss,etime,cmd --no-headers; systemctl show technitium-dns-server -p ActiveState,SubState,MainPID,ExecMainStartTimestamp --no-pager'
for h in arm1-local arm2-local arm3-local arm4-local; do
  echo "=== $h ==="
  ssh "$h" 'uptime; free -m | head -2; sudo podman stats --no-stream --format "{{.Name}} cpu={{.CPUPerc}} mem={{.MemUsage}} pids={{.PIDs}}"'
done
```

Observed:

```text
home: load 0.72/1.30/1.09; Mem 15926 total, 9171 used, 6755 available
      DnsServerApp pid 2813510 %CPU 1.9 %MEM 3.8 RSS 632692 KB, service active since 12:36:37 WIB
arm1: load 0.41/0.31/0.21; tech container cpu=10.28% mem=501.4MB, host 1917MB total / 916MB available
arm2: load 0.05/0.22/0.27; tech container cpu=7.24%  mem=443.4MB, host 1812MB total / 445MB available
arm3: load 0.00/0.06/0.08; tech container cpu=8.69%  mem=465.7MB, host 1812MB total / 882MB available
arm4: load 0.07/0.03/0.07; tech container cpu=8.97%  mem=459.2MB, host 1812MB total / 891MB available
```

`podman stats --no-stream` CPU percentages are instantaneous samples, not sustained load; all four ARM hosts had low 1/5/15-minute load averages.

### 3. Query latency benchmark

Probe script: `~/toolchains/tools/probes/dns-performance-2026-12-18/measure.py` (Python 3, `dig` 9.18.51-dev, outputs `results.csv` and `results.txt`).

Method:

- Warm each node with `example.com A`, then send 100 cached `example.com A` queries per node.
- Send 50 uncached queries per node with unique random labels under `example.com` (`perf-<timestamp>-<random>.example.com`) to exercise DoH forwarding.
- `dig @<node> <name> A +time=3 +tries=1 +noall +comments +stats +answer`; parse `Query time` from `dig`. Errors counted as `SERVFAIL`/timeout/missing timing. Run from the workstation at `192.168.50.20` on the LAN.

Command:

```bash
python3 /home/moo/toolchains/tools/probes/dns-performance-2026-12-18/measure.py
```

Results at `2026-12-18 13:12:08 WIB`:

| Node | Kind | n | Errors | min ms | avg ms | p50 ms | p95 ms | max ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `home` | cached | 100 | 0 | 0 | 0.44 | 0 | 1 | 1 |
| `arm1` | cached | 100 | 0 | 1 | 1.89 | 2 | 2 | 3 |
| `arm2` | cached | 100 | 0 | 1 | 1.31 | 1 | 2 | 3 |
| `arm3` | cached | 100 | 0 | 1 | 1.56 | 1 | 2 | 19 |
| `arm4` | cached | 100 | 0 | 1 | 1.46 | 1 | 2 | 3 |
| `home` | uncached | 50 | 0 | 19 | 20.68 | 20 | 23 | 30 |
| `arm1` | uncached | 50 | 0 | 25 | 28.50 | 27 | 38 | 40 |
| `arm2` | uncached | 50 | 0 | 27 | 33.28 | 30 | 39 | 139 |
| `arm3` | uncached | 50 | 0 | 27 | 34.08 | 34 | 39 | 50 |
| `arm4` | uncached | 50 | 0 | 26 | 65.22 | 36 | 188 | 217 |

All responses were `NOERROR`. The `arm4` uncached tail reproduced across two benchmark runs (first run with 25 samples: p95 214 ms, max 240 ms; second run with 50 samples: p95 188 ms, max 217 ms), while its cached responses stayed at p50 1 ms. Worth watching if `arm4` ever becomes a primary resolver path, but at 1.24 q/s aggregate it is not causing visible query failures.

### 4. ServerFailure inspection

```bash
ssh home 'sudo grep -c "RCODE: ServerFailure" /var/log/technitium/dns/2026-12-18.log; \
  sudo grep "RCODE: ServerFailure" /var/log/technitium/dns/2026-12-18.log | tail -5'
dig @192.168.50.200 n0.eu A +time=3 +tries=1 +noall +comments
dig @1.1.1.1 n0.eu A +time=3 +tries=1 +noall +comments
```

Output showed 22 `RCODE: ServerFailure` lines in `home`'s log up to 13:10, all inspected lines for `n0.eu` from `192.168.50.26`. Both Technitium (`192.168.50.200`) and Cloudflare (`1.1.1.1`) returned `status: SERVFAIL` for `n0.eu`, so the domain fails upstream too.

## Gotchas

- `dig +stats +noall` suppresses the stats block. Put `+noall` first, then `+comments +stats +answer`: `dig @<ip> name A +noall +comments +stats +answer`.
- `podman stats --no-stream` CPU percent is a short instantaneous sample and can look much higher than sustained load; cross-check host `uptime` load averages.
- Technitium API tokens live in `/tmp/opencode/techcluster/` with mode 600 on `/tmp/opencode/techcluster`; do not print or commit them.
- The first benchmark run at 13:10 produced only `None` timings because of the `dig` flag order; its CSV was overwritten by the fixed run. Only the 13:12 results above are valid.
- The `n0.eu` SERVFAIL is reproducible on public DNS, so do not use it as a health check for the local cluster.

## Not verified

- No sustained load/throughput test (no `dnsperf` installed; only sequential 1-2 q/s LAN latency and aggregate stats).
- No root-cause for the `arm4` uncached tail latency (container network path, DoH connection reuse, or Wi-Fi/link jitter were not measured).
- Client-side latency for LAN clients on other segments was not measured; benchmark ran from `192.168.50.20`.
- No long-term baseline or monitoring was added.

## References

- [Technitium DNS Server API Documentation](https://github.com/TechnitiumSoftware/DnsServer/blob/master/APIDOCS.md)
- [Technitium DNS Server dashboard stats API](http://192.168.50.200:5380/api/dashboard/stats/get) (local instance, documented in the API docs above)
- [Technitium DNS Server cluster state API](http://192.168.50.200:5380/api/admin/cluster/state) (local instance, documented in the API docs above)
- [How to Monitor DNS Query Latency and Performance](https://oneuptime.com/blog/post/2026-03-20-monitor-dns-query-latency/view) (general `dig` timing / latency monitoring guidance)

## Related

- [[technitium-dns-performance-tuning-2026-12-18]]
- [[technitium-native-clustering-execution-2026-12-18]]
- [[technitium-dns-local-time-asia-jakarta-2026-12-18]]
- [[technitium-cloudflare-doh-forwarder]]
