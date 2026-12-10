---
type: troubleshooting
tags: [lte, usb-modem, zte, advan-ipocket, rndis, wifi, mikrotik, path-mtu, nftables, ipv6, nat66, clatd, throughput, packet-loss]
created: 2026-12-10
last_verified: 2026-12-10
status: current
---

# LTE USB modem: the RNDIS path drops 62% of frames while the same modem over WiFi does 3 MB/s

An ADVAN iPocket (ZTE-based) LTE USB modem became the house uplink behind the
MikroTik. TCP through the USB interface collapsed to under 1 KB/s while ICMP
stayed at 0% loss and 25 ms. The same modem joined over WiFi, with the same SIM
and the same LTE cell, moved 2 to 3.6 MB/s immediately. So the fault was the
host's USB network path, not the carrier.

This note also records a wrong conclusion reached halfway through, and the
measurement that killed it, because the wrong version is easy to reach again.

Related: [[mikrotik-pc-usb-tether-wan-failover]] and
[[mikrotik-pc-usb-tether-loop-guard-and-tls-stall-2026-12-10]].

## Summary

| Path to the same modem, same SIM, same LTE cell | IPv4 | IPv6 |
|---|---|---|
| USB `rndis_host` interface | 0 to 1.6 KB/s | 35 KB/s |
| WiFi adapter to the modem's own hotspot | 2.0 to 3.6 MB/s | 3.4 MB/s |

- The USB interface logged **656,931 rx_errors on 1,062,569 packets**, of which
  502,558 are `rx_length_errors` (deliveries shorter than an Ethernet header)
  and 153,528 are `rx_frame_errors` (RNDIS messages that failed their length
  and offset checks). The WiFi interface logged **0 errors** on 482,541
  packets.
- TCP through USB showed 33% retransmissions and 69% out-of-order delivery,
  which is exactly what a frame-corrupting USB path produces. ICMP survived
  because it is small and sparse.
- The LTE path MTU is **1400** and the modem advertises **1500**. That is a real
  second fault, fixed by setting the host MTU to 1400, but it was not the cause
  of the collapse.
- Ruled out with measurements: carrier throttling (WiFi disproves it), TTL
  rewriting, the APN, the host TCP stack, signal strength, GRO, and MSS.
- LAN clients behind the MikroTik get about 700 to 800 KB/s once the PC uses
  WiFi for its uplink, against roughly 1 KB/s over USB.

## Time estimate

About 90 minutes of interactive work:

| Step | Time | Basis |
|---|---|---|
| Modem web UI login (including reading the minified JS for the API and lockout rule) | ~20 min | estimate |
| Path-MTU sweep and MTU fix | ~3 min | measured, the sweep runs in seconds |
| Throughput matrix over USB (v4/v6, parallel, upload, token-bucket probe) | ~25 min | estimate from successive runs |
| NAT64 probe and netns prototype of IPv6 forwarding | ~10 min | estimate |
| The WiFi A/B that found the real cause | ~15 min | measured, mostly waiting on transfers |
| LAN forwarding checks and MSS test | ~10 min | measured |

The lesson in time terms: the decisive test took 15 minutes and should have
come first.

## Environment

- Host: Fedora, `br0` = 192.168.50.20/24.
- Modem: USB `19d2:1557`, "ADVAN iPocket", firmware
  `MZ37A_IDN_ADVZ10_ZX_P42U17_W_286_20250302`, driver `rndis_host`, USB 2.0 at
  480 Mbps, firmware string `ZTE RNDIS device`, LTE, `signalbar 5`,
  RSRP -81 dBm, APN `xlunlimited`, CGNAT address in `10.103.x.x`.
- Modem hotspot: SSID `Ishtar`, 2.4 GHz channel 6, host signal -29 dBm.
- MikroTik RouterOS 7.25 at 192.168.50.1, LAN clients reach the internet
  through a static default route pointing at this PC.
- The LAN is one flat L2 segment: `br0` has `enp8s0` as a slave and the
  MikroTik bridges its clients onto the same broadcast domain.

## Step 1: logging into the modem web UI

The page at `http://192.168.0.1/index.html#entry` is a JavaScript app posting to
`/reqproc/proc_post` with `goformId=LOGIN` and a **Base64-encoded** password.
It counts failures. Read the rules out of the app before spending an attempt:

```bash
curl -s -m 8 http://192.168.0.1/js/set.js -o /tmp/opencode/set.js
grep -oaE "(PASSWORD_ENCODE|MAX_LOGIN_COUNT|LOGIN_SECURITY_SUPPORT|HAS_LOGIN)\s*:\s*[^,}]{0,20}" /tmp/opencode/set.js
curl -s -m 5 "http://192.168.0.1/reqproc/proc_get?cmd=psw_fail_num_str&multi_data=1&isTest=false"
```

That returned `PASSWORD_ENCODE:true`, `MAX_LOGIN_COUNT:5`, and a recorded
failure count that told us how many attempts were left. Login:

```bash
cd /tmp/opencode; curl -s -c cj.txt -m 6 http://192.168.0.1/index.html > /dev/null
PW=$(printf '%s' 'THE-PASSWORD' | base64)
curl -s -b cj.txt -c cj.txt -m 8 -X POST "http://192.168.0.1/reqproc/proc_post" \
  --data-urlencode "goformId=LOGIN" --data-urlencode "password=$PW"
```

`{"result":"0"}` means success. Useful authenticated reads:

```bash
curl -s -b cj.txt "http://192.168.0.1/reqproc/proc_get?cmd=modem_main_state,simcard_state,ppp_status,wan_ipaddr,wan_apn,network_type,signalbar,rssi,lte_rsrp&multi_data=1&isTest=false"
```

Unauthenticated calls that still answer: `cmd=Language`, `cmd=cr_version`,
`cmd=wa_inner_version`.

## Step 2: the path MTU really is 1400

The interface came up at 1500 and the LTE path is 1400, with no ICMP
frag-needed coming back:

```bash
for s in 1372 1400 1440 1452 1472; do
  printf "%-5s " $((s+28))
  ping -4 -M do -s $s -c1 -W2 -q 1.1.1.1 >/dev/null 2>&1 && echo ok || echo FAIL
done
```

1400 bytes total passes, 1428 fails, on Cloudflare, OVH, Scaleway and 1.1.1.1.
Fix and persist:

```bash
sudo ip link set enp21s0f4u2 mtu 1400
sudo nmcli connection modify "Wired connection 1" 802-3-ethernet.mtu 1400
```

Verified in a capture: 1360-byte segments, advertised MSS 1360.

Real fault, real fix, **not** the cause of the collapse: throughput stayed
between 275 B/s and 1.6 KB/s afterwards.

## Step 3: measuring the collapse over USB

Kernel view (`ss -tin` during a stalled curl):

```
bbr wscale:13,10 rto:734 rtt:241.53/101.579 mss:1360 pmtu:1400 cwnd:11
bytes_received:8160 segs_in:42 rcv_ooopack:35 delivered:2 minrtt:209.094
```

35 of 42 inbound packets out of order. Packet-level, 12.9 s of pulling
`100Mo.dat` from Scaleway:

```
total 119  server->pc 58  pc->server 61
data segs 55  bytes 74800  span 12.9s
unique seqs 37  duplicate/retransmitted 18 (32.7%)
out-of-order 38 (69.1%)
inter-packet gap median 0ms  max 4925ms  p90 30ms
```

Token-bucket probe, to separate policing from loss: 100 KB, 300 KB, 500 KB,
1 MB and 2 MB fetches all delivered 0 to 13.7 KB in 12 s. Only the TLS
handshake burst (10 to 14 KB) got through.

Trap avoided here: `ss minrtt 209 ms` against `ping` at 25 ms was **not** a
discrepancy. `ss` was measuring Scaleway, which pings at 209 to 274 ms from
this link, while `ping` targeted 1.1.1.1. TCP connect time to 1.1.1.1 was
21.8 ms, matching ICMP.

## Step 4: the wrong turn, and the test that corrected it

Everything about the USB numbers looked like carrier policy applied to
tethered IPv4: small bursts pass, bulk dies, upload works, ICMP is unaffected.
IPv6 over USB was 60 to 116 KB/s, two orders of magnitude better than IPv4 at
the same moment, which read as "the carrier polices v4 only".

Four things were eliminated before the real cause surfaced:

- **TTL rewrite.** nftables `oifname <usb> ip ttl set 65`, A/B against no rule:
  459 B/s versus 573 B/s. Not TTL-based. Unit disabled, rule removed.
- **APN.** The phone had used `internet`, the modem dials `xlunlimited`.
  Switched to a manual `internet` profile, forced a real re-dial
  (`DISCONNECT_NETWORK` then `CONNECT_NETWORK`), confirmed `wan_apn=internet`,
  and measured 959 B/s over IPv4. Reverted to `apn_mode=auto`.
- **Host TCP stack.** The MikroTik's own `tool fetch` through this modem failed
  with `timeout receiving content` while its ICMP was 3/3, which only proves
  the fault is below the host, not that it is the carrier.
- **GRO and MSS.** GRO off changed nothing. Clamping forwarded MSS to 1360
  changed nothing.

The test that settled it: join the modem's **own WiFi hotspot** and measure the
same URL, same minute, bound to each interface.

```bash
nmcli device status                       # wlp19s0u5 connected, SSID Ishtar
for r in 1 2; do
  printf "usb-v4: ";  curl -4 --interface enp21s0f4u2 -s -o /dev/null -w "%{speed_download}B/s " -m 10 "https://speed.cloudflare.com/__down?bytes=3000000"
  printf " wifi-v4: "; curl -4 --interface wlp19s0u5   -s -o /dev/null -w "%{speed_download}B/s " -m 10 "https://speed.cloudflare.com/__down?bytes=3000000"
  printf " usb-v6: ";  curl -6 --interface enp21s0f4u2 -s -o /dev/null -w "%{speed_download}B/s " -m 10 "https://speed.cloudflare.com/__down?bytes=3000000"
  printf " wifi-v6: "; curl -6 --interface wlp19s0u5   -s -o /dev/null -w "%{speed_download}B/s\n" -m 10 "https://speed.cloudflare.com/__down?bytes=3000000"
done
```

Result: USB 0 and 1.6 KB/s, WiFi 2.97 and 3.02 MB/s on IPv4, WiFi 3.3 MB/s on
IPv6. Same modem, same SIM, same cell, same second. The carrier is fine.

## Step 5: the evidence in the counters

```bash
ip -s link show enp21s0f4u2   # USB
ip -s link show wlp19s0u5     # WiFi
```

USB, after a ten second transfer: `errors` rose by 7,184 on 8,935 packets, and
the lifetime figure was 656,560 errors on 1,062,151 packets, about **62%**.
WiFi: 614,049,366 bytes over 482,541 packets with **0 errors, 0 dropped**.

`rx_errors` on `usbnet`/`rndis_host` means URBs that came back malformed or
failed, so frames are being lost or corrupted inside the USB/RNDIS path. TCP
retransmits into that, and the link never converges. ICMP survives because it
is one small packet at a time.

### What the driver source says

Read the two accounting sites directly (v6 tree):

- `usbnet.c`: `rx_length_errors` is incremented after a *successful* RNDIS
  parse when `skb->len < ETH_HLEN`, i.e. the device delivered a runt.
- `rndis_host.c`, `rndis_rx_fixup()`: `rx_frame_errors` is incremented when a
  batched message fails its checks
  (`msg_type != RNDIS_MSG_PACKET || skb->len < msg_len || data_offset + data_len + 8 > msg_len`).

So both counters are protocol-level defects inside the modem's RNDIS
implementation, not ordinary IP loss. Note the correction: they do not prove
"62% of payload frames died", because a runt or a failed parse is not a full
frame. What they do prove is that the receive path is emitting a high rate of
unusable messages, roughly 50 per second even when the link is only doing
36 KB/s.

The same file contains a known-workaround for this class of device:

```c
dev->rx_urb_size = dev->hard_mtu + (dev->maxpacket + 1);
/* some devices require a receive limit above 2048 for RX aggregation */
if (dev->driver_info->data & RNDIS_DRIVER_DATA_RX_AGGREGATION)
        dev->rx_urb_size = max_t(size_t, dev->rx_urb_size, 16 * 1024);
```

The OnePlus Nord CE 2 entry uses `rndis_rx_aggregation_info` for exactly this.
This modem matches the `zte_rndis_info` entry (`0x19d2` plus
`USB_CLASS_WIRELESS_CONTROLLER, 1, 3`), which carries only
`RNDIS_DRIVER_DATA_DST_MAC_FIXUP`, so its RX buffer stays near 2 KB while the
device batches. That is the most likely mechanism, **inferred** rather than
observed: `usbmon` and dynamic debug were both unavailable on this host, so the
actual URB lengths were never seen.

The file's own header is worth quoting, because it is the kernel maintainers
speaking:

> **USE OF RNDIS IS STRONGLY DISCOURAGED** in favor of such non-proprietary
> alternatives as CDC Ethernet or the newer "Ethernet Emulation Model" (EEM).

The device offers no alternative: `bNumConfigurations` is 1, with a
vendor-specific CDC/RNDIS interface, a CDC Data interface, and a mass-storage
function. There is no ECM or NCM configuration to switch to, and therefore no
in-kernel path that avoids RNDIS.

Also worth noting: after reconnecting the USB interface while WiFi was up, the
modem handed out **no IPv4 lease at all** on USB, only a link-local and a v6
prefix. It was unreliable even at the DHCP layer.

Things that did **not** explain it: USB negotiated 480 Mbps (High Speed), so not
a slow port; `dmesg` showed no USB error lines beyond the promiscuous-mode
toggles our own captures cause; forcing `generic-receive-offload` off changed
nothing.

### It is loss, not reordering

An earlier reading of the TCP-level numbers suggested the path was reordering
packets. It is not. Sequencing a UDP flow (5 Mbps reverse `iperf3`, 8 s capture,
sequence numbers taken from the iperf3 counter) gave:

```
expected sent      3844
received unique    2365
true loss          1479  (38.5%)
duplicates            0
arrived late          0  (0.0%)
```

Zero reordering at the UDP layer. Loss bursts had median 1 packet, p90 = 5,
max = 12 consecutive. The 69% out-of-order figure seen at TCP level is what
retransmission and SACK recovery look like from above, not the carrier
reordering anything.

Loss also scales with packet size on the USB path: 5% at 64-byte probes versus
17.5% at 1372 bytes on IPv4, and 12.5% versus 30% on IPv6. Bulk TCP sends
almost nothing but MTU-sized segments, so it takes the worst of it.

A 2 Mbps UDP downlink test against `iperf.he.net` made the split explicit:
USB delivered 1.07 Mbps with **59% loss** and 8.3 ms jitter; WiFi delivered
2.27 Mbps with **3.9% loss** and 2.0 ms jitter.

### Why video still looked fine

HTTP/3 versus HTTP/1.1 against `https://cloudflare-quic.com/`, bound to the USB
interface, three alternating pairs:

| pair | HTTP/3 | HTTP/1.1 |
|---|---|---|
| 1 | 780,357 B/s | 30,607 B/s |
| 2 | 919,415 B/s | 84,173 B/s |
| 3 | 302,517 B/s | 70,123 B/s |

QUIC is 4x to 25x faster on the broken path, and nearly identical over clean
WiFi. Small QUIC fetches complete in one burst before the loss window bites,
and a video player's buffer hides the rest. "YouTube is smooth" was therefore
never evidence of a healthy link, only of a tolerant transport fetching small
pieces.

## Step 6: what LAN clients get now

With WiFi as the uplink, the PC pulls 2.0 to 3.6 MB/s (16 to 28 Mbps). LAN
clients behind the MikroTik get less:

| Measurement |
|---|
| MikroTik `tool fetch`, 10 MB: 10,000,000 bytes in 14 s (~714 KB/s) |
| `nas` (LAN client) curl: 619 to 833 KB/s across four runs |
| PC itself, same minutes: 2.0 to 3.6 MB/s |

Roughly a 3x gap between the host's own traffic and forwarded traffic. An MSS
clamp to 1360 on the forward path did not change it (624 and 806 KB/s with the
clamp in place), so it is not the 1400-byte path MTU. Not resolved; recorded
here rather than guessed at.

For comparison, the same LAN client over the USB uplink measured about 1 KB/s,
so the WiFi move is roughly a three-order-of-magnitude improvement.

## Step 7: the IPv6 work that turned out not to be needed

Investigated while the carrier was still the suspect, kept because it is
accurate and would apply to a genuinely v6-only uplink.

- The carrier runs a **NAT64 gateway** at `64:ff9b::/96`: `64:ff9b::808:808`,
  `64:ff9b::101:101` and `64:ff9b::8b63:1` all answered, and TCP to
  `[64:ff9b::101:101]:80` completed a handshake in 23 ms.
- `clatd 2.1.0-5.fc44` and `tayga` are packaged in Fedora, so a CLAT is
  possible if IPv4 ever needs to ride IPv6.
- LAN IPv6 was prototyped in a network namespace with a veth pair, real kernel
  forwarding and NAT66 masquerade: pings at 0% loss and 36 KB/s, then torn
  down. Order matters: set `accept_ra=2` on the uplink **before**
  `all.forwarding=1`, or the host loses its RA-learned default route.
- Gotcha: this nft build rejects a chain named `fwd` when unquoted
  (`Error: syntax error, unexpected fwd, expecting string or last`). Use another
  name or quotes.

None of it was deployed, and with WiFi working there is no reason to.

## Gotchas

- `accept_ra` must be 2 before IPv6 forwarding is enabled, otherwise the host
  drops its own v6 default route on the next RA.
- Comparing `ss` minrtt to a `ping` of a different host is meaningless here.
- The modem UI locks after 5 bad passwords for 300 s and Base64-encodes the
  password in the POST body. Count the recorded failures first.
- `wan_ipaddr` does not change when an APN change is saved; a real
  disconnect/connect cycle is required.
- An nft chain literally named `fwd` is a syntax error on this host.
- A metric-1000 blackhole loop guard breaks the uplink when the modem comes up
  at metric 20101. That guard was removed earlier for exactly that reason.

## Not verified

- The exact URB lengths, so the aggregation-overflow explanation is inferred
  from the driver code and the two error counters. `usbmon` could not be loaded
  (`/sys/kernel/debug/usb/usbmon` not accessible) and dynamic debug writes were
  refused on this host.
- Whether a different USB port, cable, or a driver quirk
  (`rndis_rx_aggregation_info` for this id) fixes the error rate.
- Whether the modem firmware can be moved to an ECM/NCM composition with an AT
  command such as `AT+ZUSBMODE`; the descriptors expose only one configuration.
- Why forwarded traffic is ~3x slower than the host's own traffic once WiFi is
  the uplink.
- Whether the WiFi uplink is stable over hours; only short runs were measured.
- Which transport this browser's YouTube actually uses. No UDP/443 flow was
  observed while sampling, and `yt-dlp` could not extract over this link
  (`RemoteDisconnected` retries, then zero bytes written), so the YouTube
  throughput number is missing. QUIC being unblocked and fast was measured
  separately, on `cloudflare-quic.com`.
- Whether the USB fault predates the MTU change. It does appear to: the first
  modem measurements were taken at MTU 1500 and were already 0.5 to 0.9 KB/s,
  and the phone tether before that was also slow over RNDIS at MTU 1500.

## References

- [MikroTik RouterOS IPv6 Neighbor Discovery / SLAAC](https://mikrotikdocs.fyi/ipv6/ipv6-nd/)
- [accept_ra semantics (sysctl-explorer)](https://sysctl-explorer.net/net/ipv6/accept_ra/)
- [Linux IPv6 forwarding sysctl](https://sysctl-explorer.net/net/ipv6/forwarding/)
- [clatd README (464XLAT CLAT for Linux)](https://github.com/toreanderson/clatd)
- [RFC 6877, 464XLAT](https://www.rfc-editor.org/rfc/rfc6877)
- [RFC 4193, Unique Local IPv6 Unicast Addresses](https://www.rfc-editor.org/rfc/rfc4193)
