---
type: investigation
tags: [network, speedtest, bandwidth, cloudflare-warp, warp, speedtest-cli, mikrotik, pppoe, singapore, indonesia, fedora, home]
created: 2027-01-02
last_verified: 2027-01-02
status: current
---

# Speedtest on fedora through Cloudflare WARP: 344-381 down / 315-363 up via Singapore

## Request

The user asked, in two words, to "do speedtest": run an internet speed test on this host and report the numbers.

## Result

Two `speedtest-cli --secure` runs in the ~03:30-03:38 WIB window on 2027-01-02. Both were tunneled through Cloudflare WARP and both auto-selected Singapore servers that Speedtest placed **909.73 km** away:

| Run | Server | Ping | Download | Upload |
|---|---|---:|---:|---:|
| 1 | fdcservers.net, Singapore | 31.864 ms | 343.86 Mbit/s | 314.74 Mbit/s |
| 2 | IDCloudHost, Singapore | 24.625 ms | 380.50 Mbit/s | 363.32 Mbit/s |

Rough band across the two samples: **344-381 Mbit/s down, 315-363 Mbit/s up, 24-32 ms ping**. Treat these as **WARP-tunnel-to-Singapore** numbers, not the raw ISP line speed.

## Time estimate

The runs were not wrapped in `/usr/bin/time`, so no exact elapsed values were captured. The following are estimates from the interactive session, clearly labeled as such:

- Tool/context checks (`which`, `warp-cli status`, route lookup, `cdn-cgi/trace`): under 10 s each.
- One speedtest run (server selection plus download and upload phases): roughly 30-60 s; the two runs together used about 1-2 minutes of test traffic (estimate).
- Whole task, including the confirmation run, network-context checks, the note and the README update: on the order of 10-15 minutes wall clock (estimate; writing dominates).

A future measurement should use `time speedtest-cli --secure` to replace these estimates with measured durations.

## Environment and network path

- Host `fedora`, Fedora 44. Installed client: `speedtest-cli-2.1.3-17.fc44.noarch` (Python 3.14.11). Only the community Python `speedtest-cli` is present; the official Ookla `speedtest` binary is not installed (`which speedtest` empty).
- `warp-cli 2026.9.3927.0`; `warp-cli status` reports `Status update: Connected` and `Network: healthy`.
- Interfaces: `br0 192.168.50.20/24`; `enp8s0` is a bridge port (`master br0 state forwarding`, confirmed via `bridge link`); `wlp19s0u5` is `DOWN`; `CloudflareWARP 100.96.0.24/32` is the tunnel interface.
- The ordinary default route is `default via 192.168.50.1 dev br0`, but WARP policy routing overrides it for proxied traffic: `ip route get 1.1.1.1` returns `1.1.1.1 dev CloudflareWARP table 65743 src 100.96.0.24`.
- `https://1.1.1.1/cdn-cgi/trace` returns `ip=104.28.204.164`, `colo=SIN`, `loc=ID`, `warp=on`.
- The LAN gateway is the MikroTik hEX S at `192.168.50.1` with the PPPoE WAN. See [[mikrotik-hex-s-sqm-cake-fq-codel-cpu-ceiling]] and [[network-audit-mikrotik-altos-tplink-2026-12-11]].

## Steps and real output

### 1. Find a client

```text
$ which speedtest speedtest-cli librespeed
/usr/bin/speedtest-cli

$ speedtest-cli --version
speedtest-cli 2.1.3
Python 3.14.11 (main, Dec  8 2026, 00:00:00) [GCC 16.2.1 20261029 (Red Hat 16.2.1-3)]
```

### 2. Establish the path before trusting the number

```text
$ warp-cli status
Status update: Connected
Network: healthy

$ ip route get 1.1.1.1
1.1.1.1 dev CloudflareWARP table 65743 src 100.96.0.24 uid 1000
    cache

$ curl -s --max-time 10 https://1.1.1.1/cdn-cgi/trace | grep -E '^(ip|loc|warp|colo)='
ip=104.28.204.164
colo=SIN
loc=ID
warp=on
```

### 3. First speedtest run

```text
$ speedtest-cli --secure
Retrieving speedtest.net configuration...
Testing from Cloudflare Warp (104.28.204.164)...
Retrieving speedtest.net server list...
Selecting best server based on ping...
Hosted by fdcservers.net (Singapore) [909.73 km]: 31.864 ms
Testing download speed................................................................................
Download: 343.86 Mbit/s
Testing upload speed......................................................................................................
Upload: 314.74 Mbit/s
```

### 4. Second run to check variance

```text
$ speedtest-cli --secure 2>&1 | tail -8
Hosted by IDCloudHost (Singapore) [909.73 km]: 24.625 ms
Testing download speed................................................................................
Download: 380.50 Mbit/s
Testing upload speed......................................................................................................
Upload: 363.32 Mbit/s
```

The selected server changed between runs (fdcservers to IDCloudHost) but stayed in Singapore at the same reported distance.

## Reproduce

```bash
speedtest-cli --secure
warp-cli status
ip route get 1.1.1.1
curl -s --max-time 10 https://1.1.1.1/cdn-cgi/trace | grep -E '^(ip|loc|warp|colo)='
```

Run the speedtest command twice if a variance band is wanted. The auto-selected server can change between runs.

## Interpretation and comparison with the raw-line baseline

The 2026-11-05 MikroTik note measured the raw PPPoE line at roughly **630 Mbps down / 282 Mbps up**, with idle RTT of 2.5-3.2 ms to 1.1.1.1, using multi-stream HTTP/iperf-style downloads against OVH/Hetzner mirrors from the router side.

Today's WARP-routed speedtest.net result is lower on download (344-381 vs ~630) but higher on upload (315-363 vs ~282). Do **not** conclude that the upstream plan got faster or that WARP improves upload. The measurements differ in date (two months apart), vantage point (router vs a LAN host), test tool, server geography, stream model and tunnel state. The upload inversion is a warning that the two baselines are not directly comparable, not evidence of a plan change.

The 24-32 ms ping to the chosen Singapore speedtest servers and the `colo=SIN` trace are consistent with traffic from the Indonesian access network entering Cloudflare's Singapore edge and then reaching a Singapore test server. The old 2.5-3.2 ms figure was measured to a nearby Cloudflare edge on the raw connection. WARP plus the longer server path plausibly explains the lower download, but this session did not isolate WARP as the cause.

## Gotchas

- `speedtest-cli` here is the community Python client (sivel), RPM `speedtest-cli`, not Ookla's official `speedtest` CLI. Both use the Speedtest.net server network, but concurrency and reporting differ, so numbers need not match the official binary or the website.
- The line `Testing from Cloudflare Warp (104.28.204.164)...` is the immediate tell that the test is tunneled. Any speedtest run while WARP is connected measures the WARP path.
- Server selection follows the client/egress geolocation. Both runs landed on Singapore hosts listed as 909.73 km away, i.e. regional rather than local servers. A local Indonesian result requires WARP off, or a WARP split-tunnel configuration that keeps the test traffic direct.
- `warp=on` and `colo=SIN` describe the Cloudflare side of the trace. They do not, by themselves, prove the exact WARP ingress city.
- Two samples give a rough band only. speedtest.net throughput is server- and session-dependent; this is not a statistically stable mean.

## What was not verified

- **Raw ISP speed with WARP disconnected.** Deliberately not done: `warp-cli disconnect` changes routing for the whole host and could interrupt other traffic or sessions. The intended A/B, when the user accepts that brief routing change, is `warp-cli disconnect && speedtest-cli --secure && warp-cli connect`, followed by `warp-cli status` to confirm reconnection.
- The official Ookla CLI (`speedtest`) result; the binary is not installed.
- A Jakarta or other local Indonesian server result, for example via `speedtest-cli --list | grep -i jakarta` and an explicit `--server` id.
- Loaded latency or bufferbloat during saturation (no concurrent ping was run), so this adds no data to the SQM analysis in the MikroTik note.
- Whether WARP always egresses at SIN or sometimes selects another colo.

## Repo state

- Repo: `~/code/homelab-research` (GitHub `txtsamu/homelab-research`), branch `master`, base commit before this note: `5c7083a`.
- No system, network or router configuration was changed. This was a read-only measurement session plus the documentation commit.

## Related notes

- [[mikrotik-hex-s-sqm-cake-fq-codel-cpu-ceiling]] — raw line baseline ~630/282 Mbps and the hEX S CPU/SQM ceiling.
- [[network-audit-mikrotik-altos-tplink-2026-12-11]] — router and Wi-Fi audit; PPPoE MTU raised 1480 to 1492.
- [[altos-ap-slow-internet-fiber-pppoe-down-lte-tether-2026-12-10]] — earlier fiber/PPPoE outage and hotspot failover measurements.
- [[fedora-memory-audit-warp-svc-leak-daily-restart]] — prior WARP-on-fedora operational history.

## References

- [Speedtest CLI — Ookla official](https://www.speedtest.net/apps/cli) — documents the separate official Linux `speedtest` binary; this host instead has the Python `speedtest-cli`.
- [How to Test Internet Speed from the Linux Terminal — LinuxConfig](https://linuxconfig.org/how-to-run-a-speed-test-from-command-line-using-speedtest-cli) — background and usage for the Python `speedtest-cli`.
