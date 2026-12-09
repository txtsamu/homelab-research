---
type: troubleshooting
tags: [mikrotik, routeros, usb-tethering, wan-backup, routing-loop, blackhole-route, systemd, tcp, retransmissions, packet-loss, xl-axiata, rndis, technitium]
created: 2026-12-10
last_verified: 2026-12-10
status: current
---

# Finishing the PC + Android USB tether backup: the loop guard, and why every TLS handshake stalls 4 to 5 seconds

Follow-up to [[mikrotik-pc-usb-tether-wan-failover]]. The ISP is still down, the phone tether is still the only WAN, and the path works. Two things were unfinished there: a forwarding loop that appears if the tether dies while the PC still has a route toward the router, and an unresolved question about multi-second TLS stalls. The loop guard is now installed and persistent. The stalls are measured, explained, and **not** caused by our side.

## Time estimate

- Adding and persisting the loop guard: **under 1 minute** (measured, `systemctl enable --now` plus one route).
- Proving the guard with a live route removal: **0.06 s** of broken connectivity (measured with `date +%s.%N`).
- Packet-level diagnosis of the TLS stalls: **about 25 minutes** of captures, counter snapshots and analysis (the slow part is the per-flow throughput matrix, roughly 10 minutes of that).
- Re-verification sweep (router ping, LAN client egress, `br0` capture): **about 5 minutes**.

## Starting state

```
router  0.0.0.0/0 via 192.168.50.20  distance 10  static  active    (comment PC-USB-tether-backup)
pc      default via 10.77.122.3 dev enp21s0f4u2 metric 101 (DHCP, phone tether)
pc      default via 192.168.50.1 dev br0        metric 20425 (static, shadowed)
pc      br0 192.168.50.20/24, tether enp21s0f4u2 10.77.122.166/24
pppoe-out1  running=false, add-default-route=true, default-route-distance=1
```

The router route is static, so it survives a reboot. `pppoe-out1` carries distance 1, so when the ISP returns the router switches back with no intervention. Nothing on the router needed changing.

## The loop guard

The risk: the tether default is the PC's only real default. If the phone is unplugged, the PC falls back to `default via 192.168.50.1 metric 20425`, which points at the router, which points back at the PC. LAN traffic would ping-pong until TTL expiry, with the router burning CPU per packet.

A blackhole default between the two metrics kills that without touching anything else:

```bash
sudo ip route add blackhole 0.0.0.0/0 metric 1000
ip route show default
# default via 10.77.122.3 dev enp21s0f4u2 proto dhcp src 10.77.122.166 metric 101
# blackhole default metric 1000
# default via 192.168.50.1 dev br0 proto static metric 20425
```

Added to `/etc/systemd/system/tether-loopguard.service` and enabled so it comes back after a reboot:

```ini
[Unit]
Description=Blackhole default (metric 1000) so the PC never loops LAN traffic back to the MikroTik when the USB tether WAN is gone
After=NetworkManager.service network.target
Wants=NetworkManager.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/ip route replace blackhole 0.0.0.0/0 metric 1000
ExecStop=/usr/bin/ip route del blackhole 0.0.0.0/0 metric 1000

[Install]
WantedBy=multi-user.target
```

```bash
sudo install -m 0644 tether-loopguard.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tether-loopguard.service
```

`ip route replace` in `ExecStart` makes it idempotent, so starting it again never stacks a second entry.

### Proving it, for 60 milliseconds

The guard is only worth having if it actually wins the lookup when the tether default is gone. Removing the DHCP route for a moment shows both halves:

```bash
sudo ip route del default via 10.77.122.3 dev enp21s0f4u2 metric 101
ip route get 8.8.8.8            # RTNETLINK answers: Invalid argument  (blackhole)
ping -c1 -W1 8.8.8.8           # fails, and nothing loops back to the router
sudo ip route add default via 10.77.122.3 dev enp21s0f4u2 \
  src 10.77.122.166 metric 101 proto dhcp
ip route get 8.8.8.8            # back out the tether
```

Total outage: 0.057 s, measured. Note that `ip route get 8.8.8.8 table 4242` is a syntax error in iproute2 6.x (`inet prefix is expected rather than "table"`), which is why the live removal was used instead of a scratch table.

## Re-verification after the change

```bash
# router itself, through the tether
POST /rest/ping {"address":"1.1.1.1","count":"5"}
# 5 replies: 33ms, 24ms, 34ms, 33ms, 68ms

# a LAN client, not the router
ssh nas 'curl -4 -s https://speed.cloudflare.com/cdn-cgi/trace | grep -E "^(ip|warp)="'
# ip=140.213.33.187   <- XL Axiata mobile address
# warp=off

# and the traffic really does cross the PC's LAN interface
sudo tcpdump -ni br0 -w br.pcap "host 192.168.50.10 and host 141.95.207.211"
# 18 packets: SYN from 192.168.50.10, SYN-ACK from the server, ClientHello, ...
```

That closes the old open question. A `br0` capture for `nas` had come back empty in the earlier session, which looked like forwarding was broken. It was not. At that time `nas` was egressing through a WARP tunnel on a Google Cloud address (`34.160.111.145`), so its traffic never returned through the PC. Once the client actually used the LAN default route, the capture filled up.

## Why every new TLS connection takes 4.4 to 6.0 seconds

`curl -w` on any host through the tether:

```
speed.cloudflare.com   connect 0.03s   appconnect 4.87s / 6.04s / 6.04s
proof.ovh.net          appconnect 5.03s / 5.00s / 5.36s
https://1.1.1.1/       appconnect 5.34s / 4.96s / 6.04s
```

A flat five seconds, on every destination, is a retransmission timer, not a slow server. The capture shows it directly:

```
05:56:29.987  pc > 1.1.1.1   ClientHello, 1400 + 155 bytes
05:56:30.036  1.1.1.1 > pc   ServerHello+cert, 1400, 1400
05:56:30.037  1.1.1.1 > pc   last 915 bytes          <- never arrives
05:56:34.396  1.1.1.1 > pc   same 915 bytes again    <- 4.36 s later
```

The final packet of the handshake is dropped somewhere upstream, and the sender only recovers after its RTO. Every handshake pays it, so page loads start with a five-second freeze.

### Measuring the drop rate on a bulk transfer

Capturing one 10 MB download from `proof.ovh.net` (`dl.pcap`, 17,365 packets) and comparing sequence coverage with what crossed the wire:

```
server bytes on wire: 15,656,268   unique: 10,522,759   duplicate factor: 1.49x
retransmitted bytes: 5,133,509
1400-byte segments: 7,513   retransmitted: 3,173 (42.2%)
small segments: 5   retransmitted: 3
duplicate ACKs from the PC: 6,053 of 6,148 pure ACKs (98.5%)
retransmissions the client had already ACKed: 0
```

Zero spurious retransmissions is the important line. The server is not guessing. The PC really has gaps, and its SACK blocks say so: `ack 1401, sack 2801:5497` means 1401 to 2800 is missing.

## Ruling our side out

Four independent checks, all negative:

**Not the USB link.** Phone transmit counters and PC receive counters agree for the same download.

```
PC   enp21s0f4u2 rx_packets        13,704
phone rndis0     tx_packets        13,701
```

**Not the phone's forwarding path.** For one download, what the modem received and what the phone forwarded over USB matched:

```
ccmni1 RX (cellular)   21,789,347 bytes   16,498 pkts
rndis0 TX (to PC)      22,742,645 bytes   16,474 pkts
```

The `rndis0` byte counter is inflated by RNDIS framing (it counts more bytes than it forwards on some Qualcomm drivers), so compare packets, not bytes.

**Not MTU.** A DF sweep through the tether, 20 packets per size, 0% loss at every size:

```
1472 1440 1400 1350 1300 1200 1000 500   -> all 0% packet loss
```

**Not congestion.** Latency does not rise under load, which is what a full queue would look like:

```
idle                     min/avg/max 20.5/34.8/74.6 ms   0% loss
during a 10 MB download  19.7/31.0/100.3 ms               0% loss
during an upload         16.5/47.7/142.7 ms               0% loss
```

So: small packets always arrive, latency stays flat, and full-size TCP segments vanish in bursts. That is a policer dropping bursts, not a congested link and not a broken local component.

## What it costs, and what it does not

| Test | Result |
|---|---|
| Single flow, OVH (FR) | 528 to 784 KB/s |
| Single flow, Cloudflare | 1.9 to 2.4 KB/s |
| Single flow, cachefly | 0.8 KB/s |
| 4 parallel flows, same host | 19.0 Mbps aggregate |
| 8 parallel flows, same host | 9.63 Mbps aggregate, 9.5 KB/s to 482 KB/s per flow |

The spread between destinations (0.8 KB/s to 784 KB/s) and between parallel flows (50x) is the signature of per-flow path selection through a lossy core, not a flat pipe limit. Nothing on the router or the PC changes that.

This also corrects the earlier note in [[mikrotik-pc-usb-tether-wan-failover]] that the 8 to 9 second stalls were a bad cable. The cable and port change was real and did briefly produce 0.09 to 0.28 s handshakes, but the stalls returned with the *new* cable, and the capture above shows the cause is downlink segment loss upstream of the phone. Treat that sentence in the old doc as historical, not as a diagnosis.

## Gotchas worth keeping

- `adb shell cat /sys/class/net/.../statistics/*` returns `Permission denied` (SELinux). `/proc/net/dev` is readable and has the counters you need, including drops per direction.
- Do not kill a `sudo tcpdump` with `pkill -f "<its full command line>"`. The pattern matches the shell that is running the command and kills your own session mid-script. Use `sudo timeout N tcpdump ... &` and let it expire.
- `ip route get <ip> table <id>` fails on iproute2 6.x. `ip route add ... table <id>` works. Do not assume both parse the same grammar.
- A Chrome `am start -a VIEW -d <url> -t application/octet-stream` did not create a file in `/sdcard/Download` (nothing appeared in 40 s), so it is not a usable bulk-download harness on MIUI without more setup.
- `tshark` is not installed on the PC; the whole analysis above is `tcpdump -nr` piped into short Python range-union and diff scripts.

## Not verified

- The XL quota itself. `dumpsys netpolicy` shows the OS defaults (`limitBytes=-1`), not the plan. Check `*123#` or the myXL app before concluding this is FUP shaping rather than a busy core.
- A phone-direct bulk download at TLS level. The device has `toybox nc` but no `curl` and no TLS client, and plain-HTTP mirrors mostly redirect or 400, so the phone's own TCP could only be compared indirectly through `ccmni1` counters.
- Behaviour at ISP return. `pppoe-out1` is still down; the distance 1 route has not been observed taking over yet.
- Whether the loss pattern changes over the day. Every measurement here was taken around 05:50 to 06:05 local.

## Open item spotted while verifying

`dig @192.168.50.42 example.com` returns `SERVFAIL` after a 2 second wait, and `.42` is second in the DHCP DNS list (`192.168.50.200,192.168.50.42,192.168.50.40`). `.200` and `.40` both answer `NOERROR` in about 100 ms. This is the open item already recorded at the end of [[technitium-servfail-quad9-forwarder-dead-route-after-bridge]]: either fix `.42` or drop it from the DHCP list. It only bites clients that land on `.42` first, but it costs them two seconds when they do.

## Related

- [[mikrotik-pc-usb-tether-wan-failover]]: the original build of this path, the `ip rule` WARP fix, and the cable-change claim corrected above.
- [[technitium-servfail-quad9-forwarder-dead-route-after-bridge]]: the `.42` SERVFAIL history and the dead Quad9 forwarder route.
- [[lan-wide-warp-failover-routing-outage]]: why next-hop liveness is not end-to-end reachability, which is why the router's route intentionally has no `check-gateway`.
- [[pod-internet-egress-isp-ttl-bug]]: the unrelated 8 to 9 second TLS signature caused by FastTrack and `change-ttl`, worth knowing so the two are not confused again.
