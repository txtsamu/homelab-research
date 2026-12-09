---
type: troubleshooting
tags: [proxmox, px2, homelab, networking, arp, wake-on-lan, wol, victoriametrics, blackbox-exporter, node-exporter, outage, monitoring]
created: 2026-12-09
last_verified: 2026-12-09
status: current
---

# px2 unreachable: ARP dead, magic packet did not wake it, 11h37m outage

px2 (Proxmox host, `192.168.50.50`, former `pve-nas`) vanished from the LAN on
**2026-12-07 19:56 WIB** and came back on its own at **2026-12-08 07:33 WIB**.
No SSH port answered, no other port answered, and Wake-on-LAN was tried from two
senders without success. Root cause is unconfirmed: the evidence rules out load,
memory pressure, thermal runaway and a network renumbering, and leaves power,
PSU, hard hang or link loss.

Written up on 2026-12-09, after the host was already back, so the recovery time
comes from VictoriaMetrics history rather than a live watch.

## Time estimate

| Step | Time | Basis |
|---|---|---|
| Confirm the host is really off the wire (ssh, ping, arp/arping) | under 1 min | measured |
| Subnet sweep for a moved IP (`nmap /24`) | about 30 s | measured |
| Pull exact down time from VictoriaMetrics | 2 to 3 s per query | measured |
| Pre-death health check queries | 2 to 3 s per query | measured |
| Magic packet attempt and watch (each sender) | 80 s and 88 s | measured |
| **Total active work** | **~20 min over two sessions** | estimate |

The outage itself lasted 11 h 37 min; that is wall clock, not work time.

## Symptoms

- `ssh px2` failed at connect time: `connect to host 192.168.50.50 port 22: No route to host`.
- `ping 192.168.50.50` returned `Destination Host Unreachable` from the workstation
  (`192.168.50.20`), not a timeout.
- `ip neigh show 192.168.50.50` showed `FAILED`.
- The same check from px1 (`192.168.50.30`) also failed, so it was not one
  workstation's routing.

`Destination Host Unreachable` plus `FAILED` on ARP is the important part: the
host was not answering layer 2 at all. That is not an SSH, firewall or sshd
problem, so scanning alternate SSH ports was pointless from the start. Port
scans were still run once to be sure, see below.

## What was run, in order

### 1. Confirm the failure mode

```bash
ssh -o BatchMode=yes -o ConnectTimeout=5 px2 'hostname; uptime'
# ssh: connect to host 192.168.50.50 port 22: No route to host

ping -c 2 192.168.50.50
# From 192.168.50.20 icmp_seq=1 Destination Host Unreachable

ip neigh show 192.168.50.50
# 192.168.50.50 dev br0 FAILED
```

Check that the gateway and other LAN hosts were fine, so this was one host and
not the network:

```bash
ping -c 2 $(ip route | awk '/default/{print $3; exit}')   # gateway fine
arping -c 3 -I br0 192.168.50.50                          # 0 responses
```

`arping` sending 3 probes and receiving 0 confirmed no NIC was answering ARP
for that IP, even before any IP-layer involvement.

### 2. Rule out a moved IP or a different port

```bash
nmap -Pn -n -p 22,80,443,2222,22222,8022,9090,10000,8006,5900,3389,21,23,6443 \
     --host-timeout 30s 192.168.50.50
# every port "filtered"
```

Do not trust this output. With `-Pn` nmap declares the host up and reports
`filtered` for everything when the packets go nowhere. The real check was a
subnet sweep for the two relevant services:

```bash
nmap -n -p 8006,22 --open 192.168.50.0/24 --host-timeout 20s
```

Result: `192.168.50.30` (px1, ports 22 and 8006) and a set of other known hosts.
No second Proxmox on 8006, so px2 had not come back under a different address.

Cross-check from px1 also failed (`ping` 100% loss), and a sweep of px1's
second LAN, `10.10.10.0/24`, found only px1 itself on 8006.

### 3. Get the exact down time from VictoriaMetrics

VictoriaMetrics runs in k3s on `home` (namespace `homelab`, single-node
`vmsingle`). Reaching it needs the current pod IP, see the gotcha below.

```bash
# on home
VM=<vmsingle-pod-ip>:8428
END=$(date +%s); START=$((END-35*86400))
curl -sG "http://$VM/api/v1/query_range" \
  --data-urlencode 'query=up{instance="192.168.50.50:9100",job="node"}' \
  --data-urlencode "start=$START" --data-urlencode "end=$END" \
  --data-urlencode "step=300"
```

Then the same query with `step=15` around the transition gave the exact edges.

| Series | Last good sample | First bad sample |
|---|---|---|
| `up{job="node", instance="192.168.50.50:9100"}` | 2026-12-07 19:56:00 | 19:56:15 |
| `probe_success{job="blackbox-icmp", instance="192.168.50.50"}` | 19:56:30 | 19:56:45 |
| `probe_success{job="blackbox-http", instance="https://192.168.50.50:8006"}` | (failed by now) | |

The node exporter scrape and the ICMP probe agree to within 30 s, so this was
not a scrape config or target-list problem. Both stopped at once.

Caution with blackbox jobs: `up` for a blackbox job measures the exporter, not
the target. `up{job="blackbox-icmp",instance="192.168.50.50"}` stayed `1` while
px2 was dead, because the blackbox exporter itself was healthy. The target
health is `probe_success`.

### 4. Check the last samples for a software cause

```bash
curl -sG "http://$VM/api/v1/query_range" \
  --data-urlencode 'query=node_load1{instance="192.168.50.50:9100"}' \
  --data-urlencode "start=<$START>" --data-urlencode "end=<$END>" --data-urlencode "step=120"
```

Numbers from the last 70 minutes before the drop:

- `node_load1`: 0.01 to 0.53, nothing busy.
- `node_memory_MemAvailable_bytes`: 3.61 to 3.67 GB free, no pressure.
- `node_hwmon_temp_celsius` (`platform_coretemp_0`): 39 to 40 C.
- `node_network_up{device="eno1"}`: `1` on the last sample.
- `node_time_seconds - time()`: steady around -14.95 s, no clock jump.
- `node_boot_time_seconds`: `1793692464`, uptime about 34 days.

Nothing degrades before the silence. That pattern fits a power cut, PSU trip,
hard hang or link loss far better than a graceful shutdown or a software crash
that would leave load, memory or temperature traces.

### 5. Find the MAC and try Wake-on-LAN

The MAC is still in px1's ARP cache from when px2 was alive:

```bash
ssh px1 'grep 192.168.50.50 /proc/net/arp'
# 192.168.50.50  0x1  0x0  a0:b3:cc:ff:f4:b4  *  vmbr0
```

Flags `0x0` means stale, but the hardware address is the last one seen, and it
was later confirmed correct: when px2 came back, ARP resolved to exactly
`a0:b3:cc:ff:f4:b4`.

Magic packet, sent to both broadcast addresses on ports 9 and 7:

```python
import socket
mac = "a0:b3:cc:ff:f4:b4"
payload = b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16
for bcast in ("192.168.50.255", "255.255.255.255"):
    for port in (9, 7):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(payload, (bcast, port))
        s.close()
```

Sent from the workstation first, resent every ~24 s while pinging for 80 s, then
the whole sequence repeated from px1 (different NIC, same L2) for 88 s. Both
watches ended with `192.168.50.50 dev ... FAILED` and zero replies.

### 6. Confirm the recovery afterwards

```bash
curl -sG "http://$VM/api/v1/query" \
  --data-urlencode 'query=node_boot_time_seconds{instance="192.168.50.50:9100"}'
# boot_time 2026-12-08 07:33:24 WIB
```

`probe_success` flips back to `1` at 2026-12-08 07:34, and the new boot time
confirms a real reboot. Total outage: 2026-12-07 19:56 to 2026-12-08 07:33,
about 11 h 37 min. The Dec 7 magic packets did not cause that wake, they were
sent eight hours earlier.

## Why the magic packet probably did not work

WoL needs three things, and any one missing kills it:

1. NIC firmware listening in soft-off, armed with `ethtool -s <iface> wol g`.
   Checked on 2026-12-09: **this was already on.** `ethtool eno1` on px2 reports
   `Supports Wake-on: pumbg` and `Wake-on: g`, and it survived the cold boot,
   because the `e1000e` driver reads the setting from the NIC NVM. So the NIC
   side is not the culprit.
2. BIOS/UEFI "Wake on LAN" enabled and standby power left on the slot. Cannot be
   read remotely. The fact that `g` came back after a full power cycle suggests
   the firmware APM/WoL bits are set, but it is not proof.
3. The machine actually in S5/S4/S3. A hung kernel or a dead PSU never reads the
   packet. With the NIC armed, this is now the most likely explanation: either
   the box was not in a soft-off state, or it had no standby power at all, which
   is exactly what a PSU or breaker event looks like. The cold boot at 07:33 is
   consistent with a manual power-on or power returning, not with our packet.

### What was done about it (2026-12-09)

Discovery, read only:

```bash
ssh px2 'ethtool eno1 | grep -iA1 "Wake-on"'
#  Supports Wake-on: pumbg
#  Wake-on: g

ssh px2 'grep -rn wol /etc/network/interfaces /etc/network/interfaces.d/ /etc/rc.local /etc/systemd/system/ /etc/udev/rules.d/ 2>/dev/null'
# no output: nothing re-applied it, the value came from the NIC NVM
```

Since nothing persisted the setting explicitly, a one-shot unit was added so it
is deterministic even if a driver update or NVM change loses it. The unit does
not touch the link and needs no reboot:

```ini
# /etc/systemd/system/wol-eno1.service
[Unit]
Description=Enable Wake-on-LAN (magic packet) on eno1
After=network.target

[Service]
Type=oneshot
ExecStart=/usr/sbin/ethtool -s eno1 wol g
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload
systemctl enable --now wol-eno1.service
systemctl is-enabled wol-eno1.service   # enabled
systemctl is-active  wol-eno1.service   # active
ethtool eno1 | grep -iA1 "Wake-on"      # Wake-on: g
ip -br link show eno1                   # still UP, no flap
```

Still open on the hardware side: the BIOS "Wake on LAN" option and "Restore on
AC Power Loss = Power On" can only be set at the console. And WoL cannot be
tested without powering the host down, which was explicitly out of scope here.


## Gotchas found along the way

- **VictoriaMetrics pod IP moves.** `10.42.0.105` was the vmsingle IP during the
  outage, later `10.42.0.136` after the pod restarted (AGE 36 h), and the old IP
  gave `curl` exit 7 / HTTP 000. Get it fresh: `kubectl get pods -n homelab -o wide | grep vmsingle`.
  The service name `vmsingle-victoria-metrics-single-server.homelab.svc.cluster.local:8428`
  is stable but only resolves inside the cluster.
- **Instant queries hide dead targets.** `node_network_info{instance="192.168.50.50:9100"}`
  returned an empty result while the host was down, because instant queries only
  look back 5 min by default. Pass `time=<unix-ts>` for a point inside retention.
- **`-Pn` lies.** All-filtered output from `nmap -Pn` against a dead host means
  nothing. Sweep the subnet for the service instead.
- **ARP flags in `/proc/net/arp`.** `0x0` with a non-zero hardware address means
  stale, not invalid. It still gave the right MAC (verified after recovery).
- **MikroTik SSH needs a password.** `admin@192.168.50.1` rejects the automation
  key, so the router-side ARP/DHCP lease could not be read to verify the MAC.
  The px1 ARP cache was enough.
- **px2 is bare metal, not a VM.** `node_hwmon_temp_celsius` exposes
  `platform_coretemp_0`, and the docs list disks `sdf`/`sdg`, NIC `eno1`, no NVMe.
  No BMC/IPMI path is documented, so remote power control is WoL only.

## Not verified

- Root cause. Power loss, PSU failure, hard hang and physical link loss all fit
  the data. Nothing distinguishes them without being at the machine.
- Whether WoL is enabled on px2's NIC or BIOS. The packets were correct and
  reached the LAN broadcast domain (the MAC was right). On 2026-12-09 the NIC
  was confirmed armed (`Wake-on: g`), so the NIC is not deaf; the BIOS option is
  still unverified. Do not read the failed wake as "WoL is broken on the network".
- Whether a magic packet actually wakes px2 now. That needs a power-off, which
  was out of scope. The systemd unit only guarantees the NIC setting.
- The MikroTik DHCP reservation and MAC for px2, blocked on router credentials.
- Whether the switch port or cable was involved.

## Related

- [[px2-perses-monitoring-added]] - why px2 has node, blackbox and pve metrics at all.
- [[proxmox-px1-px2-rename-cert-fix]] - px2 is the renamed `pve-nas`.
- [[checkmk-k8s-deployment-monitor-lan]] - earlier note where px2 was also unreachable.
- [[home-vm-reboot-hangs-k3s-killall-self-stop-2026-11-28]] - other home/px power and reboot issues.
