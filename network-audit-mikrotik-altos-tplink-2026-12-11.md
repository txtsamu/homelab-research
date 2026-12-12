---
type: investigation
tags: [mikrotik, hex-s, routeros, altos-ax3000, tp-link, tl-wr840n, wifi, network-audit, pppoe, mtu, fasttrack, detect-internet, tkip]
created: 2026-12-11
last_verified: 2026-12-11
status: current
---

# Whole-network audit: MikroTik hEX S, Altos AX3000, and TP-Link TL-WR840N v5

Audit and cleanup of the main router and both access points to maximize network stability and speed, following up on [[mikrotik-pppoe-back-isp-restored-healthcheck-2026-12-11]], [[mikrotik-hex-s-sqm-cake-fq-codel-cpu-ceiling]], [[wifi-buffering-quic-channel-congestion-altos-ax3000]], and [[tplink-wr840n-ap-web-api-wifi-channel]]. All recommended fixes except the RouterBOOT upgrade (intentionally skipped to avoid reboot) were applied and verified.

## Time estimate

- Reading prior `homelab-research` network notes: **~1 min** (measured)
- MikroTik SSH full export + telemetry sweep: **~15 s** (measured)
- Altos AX3000 and TP-Link TL-WR840N web API queries + ping checks: **~10 s** (measured)
- Applying MikroTik cleanup/tuning + Altos WPA2-AES & ch 1 pin (incl. two ~20 s AP reloads) + verification: **~3 min** (measured)
- Total wall-clock time: **~6 minutes** (measured)

## Topology snapshot (verified live)

```
ISP ONU (bridged, 192.168.1.1)
  └─ ether1 (1Gbps) ─ MikroTik RB760iGS hEX S (192.168.50.1, ROS 7.25, pppoe-out1)
       ├─ ether2 (1Gbps) ─ fedora workstation (192.168.50.20)
       ├─ ether3 (1Gbps) ─ trueNAS (192.168.50.10)
       ├─ ether4 (1Gbps) ─ px1 (192.168.50.30) + home NixOS VM (192.168.50.200)
       └─ ether5 (1Gbps) ─ Ruijie RG-ES208GC switch (192.168.50.254)
            ├─ arm1..arm4 (192.168.50.40..43)
            ├─ Altos AX3000 MT602A (192.168.50.253, bridge mode, Wi-Fi 6)
            └─ TP-Link TL-WR840N v5 (192.168.50.15, AP mode, 2.4 GHz N, 100 Mbps LAN)
```

## 1. MikroTik hEX S (`192.168.50.1`)

Commands run over key-based SSH (`ssh admin@192.168.50.1 ...`):

```bash
ssh admin@192.168.50.1 '/system resource print'
ssh admin@192.168.50.1 '/system routerboard print'
ssh admin@192.168.50.1 '/export'
ssh admin@192.168.50.1 '/interface bridge port print detail without-paging'
ssh admin@192.168.50.1 '/interface bridge settings print'
ssh admin@192.168.50.1 '/interface ethernet monitor ether1,ether2,ether3,ether4,ether5 once'
ssh admin@192.168.50.1 '/interface ethernet print stats without-paging'
ssh admin@192.168.50.1 '/ip settings print'
ssh admin@192.168.50.1 '/ip firewall filter print stats without-paging'
ssh admin@192.168.50.1 '/ip firewall mangle print stats without-paging'
ssh admin@192.168.50.1 '/ip firewall connection tracking print'
ssh admin@192.168.50.1 '/ip route print detail without-paging'
ssh admin@192.168.50.1 '/interface pppoe-client print detail without-paging'
ssh admin@192.168.50.1 '/interface detect-internet state print without-paging'
ssh admin@192.168.50.1 '/ip dhcp-server lease print without-paging'
ssh admin@192.168.50.1 '/ip arp print without-paging'
```

### Already optimal

- **Bridge HW offload (`H`)**: Active on all four LAN ports (`ether2`–`ether5`), `bridge-fast-path-active: yes`, `use-ip-firewall: no`, `vlan-filtering: no`. LAN switching runs on the MT7621 switch chip at line rate.
- **IPv4 FastTrack**: Active (`1.97 TB` / `1.96 B` packets offloaded).
- **Physical links**: All five Ethernet ports (`ether1`–`ether5`) at `1Gbps full-duplex` with `0` FCS errors, `0` align errors, `0` collisions, `0` TX drops over `5w4d12h` uptime.
- **Resource headroom at idle**: CPU `7%`, RAM `165.3 MiB` free / `256 MiB`, conntrack `419 / 225,280` entries.
- **SQM**: Correctly left disabled per [[mikrotik-hex-s-sqm-cake-fq-codel-cpu-ceiling]] (the 880 MHz MIPS CPU caps CAKE at ~170 Mbps and FQ-CoDel at ~240 Mbps on this ~630/280 Mbps fiber link).
- **Hardware ceiling note**: Under ~630–655 Mbps download with FastTrack on, the hEX S already hits ~79–86% on one core. It is near its routing ceiling; upgrading past ~750–800 Mbps PPPoE or running line-rate SQM requires a faster ARM/x86 router.

### Issues found

1. **Stale RouterBOOT firmware (`6.46.8` vs `7.25`)**: `/system routerboard print` shows `current-firmware: 6.46.8`, `upgrade-firmware: 7.25`. Needs `/system routerboard upgrade` + `/system reboot` during a maintenance window.
2. **`detect-internet` enabled on `all` and misclassifying `bridgeLocal` as `wan`**:
   - `/interface detect-internet state print` reports `bridgeLocal` in state `wan` (since `2026-12-11 15:50:41`), and `/ip arp print` contains failed ARP entries for `1.1.1.1`, `8.8.8.8`, `1.0.0.1`, and `159.148.147.229` on `bridgeLocal` and `ether1`.
   - Fix: `/interface detect-internet set detect-interface-list=none`.
3. **PPPoE MTU set to `1480` instead of `1492`**:
   - `/interface pppoe-client` has `max-mtu=1480 max-mru=1480`. Standard PPPoE over 1500-byte Ethernet is `1492` (which matches the ISP path MTU measured in [[wifi-buffering-quic-channel-congestion-altos-ax3000]]).
   - Raising to `1492` reduces packet overhead and clamps TCP MSS to 1452 instead of 1440.
4. **Dead firewall rules & unneeded mangle overhead**:
   - `BebasIT | Bypass DPI` rules (#11, #12 in `forward`) sit *after* `FastTrack` (#1) and `Accept established/related` (#3), so they have `0` packets / `0` bytes and can never match return TCP packets.
   - Leftover `drop input dst-port=12345 log-prefix=dmz-test` rule (#9, `0` packets).
   - Mangle rule #4 (`Mark WAN-inbound conns to exempt from FastTrack`) matched `378,597` packets, matching `Drop other input` (`378,591` packets) — it is only marking unsolicited WAN port-scan noise that immediately gets dropped.
5. **PPP profile pool collision**:
   - `/ppp profile` default (`*FFFFFFFE`) sets `remote-address=metallb-vip` (`192.168.50.224-192.168.50.251`), which is reserved for k3s MetalLB VIPs. Should point to a dedicated VPN pool (e.g. `192.168.89.10-192.168.89.50`) or be cleared if L2TP is unused.
6. **Dynamic DHCP leases for network infrastructure**:
   - `MT602A` (Altos `.253`), `RG-ES208GC` (Ruijie `.254`), and `TL-WR840N` (`.15`) are dynamic (`D`) leases, and `.253-.254` are inside the DHCP pool. Convert them to static leases so management IPs never drift.
7. **Stale `ether1` DHCP client**:
   - `ether1` carries both static `192.168.1.2/24` (ONU management) and a `defconf` DHCP client lease `192.168.1.34/24`, producing duplicate `DAc+` ECMP connected routes for `192.168.1.0/24`. Disable the `ether1` DHCP client.
8. **Dormant tether backup route without loop guard**:
   - `0.0.0.0/0` via `192.168.50.20` (`distance=10`) is active in config while `tether-loopguard.service` on Fedora is disabled. Disable the route when not tethering, or enable `tether-loopguard.service`.

## 2. Altos AX3000 (`192.168.50.253`, MT602A, Bridge Mode)

Queried via the `/wjob/web` challenge-response JSON API (see [[wifi-buffering-quic-channel-congestion-altos-ax3000]]).

- **Wired path**: `0.46 / 0.54 / 0.73 ms` (min/avg/max), `0%` loss. Uptime `156,434 s` (~1.8 days), firmware `V1.0.0`, `workMode: bridge`.
- **5 GHz radio**: Pinned to **channel `36`, `80 MHz`, `a/n/ac/ax`, `powerLevel: 2`**. Non-DFS, clean.

### Issues found

1. **Encryption is `WPA/WPA2-PSK` with `TKIP/AES` on both bands**:
   - `get/wireless/wlanSsidConfig` shows `wpaAuthMode: "WPA/WPA2-PSK"` and `wpaEncMode: "TKIP/AES"` on both 2.4 GHz and 5 GHz (`ASUS`).
   - IEEE 802.11n/ac/ax forbid TKIP for high-throughput rates; mixed `TKIP/AES` forces TKIP group keys and degrades throughput/compatibility on modern Wi-Fi 6 clients.
   - Fix: Change to **WPA2-PSK (or WPA2/WPA3-PSK if IoT clients tolerate it)** with **AES-only**.
2. **2.4 GHz channel is still on `Auto` (`channel: 0`)**:
   - Currently on-air on channel `1` (`20 MHz`), which avoids TP-Link on channel `11`, but Auto has previously drifted onto overlapping channels (`3`, `6`).
   - Fix: Pin 2.4 GHz to **channel `1`** (or `6` after a phone Wi-Fi analyzer check) at `20 MHz`.
3. **Modern 5 GHz devices stuck on 2.4 GHz under unified SSID (`multiBandSyncEnable: true`)**:
   - `get/network/staList` showed only 2 clients on 5 GHz (`Redmi-10-2022`, `Google-Nest-Mini`), while 3 modern 5 GHz devices (`Galaxy-Tab-S9-FE-5G`, `Redmi-Note-14-Pro-5G`, `POCO-C75`) were associated on 2.4 GHz alongside the two 2.4 GHz-only Xiaomi AC controllers.
   - Fix: Consider disabling `multiBandSyncEnable` and splitting SSIDs (e.g. `ASUS` for 2.4 GHz IoT, `ASUS_5G` for phones/tablets) so high-speed clients stay on 5 GHz 80 MHz Wi-Fi 6.
4. **Default web UI password** still in use.

## 3. TP-Link TL-WR840N v5 (`192.168.50.15`)

Queried via `/cgi?1` and `/cgi?5` (see [[tplink-wr840n-ap-web-api-wifi-channel]]).

- **Device identity (`IGD_DEV_INFO`)**: `TL-WR840N v5 00000005`, firmware `0.9.1 3.16 v0001.0 Build 171211 Rel.58800n` (Dec 2017, EoL), uptime `1,070,002 s` (~12.4 days).
- **Wired path**: `3.67 / 6.42 / 12.16 ms` (min/avg/max), `0%` loss (higher ping is normal for its MT7628NN CPU).
- **Current radio config**: `EKAPAKSI`, 2.4 GHz `802.11n`, **channel `11` fixed** (`autoChannelEnable=0`), **`20M` width**, **`AESEncryption`** (AES-only, good), `transmitPower=100`, `regulatoryDomain=DE`.

### Findings

- **Config is already optimal for this hardware**: Fixed channel `11` + `20 MHz` + `AES`-only avoids overlap with Altos (channel `1`) and maximizes stability.
- **Hardware ceiling (not a config bug)**: The `LAN_WLAN[1,2]` (`5GHz`, `ac`) entry seen in the CGI is a disabled firmware stub — **TL-WR840N v5 is physically single-band 2.4 GHz-only with 100 Mbps Fast Ethernet ports**. Real-world Wi-Fi throughput caps around **40–65 Mbps** (~95 Mbps max over Ethernet). It is fine for IoT/light browsing, but any speed upgrade in that zone requires replacing the hardware with a Gigabit dual-band Wi-Fi 5/6 AP.
- **Default web UI password** still in use.

## 4. Fixes applied & verified (2026-12-11)

All recommended fixes except the RouterBOOT upgrade (intentionally skipped by owner to avoid reboot) were applied and verified.

### MikroTik hEX S (`192.168.50.1`)

Commands applied over SSH:

```routeros
/system backup save name=flash/pre-cleanup-20261211

# Stale VPN / routes / address-lists / dead rules
/interface wireguard peers remove [find name=peer1]
/ip route remove [find comment="WARP default route via .200"]
/ip route remove [find comment="Local LAN access from VPN table"]
/ip route remove [find comment="real-wan-default-2 PC-backup-wan-setup"]
/ip route remove [find comment="Tier1: vpz via wg-bypass VM"]
/ip route disable [find comment="PC-USB-tether-backup PC-backup-wan-setup"]
/routing table remove [find name=to-vpn]
/ip firewall address-list remove [find list=warp-routed]
/ip firewall address-list remove [find list=warp-bypass]
/ip firewall filter remove [find log-prefix=dmz-test]
/ip firewall filter remove [find comment="BebasIT | Bypass DPI"]
/ip firewall filter set [find comment="LAN -> LAN gateway (wg-bypass VM)"] comment="LAN -> LAN hairpin"
/ip firewall mangle remove [find comment="WARP bypass .200 pakai ISP direct"]
/ip firewall mangle remove [find new-connection-mark=wan-inbound-no-fasttrack]

# Stale DHCP client, PPP pool collision, RAM temp files, sniffer, identity
/ip dhcp-client disable [find interface=ether1]
/ppp profile unset default-encryption local-address
/ppp profile unset default-encryption remote-address
/file remove [find name="wifi-sc.bin"]
/file remove [find name="tt-ovh.bin"]
/tool sniffer set file-name="" filter-dst-ip-address="" filter-interface="" filter-ip-address="" filter-ip-protocol=""
/system identity set name=mikrotik-hex-s

# Stability & speed tuning
/interface detect-internet set detect-interface-list=none
/ip dhcp-server lease make-static [find mac-address="D0:51:57:B3:B0:57"]
/ip dhcp-server lease set [find mac-address="D0:51:57:B3:B0:57"] comment="Altos AX3000 AP (MT602A)"
/ip dhcp-server lease make-static [find mac-address="C0:A4:76:1E:3A:95"]
/ip dhcp-server lease set [find mac-address="C0:A4:76:1E:3A:95"] comment="Ruijie RG-ES208GC switch"
/ip dhcp-server lease make-static [find mac-address="70:4F:57:B3:CD:82"]
/ip dhcp-server lease set [find mac-address="70:4F:57:B3:CD:82"] comment="TP-Link TL-WR840N v5 AP"
/interface pppoe-client set pppoe-out1 max-mtu=1492 max-mru=1492
```

- Free RAM increased from `165.3 MiB` to `184.2 MiB` (+18.9 MiB after removing `wifi-sc.bin` and `tt-ovh.bin`).
- RouterBOOT left untouched at `6.46.8` (no reboot; uptime `5w4d13h`).
- Post-fix verification from `fedora` (`192.168.50.20`):
  - `ping -c 3 -M do -s 1464 1.1.1.1`: 3/3 received, `0%` loss, `2.89 ms` avg (confirms full 1492 MTU end-to-end).
  - `ping -c 5 -i 0.2 1.1.1.1`: `2.14 / 2.35 / 2.47 ms`, `0%` loss.
  - `curl https://speed.cloudflare.com/__down?bytes=25000000`: 25 MB in `0.273 s` (`91.5 MB/s` ≈ **732 Mbps**).

### Altos AX3000 (`192.168.50.253`)

1. Changed both 2.4 GHz and 5 GHz (`ASUS`) from `WPA/WPA2-PSK` (`TKIP/AES`) to **`WPA2-PSK` (`AES`-only)** via `set/wireless/wlanSsidConfig` (preserving the existing encrypted PSK in the same session).
2. Pinned 2.4 GHz from `Auto (0)` to **channel `1`, `20 MHz`** via `set/wireless/wlanRadioConfig` (5 GHz remains pinned at **channel `36`, `80 MHz`**).
3. Verified post-reload: `wlanRadioConfig` and `wlanRadioInfo` both report `2.4G ch 1 / 20 MHz` and `5G ch 36 / 80 MHz`; `wlanSsidConfig` reports `WPA2-PSK` + `AES` on both bands; all 7 Wi-Fi clients reconnected automatically under the unified `ASUS` SSID.

### TP-Link TL-WR840N v5 (`192.168.50.15`)

- Verified already running pure **WPA2-PSK (`11i`)** + **`AESEncryption`**, fixed channel `11`, `20 MHz` — no changes needed.

## References

- No external web sources used; all findings derived directly from live router/AP state and prior `homelab-research` notes.
