---
type: how-to
tags: [kt02h20, ktmicro, fiio, jadeaudio, ja11, tinhifi, crossflash, firmware, ktflash, usb-dac, alsa, fedora, linux, diskos, snowsky-disc, mq_player, 44-1khz]
created: 2026-11-29
last_verified: 2026-11-30
status: current
---

# Flashing the TINHIFI KT02H20 image onto a FiiO JA11 (reverse cross-flash)

**Host:** Fedora 43
**Tool:** `ktflash` 1.2.0, RPM-installed at `/usr/bin/ktflash` (not the source build in the older notes)
**Image written:** `KT02H20_TINHIFI.bin`, 62,784 bytes, sha256 `9aca008fbc8a7faf9925002d4f65340b0820147cec55b2b4020de979d89e0bc9`
**Device before:** `2972:0101` JadeAudio JA11, UAC 1.0 mode, FiiO firmware 2.2.0

The user downloaded TINHIFI's `writechip.zip` (see [[tinhifi-writechip-zip-cn-domain-tls-block-2026-11-29]]) and asked to flash the `.bin` inside it to their JA11. That bin is **not** FiiO firmware. It is TINHIFI's own KT02H20 image, and it turned the JA11 into a generic `31b2:2003 "USB-C Audio"` dongle. The flash worked first try; the interesting part is what you lose.

This is the reverse of [[kt02h20-generic-31b2-1052-crossflash-ja11-v21-2026-11-27]]. Tool background and protocol: [[ktflash-rust-toolkit-linux-kt02h20-reflash-2026-11-26]]. Recovery path if it had come back stuck: [[fiio-ja11-stuck-bootloader-recover-wrong-firmware-2026-11-27]].

> [!CAUTION]
> No read-back exists. The FiiO 2.2.0 image on the dongle was not backed up and cannot be. Recovery is only possible because FiiO publishes the `.bin` for download (see the revert section).

## What the bin actually is

```
$ ktflash image KT02H20_TINHIFI.bin
● KT02H20_TINHIFI.bin  (62784 bytes)
    magic       KT_Helios_v1b
    chip        KT02H20B
    declared    62784 (0xF540)
    build       4772b0c 2024-03-18 V:1.0
    ENTY        load 0x00083000  size 0x1D188
    ℹ declared size matches file length (62784 bytes)
    ⚠ ENTY size 0x1D188 is larger than the whole file (0xF540)
```

The `ENTY` warning is the same harmless one every official image in this family carries.

Its USB identity, read out of the config block at file offset `0x1170`:

```
$ od -A x -t x1z -v -j 4440 -N 64 KT02H20_TINHIFI.bin
001158 30 00 ...                                        >0...............<
001168 00 00 00 00 b2 31 03 20 00 00 00 00 00 00 00 00  >.....1. ........<
001178 00 00 00 00 00 00 00 00 00 00 00 00 31 2a 2a 2a  >............1***<
```

`b2 31 03 20` = VID `0x31b2`, PID `0x2003`. The strings in the same block are `KTMicro` / `USB-C Audio` / `2020-02-20-0000-0000-0000` and version `1.0.1`.

`KT02H20_1.0.17.ini` in the same folder only contains `[KT_CONFIG]` / `CustomVID=0`, so it adds nothing on Linux.

## Time estimate

Total wall clock: **about 5 minutes**, mostly verification.

| Step | Time | Basis |
|---|---|---|
| dry-run plan | <1 s | measured |
| HID unlock + re-enumeration | ~3 s | measured (write returns instantly, bootloader visible 3 s later) |
| actual write | **4 s** (`18:41:42` → `18:41:46`, first packet to RESET ack) | measured |
| verification (descriptors, card, tone, register dump) | ~2 min | measured |

Nothing long-running; no scheduling needed.

## 0. Record what you are about to destroy

Read-only, and the only pre-flash fingerprint that will exist:

```
$ lsusb -v -d 2972:0101 | grep -E "bcdDevice|iProduct|bcdADC|Negotiated speed"
  Negotiated speed: Full Speed (12Mbps)
  bcdDevice            2.20
        bcdADC               1.00
  iProduct                4 JadeAudio JA11

$ cd ~/sessions/2026-10-26-iem-dsp-eq
$ sudo ./venv/bin/python -I dump_regs.py 2972 0101 ja11_pre_tinhifi_2026-11-29
ja11_pre_tinhifi_2026-11-29: 256/256 registers answered
0x24 DAC EQ en: 0x4
0x3A: 0x4
0x3B: 0xd
strings: version 2.2.0 | manuf FIIO | product JadeAudio JA11
DAC bands: 1000/2000/5000/8000/10000 Hz, all +0.0 dB
```

Two useful facts fell out of that dump: the unit was already on **V2.2.0** in UAC 1.0 mode, and its saved PEQ was flat, so nothing tuned was lost by the erase.

## 1. `ktflash probe` cannot see `2972:0101`

```
$ ktflash probe
error: no KTMicro-family / FiiO JA11 / bootloader device found
```

The device was present (`lsusb` showed `2972:0101`) but sitting in UAC 1.0 mode, and the tool's recognised set is `31b2:0111`, `2972:0102` and `8888:cdc0`. `probe` is read-only, so this is a detection gap, not a device problem. Either switch the dongle back to UAC 2.0 first, or unlock by hand as in the next step.

## 2. Unlock by hand (PID not in `ktflash unlock`'s allow-list)

Same 10-byte HID write as for the generic `31b2:1052` board:

```
$ cd ~/sessions/2026-10-26-iem-dsp-eq
$ sudo ./venv/bin/python -I -c "
import hid
d = hid.device()
d.open(0x2972, 0x0101)
d.write(b'T12345678\x00')
print('sent T12345678 (10B)')
"
sent T12345678 (10B)
```

Three seconds later:

```
$ lsusb | grep -iE '31b2|2972|8888'
Bus 001 Device 018: ID 8888:cdc0 KTMicro 2021-07-15-0000-0000
$ ls -l /dev/ttyACM0
crw-rw----. 1 root dialout 166, 0   Nov 29 18:41 /dev/ttyACM0
```

The bootloader is one-shot per boot: the next step must follow immediately.

## 3. Dry-run, then write

```
$ ktflash flash-cdc --image KT02H20_TINHIFI.bin
flash-cdc plan for KT02H20_TINHIFI.bin
  image      62784 bytes  chip="KT02H20B" magic="KT_Helios_v1b"
  flag=0 (CHP-only, direct RESET)  write base=0x00000  (from image[0x0F]=0x5f)
  packets    62 data + 1 final = 63 total, 63414 wire bytes
```

`flag=0` and base `0x00000` are derived from the same header byte as every JA11 image, so the TINHIFI image uses the identical write shape. Only the packet count differs (62 vs 66).

```
$ ktflash flash-cdc --image KT02H20_TINHIFI.bin --execute --yes --expect 31b2:2003
[execute] transport: serial /dev/ttyACM0
[execute] journal: /home/moo/.local/share/ktflash/1795952502-8888-cdc0.journal.json
  KTM    -> [78]  ok
  CHP    -> [b2, 85, 40, 12, 4b, 54, 30, 32, 48, 32, 30, 42, 76]  (13 bytes)
  ERASE  -> [78]  ok
  PWO    -> [78, 78]  ok
  KSTA   -> [78]  ok (erase complete)
  pkt   0/63 @0x00010 len=1008 -> [78, a5]
  ... every packet [78, a5]
  STP    -> [78]  ok
  RESET  -> [78]  ok

UPGRADE FIRMWARE SUCESS — device should re-enumerate to normal mode.
[reprobe] ✅ 31b2:2003 — Flash confirmed.
```

The `CHP` reply is the same `KT02H20B` + status byte as the JA11 runs (`0x76` here), so the chip handshake matched. `--expect 31b2:2003` is what makes the reprobe meaningful; without it the tool only confirms *something* came back.

## 4. Verification

```
$ lsusb | grep 31b2
Bus 001 Device 019: ID 31b2:2003 KTMicro USB-C Audio

$ lsusb -v -d 31b2:2003 | grep -E "bcdDevice|bcdADC|iProduct|Negotiated speed"
  Negotiated speed: High Speed (480Mbps)
  bcdDevice            0.01
        bcdADC               2.00
  iProduct                3 USB-C Audio

$ cat /proc/asound/cards | tail -2
 3 [Audio          ]: USB-Audio - USB-C Audio
                      KTMicro USB-C Audio at usb-0000:13:00.0-1, high speed

$ speaker-test -D plughw:3,0 -c 2 -t sine -f 1000 -l 1
Time per period = 4.985871
```

Register dump confirms the new firmware is really running:

```
$ sudo ./venv/bin/python -I dump_regs.py 31b2 2003 tinhifi_after_flash_2026-11-29
256/256 registers answered
0x5B vid/pid: 0x200331b2
0x24 DAC EQ en: 0x2
0x3A: 0x4
0x3B: 0xc
strings: version 1.0.1 | manuf KTMicro | product USB-C Audio
DAC bands: 1000/2000/5000/8000/10000 Hz, all +0.0 dB
```

## 5. It is a UAC 2.0-only personality

Worth stating separately because it is easy to misread from the old notes. The TINHIFI image declares **UAC 2.0 and nothing else**:

```
bcdUSB               2.01
bcdADC               2.00            <- Audio Device Class 2.0
bClockID             3               <- Clock Source unit, UAC2-only
Negotiated speed: High Speed (480Mbps)
```

The image's own strings agree: `Audio hs 2.0`, `TX-384Khz Hifi Type-C Audio`, `usb_task`. There is no alternate UAC 1.0 configuration and no "Audio 1.0" string.

The pre-flash JA11 was `2972:0101` with `bcdADC 1.00` only because FiiO firmware carries *both* personalities and had been left in UAC 1.0 mode. So the flash did not "upgrade" the device from UAC1 to UAC2; it replaced a dual-personality firmware with a UAC2-only one. A UAC1-only host that previously worked with the JA11 will no longer see this dongle.

Whether FiiO command `0x20` can still flip this image to UAC 1.0 is unverified. It exists in the JA11 build; it was not tried on `31b2:2003`.

## 6. What actually changed

| | Before (FiiO 2.2.0) | After (TINHIFI 1.0.1) |
|---|---|---|
| USB ID | `2972:0101` (UAC 1.0) | `31b2:2003` |
| Product string | `JadeAudio JA11` | `USB-C Audio` |
| `bcdDevice` | `2.20` | `0.01` |
| Speed | Full Speed 12 Mbps (UAC 1.0 mode) | High Speed 480 Mbps |
| `bcdADC` | 1.00 | 2.00 |
| Card name | `[JA11]` | `[Audio]` |
| Rates on the host | 44.1 / 88.2 / 176.4 / 352.8 / 48 / 96 / 192 / 384 kHz | **48 / 96 / 192 / 384 kHz only** |
| Formats | S16/S24_3/S32 | S16/S24_3/S32 |
| Out endpoint | ASYNC + sync feedback EP | **SYNC**, "internal programmable clock synchronized to SOF" |
| `0x24` DAC EQ en | `0x4` | `0x2` |
| `0x3B` DAC PGA | `0xd` | `0xc` |
| DAC/ADC bands | flat | flat |
| MaxPower | not recorded | 98 mA |

The big functional loss is **44.1 kHz**: the 44.1 family is gone from the descriptor, so the host must resample everything CD-rate. Proven at the hardware level:

```
$ speaker-test -D hw:3,0 -c 2 -r 44100 -t sine -f 1000 -l 1
Setting of hwparams failed: Invalid argument

$ speaker-test -D hw:3,0 -c 2 -r 48000 -t sine -f 1000 -l 1
Time per period = 4.985838
```

The endpoint also moved from ASYNC (with a feedback EP) to SYNC on the internal SOF-locked clock. That is the generic KTMicro 1.0.1 personality, not the FiiO one, and it is the same delta the 2026-11-27 note describes in the other direction.

## 7. Reverting to FiiO firmware

The dongle is now `31b2:2003`, which is in neither `ktflash unlock`'s allow-list nor `ktflash probe`'s detection set. The whole procedure is the 2026-11-26 recipe with two adjustments: unlock by hand, and `--expect 2972:0102`.

One line to fetch the official image (from the FiiO firmware post linked in the older notes):

```
cd /tmp/opencode && curl -fsSL -o ja11-v2.2.zip "https://fiio-firmware.fiio.net/JA11/%E8%8B%B1%E6%96%87%E5%9B%BA%E4%BB%B6/JadeAudio%20JA11%20Firmware%20V2.2.zip" && unzip -q -o ja11-v2.2.zip -d ja11-v22 && sha256sum "ja11-v22/JadeAudio JA11 Firmware V2.2/Firmware/JadeAudio JA11_V2.2.bin"
```

Expected sha256: `65fea4995a4425064bc737c7bc8ec64e212c8b6297c6b9dfcc2b90a5814103de`.

Then unlock `31b2:2003` with the same `T12345678\0` HID write (`d.open(0x31b2, 0x2003)`), wait for `8888:cdc0`, and:

```
ktflash flash-cdc --image "/tmp/opencode/ja11-v22/JadeAudio JA11 Firmware V2.2/Firmware/JadeAudio JA11_V2.2.bin" --execute --yes --expect 2972:0102
```

That V2.2 command was not executed on this unit, so treat it as the documented path rather than a verified one.

### V2.1 revert, verified 2026-11-30

The same unlock and write path was run from `31b2:2003` with the official V2.1 image, and it works. The ZIP is at `~/Downloads/JadeAudio JA11 Firmware V2.1.zip` (URL in [[fiio-ja11-stuck-bootloader-recover-wrong-firmware-2026-11-27]]). The `.bin` is 67,312 bytes, sha256 `470ba6c0270efd5885c8e9015c381e6279e6c2299d6795843de12c89c10adfff`.

```
IMG="/tmp/opencode/ja11-v21/JadeAudio JA11 Firmware V2.1/JadeAudio JA11_V2.1.bin"
sha256sum "$IMG"

sudo ~/sessions/2026-10-26-iem-dsp-eq/venv/bin/python -I -c "
import hid
d = hid.device()
d.open(0x31b2, 0x2003)
print('sent', d.write(b'T12345678\x00'))
"
sleep 3
lsusb | grep 8888

ktflash flash-cdc --image "$IMG" --execute --yes --expect 2972:0102
```

Observed:

```
sent 10
Bus 001 Device 022: ID 8888:cdc0 KTMicro 2021-07-15-0000-0000
...
UPGRADE FIRMWARE SUCESS — device should re-enumerate to normal mode.
[reprobe] no recognised device re-enumerated after RESET
error: no recognised device re-enumerated after RESET
```

The write succeeded; all 67 packets were acknowledged and STP/RESET returned `ok`. The re-probe failed because it expected `2972:0102`, and V2.1 came back in its UAC 1.0 personality, `2972:0101`. That is a normal JA11 state, not a failed flash:

```
$ lsusb -v -d 2972:0101 | grep -E "Negotiated speed|bcdDevice|bcdADC|iProduct"
  Negotiated speed: Full Speed (12Mbps)
  bcdDevice            2.10
  iProduct                4 JadeAudio JA11
        bcdADC               1.00

$ aplay -D hw:3,0 --dump-hw-params /dev/zero
FORMAT: S16_LE S24_3LE
CHANNELS: 2
RATE: [44100 96000]

$ speaker-test -D hw:3,0 -c 2 -r 44100 -t sine -f 1000 -l 1
Time per period = 4.990225
```

So V2.1 restores 44.1 kHz on this JA11 and returns the dongle to the `2972:0101` UAC 1.0 state it had before the TINHIFI flash. The 192/384 kHz rates need the UAC 2.0 personality; that switch was not exercised. The whole revert took about a minute: unlock under a second, write 4 seconds, then verification.

## 8. What it breaks on the Snowsky Disc: every 44.1 kHz song

This is the practical cost, found a few minutes after the flash. The Disc was playing fine from the JA11 the day before and then skipped every track on the playlist.

Symptom, read over `ssh disc` (key-only, port 2222, see [[fiio-snowsky-disc-diskos-flash-fedora]]):

```
$ tail -n 120 /usr/data/fiio/log/fiio_player.log | grep -E "song=|cannot set|sample_rate="
18:50:16  song=Bendera               -> cannot set hw params: Unknown error -22
18:50:20  song=Nandemonaiya (.dsf)   -> cannot set hw params: Unknown error -22
18:50:24  song=Sahabat atau Cinta    -> sample_rate=48000 ... audio_track_create ok!
18:50:42  song=The Object of My Affection -> cannot set hw params: Unknown error -22
18:50:47  song=Aku Bukan Binatang    -> cannot set hw params: Unknown error -22
...
```

`-22` is `EINVAL`: the Disc opens the USB PCM at the file's native rate and the dongle refuses the rate. The file rates on the SD card match exactly:

```
44100 Hz 16bit  01 - Hanya Kamu Yang Bisa.flac
44100 Hz 16bit  01 - Bendera (Album Version).flac
48000 Hz 24bit  06 - Sahabat atau Cinta.flac      <- the only one that played
```

The decisive comparison is in the player's own log, one day apart:

```
2026-11-28 21:39  max_rate = 384000, min_rate = 44100   <- JA11 on FiiO V2.2
2026-11-29 18:50  max_rate = 384000, min_rate = 48000   <- JA11 on TINHIFI 1.0.1
```

Same Disc, same player binary, same library. `audio_router_manager` derives `min_rate` from the USB descriptor, which is why the log line changes. That is not the playback gate, though: the check goes to the kernel (see the update below). `/proc/asound/card1/stream0` on the Disc shows the same four rates Fedora showed.

The `.dsf` failure is **not** a regression: the JA11 reported `DSD support(DSD64=0 ... DSD512=0)` the day before as well, so that dongle never did native DSD on the Disc.

**Update 2026-11-30: this is a dead end, not a config gap.** The gate is tinyalsa, not alsa-lib. `mq_player` asks `pcm_params_get_min(params, PCM_PARAM_RATE)` at `0x477c0c`; the kernel answers `48000` on this firmware, so `44100` fails before `pcm_open()` and no `plug`/`alsa.conf`/fake-`stream0` trick can change it. An `LD_PRELOAD` shim that widened the check and resampled 44.1 to 48 kHz did start the track (`pcm_control.c: 390> OK`, `sample_rate=44100`, `[START]` at 23:32:41), and then the Disc stopped logging, dropped off Wi-Fi, and stayed down for 15 hours until a manual power cycle. Full evidence and timeline: [[kt02h20-tinhifi-44100-tinyalsa-hang-2026-11-30]]. Do not retry this on the dongle.

Fix: revert to FiiO firmware (section 7). Keeping the TINHIFI image means only 48/96/192/384 kHz files play; forcing CD-rate through it is unsafe.

## Gotchas

- **`ktflash probe` does not recognise every PID it can flash.** `2972:0101` and `31b2:2003` both return "no device found". Use `lsusb` as the source of truth and drive `flash-cdc` directly.
- **`ktflash unlock` is allow-listed to `31b2:0111` and `2972:0102`.** Both the pre-flash (UAC 1.0, `0101`) and post-flash (`2003`) states need the hand-rolled HID write, so keep the `hid` venv around.
- **The TINHIFI bin is generic-firmware-shaped.** Its version string is `1.0.1`, the same version the generic `31b2:1052` board shipped with, and its bands are flat. There is no TINHIFI tuning curve hidden in the image; whatever TINHIFI "sound" exists comes from the app-side EQ.
- **44.1 kHz is rejected by the hardware afterwards.** On Fedora, anything CD-rate gets resampled by PipeWire. On the Disc it is not resampled: the player refuses it, and forcing it through a shim took the system down ([[kt02h20-tinhifi-44100-tinyalsa-hang-2026-11-30]]). If bit-perfect 44.1 matters, this image is the wrong choice.
- **The vendor's own logs in `writechip/Log/` do not cover this image.** Their `CHP` replies are `0211LC02` and `0210B02` (KT0211L and KT0210B boards). Only the `KT02H20_TINHIFI.bin` header tells you it is a KT02H20B write.
- **The erase resets the PEQ sector.** Harmless here because the JA11's bands were already flat, but a tuned curve would have gone.
- Root is needed for the unlock only (`/dev/hidrawN` is `0600 root:root`); the CDC write half is `root:dialout 0660` and `ktflash` runs as the user.

## What was not verified

- **Reverting to V2.2.** The V2.2 command above was not run on this unit. The V2.1 revert was run and verified on 2026-11-30 (section 7).
- **Whether TINHIFI's app/WebEQ recognises the reflashed JA11.** The image declares the TINHIFI VID/PID, which is the point, but the app-side handshake was not exercised.
- **Mic and inline controls.** Only playback was tested. No mic hardware check on this board.
- **Long-run stability and actual sound quality.** A 1 kHz tone played clean at 48 kHz for five seconds; nobody listened, and the `0x3B` gain-index change (`0xd` → `0xc`) was not measured on an analyser.
- **Whether the 44.1 kHz descriptor can be enabled by patching the image.** Not attempted. It is the only fix that would satisfy the player's kernel-level check, because the player reads the kernel's minimum rate rather than `stream0`. See [[kt02h20-tinhifi-44100-tinyalsa-hang-2026-11-30]].

## References

- [ParkWardRR KT02H20 toolkit](https://github.com/ParkWardRR/fiio-ja11-jcally-jm12-moondropkt02-kt02h20-dac-amp-toolkit) — `ktflash` source of truth for the flash path
- [TINHIFI DAC Custom EQ page](https://tinhifi.com/pages/eq) — vendor page that ships `writechip.zip`
- [FiiO JA11 firmware thread](https://forum.fiio.com/note/showNoteContent.do?id=202406211150090736905) — official V2.1/V2.2 ZIPs for the revert
- [USB Audio Class endpoint synchronisation types](https://www.usb.org/sites/default/files/audio10.pdf) — ASYNC vs SYNC vs ADAPTIVE in the descriptor

Related notes: [[tinhifi-writechip-zip-cn-domain-tls-block-2026-11-29]], [[kt02h20-generic-31b2-1052-crossflash-ja11-v21-2026-11-27]], [[ktflash-rust-toolkit-linux-kt02h20-reflash-2026-11-26]], [[fiio-ja11-stuck-bootloader-recover-wrong-firmware-2026-11-27]], [[fiio-ja11-kt02h20-power-and-volume-ceilings-2026-11-16]], [[fiio-ja11-firmware-reverse-engineering-output-diagnosis-2026-11-26]]
