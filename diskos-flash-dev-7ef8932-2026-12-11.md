---
type: build-log
tags: [diskos, snowsky-disc, flash, mask-rom, installer, dev, mq_ui, bad-blocks, nand, first-boot]
created: 2026-12-11
last_verified: 2026-12-11
status: current
---

# Flash `dev` `7ef8932` onto the Disc

Repo `txtsamu/diskos`, branch `dev`, flashed commit `7ef8932` (`7867d07..7ef8932`, pushed to
`origin/dev`). This is the image built after the four pre-flash fixes described in
[[diskos-readiness-fixes-7ef8932-2026-12-10]]: the stale-test Makefile stamp, the segfaulting libusb
mock, the missing curl/mbedTLS notices, and the two-month-old `payload/mq_ui`.

The request was "flash latest build". The write succeeded on the first attempt, in one mask-ROM
session, with the same two bad blocks every earlier flash skipped.

## Time estimate

All figures measured from the installer log timestamps (WIB, UTC+7):

| Step | Wall clock | Kind |
|---|---|---|
| Preflight (`lsusb`, `doctor`) | about 5 s | measured |
| Stock firmware unpack + sha256 verify | `02:19:00` to `02:19:01` | measured (1 s) |
| Image build (public, no `--ui`) | `02:19:01` to `02:19:03` | measured (2 s) |
| Mask-ROM scan, erase, program, verify | `02:19:03` to `02:39:03` | measured (20 m 00 s) |
| **Whole command** | `02:19:00` to `02:39:03` | measured (**20 m 03 s**) |

Inside the write, the 96 MiB payload itself moved in **118.397 s** (from
`~/.local/share/diskos-installer/last-flash.log`: `bytes=100663296 elapsed-ms=118397`), and the flash
protocol then sits on a fixed `Wait 1080 seconds` (18 min) while the NAND programs. That fixed wait
dominates the 20 minutes, not the USB transfer. First boot to a usable UI is about 7 minutes but was
not observed in this run, so **about 02:46** was the estimate for a usable screen.

## Why this image, and why no `--ui`

`payload/mq_ui` was replaced with the current build in `7ef8932` (`c3c602c0` 4,285,004 B to
`9db5b66c` 5,538,836 B), so the default bake is now correct and the old mandatory `--ui ui/mq_ui`
flag is not needed. Verified rather than assumed, by reading the built squashfs back:

```console
$ md5sum ~/.local/share/diskos-installer/build/diskos_public.bin
b5f9777876d305ae2328e532036e24c1

$ unsquashfs -cat ~/.local/share/diskos-installer/build/diskos_public.bin opt/diskos/mq_ui | md5sum
9db5b66c7df3ba39f69c8c58b9dd003b

$ unsquashfs -cat ~/.local/share/diskos-installer/build/diskos_public.bin etc/diskos_manifest
SHA256=6140a0fffe59199f03abc1ec8a6178a408560932ce35bfe0e9a4fffdf321afa3
SIZE=5538836
ARCH=mips-le
VARIANT=public
BUILT=2026-12-10T19:19:01Z
```

The image md5 differs from the one built the previous evening (`a562c67a`) with the same sources and
the same UI. That is expected: squashfs records timestamps, so no two builds are bit-identical.

## Preflight

```console
$ lsusb | grep -i ingenic
Bus 005 Device 009: ID a108:eaef Ingenic Semiconductor Co.,Ltd Ingenic USB BOOT DEVICE

$ ./diskos-installer doctor
✓ device: 1 in mask-ROM mode
✓ device: can be opened by this user (/dev/bus/usb/005/009)
02:18:55 OTA state for an image built now: ON (accepts updates signed by the baked root key, key sha256 e19993de778056b8...)  [--no-ota forces OFF; --ota-key PATH uses your own key]
02:18:55 diskOS installed via this tool: yes (variant=public, at 2026-11-28T16:35:35Z)
02:18:55 saved bone-stock image (for restore): yes
```

Previous install state was `2026-11-28` (`82ffa18`), so this write was 30 source commits newer.

## The flash

```sh
cd /home/moo/code/projects/diskos/diskos
./diskos-installer install \
  --firmware /home/moo/data/Downloads/Archived/SNOWSKY_DISC_update_20260909_v257.zip \
  --variant public -y \
  > /tmp/opencode/flash-7ef8932.log 2>&1
```

Run in the background and left alone until the completion notification. Key lines:

```console
START 2026-12-11 02:19:00 WIB
02:19:01 stock rootfs matches the pinned known-good V257 image (sha256 verified)
02:19:01 stock rootfs OK: PRODUCT=SNOWSKY_DISC MAIN_OS_VER=257
02:19:03 ✓ image built: .../diskos_public.bin (100663296 bytes) md5=b5f9777876d305ae2328e532036e24c1
02:19:03 stock image staged as backup g0030 (sha256=e75d85bddb7b9fe3...), pending the base check
02:19:03 writer capacity (pre-write): 768 blocks (image needs 768)
02:19:03 base required on the Disc: V2.57 (recovery 18)
02:39:03 usbboot exit=0
02:39:03 scan: bad-blocks-found=2 list=[128, 522]
02:39:03 writer capacity: 768 blocks (image needs 768)
02:39:03 write: skipped=2 retried=0 worst=0
02:39:03 result: 0x600DF10C [F001] SUCCESS
02:39:03 ✓ flash verified OK
02:39:03 backup g0030: committed
02:39:03 ✓ diskOS flashed and verified. Power-cycle the device to boot it.
EXIT=0
END 2026-12-11 02:39:03 WIB
```

`0x600DF10C` is the same `[F001] SUCCESS` value the 2026-11-19 and 2026-11-28 flashes returned. The
bad-block list is byte-identical to the previous flash (`[128, 522]`), with zero retries and `worst=0`,
so the NAND wear map has not moved since November.

## Gotchas

- **This was the first write in the mask-ROM session, which is why it worked first try.** A second write
  in the same session fails the base gate with `E320`, because the NAND power-on state that the gate
  reads is gone after the first program pass. If a flash fails and the device is still in mask ROM,
  power-cycle it before retrying. See [[ingenic-x2000-swb-reboot-to-usb-boot]].
- **The device does not reboot after a mask-ROM write.** It stays in mask ROM until it is unplugged and
  powered on by hand. `lsusb` still shows `a108:eaef` after `SUCCESS`; that is normal, not a failed
  boot.
- **The USB node re-enumerates mid-flash.** `/dev/bus/usb/005/009` was recreated at `02:21` with the same
  address, right after the scan phase. A changing mtime on that node is not a disconnect.
- **`payload/mq_ui` being current removes the old `--ui` requirement, but still check the baked md5.**
  The check costs one `unsquashfs -cat`, and it is the only way to know what the Disc will run.
- **Image md5 is not a reproducibility check.** It changes between builds of identical sources because
  squashfs keeps timestamps. Compare the in-image `opt/diskos/mq_ui` md5 instead.

## Release

The user powered the Disc on, reported it working, and asked for `dev` to be promoted to stable and
published. The repo convention is a fast-forward of `main`, an annotated fork tag, and a GitHub release
on `txtsamu/diskos` carrying `mq_ui` and `SHA256SUMS`.

Correction worth recording: an earlier check in this session concluded fork tags had no GitHub releases
because `gh release view v1.2.1-fork.9` returned `release not found`. That was wrong. `gh` resolves the
default repo from the remotes and picked `upstream` (`b0hemia/diskOS`), not `origin` (`txtsamu/diskos`).
With `-R txtsamu/diskos` the list shows fork build 1 through 9, each with a release. Always pass `-R` in
this checkout, which has three remotes.

```console
$ git checkout main && git merge --ff-only dev
$ git tag -a v1.2.1-fork.10 -m "diskOS 1.2.1 fork build 10 (stable)"
$ git push origin main
   df8b802..7ef8932  main -> main
$ git push origin v1.2.1-fork.10
 * [new tag]         v1.2.1-fork.10 -> v1.2.1-fork.10

$ gh release create v1.2.1-fork.10 -R txtsamu/diskos --verify-tag --latest \
    --title "diskOS 1.2.1 fork build 10 (stable)" --notes-file notes.md mq_ui SHA256SUMS
https://github.com/txtsamu/diskos/releases/tag/v1.2.1-fork.10
```

The tag is pinned to `7ef8932`, the exact tree that was flashed. `main` later fast-forwarded to
`8d86dac` for the docs commit, so the release source archive lacks `docs/USB_DAC.md`, which the release
notes say explicitly. Verified after the release: `isDraft false`, `isPrerelease false`, listed as
`Latest`, assets `mq_ui` (5,538,836 B, sha256 `6140a0ff...`) and `SHA256SUMS`.

`CHANGELOG.md` was left alone because it keeps the `[Unreleased]` heading at every fork tag, including
`v1.2.1-fork.9`.

First boot was not captured from the host, but the mask-ROM device disappeared from `lsusb` by `02:54`,
which means the unit was power-cycled and booted normally. On-device behaviour is user-reported, not
measured here.

## USB DAC mode documented

The user reported that Apple Music hi-res now works with the Disc in USB DAC mode, and asked how the
code does it. The answer is now `docs/USB_DAC.md` in the repo (`8d86dac`, on `dev`): the Disc is a
stock-built UAC2 gadget (`uac_demo`, function `uac2.a`, ALSA card `FIIOUAC2Gadget`), diskOS only sends
`0642 2`/`0657 1`, the host chooses the rate, and `ui/dacinfo.c` displays it from the kernel uevents
with an ALSA `hw_params` fallback. The doc also records the `6c48f4d` behaviour that made the switch
reliable (10 s DAC settle, re-select rebind, ordered exit) and the digital-volume caveat. The
`docs/UI_ARCHITECTURE.md` settle figure was corrected at the same time (3.2 s, 10 s for DAC and
storage).

## What was not verified

- First boot from the host side: no screenshot, no `/usr/data/diskos_install.log` read, no on-device
  `mq_ui` md5. The user reported the device working flawlessly after the power-cycle.
- The `dev` variant was not built or flashed, only `public`.
- No second flash in this session was attempted, deliberately.
- No Windows installer package was built, so that artifact is not part of the release. The `mq_ui`
  asset and `SHA256SUMS` are attached; `build/deterministic_zip.py` and the `v1.2.x` packaged-installer
  line were not run.

## References

No external sources. Everything came from the repo, the installer log, and earlier notes:

- `/tmp/opencode/flash-7ef8932.log` (this run) and `~/.local/share/diskos-installer/last-flash.log`
  (usbboot-level byte counts and the fixed program wait).
- `diskos_installer/` (`install`, `doctor`, the base gate) in `txtsamu/diskos`.
- Related notes: [[diskos-readiness-fixes-7ef8932-2026-12-10]],
  [[diskos-dev-readiness-check-7867d07-2026-12-10]],
  [[diskos-flash-dev-82ffa18-2026-11-28]], [[ingenic-x2000-swb-reboot-to-usb-boot]].
