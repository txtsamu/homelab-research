---
type: how-to
tags: [ibasso, dc04u, dc04-ultra, usb-dac, firmware, flash, reverse-engineering, dotnet, ilspy, hidraw, libusb, pyusb, z3, formal-verification, agy, fedora, linux]
created: 2026-12-30
last_verified: 2026-12-30
status: current
---

# Upgrading the iBasso DC04 Ultra firmware from Linux (vendor tool reverse engineered, Linux flasher built and verified)

iBasso ships only a Windows firmware updater for the DC04 Ultra. The official
V3.76 package was downloaded, the .NET GUI and its protocol were reverse
engineered, and a Linux Python flasher was built in
`~/code/projects/ibasso-dc04u-flasher` (code copy in this repo:
[ibasso-dc04u-flasher/](ibasso-dc04u-flasher/)). The flasher was reviewed and fixed with
`agy`, checked with Z3 SMT proofs, and then used to upgrade the device on
2026-12-30 from `2.59.30` to `3.76.30`. CPU and MOD were read back and compared
byte-for-byte before reboot.

Related notes: [[fission-rational-hifi-firmware-upgrade-linux-flasher-ktmicro-kt0211l]],
[[kt02h20-jcally-dac-ja11-firmware-flash-protocol]],
[[8bitdo-ultimate-2c-wireless-linux-web-firmware-update]].

## Time estimate

Artifact timestamps in `/tmp/opencode/ibasso` and the project directory show
the session ran from about 21:32 to 22:03 WIB on 2026-12-30, roughly 30 minutes
from first Lanzou attempt to final post-flash check (measured from file
timestamps, not a stopwatch).

| Step | Time | Basis |
|---|---|---|
| Firmware challenge/download and unpack | ~5 min (21:34 to 21:39) | artifact timestamps |
| .NET decompile + protocol/BROM probes | ~7 min (21:39 to 21:46) | artifact timestamps |
| Initial flasher, tests and Z3 formal script | ~7 min (21:46 to 21:53) | artifact timestamps |
| `agy` review/fixes + re-verification | ~4 min (21:56 to 22:00) | log timestamps |
| Full flash command (CPU write 8.09 s, MOD write 2.02 s, readback verify, reboot) | under 1 min | write durations measured; full command not separately timed |
| Post-flash `inspect` | under 10 s | observed |

## Result

| | Before | After |
|---|---|---|
| Firmware version reply | `4b 80 3f 08 58 f0 02 3b 30` | `4b 80 3f 08 58 f0 03 4c 30` |
| Displayed version (`major.minor.build`) | `2.59.30` | `3.76.30` |
| Flash header user flag | `0x4F414D41` | `0x4F414D41` |
| CPU | addr `0x48000000`, 216052 bytes, checksum `0x013A8B92` | addr `0x48000000`, 354486 bytes, checksum `0x021738E6` |
| MOD | size 0 | addr `0x48080000`, 96720 bytes, checksum `0x00ACFC34` |
| PBK / EXT | size 0 | size 0 (skipped) |
| Compiled string | `Sep  8 2026 20:57:02` | `Dec 16 2026 14:18:02` |
| USB product string | `DC04U` | `DC04U HiFi` |

The tool verified the full CPU and MOD regions by readback before sending
`END_AND_REBOOT`, then normally re-enumerated as `0661:0883` and answered the
HID version query with `3.76.30`.

## 1. Firmware package

The official global package is:

`https://www.ibasso.com/uploadfiles/download/DC04U_3.76_firmware.zip`

The download path was protected by a JavaScript form challenge. The working
workaround was to fetch the challenge script, compute the form fields
(`wsidchk`, `pdata`, `id`, `ts`, `cttl`) and GET the resulting
`/z0f76a1d14fd21a8fb5fd0d03e0fdc3d3cedae52f?...` URL, which sets the
`wssplashchk` cookie and returns the zip. The Lanzou link
`https://ibasso.lanzouu.com/iyEJu4kx8cfi` (Chinese tutorial package) was tried
first and hit `?SignError`; it was not needed.

```bash
mkdir -p /tmp/opencode/ibasso/fw376
sha256sum /tmp/opencode/ibasso/DC04U_3.76_firmware.zip
# 63d2d3ff529d30e579f44bc2dfa769ce646f873aecc7a140328e2487625dd01b

7z x -o/tmp/opencode/ibasso/fw376 /tmp/opencode/ibasso/DC04U_3.76_firmware.zip
sha256sum /tmp/opencode/ibasso/fw376/DC04U_V3.76.bin
# fc8914cbace2eddaaa5ba2fa445d32e6651f8ed7e83325ee4256929c0af851ed
```

Extracted files: `DC04U_V3.76.bin` (621008 bytes), `odt_usb_downloader_v1.2.6.exe`
(Windows GUI SFX), and `README.pdf`. The README says to select
`VID_0661&PID_0883`, load `DC04U_V3.76.bin`, click Download, keep power on, and
recheck volume after updating.

## 2. Device inspection and normal-mode HID

The plugged-in device appears as USB `0661:0883` (`DC04U`), HID interface 0
bound to `usbhid` at `/dev/hidraw7`, plus two audio interfaces. The HID report
descriptor declares report IDs `0x03`, `0x4B`, and `0x01`; the vendor command
interface is the `0x4B` output report (64 bytes total: report ID plus 63 data
bytes).

A read-only HID query returned the running version:

```bash
sudo /tmp/opencode/venv/bin/python /tmp/opencode/ibasso/hid_probe.py
# wrote 64 4b 80 3f 08 58 f0 00 ...
# resp 64 4b 80 3f 08 58 f0 02 3b 30 00 ...
```

The request frame is `4b 80 3f 08 58 f0` padded to 64 bytes. In the reply,
byte 6 is major, byte 7 is minor as decimal, byte 8 is the build byte printed
in hex (or `30` when zero), matching `ibasso-control`'s formatter. That gives
`2.59.30` before the update.

## 3. Reverse engineering the Windows updater

The SFX was extracted with `7z`. It contains the .NET GUI
`odt_usb_earphone.exe`, native `odt_hid.dll`, and LibUsbDotNet/HID helper
assemblies. The GUI was decompiled with `ilspycmd`:

```bash
DOTNET_ROLL_FORWARD=Major /tmp/opencode/dotnet-tools/ilspycmd -p \
  -o /tmp/opencode/ibasso/decomp_odt \
  /tmp/opencode/ibasso/fw376/sfx/odt_usb_earphone.exe
```

Key methods in `odt_usb_earphone.decompiled.cs`:

- `getOutputBufferData` / `SendData` / `ReadAndWriteToDevice`: normal-mode
  reset writes a HID output report starting `4B 01 FF` (`75, 1, 255` in
  decimal) padded to the report length (64 bytes). This reboots the device
  into BROM mode `0666:0888`; the code also has an alternative vendor control
  transfer `bmRequestType=0x40, bRequest=0x0F` gated by `flag_filter_driver`.
- `message.msg_create` and `msg_recv_handler`: ODT framing with magic
  `1482184002` (`0x58585542`), little-endian header `<IHBBH` (magic, cmd, seq,
  flag, length) plus CRC-32 of the 10 header bytes, then optional body plus
  CRC-32 of the body.
- `odt_api`: request command base `0x0100`, response base `0x0200`, and the
  command table used below.
- `odt_transmit`: splits outgoing bytes into 512-byte zero-padded packets sent
  to BROM OUT endpoint `0x02`; reads 512-byte packets from IN endpoint `0x81`
  using a 10 s read timeout and the command timeout.
- `odt_write_flash` / `odt_read_flash`: 256-byte slices by default; read
  forces slice 256.
- `spv_app.try_decode` and `calcu_resource_checksum`: new and legacy image
  layouts, plus the integrity checksum patch step.
- `my_bgw_download_DoWork`: exact order is reset into BROM, open
  `0666:0888`, claim interface 0, init endpoints IN 129 (`0x81`) and OUT 2,
  handshake, read existing firmware header/time (advisory), write each
  non-zero bin entry in order, then `END_AND_REBOOT`.

The native `odt_hid.dll` turned out to wrap libusb (libusbK/WinUSB strings,
`spv40_*` exports), which matched the Linux BROM descriptors observed after
reset: interface 0, HID class, two interrupt endpoints, `0x81` IN and `0x02`
OUT, each `wMaxPacketSize = 512`.

### Protocol summary

| Item | Value |
|---|---|
| Normal device | `0661:0883`, HID report ID `0x4B`, reset report `4b 01 ff` + zeros (64 bytes) |
| BROM device | `0666:0888`, manufacturer `ACTT`, product `USB20`, interface 0, interrupt IN `0x81`, OUT `0x02`, 512-byte packets |
| Frame | `<IHBBH` magic `1482184002`, cmd u16, seq u8, flag u8, length u16, crc32(header[0:10]) u32; if length > 0: body + crc32(body) u32 |
| Handshake | cmd `0x110`, flag 1, no body; reply `0x210`, 44 bytes (11 u32: capture, version, efuse[0..7], chip id) |
| Set flash write area | cmd `0x120`, body `<IIII` = addr, data_len, slice, reserved 0; reply `0x220`; timeout `min(data_len // 4096 * 100 + 500, 30000)` ms |
| Write flash data | cmd `0x121`, body 1..slice bytes; reply `0x221`, body[0] must be 0 |
| Set flash read area | cmd `0x122`, body same 16 bytes, slice forced 256; reply `0x222` |
| Read flash data | cmd `0x123`, empty body; reply `0x223` with data chunk |
| End and reboot | cmd `0x124`, empty; reply `0x224` |

BROM probe output before building the final tool:

```text
-> cmd 0x110 len=0 timeout=800ms
<- cmd 0x210 len=44 flag=0 seq=0
chip_info bytes 44 ... chip id=0x49114480
-> cmd 0x122 len=16 timeout=2000ms
<- cmd 0x222 len=0 flag=0 seq=0
-> cmd 0x123 len=0 timeout=2000ms
<- cmd 0x223 len=96 flag=0 seq=0
flash header 6f 00 40 0a 53 50 56 40 ... 41 4d 41 4f 00 ...
magic 0x40565053 flag 0x4f414d41
-> cmd 0x124 len=0 timeout=2000ms
<- cmd 0x224 len=0 flag=0 seq=0
normal device back: Bus 001 Device 011: ID 0661:0883 Hamamatsu Photonics K.K. DC04U
```

### Firmware image V3.76 layout

The V3.76 bin uses the new layout (`user_flag` high bytes `0x4F414D00`) and
already carries the integrity flag `0x4F414D41`; its checksums already match,
so the vendor tool does not need to rewrite the file before flashing.

- File size at least 4096 bytes, magic at offset 4 must be `0x40565053`.
- `user_flag` at 12, `encrypt_size` at 16, build date address at 20, build
  time address at 24, entry count at 28.
- Entries at `32 + i*16`: 4-byte ASCII name, `addr` u32, `size` u32,
  `checksum` u32. Data file offset is `addr & 0xFFFFFF`.
- Entry 0 is CPU at address `0x48000000` (file offset 0) and contains the
  header. MOD is at `0x48080000` (file offset `0x80000`). PBK and EXT are
  zero-length and skipped.
- CPU checksum is the byte sum of the CPU data copy after all entry checksum
  fields are patched (CPU field zero); later entry checksums are plain byte
  sums of their data.

```bash
cd ~/code/projects/ibasso-dc04u-flasher
~/toolchains/venvs/ibasso-dc04u-flasher/bin/python dc04u_flasher.py \
  info firmware/DC04U_V3.76.bin
```

Validated V3.76 values: build date `Dec 16 2026`, build time `14:18:02`,
CPU 354486 bytes checksum `0x021738E6`, MOD 96720 bytes checksum `0x00ACFC34`,
PBK/EXT zero.

## 4. The Linux flasher

Project: `~/code/projects/ibasso-dc04u-flasher`, with the code and tests also
in this repo at [ibasso-dc04u-flasher/](ibasso-dc04u-flasher/). The repo copy
omits the official firmware binaries; `dc04u_flasher.py`, tests, formal
script, udev rule, requirements and README are there.

Setup:

```bash
python3 -m venv ~/toolchains/venvs/ibasso-dc04u-flasher
~/toolchains/venvs/ibasso-dc04u-flasher/bin/pip install -r \
  ~/code/projects/ibasso-dc04u-flasher/requirements-formal.txt

sudo install -m 0644 \
  ~/code/projects/ibasso-dc04u-flasher/udev/70-ibasso-dc04u.rules \
  /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --action=change --subsystem-match=hidraw --subsystem-match=usb
```

The udev rule grants the active user access to the normal-mode `/dev/hidraw*`
and both USB device nodes (`0661:0883` and `0666:0888`). Before the rule,
`/dev/hidraw7` was `crw------- root:root`; after the rule it has a `user:moo`
ACL and both `version` and `inspect` work without sudo (verified).

Commands:

```bash
cd ~/code/projects/ibasso-dc04u-flasher
PY=~/toolchains/venvs/ibasso-dc04u-flasher/bin/python

$PY dc04u_flasher.py info firmware/DC04U_V3.76.bin     # offline only
$PY dc04u_flasher.py version                            # read-only HID
$PY dc04u_flasher.py inspect                            # BROM read, then reboot
$PY dc04u_flasher.py flash firmware/DC04U_V3.76.bin     # dry run
$PY dc04u_flasher.py flash firmware/DC04U_V3.76.bin --execute --yes
```

Safety behaviour in `dc04u_flasher.py`:

- Validates firmware magic, layout, flag, bounds, overlap, printable strings and
  all integrity checksums before touching USB.
- Finds the normal-mode hidraw node by exact `HID_ID` and HID report
  descriptor (prefers report ID `0x4B` when multiple nodes match).
- Writes 256-byte chunks after `SET_FLASH_WRITE_AREA`, checks every write
  reply status byte, and skips zero-size entries.
- Reads back every written region and compares byte-for-byte before sending
  `END_AND_REBOOT`. On a write or verify failure it leaves the device in BROM
  mode instead of rebooting into a potentially incomplete image.

### `agy` review

`agy` (Antigravity CLI, invoked in non-interactive `--mode accept-edits`) was
run with the reverse-engineered facts above and instructions not to touch
hardware. It found and fixed transport/parsing/error-handling issues and added
regression tests:

- hidraw selection now uses numeric ordering, exact uevent line matching, and a
  HID report-descriptor parser to prefer the `0x4B` interface;
- USB open now ensures an active configuration, handles non-zero alternate
  settings, and releases resources on failure;
- all `OSError` paths in HID IO are wrapped as `TransportError`;
- stricter guards for command range, 32-bit address range, write slice size,
  read slice 256, old flash header count/date address plausibility, and
  printable entry names;
- `read_flash` now loops until the requested byte count is read instead of
  assuming a fixed number of full chunks;
- CLI now handles firmware errors, non-interactive confirmation, interrupts,
  and BROM recovery messaging cleanly.

Final verification after the review:

```bash
$PY -m unittest discover -s tests -v
# Ran 47 tests in 0.229s - OK

$PY formal/verify_flasher.py
# ... 24 obligations printed PROVED, ending:
# ALL FORMAL OBLIGATIONS PROVED
```

The Z3 script proves properties including request-to-response mapping, frame
lengths and field ranges, parser buffer bounds/consumption, chunk loop progress
and full coverage, timeout formula and no 32-bit overflow, image table/bounds
safety, and HID reset report structure. It is a formal model of the pure
logic, not a proof of the Python interpreter or USB hardware.

## 5. Hardware flash and verification

Actual flash command:

```bash
cd ~/code/projects/ibasso-dc04u-flasher
sudo ~/toolchains/venvs/ibasso-dc04u-flasher/bin/python dc04u_flasher.py \
  flash firmware/DC04U_V3.76.bin --execute --yes
```

Key output:

```text
Current flash header:
  CPU  addr=0x48000000 size=216052 checksum=0x013A8B92
  compiled=Sep  8 2026 20:57:02
Writing CPU: 354486 bytes at 0x48000000 (erase/write-area timeout 9100 ms)
  CPU written in 8.09s (43827 B/s)
Writing MOD: 96720 bytes at 0x48080000 (erase/write-area timeout 2800 ms)
  MOD written in 2.02s (47998 B/s)
Verifying CPU: 354486 bytes at 0x48000000
  CPU verify OK
Verifying MOD: 96720 bytes at 0x48080000
  MOD verify OK
Rebooting device via END_AND_REBOOT ...
Device returned to normal mode (0661:0883).
Running firmware version: 3.76.30 (raw reply: 4b 80 3f 08 58 f0 03 4c 30)
Flash complete. Recheck the volume level before listening.
```

Post-flash `inspect` confirmed the installed header, checksum and compile time:

```text
Current flash header:
  user flag=0x4F414D41
  CPU  addr=0x48000000 size=354486 checksum=0x021738E6
  MOD  addr=0x48080000 size=96720 checksum=0x00ACFC34
  PBK  addr=0x48098000 size=0 checksum=0x00000000
  EXT  addr=0x48098000 size=0 checksum=0x00000000
  compiled=Dec 16 2026 14:18:02
Device returned to normal mode (0661:0883).
Running firmware version: 3.76.30 (raw reply: 4b 80 3f 08 58 f0 03 4c 30)
```

`lsusb` after the update shows `0661:0883 ... DC04U HiFi`, with no `0666:0888`
BROM device remaining.

## Gotchas

- BROM is a HID-class device with 512-byte interrupt endpoints, not bulk. Linux
  binds `usbhid` to interface 0; libusb must detach the kernel driver before
  claiming interface 0. That is what the vendor DLL's libusb layer effectively
  did on Windows.
- The report descriptor and normal-mode protocol live on report ID `0x4B`, not
  the consumer-control report ID `0x03`.
- Do not trust the shipped image's `user_flag` pattern alone: the vendor's
  integrity-check path sets `0x41` and patches checksums. V3.76 already has
  `0x4F414D41` and matching checksums; the tool rejects other flags instead of
  silently patching.
- The BROM version reply bytes are not a BCD string: display is
  `major.minor_decimal.build_hex` (with `30` for zero). Raw `03 4c 30` is
  `3.76.30`, not `3.4c.30`.
- Verify flash by readback before `END_AND_REBOOT`; if verification fails, the
  device stays in BROM (`0666:0888`) for a retry rather than booting corrupted
  firmware.
- The vendor README warns to recheck volume after an update because the flash
  resets device settings.
- Initial `/dev/hidraw7` permissions were root-only. The included udev rule was
  installed and tested; without it, run the flasher with sudo.
- Lanzou's Chinese tutorial package (`iyEJu4kx8cfi`) hit `?SignError`; the
  official global zip via the ibasso.com challenge flow was the usable source.
- Do not put scratch artifacts in `~`: project code lives in
  `~/code/projects/ibasso-dc04u-flasher`, the venv in
  `~/toolchains/venvs/ibasso-dc04u-flasher`, logs/artifacts in
  `/tmp/opencode/ibasso`.

## Not verified

- The vendor Windows tool was never run on Windows for a side-by-side
  comparison; the protocol came from its ILSpy decompilation and the device's
  observed USB responses.
- The failure/recovery path (write error or verify mismatch leaving the device
  in BROM) is covered by offline mock tests, not by deliberately breaking a
  hardware flash.
- Legacy firmware layout support was not implemented or tested; the flasher
  accepts only the new layout with integrity flag `0x4F414D41`.
- Audio playback, volume behaviour, and the V3.76 release-note fixes were not
  functionally tested; verification covers USB version query, flash header,
  checksum values and full CPU/MOD readback.
- The Z3 formal script verifies the pure logic model and constants, not the
  Python runtime, libusb, or the physical USB device.

## References

- iBasso official DC04U V3.76 firmware: [DC04U_3.76_firmware.zip](https://www.ibasso.com/uploadfiles/download/DC04U_3.76_firmware.zip)
- Lanzou tutorial package mirror (not used): [ibasso.lanzouu.com/iyEJu4kx8cfi](https://ibasso.lanzouu.com/iyEJu4kx8cfi)
- ibasso-control (runtime HID protocol reference): [github.com/dum1pr0/ibasso-control](https://github.com/dum1pr0/ibasso-control)
- DC04U local app (checked, no firmware update support): [github.com/egelwhi/DC04U-local-app](https://github.com/egelwhi/DC04U-local-app)
- ILSpy / ilspycmd (decompiler): [github.com/icsharpcode/ILSpy](https://github.com/icsharpcode/ILSpy)
- Z3 (SMT solver): [github.com/Z3Prover/z3](https://github.com/Z3Prover/z3)
- pyusb (USB transport): [github.com/pyusb/pyusb](https://github.com/pyusb/pyusb)
