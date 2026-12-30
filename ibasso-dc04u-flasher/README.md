# ibasso-dc04u-flasher

Linux firmware flasher for the iBasso DC04 Ultra (DC04U). The vendor updater is
Windows-only; this tool reproduces the ODT protocol reverse engineered from
`odt_usb_downloader_v1.2.6.exe` (`odt_usb_earphone.exe` + `odt_hid.dll`) and
was verified on hardware on 2026-12-30: firmware `2.59.30` -> `3.76.30`,
followed by full CPU and MOD readback verification.

This folder is the code copy in `homelab-research`. The official iBasso
firmware binaries are not committed here; put the extracted
`DC04U_V3.76.bin` at `firmware/DC04U_V3.76.bin` (ignored by git) or pass its
path explicitly, or set `DC04U_FIRMWARE`.

## Status (verified on hardware)

| Item | Result |
|---|---|
| Official firmware | `DC04U_V3.76.bin`, 621,008 bytes, SHA-256 `fc8914cbace2eddaaa5ba2fa445d32e6651f8ed7e83325ee4256929c0af851ed` |
| Build string | `Dec 16 2026 14:18:02` |
| Before | version reply `4b 80 3f 08 58 f0 02 3b 30` -> `2.59.30`, CPU size 216052, compiled `Sep  8 2026 20:57:02` |
| After | version reply `4b 80 3f 08 58 f0 03 4c 30` -> `3.76.30`, CPU 354486 / MOD 96720, compiled `Dec 16 2026 14:18:02` |
| Write + verify | CPU 8.09 s, MOD 2.02 s, 256-byte slices, both readbacks OK |

Recheck the volume level after upgrading, as the vendor README warns.

## Files

- `dc04u_flasher.py` - single-file CLI and protocol implementation
- `tests/test_dc04u_flasher.py` - 47 offline tests, including a mock BROM device
  (one actual-firmware test skips unless `firmware/DC04U_V3.76.bin` or
  `DC04U_FIRMWARE` is available)
- `formal/verify_flasher.py` - Z3 SMT proofs for framing, response mapping,
  chunking loop, write timeout and image layout bounds
- `udev/70-ibasso-dc04u.rules` - optional non-root access rule
- `requirements.txt`, `requirements-formal.txt`

## Setup

```bash
python3 -m venv ~/toolchains/venvs/ibasso-dc04u-flasher
~/toolchains/venvs/ibasso-dc04u-flasher/bin/pip install -r requirements-formal.txt

# Optional: run without sudo (uses TAG+="uaccess"; log out/in or trigger udev)
sudo install -m 0644 udev/70-ibasso-dc04u.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --action=change --subsystem-match=hidraw --subsystem-match=usb
```

Without the udev rule, run the tool with `sudo`.

## Usage

```bash
PY=~/toolchains/venvs/ibasso-dc04u-flasher/bin/python
cd ~/code/homelab-research/ibasso-dc04u-flasher

$PY dc04u_flasher.py info /path/to/DC04U_V3.76.bin    # offline validation
$PY dc04u_flasher.py version                           # read-only HID query
$PY dc04u_flasher.py inspect                           # BROM read + reboot, no writes
$PY dc04u_flasher.py flash /path/to/DC04U_V3.76.bin    # dry run, touches nothing
$PY dc04u_flasher.py flash /path/to/DC04U_V3.76.bin --execute --yes
```

`flash` without `--execute` only validates the image and prints the plan.
`--execute` without `--yes` asks for interactive `YES` confirmation.

## How it works

1. **Normal mode** `0661:0883`: find the hidraw interface whose HID report
   descriptor declares report ID `0x4B`; write the 64-byte output report
   `4b 01 ff 00 ... 00`. The device reboots into BROM mode `0666:0888`.
2. **BROM mode**: interface 0, interrupt endpoints `0x02` OUT and `0x81` IN,
   512-byte zero-padded packets. ODT frame header:
   `<IHBBH` magic `1482184002`, cmd, seq, flag, content length, CRC-32 of the
   10-byte header; if content length > 0, content + CRC-32(content).
3. **Commands**: handshake `0x110` (flag 1, 44-byte chip info), set flash write
   area `0x120`, write data `0x121` (256-byte slices, status byte 0), set/read
   flash area `0x122`/`0x123` (forced 256-byte slice), end and reboot `0x124`.
   The set-write-area timeout is `min(data_len // 4096 * 100 + 500, 30000)` ms.
4. **Image format**: V3.76 uses the new 16-byte-entry layout (`user_flag`
   `0x4F414D41`). CPU entry is at file offset 0 and contains the header; MOD is
   at file offset `0x80000`; PBK and EXT have size 0 and are skipped. Integrity
   checksums are the byte sums of each later entry and of the CPU image with
   all checksum fields patched in (CPU field zeroed).
5. **Safety**: the image is fully validated before touching USB; every written
   region is read back and compared before `END_AND_REBOOT`. A write or verify
   failure leaves the device in BROM mode for retry instead of rebooting into a
   possibly incomplete image.

## Verification

```bash
PY=~/toolchains/venvs/ibasso-dc04u-flasher/bin/python
$PY -m unittest discover -s tests -v    # 47 tests, OK (1 skipped without firmware)
$PY formal/verify_flasher.py            # all formal obligations proved
```

The code was reviewed and fixed with `agy` (Antigravity CLI) before the
hardware flash; 15 regression tests were added from that review. The formal
script is an SMT model of the pure protocol/planning logic and checks its
constants against `dc04u_flasher.py`; it does not model the Python interpreter
or the physical USB device.

Full reverse-engineering write-up:
[../ibasso-dc04u-firmware-upgrade-linux-flasher-2026-12-30.md](../ibasso-dc04u-firmware-upgrade-linux-flasher-2026-12-30.md).
