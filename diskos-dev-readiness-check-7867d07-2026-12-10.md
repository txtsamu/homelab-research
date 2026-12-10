---
type: build-log
tags: [diskos, snowsky-disc, dev, readiness, flash, installer, mq_ui, squashfs, mask-rom, host-tests, asan, stale-binaries, home-reorg]
created: 2026-12-10
last_verified: 2026-12-10
status: current
---

# Is `dev` `7867d07` ready to flash? Pre-flash verification on 2026-12-10

Repo `txtsamu/diskos`, branch `dev`, HEAD `7867d07` (`git describe` = `v1.2.1-fork.9-5-g7867d07`),
in sync with `origin/dev`, working tree clean. The Disc was already sitting in mask-ROM mode.

Request: "check dev latest commit and check my snowsky disc, i already put it on flash mode, check
homelab-research for context and summarize current status and verify if latest commit on dev is
ready to flash or not".

**Verdict: yes, ready.** The UI binary on disk is byte-identical to what the current sources produce,
the gates pass, a fresh image was built and it contains the current UI and the current payload. The
flash itself was **not** run: the installer was aborted at the confirmation prompt, nothing was
written to the device.

> All four defects this check surfaced were fixed the same day in `7ef8932`, see
> [[diskos-readiness-fixes-7ef8932-2026-12-10]]. The failure counts, the stale test binaries and the
> stale `payload/mq_ui` below describe the tree at `7867d07`, not current `dev`.

## Time estimate

| Step | Wall clock | Kind |
|---|---|---|
| Context read (homelab-research notes) + device probe | about 3 min | estimate |
| Host C test clean rebuild + full run | about 3 min | estimate, not separately timestamped |
| Python suite discovery (619 tests) | 31 s | measured (`Ran 619 tests in 31.162s`) |
| Python gate modules (checkpoint set) | under 1 s | measured (`Ran 17 tests in 0.542s`, `Ran 12 tests in 0.166s`) |
| `mq_ui` container build attempt | about 5 s | measured, no-op (`make: 'mq_ui' is up to date`) |
| Image build inside `install` | 2 s | measured (`21:54:25` to `21:54:27`) |
| **Total verification** | **about 8 min** | estimate |
| A real flash, for reference | 20 m 08 s write + about 7 min to a usable UI | measured 2026-11-28, see [[diskos-flash-dev-82ffa18-2026-11-28]] |

## 1. Device state

```console
$ lsusb | grep -iE "ingenic|snowsky"
Bus 005 Device 009: ID a108:eaef Ingenic Semiconductor Co.,Ltd Ingenic USB BOOT DEVICE
```

`a108:eaef` is the mask-ROM / USB boot mode, the state the installer flashes through (see
[[ingenic-x2000-swb-reboot-to-usb-boot]]). No mass-storage device appears in `lsblk`, which is
expected: in this mode the Disc is not a block device.

`doctor` confirms the mode and the permissions:

```console
$ ./diskos-installer doctor
✓   usbboot: /home/moo/code/projects/diskos/diskos/vendor/linux-x86_64/usbboot (bundled)
✓   mksquashfs: /usr/bin/mksquashfs (system)
✓   unsquashfs: /usr/bin/unsquashfs (system)
✓   squashfs LZO pack/extract check: OK
✓ device: 1 in mask-ROM mode
✓ device: can be opened by this user (/dev/bus/usb/005/009)
✓ diskOS installed via this tool: yes (variant=public, at 2026-11-28T16:35:35Z)
✓ saved bone-stock image (for restore): yes
```

The bundled `mksquashfs` that caused the E104 SIGFPE in the 2026-10-19 flash is **not** in this
tree: `vendor/linux-x86_64/` holds only `usbboot`, the two DRAM blobs and the SPL, so the installer
falls back to Fedora's `squashfs-tools` and the LZO check passes. No fix needed this time.

## 2. Branch state

```console
$ git log --oneline dev ^main | cat
7867d07 Prune root instructions to the minimum the ablation supports
b750dd9 Replace agent prose with enforceable checks and prune instructions
f67fc9b Refresh comments.md dacinfo anchors and entry counts
07e9794 Guard serial_stop fuser against nodes that are not serial ports
6c48f4d Clean up repo, standardize checks, fix USB DAC switching

$ git rev-list --count 82ffa18..dev
30
```

30 commits sit between the last flashed build (`82ffa18`, 2026-11-28) and `dev` today: the
2026-11-28 audit2 wave (clocks, locks, scanner, Wi-Fi backoff, BT, theme, net waits, settings, DB),
the 2026-12-06 Workstream 4 (repo cleanup, USB DAC switching, SPDX, six logic fixes), the 2026-12-07
agent-instruction work, and `07e9794`'s `serial_stop` guard on `payload/diskos-debug.sh`.
Only the last two of those are documentation/instruction changes; the rest are runtime code.

## 3. Host C suite

First run **failed** in `m3u_test` and that was a false alarm. The relevant part of the output:

```console
--- m3u ---
  ok: core path injected before open
  ok: core reports the injected path
make: *** [Makefile:301: run] Error 2
```

```console
$ ./m3u_test; echo "rc=$?"
rc=2
$ strace -f -e trace=openat,unlink ./m3u_test 2>&1 | grep song.db
unlink("/home/moo/projects/diskos/diskos/ui/tests/.tmp/m3u_test/song.db") = -1 ENOENT
openat(AT_FDCWD, "/home/moo/projects/diskos/diskos/ui/tests/.tmp/m3u_test/song.db", O_RDWR|O_CREAT|...) = -1 ENOENT
```

The binary had `/home/moo/projects/diskos/...` baked in at compile time. The repo lives at
`/home/moo/code/projects/diskos/diskos` since the 2026-12-09 home reorg
([[home-reorg-code-toolchains-data-media-2026-12-09]]), so `sqlite3_open` failed and `setup()` did a
silent `exit(2)`. Every `ui/tests/*_test` binary was stale the same way (`grep -l /home/moo/projects/diskos ui/tests/*_test`).
`make` never rebuilt them because no dependency had changed.

After a clean rebuild the whole suite passes:

```console
$ make -C ui/tests clean && make -C ui/tests check > /tmp/opencode/hosttests.log 2>&1; echo $?
0
$ grep -c '^--- ' /tmp/opencode/hosttests.log
55
```

55 sections, including the 55 C test binaries plus the Python harnesses (`boot_probe`, `boot_select`,
`font_coverage`, `gadget_list`, `launcher`, `settings_tree`, `storage`, `outseq_guard`, `rmguard`),
all ASan/UBSan builds.

## 4. Python suites and the lint gates

The gate set that `tools/checkpoint.sh` runs:

```console
$ python3 -m unittest tests.test_source_hygiene tests.test_error_codes tests.test_agent_docs
Ran 17 tests in 0.542s
OK

$ ( cd tests && python3 -m unittest test_windows_flash )
Ran 12 tests in 0.166s
OK

$ make -C ui check-theme checkpunct check-spdx
check-theme: (no output = clean)
checkpunct: clean
check-spdx: clean
```

A **full** discovery run is noisy, and the noise is pre-existing. `python3 -m unittest discover -s tests`
gives `FAILED (failures=3, errors=7, skipped=156)` on `dev`. Run module by module from the repo root
it is `failures=2, errors=8`. Those numbers are identical on `main` `df8b802` in a throwaway worktree,
with the same test IDs, so none of it is a `dev` regression:

| Failing test | Cause |
|---|---|
| `test_gui_theme.FontChoice.*` (3 errors) | `ModuleNotFoundError: No module named 'tkinter'` on this host |
| `test_windows_driver_setup.GuiDriverTests.*` (4 errors) | same missing `tkinter` via `gui.py:_build_config` |
| `test_windows_cli.FirmwareDependencyTests.test_spec_inventory_...` (1 error) | `test_windows_release_inventory` only imports when run from `tests/`; the inventory diff itself also differs on `main` |
| `test_usbboot_transport...test_bulk_progress_...` (2 failures) | native libusb mock segfaults, `returncode -11`, direction 1 case 4; same on `main` |
| `test_gui_entry` / `test_windows_cli` staging | cwd-sensitive (`RECOVERY.txt`, `diskos_installer` import); pass when run from the right directory or alone (55 tests OK) |

`test_gui_entry` is worth one line more, because it looked like a `dev` regression at first: it failed
inside a broad discovery run but passes alone (`Ran 55 tests in 0.098s OK`) and passes in the same
five-module batch on both `dev` and `main`. Ordering/state, not code.

## 5. The UI binary matches the sources

`ui/mq_ui.manifest` records a `src_md5` over `APP_SRCS` plus `ui/*.h`. Recomputing it the same way
`make` does:

```console
$ cd ui && srcs=$(make -p 2>/dev/null | grep -m1 '^APP_SRCS :=' | cut -d= -f2-) && cat $srcs *.h | md5sum
242d30a36d87ea8a6feb49e1c49be61c
$ grep src_md5 mq_ui.manifest
src_md5: 242d30a36d87ea8a6feb49e1c49be61c
```

Identical, so the binary on disk was built from exactly the current UI sources. Container rebuild is
a no-op, which says the same thing from the other side:

```console
$ cd ui && podman run --rm -u "$(id -u):$(id -g)" -v "$PWD:/src:Z" localhost/diskos-ui-builder
make: 'mq_ui' is up to date.
-rwxr-xr-x. 1 root root 5538836 Dec  6 13:23 mq_ui
```

`docker` is not installed on this host; `podman` runs the same pinned builder image
(`localhost/diskos-ui-builder`, 7 weeks old). The `root root` in that listing is the container's view
of the mounted file; on the host it is `moo moo`.

Binary: `md5 9db5b66c7df3ba39f69c8c58b9dd003b`, 5,538,836 bytes, `built 2026-12-06T13:23:18Z`,
`mipsel-linux-musl-gcc 11.2.0`. It predates `07e9794` but that commit only touched
`payload/diskos-debug.sh` and a test, not `ui/`, which is why the source hash still matches.

## 6. Image build (the actual readiness check)

Run with stdin not a tty, which makes `ui.confirm()` return its default `False` and stops after the
build with **nothing written**:

```sh
cd /home/moo/code/projects/diskos/diskos
./diskos-installer install \
  --firmware /home/moo/data/Downloads/Archived/SNOWSKY_DISC_update_20260909_v257.zip \
  --ui ui/mq_ui --variant public < /dev/null
```

```console
21:54:25 stock rootfs matches the pinned known-good V257 image (sha256 verified)
21:54:25 stock rootfs OK: PRODUCT=SNOWSKY_DISC MAIN_OS_VER=257
21:54:25 OTA updates: ON (accepts updates signed by the baked root key, key sha256 e19993de778056b8...)
21:54:25 [3/6] validating the diskOS UI binary
21:54:27 output squashfs validated (full extraction + boot hook + S97 + manifest + UI hash/mode)
✓ image built: /home/moo/.local/share/diskos-installer/build/diskos_public.bin (100663296 bytes) md5=defcf50ace61ff46f4f94fea9500a6f0
! aborted before flashing (nothing written to the device).
```

Then checked what the image actually contains, rather than trusting the log:

```console
$ unsquashfs -cat .../diskos_public.bin opt/diskos/mq_ui | md5sum
9db5b66c7df3ba39f69c8c58b9dd003b        # == ui/mq_ui
$ unsquashfs -cat .../diskos_public.bin usr/project/diskos-debug.sh | md5sum
6062a37d2755dbd61c97c2dcfc86b503        # == payload/diskos-debug.sh, includes 07e9794
$ unsquashfs -cat .../diskos_public.bin etc/diskos_manifest
SHA256=6140a0fffe59199f03abc1ec8a6178a408560932ce35bfe0e9a4fffdf321afa3
SIZE=5538836
ARCH=mips-le
VARIANT=public
BUILT=2026-12-10T14:54:25Z
```

So `diskos_public.bin` (md5 `defcf50a...`, 96 MiB) is `dev` `7867d07` end to end: current UI, current
debug payload, OTA ON with the stock root key.

## 7. Gotchas worth keeping

- **`--ui ui/mq_ui` is mandatory.** `payload/mq_ui` is the old bundled UI: `md5 c3c602c0...`,
  4,285,004 bytes, dated 2026-10-19. `doctor` advertises it as "the default UI". Flashing without
  `--ui` silently bakes the October binary. This is the same trap recorded in
  [[diskos-flash-dev-82ffa18-2026-11-28]].
- **After any home reorg, `make -C ui/tests clean` first.** Absolute paths are compiled into the C
  test binaries (`-D*_TEST_DIR='"$(TMPABS)/..."'`) and into `CPT_TMP`, and `make` will not rebuild
  them just because the tree moved. A stale binary fails in a way that looks like a code bug.
- **`./diskos-installer install` with a non-tty stdin never blocks and never flashes.** `confirm()`
  returns the default when `sys.stdin.isatty()` is false, so `< /dev/null` is a safe build-only mode.
  There is no `--build-only` flag.
- `git worktree list` still carries a prunable registration at `/home/moo/sessions/2026-10-27-diskos-outseq/baseline`
  (a casualty of the reorg). Harmless, `git worktree prune` clears it.

## What was not verified

- **No flash.** The 20-minute write was not started. `state.json` still records the 2026-11-28
  install (`phase: flash-verified`, `installed_at 2026-11-28T16:35:35Z`).
- **No boot test.** First boot to a usable UI (about 7 min last time), the watchdog hand-off to
  `/opt/diskos/mq_ui`, the USB DAC switch path, and the `serial_stop` guard on hardware are all
  untested today.
- No clean from-scratch LVGL rebuild: the container build was a no-op because the sources and
  objects already agreed. A full rebuild takes far longer than this check and the `src_md5` match
  covers the question it would answer.
- `test_spec_inventory_is_complete_and_exact_on_every_platform` was **not** chased to the bottom. It
  fails on `main` as well, and it is a Windows release-packaging inventory, not flashing.

## References

No external sources were used. Everything came from this machine and the repo: `docs/DEV_WORKFLOW.md`,
`ui/Makefile`, `diskos_installer/ui.py` (`confirm`), `diskos_installer/imagebuild.py` (`_edit_install`,
`etc/diskos_manifest` write), `tools/checkpoint.sh`, and the prior notes
[[diskos-flash-dev-82ffa18-2026-11-28]], [[ingenic-x2000-swb-reboot-to-usb-boot]],
[[fiio-snowsky-disc-diskos-flash-fedora]], [[diskos-build-diskos-bin-image-locally]],
[[diskos-workstream-4-cleanup-dac-standardize-commit-2026-12-06]],
[[home-reorg-code-toolchains-data-media-2026-12-09]].
