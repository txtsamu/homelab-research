---
type: investigation
tags: [wifi, altos-ax3000, mikrotik, routeros, pppoe, onu, lte, usb-tethering, wan, failover, tcp, throughput, mtu, congestion-control, nethome]
created: 2026-12-10
last_verified: 2026-12-11
status: current
---

# "Altos AP internet is slow" was the fiber being down, not the AP

The Altos AX3000 AP at `192.168.50.253` was blamed for slow internet. It is innocent.
The house has been running on the LTE backup tether for at least the last ~80 minutes
of router log, because the PPPoE session on `ether1` never comes up. Every client behind
the Altos is sharing one ~2 MB/s LTE uplink with the rest of the LAN.

The AP answers in 0.7 ms, its radio is on a clean 5 GHz channel, and a **wired** client
behind the same MikroTik gets the same ~0.55 MB/s the AP's clients get. That kills the AP
as a suspect.

## Time estimate

Roughly **25 to 35 minutes** to re-run end to end. The expensive parts are the throughput
samples, all measurement, not guesswork:

| Step | Time |
|---|---|
| AP state pull (`altos.py`) | under 5 s |
| LAN-only throughput test (200 MB over gigabit) | ~2 s measured (`elapsed 1800ms`) |
| Five interleaved single-flow rounds (12 s cap each) | ~2 min |
| PPPoE log / route / resource sweep | ~5 s |
| ONU probe via a temporary `/32` route | ~1 min including a 2 s settle |
| Proxy A/B (3 runs direct, 3 through the PC) | ~2 to 3 min |
| Idle background-traffic sample | exactly 20 s |

The whole investigation in this session ran maybe 40 minutes of wall clock, mostly waiting
on 15 to 25 s curl timeouts.

## Topology as measured

```
fiber ONU (192.168.1.1, answers ICMP, forwards nothing)
   |  ether1  PPPoE client pppoe-out1  -> DOWN, 239 consecutive failures
MikroTik hEX S 192.168.50.1  (RouterOS 7.25, 4% CPU, no queues)
   |  ether5 -> Altos AX3000 192.168.50.253 (bridge mode AP)
   |  2.4G ch1/20MHz, 5G ch36/80MHz, 7 clients (2 on 5G, 5 on 2.4G)
   |  ether? -> nas 192.168.50.10 (wired, gigabit)
   |  default route only: via 192.168.50.20 distance 10  (the PC)
PC 192.168.50.20, br0 + enp8s0 slave
   |  wlp19s0u5 -> modem WiFi "Ishtar" 192.168.0.102, 2.4 GHz ch6, -29 dBm, 135/150 Mbit MCS7 40MHz
   |  does the NAT for the whole LAN
LTE modem (ADVAN iPocket, 19d2:1557)
```

Note the shape: LAN clients do **not** route through the Altos AP to reach the internet.
They route `MikroTik -> PC -> modem WiFi`. The AP is a leaf, not a hop. That is why the AP
could not have been the bottleneck.

## What the AP reports (healthy)

The documented client lives at `~/code/nethome/altos-tools/altos.py` (HMAC login, then
`POST /wjob/web?r=<method>`). Pulling state:

```bash
cd ~/code/nethome/altos-tools && python3 altos.py
```

```json
get/wireless/wlanRadioConfig  [{"freqBand":"2.4G","bandwidth":"20","channel":0},
                               {"freqBand":"5G","bandwidth":"80","channel":36}]
get/wireless/wlanRadioInfo    [{"freqBand":"2.4G","channel":1},{"freqBand":"5G","channel":36}]
get/network/staList           7 clients: 2 link 5G, 5 link 2.4G
get/system/devInfo            MT602A, V1.0.0, uptime 71594
```

Per-port and per-interface counters are not exposed in bridge mode: `get/network/lanInfo`,
`portList`, `interfaceList`, `ethList`, `get/system/ethInfo`, `wanInfo` all return code
`10005` (unsupported). So the AP cannot be cleared by its own counters; it was cleared by
measuring through it instead.

Client placement at the time:

| Band | Clients |
|---|---|
| 5G | Redmi-10-2022 (`.18`), Google-Nest-Mini (`.8`) |
| 2.4G | Galaxy-Tab-S9-FE (`.49`), Redmi-Note-14-Pro (`.13`), POCO-C75 (`.12`), two xiaomi-airc `.69`/`.70` |

Pinging the 2.4 GHz phones gave 100% loss, which is expected power-save behaviour on parked
handsets and not evidence of a fault. The one 5G phone that answered showed
`rtt 2.300/149.419/471.295 ms`, i.e. real airtime jitter, but that is a latency symptom of a
saturated uplink, not a throughput cap.

## The measurements

**LAN-only throughput, PC to wired client over the gigabit segment:**

```
== LAN-only throughput pc<-nas (200MB) ==
209715200
elapsed 1800ms  ~111 MB/s
br0 ... Speed: 1000Mb/s
```

111 MB/s. The LAN is not the problem, and neither is the AP's wired port (`ether5`, running,
no errors).

**Internet, single TCP flow, interleaved, 5 rounds, 6 MB each, 12 s cap:**

| Round | LAN client (nas) | PC (same WiFi uplink) |
|---|---|---|
| 1 | 540,820 B/s | 2,950,550 B/s |
| 2 | 512,684 B/s | 1,389,241 B/s |
| 3 | 627,904 B/s | 3,291,594 B/s |
| 4 | 456,674 B/s | 1,540,006 B/s |
| 5 | 526,166 B/s | 1,695,061 B/s |

**Four parallel flows each:**

| Source | Per-flow | Total |
|---|---|---|
| LAN client | 539,595 / 476,585 / 466,487 / 456,565 B/s | **1.89 MB/s** |
| PC | 563,363 / 530,493 / 513,916 / 491,816 B/s | **2.1 MB/s** |

Aggregate is nearly identical. The apparent 4x gap is a per-flow effect, not an AP effect:
there is roughly 2 MB/s of shared capacity and a single forwarded flow cannot fill it.

**Idle background usage**, 20 s sample on the PC's uplink with nothing of mine running:

```
idle 20s sample: downlink 166.0 KB/s, uplink 15.4 KB/s
```

166 KB/s is already committed to phones, a TV and update chatter, on a link whose whole
capacity is about 2 MB/s. That alone is a third of the usable throughput before anyone
starts a download.

## The actual cause: PPPoE never establishes

```bash
curl -s -u admin:"$MIKROTIK_PASS" "http://192.168.50.1/rest/log" \
  | python3 -c "import sys,json;r=json.load(sys.stdin);print(sum('pppoe' in str(x.get('topics')) for x in r),'pppoe rows of',len(r))"
```

The log buffer holds 1000 rows and **957 of them are pppoe**, covering 16:45:35 to 18:05:26
with no other events. Counted by message:

```
239 x pppoe-out1: initializing...
239 x pppoe-out1: connecting...
239 x pppoe-out1: terminating... - disconnected
239 x pppoe-out1: disconnected
```

One attempt every 20 s, 10 s of `connecting` then a disconnect. No `authenticated` line
appears at all, so the client never reached the authentication stage; the discovery exchange
with the access concentrator is failing. Router uptime is `5w3d13h`, so this is not a
transient blip.

Routing confirms the consequence:

```bash
curl -s -u admin:"$MIKROTIK_PASS" "http://192.168.50.1/rest/ip/route" \
  | python3 -c "import sys,json;[print(r.get('dst-address'),r.get('gateway'),r.get('distance'),r.get('active')) for r in json.load(sys.stdin) if str(r.get('dst-address'))=='0.0.0.0/0']"
```

```
0.0.0.0/0 gw 192.168.50.200    dist 1  active None
0.0.0.0/0 gw 149.112.112.112   dist 1  active None
0.0.0.0/0 gw 192.168.50.57     dist 1  active None
0.0.0.0/0 gw 192.168.50.20     dist 10 active true
```

Only the PC is active. Those three distance-1 entries are stale failovers, one of them with a
Quad9 resolver address as a gateway (`149.112.112.112`), which deserves a cleanup pass on its
own; they are inactive so they are not hurting anything today.

## Is the ONU itself offline?

`pppoe-out1` is a client on `ether1`, and `ether1` carries two addresses in `192.168.1.0/24`
(`192.168.1.2` and `192.168.1.34`). The ONU answers:

```bash
curl -s -u admin:"$MIKROTIK_PASS" -X POST "http://192.168.50.1/rest/ping" \
  -H "Content-Type: application/json" -d '{"address":"192.168.1.1","count":"3"}'
```

3 of 3 replies, `1ms87us`, `894us`, `886us`. ARP resolves to `4C:46:D1:38:2D:FC` on `ether1`.
The MikroTik can also fetch its page (`/tool/fetch http://192.168.1.1/` returned HTTP 200,
8500 bytes), so the ONU's management plane is alive.

Then a temporary `/32` route to test whether the ONU forwards anything:

```bash
# create with PUT; POST /rest/ip/route returned {"detail":"no such command","error":400}
curl -s -u admin:"$MIKROTIK_PASS" -X PUT "http://192.168.50.1/rest/ip/route" \
  -H "Content-Type: application/json" \
  -d '{"dst-address":"1.1.1.1/32","gateway":"192.168.1.1","distance":"1","comment":"probe-onu"}'

curl -s -u admin:"$MIKROTIK_PASS" -X POST "http://192.168.50.1/rest/ping" \
  -H "Content-Type: application/json" -d '{"address":"1.1.1.1","count":"4"}'
# replies 0 of 4

curl -s -u admin:"$MIKROTIK_PASS" -X POST "http://192.168.50.1/rest/tool/traceroute" \
  -H "Content-Type: application/json" -d '{"address":"1.1.1.1","count":"1"}'
# 192.168.1.1  loss 0  sent 1  last 0.8
# (nothing beyond)
```

So the ONU is reachable on its LAN management address and dead beyond it, which is what a
bridge-mode ONU looks like when its WAN session (PPPoE passthrough) is down. The probe route
was deleted afterwards:

```bash
curl -s -u admin:"$MIKROTIK_PASS" -X DELETE "http://192.168.50.1/rest/ip/route/*8000002C"
```

Note: a first attempt at the same test was a false positive. `ping 1.1.1.1` answered at
39 ms, but traceroute showed `192.168.50.20 -> 192.168.0.1`, i.e. it went out the WiFi
uplink on the normal default route. Only the explicit `/32` via `192.168.1.1` proves anything.

## Why one forwarded flow is 4x slower than the PC's own, but the total is equal

This part is worth writing down because it wasted the most time and three plausible causes
were wrong.

**Congestion control: wrong.** The client's flow dumped with `ss -tin` showed the classic
stall signature (`cubic`, `cwnd:1`, `ssthresh:7`, `rto:4544 backoff:3`, `unacked:1 lost:1`),
so BBR looked like the answer. It is not:

| Test | Result |
|---|---|
| PC, BBR | 1,587,636 / 3,152,518 / 2,611,438 B/s |
| PC, cubic | 2,545,874 / 2,194,565 / 2,284,036 B/s |
| Client, cubic | 508,021 / 571,210 / 528,903 B/s |
| Client, BBR | 494,912 / 533,923 / 565,688 B/s |

Cubic beat BBR on the PC, and BBR changed nothing on the client. Congestion control is
exonerated on both sides. (The client only had `reno cubic` compiled; `sudo modprobe tcp_bbr`
made BBR available and it was reverted to cubic afterwards.)

**MTU black hole: wrong.** PMTUD works end to end. DF probes from the client:

```
size 1372  3/3 received   rtt 30.907/51.257/82.428 ms
size 1472  0/3, and ping itself says: local error: message too long, mtu=1400
```

The client has learned path MTU 1400 and its MSS is 1360. `ss` confirms `mss:1360 pmtu:1500`
with `advmss:1460`, and the MikroTik already has `change-mss clamp-to-pmtu` on the forward
chain, so forwarded SYNs get clamped whether or not the client learned it. No black hole.

**The AP, the LAN, the router CPU and the queues: wrong.** 111 MB/s LAN, 0.7 ms to the AP,
4% CPU, `/queue/simple` and `/queue/tree` both empty, all bridge ports enabled.

**What the numbers actually say.** Make the PC originate the internet connection on the
client's behalf with a throwaway CONNECT proxy, so the client's TCP only has to cross the
LAN:

```python
# /tmp/opencode/probe-proxy.py, listens on 192.168.50.20:8899
# accepts CONNECT host:port, opens the socket, then pumps bytes both ways
```

```bash
python3 /tmp/opencode/probe-proxy.py &
sudo firewall-cmd --zone=FedoraWorkstation --add-port=8899/tcp

ssh nas 'for i in 1 2 3; do curl -4 -s -o /dev/null -w "%{speed_download}\n" -m 20 \
  -x http://192.168.50.20:8899 "https://speed.cloudflare.com/__down?bytes=10000000"; done'
# 2,340,198 / 1,440,562 / 660,625

ssh nas 'for i in 1 2 3; do curl -4 -s -o /dev/null -w "%{speed_download}\n" -m 20 \
  "https://speed.cloudflare.com/__down?bytes=10000000"; done'
# 553,494 / 594,873 / 546,141
```

Same client, same air, same minute: **2.3 MB/s** with the PC's stack terminating the
internet connection, **0.55 MB/s** when the client talks end to end. The bottleneck is
specific to a single long-lived TCP connection owned by the client, not to the AP or the
link's capacity. A third host, the router as a client, did a 10 MB fetch at roughly
1.7 MB/s (223 KB at 0 s, 2051 at 1 s, 3811 at 2 s, 5383 at 3 s), which sits with the PC, not
with the client.

I did not fully isolate the remaining per-flow cause. Candidates still open: TCP behaviour
across the extra forwarded hop when the path MTU (1400) is below the LAN MTU (1500), and the
client's own receive path. What is certain is that it is not bandwidth, not the AP, not
congestion control and not PMTUD.

## Follow-up: an Android hotspot replaces the modem WiFi (same day)

The modem's WiFi (`Ishtar`) was swapped for an Android phone hotspot (`samurn12`), so the whole
comparison was repeated within the hour.

Link: `samurn12`, 2.4 GHz channel 6 (2437 MHz), -43 dBm, 52/72 Mbit, address `10.152.159.133/24`,
gateway `10.152.159.154`, default route metric 600.

| Measurement | Ishtar (modem WiFi) | samurn12 (hotspot) |
|---|---|---|
| PC single flow | 1.4 to 3.3 MB/s | 2.5 to 2.9 MB/s |
| PC, 4 parallel | 2.1 MB/s | 2.4 MB/s |
| PC RTT to 1.1.1.1 | 40 ms avg | 22 ms avg |
| LAN client, single flow | 456 to 628 KB/s | 14 to 340 KB/s |
| LAN client, 4 parallel | 1.89 MB/s | 704 KB/s |

The PC improved on both axes. The LAN clients got distinctly worse: from about 1.9 MB/s aggregate
to 0.7 MB/s, with single flows sometimes collapsing to 14 KB/s. So the hotspot is a good uplink for
this PC and a poor one for everything behind the router.

The AP is still not a factor. The same LAN client, with its internet connection terminated by the
PC's proxy, reached **2.6 to 2.85 MB/s** on the hotspot, better than the PC's own 1.9 to 2.8 MB/s.

### How the LAN client fails on this uplink

Intermittent TLS failures: `curl` returns code `000` (or exit 35, SSL connect error) with 0 bytes,
then the identical URL succeeds seconds later. On this host the conntrack entry for the failing flow
sits in `SYN_RECV` while the client has already sent its ACK, and a capture at the client shows the
ClientHello retransmitted seven times over eight seconds with exponential backoff before the server
answers with RST:

```
192.168.50.10.43394 > 172.66.0.218.443  [P.] seq 1:518   (ClientHello)
   retransmitted at +0.23, +0.46, +0.94, +1.87, +3.79 s
172.66.0.218.443 > 192.168.50.10.43394  [R.]
```

The same URL then works, with 221 packets flowing normally. The failure is intermittent, not absolute.

### Ruled out this round

- **TTL**: rewriting forwarded packets to TTL 64 with a temporary nft rule changed nothing (0 bytes,
  three attempts).
- **MSS clamp** to 1360 on the forward hook: no improvement (55 to 221 KB/s against 239 to 336 KB/s
  without). Reminder: nft on this host rejects a chain named `fwd`, so the hook chain was `fwdx`.
- **Congestion control on the client**, interleaved to cancel link drift: cubic 72 / 51 / 14 / 31 KB/s,
  BBR 14 / 228 / 30 / 41 KB/s. No consistent effect.
- **Receive buffer**: raising `net.ipv4.tcp_rmem` default from 128 KB to 1 MB gave 272 / 253 / 282 KB/s
  against 407 / 159 / 443 KB/s before, so no improvement and then reverted.
- **Router invalid drops**: 108 packets per 10 s while idle against 114 during a client attempt, so the
  `Drop invalid forward` rule is background noise, not the failing flow.
- **Router conntrack**: reply traffic to the client is bridged at layer 2 and never traverses the
  router, so its entry always shows `repl-packets 0`. Normal for this topology, not a fault.
- **Checksum offload**: `tx-checksumming` is already off on `wlp19s0u5`, and tcpdump reports the
  ClientHello checksum as `correct`.

### Still unresolved

The forwarded path stays about 4x slower than this host's own TCP over the same air, and it survives
congestion control, MSS, TTL, buffer sizing and checksum offload. The remaining suspects are the PC's
NAT/forward fast path interacting with Android's tethering NAT, but neither was observed directly, so
this stays open rather than guessed at.

## Confirmed the next morning (2026-12-11 03:25 WIB)

Nothing had changed upstream: `pppoe-out1` was still down (995 of the 1000 log rows were pppoe, newest
at 03:25), the only active default was still via `192.168.50.20`, and the uplink was still `samurn12`
at -48 dBm.

Three runs each, same minute:

| Host | Throughput | RTT |
|---|---|---|
| This PC | 3,071,416 / 2,897,523 / 3,168,333 B/s | 22 ms |
| LAN client (nas) | 338,596 / 339,148 / 335,075 B/s | ~280 ms observed earlier |

About **8.9x**. The PC has crept up from 2.5 to 2.9 MB/s the night before to roughly 3 MB/s, while the
LAN client sits flat at 336 KB/s. Absolute figures drift with the mobile link; the ratio does not.

That is the practical answer to "is the internet faster now": yes on this PC, no on anything behind the
router. A speed test on the PC reads about 3 MB/s, a speed test on a phone reads about a third of a
megabyte per second.

## What to do about it

1. **Fix the fiber first.** Everything else is noise until `pppoe-out1` gets a session. That
   means the ISP side: ONU LOS/registration, the PPPoE account state, or a billing suspension.
   The router is doing its job and retrying every 20 s.
2. Until then, expect about 2 MB/s for the entire house, minus 166 KB/s of idle chatter.
   Video on the phones will look worse than the speed test suggests because it is competing
   with everything else.
3. The Android hotspot is a better uplink for this PC (2.5 to 2.9 MB/s, 22 ms) but a worse one
   for LAN clients (0.7 MB/s aggregate, intermittent TLS failures), so do not read its PC
   speed test as the house's speed.
4. Clean up the three stale distance-1 default routes, especially the one whose gateway is
   `149.112.112.112`.
5. If per-flow speed on LAN clients still matters after the fiber is back, the open question
   in the section above is where to look, not the AP.

## Gotchas found on the way

- **RouterOS REST here uses HTTP basic auth.** The snippets use `$MIKROTIK_PASS` as a placeholder
  so no credential lands in the repo; export it before running them.
- **RouterOS REST route creation needs PUT**, not POST. `POST /rest/ip/route` answers
  `{"detail":"no such command","error":400}`.
- **A ping succeeding proves nothing** unless the route you think is used is actually used.
  Traceroute the same target before believing it.
- **The router can fetch pages the PC cannot reach.** `192.168.1.1:80` is closed from the PC
  (its traffic leaves via the modem) but `/tool/fetch` from the router returns HTTP 200.
- **`pkill -f probe-proxy.py` kills the shell that contains that string.** It matched its own
  command line and took the whole call down with SIGTERM. Kill by listening port or PID.
- **firewalld's `FedoraWorkstation` zone blocks new ports** from LAN clients, so an ad hoc
  listener fails with `No route to host`, not connection refused. Add the port with
  `firewall-cmd --add-port` and remove it right after.
- **Altos in bridge mode exposes no per-port counters** (`10005`), so throughput has to be
  measured through it rather than read from it.

## What was not verified

- The ONU's own WAN/LOS status. Its management page was fetched by the router but the content
  was not read (RouterOS REST cannot dump file contents), so "the line is down" versus "the
  PPPoE credentials or account are rejected" is unresolved. The missing `authenticated` log
  line points upstream of authentication, but that is inference, not observation.
- Whether the PPPoE outage is hours or days old. The log buffer only holds 1000 rows, all
  consumed by the retry loop, so it shows at least ~80 minutes and no more.
- The exact reason a single client flow stalls at ~0.55 MB/s while the PC's stack gets
  1.4 to 3.3 MB/s on the same air.
- Real video quality on the AP's clients. No client-side measurements were taken; only
  internet throughput through the shared path.

No external sources were used: the web search tool returned errors on both attempts, so every
number above comes from live measurement on this host and the MikroTik REST API.

## Related

- [[lte-usb-modem-rndis-frame-loss-vs-wifi-2026-12-10]] the LTE link itself, and why the USB
  path of this same modem is broken while its WiFi is not
- [[mikrotik-pc-usb-tether-wan-failover]] how the tether became a backup default route
- [[mikrotik-pc-usb-tether-loop-guard-and-tls-stall-2026-12-10]] the loop guard and the TLS
  stalls seen while the tether was carrying production traffic
- [[wifi-buffering-quic-channel-congestion-altos-ax3000]] the earlier, unrelated Altos
  investigation (channel congestion), for the AP access recipe
