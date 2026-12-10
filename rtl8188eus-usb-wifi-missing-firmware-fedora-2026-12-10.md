---
type: troubleshooting
tags: [fedora, fedora44, wifi, usb, realtek, rtl8188eus, rtl8xxxu, firmware, linux-firmware, dkms, networkmanager]
created: 2026-12-10
last_verified: 2026-12-10
status: current
---

# USB Wi-Fi dongle detected but no interface: RTL8188EUS firmware missing on Fedora 44

A cheap RTL8188EUS USB Wi-Fi adapter was plugged into the Fedora workstation. `lsusb`
showed it, `rtl8xxxu` is installed and even auto-bound to the USB interface, yet no
`wlan*`/`wl*` netdev appeared, `/sys/class/ieee80211/` stayed empty, and NetworkManager
listed no wifi device. The kernel had aborted the probe over a firmware file that
Fedora's `linux-firmware` package does not ship.

Host: Fedora 44, kernel `7.3.6-200.fc44.x86_64`.

## Time estimate

Total wall clock from plugging the dongle in to a scanning interface: **about 5 minutes**,
most of it diagnosis.

| Step | Time | Source |
|---|---|---|
| Plug in to kernel probe failure | ~4 s | journal timestamps `17:24:56` → `17:25:00` |
| Read `journalctl -k`, decide fix | ~4 min 45 s | manual, `17:24:56` → `17:29:41` |
| Download firmware blob (15 KB) | under 2 s | `curl` |
| `modprobe -r` + `modprobe rtl8xxxu` + settle | ~8 s | `17:29:41` deregister → `17:29:51` renamed to `wlp19s0u5` |
| Scan with `nmcli` | ~5 s | `--rescan yes` |

The 5 minute figure is measured, not estimated. A re-run that already knows the answer is
roughly one minute.

## Symptom

`iw dev` and `nmcli` were silent about wifi while `lsusb` was not:

```
$ lsusb | grep -i realtek
Bus 001 Device 012: ID 0bda:8179 Realtek Semiconductor Corp. RTL8188EUS 802.11n Wireless Network Adapter

$ iw dev
(no output)

$ ls /sys/class/ieee80211/
(empty)

$ nmcli -t device status
enp21s0f4u2:ethernet:connected:Wired connection 1
br0:bridge:connected:br0
enp8s0:ethernet:connected:br0-slave
lo:loopback:connected (externally):lo
virbr0:bridge:connected (externally):virbr0
```

Note that `rfkill` also lists nothing useful here: only the Bluetooth radio shows up, because
no wireless phy was ever registered. Absence of a wifi entry in `rfkill` is a symptom, not a
separate fault.

## Diagnosis

The USB device itself is fine. Check the driver binding and, more importantly, the kernel log:

```
$ lsmod | grep -E 'rtl8|cfg80211|mac80211'
rtl8xxxu   348160  0
mac80211  2109440  1 rtl8xxxu
cfg80211  1748992  2 mac80211,rtl8xxxu
```

`rtl8xxxu` is loaded with a use count of 0. The instant answer is in the journal, which works
without root even when `dmesg` is restricted by `kernel.dmesg_restrict`:

```
$ journalctl -k --no-pager | grep -iE 'rtl8|8188|firmware'
usb 1-5: New USB device found, idVendor=0bda, idProduct=8179, bcdDevice= 0.00
usb 1-5: Product: 802.11n NIC
usb 1-5: RTL8188EU rev D (TSMC) romver 0, 1T1R, TX queues 2, WiFi=1, BT=0, GPS=0, HI PA=0
usb 1-5: RTL8188EU MAC: <redacted>
usb 1-5: rtl8xxxu: Loading firmware rtlwifi/rtl8188eufw.bin
usb 1-5: Direct firmware load for rtlwifi/rtl8188eufw.bin failed with error -2
usb 1-5: request_firmware(rtlwifi/rtl8188eufw.bin) failed
usb 1-5: Fatal - failed to load firmware
rtl8xxxu 1-5:1.0: probe with driver rtl8xxxu failed with error -11
```

`error -2` is `ENOENT`: the firmware file is not on disk. `-11` is `EAGAIN` from the failed
probe. Everything downstream (no phy, no netdev, no NetworkManager entry) follows from that one
missing file.

Confirm the file is genuinely absent rather than misplaced or compressed:

```
$ ls /lib/firmware/rtlwifi/
ls: cannot access '/lib/firmware/rtlwifi/': No such file or directory

$ rpm -q linux-firmware
linux-firmware-20261124-1.fc44.noarch

$ rpm -ql linux-firmware | grep -i rtlwifi
/usr/share/licenses/linux-firmware/LICENCE.rtlwifi_firmware.txt
```

So the package is installed and ships the Realtek licence text, but not the blob. This is the
part that wastes time if you skip it: `dnf install linux-firmware` is already satisfied and
changes nothing.

## Fix

Drop the blob where the kernel looks. On Fedora `/lib/firmware` is a symlink into
`/usr/lib/firmware`, so either path works; use the real one.

```
sudo install -d -m 755 /usr/lib/firmware/rtlwifi
sudo curl -fsSL -o /usr/lib/firmware/rtlwifi/rtl8188eufw.bin \
  https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/rtlwifi/rtl8188eufw.bin
ls -l /usr/lib/firmware/rtlwifi/rtl8188eufw.bin
# -rw-r--r--. 1 root root 15262 ... rtl8188eufw.bin
```

The expected size is 15,262 bytes (checked with a `HEAD` request against the upstream repo
before downloading). Then reload the driver so it retries the probe with the file present:

```
sudo modprobe -r rtl8xxxu
sudo modprobe rtl8xxxu
```

Re-binding happens automatically because the dongle is still enumerated. No replug, no reboot.
If you prefer belt and braces, unplug and replug after the module reload.

## Verification

```
$ journalctl -k --since '-3 min' | grep -iE 'rtl8|8188'
usb 1-5: RTL8188EU rev D (TSMC) romver 0, 1T1R, TX queues 2, WiFi=1, BT=0, GPS=0, HI PA=0
usb 1-5: rtl8xxxu: Loading firmware rtlwifi/rtl8188eufw.bin
usb 1-5: Firmware revision 28.0 (signature 0x88e1)
usb 1-5: rtl8188eu_rx_iqk_path_a: Path A RX IQK failed!
rtl8xxxu 1-5:1.0 wlp19s0u5: renamed from wlan0

$ iw dev
phy#1
	Interface wlp19s0u5
		ifindex 15
		wdev 0x100000001
		type managed
		txpower 26.00 dBm

$ nmcli -t device status | grep wifi
wlp19s0u5:wifi:disconnected:

$ nmcli -f SSID,SIGNAL,SECURITY,CHAN device wifi list --rescan yes
SSID      SIGNAL  SECURITY   CHAN
(5 nearby SSIDs, WPA2/WPA1, channels 1-11)
```

Firmware revision 28.0 with signature `0x88e1` is the marker that the right blob loaded. A
successful scan is the proof the RF side works, not just that the netdev exists.

## Gotchas

- **`dnf install linux-firmware` will not fix this.** The package is installed and current
  (`20261124-1.fc44`); it simply omits `rtl8188eufw.bin`. Checking `rpm -ql linux-firmware | grep rtlwifi`
  first saves a pointless reinstall, and the repo metadata agrees:
  `dnf repoquery -l linux-firmware | grep -i 'rtlwifi\|8188'` returns only
  `/usr/share/licenses/linux-firmware/LICENCE.rtlwifi_firmware.txt`. Whether that omission is
  intentional (licensing audit) or a packaging regression was not determined; the upstream blob
  carries the standard redistributable Realtek licence, and Fedora does still ship the licence
  text alongside the missing blob.
- **No repo package provides the file at all.** `dnf provides '*/rtl8188eufw.bin'` returned
  `No matches found` against the enabled repos (fedora, updates, rpmfusion, coprs). Caveat: that
  query ran while several third-party mirrors were timing out (`packages.microsoft.com`, a
  couple of Fedora mirrors), so treat it as strong evidence rather than an exhaustive proof. The
  practical conclusion stands: fetching the blob from upstream is the shortest path, and there
  is no `dnf` package to wait for.
- **`dmesg` may be blocked.** `kernel.dmesg_restrict=1` gives
  `dmesg: read kernel buffer failed: Operation not permitted`. `journalctl -k` reads the same
  ring buffer and works as a normal user.
- **The netdev name is long and per-port.** Here it became `wlp19s0u5` (PCI slot 19, USB port
  5). Do not script against `wlan0`; it gets renamed by the predictable-name rules.
- **The MAC address in `iw dev` was randomized** (locally administered bit set) while the
  hardware MAC printed by the driver in the journal is the vendor one. NetworkManager applies
  MAC randomization per connection by default; do not treat the `iw` MAC as the dongle's real
  address, and be aware some captive portals or MAC-filtered APs will object.
- **`Path A RX IQK failed!`** appears in the log after a successful firmware load. The adapter
  scanned and functions fine, so it looks like a benign calibration warning on this 1T1R part,
  but that is an inference from one dongle, not confirmed against Realtek sources. Do not chase
  it unless throughput or range is actually bad.
- **The firmware file is unowned by any RPM.** `dnf` will not remove it on upgrade, which is
  what you want here, but a future packaged version will not overwrite it either. If a later
  `linux-firmware` starts shipping a different build of this blob, the manual copy wins until
  you delete it.
- Related trap on the same box: another USB network device, a ZTE RNDIS cellular modem, also
  presents as an Ethernet netdev and appears in `nmcli` as `ethernet`. "USB dongle with a
  netdev" does not mean wifi. See [[mikrotik-pc-usb-tether-loop-guard-and-tls-stall-2026-12-10]].

## Not verified

- Whether the Fedora package should ship this blob, and if the omission is deliberate.
- Throughput, range, and stability under load. Only association-adjacent behaviour was checked
  (scan succeeds); no connection was brought up, because the point was to prove the adapter
  works, not to migrate the workstation off its 2.5GbE link.
- Monitor mode / packet injection. `rtl8xxxu` support for this chip is basic; the
  `aircrack-ng/rtl8188eus` out-of-tree driver exists for that use case and was not needed.
- Behaviour across a reboot. The blob is in `/usr/lib/firmware`, so it should load on next boot
  with no extra step, but that was not exercised in this session.

## References

- [linux-firmware upstream: rtlwifi/rtl8188eufw.bin](https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/tree/rtlwifi) — the blob that was installed, 15,262 bytes
- [linux-hardware.org probe page for usb:0bda-8179](https://linux-hardware.org/?id=usb:0bda-8179) — confirms the device ID and in-kernel `rtl8xxxu` support
- [aircrack-ng/rtl8188eus](https://github.com/aircrack-ng/rtl8188eus) — out-of-tree driver with monitor mode and injection, noted as not needed here
- [Linux Mint forum: Wireless usb Wi-Fi RTL8188EUS [SOLVED]](https://forums.linuxmint.com/viewtopic.php?t=454291) — same "supported in kernel, check the driver loaded" starting point
- [ALFA Network: Linux support for RTL8188EUS](https://docs.alfa.com.tw/Support/Linux/RTL8188EUS/) — vendor-side background on this chip family
