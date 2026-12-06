---
type: build-log
tags: [diskos, snowsky-disc, git, worktrees, cleanup, usb-dac, srcswitch, dacinfo, spdx, host-tests, mips, cross-build, commit, pipewire, cosmic]
created: 2026-12-06
last_verified: 2026-12-06
status: current
---

# diskOS Workstream 4 full session: repo cleanup, USB DAC switching, standardization, commit

Repo `txtsamu/diskos`, branch `dev`, base commit `df8b802`, closeout commit `6c48f4d`, pushed as
`df8b802..6c48f4d` to `origin/dev`. 32 files changed, 460 insertions, 58 deletions.

This note covers the whole 2026-12-05/06 session, not only the final commit. Four workstreams ran in one working
tree: repository and build junk cleanup, Android USB DAC detection and switching fixes, codebase standardization
with guard targets, and a batch of logic bug fixes with regression tests. The last step was the MIPS cross-build,
the commit and the push. A host-side CPU investigation (`cosmic-applet-audio`) sits at the end as a separate
side note.

The deeper reasoning for the audit findings lives in
[[diskos-flawed-logic-audit-workstream-4-2026-12-05]] and
[[diskos-workstream-4a-ui-usb-route-modes-2026-12-05]]. This note is the session record: what was removed, what
changed, how it was verified, and what the commit landed.

## Time estimate

Wall clock for this session was **not instrumented**. The only measured timestamp is the commit itself:
`Sun Dec 6 02:36:36 2026 +0700`. Everything below is a reconstructed estimate, not a stopwatch reading.

| Step | Time | Kind |
|---|---|---|
| Workstream 1: inventory and delete junk, prune worktrees, delete 59 branches | about 15 min | estimate |
| Workstream 2: `srcswitch` / `dacinfo` / `main.c` USB DAC fixes plus tests | about 40 min | estimate |
| Workstream 3: `checkpunct` filter, `check-spdx`, SPDX headers, `SRCSWITCH_MODE_*` sweep | about 20 min | estimate |
| Workstream 4: six logic fixes and their regression tests | about 25 min | estimate |
| Host C tests under ASan/UBSan, Python installer/payload suites, make checks | about 5 min | estimate |
| Incremental MIPS cross-build of `mq_ui` | about 1 min | estimate, not separately timed |
| Stage, commit, push | under 1 min | estimate |
| Host `cosmic-applet-audio` side investigation | about 5 min | estimate |

Total: roughly 2 hours of agent wall clock. A clean `mq_ui` rebuild is much longer because all of LVGL
recompiles; this session only did an incremental build.

## Session at a glance

| Workstream | Theme | Output |
|---|---|---|
| 1 | Repo and build junk | about 846 MB of stale trees removed, 28 dead worktrees pruned, 20 clean worktrees removed, 59 branches deleted |
| 2 | Android USB DAC detect/switch | 10 s DAC settle budget, re-select rebind, session reconciliation, `dacinfo` ALSA reconcile |
| 3 | Standardization and guards | `checkpunct` scoped to owned sources, new `check-spdx`, mode constants |
| 4 | Logic bugs | `outroute`, `vbus`, `modes`, `diskos-debug.sh`, `state.py`, `imagebuild.py` |
| Closeout | Build and ship | `make -C ui` exit 0, commit `6c48f4d`, push to `origin/dev` |

## Workstream 1: repo and build junk cleanup

The tree had accumulated agent debris across many sessions. Removed:

| Path | Size | What it was |
|---|---|---|
| `.claude/worktrees/` | 844 MB | 8 stale agent worktrees |
| `claude-research/` | 80 KB | old research notes, already migrated into `homelab-research` |
| `ui/tests/playadmit_test` | 1.7 MB | orphan test binary with no source in the tree |
| `ui/tests/.tmp/` | not recorded | 47 scratch directories |

Git metadata cleanup, in order:

```bash
git worktree prune
git worktree list
git worktree remove <path>        # 20 clean, fully merged worktrees
git branch --merged dev
git branch -d <branch>            # 59 stale or merged local branches
git branch
```

`git worktree prune` reclaimed 28 worktrees whose directories were already gone. The 20 explicit removals were
clean and merged, so nothing unique was lost. After the branch sweep, `git branch` listed only:

```
* dev
  main
```

Tracked cleanup in the same session:

- `.gitignore` gained `.claude/worktrees/` and `claude-research/`, so neither can be re-added by accident.
- `ui/Makefile` `clean:` dropped the legacy `ipodos-ui` target, which no longer exists.

This is the only part of the session whose inputs cannot be re-inspected: the directories are gone. The sizes and
counts above are the values recorded while the cleanup ran.

## Workstream 2: Android USB DAC detection and switching

The symptom class: the DISC switches to USB DAC, Android re-enumerates slowly, and the UI declares failure at
about 3.2 s even though the gadget comes up later. A second symptom: after `mq_player` restarts, the UI can sit
in USB DAC mode when the hardware is not there.

### `ui/srcswitch.c` and `ui/srcswitch.h`

- Added `TX_DAC_SETTLE_MS` (10,000 ms) for the USB DAC and USB Storage targets only. Other targets keep
  `TX_SETTLE_MS` (3,200 ms) and Bluetooth keeps `TX_BT_SETTLE_MS` (1,800 ms).
- The 500 ms fast settle (`TX_FAST_SETTLE_MS`) still applies, but only for the case that matters: when the
  detected mode already equals the requested target, which on this device means the UAC gadget is bound
  (`uac_bound()` reads `/sys/kernel/config/usb_gadget/uac_demo/UDC`). So a fast, correct switch still completes
  in half a second, while a slow `mq_player` `usb_role` plus `uac_demo` bring-up gets up to 10 s before it is
  called a failure.
- On settle timeout the code now reconciles the session with what was observed:
  `session_set_source_mode(observed)` before toasting "Mode didn't switch". The UI and the session no longer
  disagree about the current source after a failed switch.
- Re-selecting USB DAC while already in USB DAC, with `uac_demo` present, now runs
  `dac_exit_begin(SRCSWITCH_MODE_USB_DAC)`: write `0642 0`, tear the gadget down, wait, then re-bind. That forces
  Android to re-enumerate instead of leaving a half-dead UAC interface.
- Added the `dac_info_reset` hook to `struct srcswitch_env`, called on every DAC exit path and on the re-select
  rebind, so a stale rate or format cannot survive a gadget teardown.

### `ui/main.c`

- Registers `.dac_info_reset = dacinfo_reset` in `g_srcswitch_env`.
- On `ipc_take_reconnected()`, compares `session_source_mode()` with `ui_detect_source_mode()` and, when the
  session is not Local and the two disagree, calls `session_set_source_mode(det)` plus `dacinfo_reset()`. A
  `mq_player` restart therefore cannot leave the UI stuck showing USB DAC while the gadget is gone.
- Replaced a raw `session_source_mode() == 0` with `SRCSWITCH_MODE_LOCAL` in `dacvol_env_usb_ready()`.

### `ui/dacinfo.c`, `ui/dacinfo.h`, `ui/dac_ui.c`

- `dacinfo_reset()` clears the netlink-derived rate, format and seen flag.
- `dacinfo_reconcile(uev, uev_seen, alsa_hz)` is a pure function, which is why it can be tested without netlink:
  no ALSA rate means unknown; a seen uevent with a rate wins; otherwise the ALSA `hw_params` rate is used and the
  format is taken from the uevent only if one was seen.
- `drain()` now zeroes `g_uev.rate_hz` on `ENOBUFS` as well as clearing the seen flag and format. Before, a
  dropped netlink buffer could leave a stale rate behind.
- `dacinfo_get()` reconciles the netlink uevent with the `FIIOUAC2Gadget` ALSA `hw_params` on every poll. This
  recovers the rate if Android's uevent was missed, and clears a stale rate and format when ALSA says `closed`.

## Workstream 3: codebase standardization and guards

### `checkpunct` now checks what the project owns

The old target grepped every `APP_SRCS` and every header, including generated and vendored files, so it could
never be clean. Added a filter:

```
PUNCT_EXCLUDE := $(APP)/font_% $(APP)/i18n_tables.c $(APP)/theme_presets.inc \
                 $(APP)/theme_fonts.h $(APP)/sqlite3% $(APP)/jsmn.h $(APP)/lv_conf.h $(APP)/md5.c
```

### New `check-spdx` target

`check-spdx` walks the owned `.c` and `.h` files and requires `SPDX-License-Identifier:` in the first three
lines. Missing headers were added to `ui/chargemode.c`, `ui/usbhid.c`, `ui/usbhid.h`, `ui/ui_round.h` and
`ui/md5.h`. Vendored files are excluded with the same patterns as `checkpunct`.

### Source-mode constants

Raw `0`/`1`/`2`/`3` checks were replaced with `SRCSWITCH_MODE_*` in `ui/admit.c`, `ui/bt.c`,
`ui/chargemode.c`, `ui/dac_ui.c`, `ui/main.c` and `ui/session.c`. Not every literal was converted
(`ui_detect_source_mode()` still returns `3`/`1`/`0`), so this is a reduction in magic numbers, not their
elimination.

### `comments.md`

All new invariants were written into `comments.md`: the 10 s DAC settle and its 500 ms fast path, the re-select
rebind, the session reconciliation on reconnect and on timeout, and the `dacinfo` reconcile rule. The source files
themselves stay comment-free, which is the house rule for this repo.

## Workstream 4: logic bug fixes

| File | Bug | Fix |
|---|---|---|
| `ui/outroute.c` | `usbgone_tick()` only incremented `g_usbgone_tries` on success, so refused reroutes retried forever and the give-up branch was unreachable | Count every attempt before `outroute_pick()`, toast the disconnect once, log only a reroute that actually started |
| `ui/vbus.c` | An unreadable or empty `/sys/class/udc/*/state` left `plain = 1`, contradicting `usb_host_attached()` | `(void)fgets(...)`; only a non-empty state that is not `not attached` clears `plain`, so unknown means no data host |
| `ui/modes.c` | `g_last_switch = lv_tick_get()` could store 0 at boot, which is also the "never switched" sentinel, bypassing the 3 s debounce | `now_nonzero(lv_tick_get())` at both assignment sites |
| `payload/diskos-debug.sh` | `serial_on()` launched a supervisor without ensuring `$SELF` existed, inviting duplicate untracked supervisors | `mkdir -p "$SELF"` with an error return before the supervisor launch |
| `diskos_installer/state.py` | Valid JSON that was not an object (for example a list or a string) was returned as-is and then used as a dict | `load()` returns `{"_corrupt": True}` for a non-dict document |
| `diskos_installer/imagebuild.py` | Corrupt, encrypted or colliding zip members and rootfs filesystem errors escaped as raw exceptions with no code | `extract_stock_rootfs()` raises `BuildError(..., code="E202")`; `edit_image()` raises `E233` for corrupt or crafted rootfs errors |

Regression tests added or extended:

- `ui/tests/srcswitch_test.c`: DAC settle budget, timeout reconciliation, re-select rebind.
- `ui/tests/dacinfo_test.c`: `dacinfo_reconcile()` truth table and reset behaviour.
- `ui/tests/vbus_test.c`: empty and NUL-led UDC state, no trailing newline, lone newline.
- `ui/tests/outroute_test.c`: refused attempts stop at `USBGONE_TRIES` with one toast.
- `tests/test_usbdbg_script.py`: `serial_on()` creates `$SELF`.
- `tests/test_state.py`: non-dict JSON becomes `_corrupt`.
- `tests/test_firmware_zip.py`: damaged, conflicting and encrypted zip members are refused with `E202`.
- `tests/test_image_edits.py` and `tests/test_image_validation.py`: extend the coded-error coverage.

The commit also lands the previously uncommitted Workstream 4A changes, because 4A deliberately made no commit:
the `vbus` direction reversal, the 45 s busy-modal ceiling, and the `now_nonzero()` calls in `outroute.c`. A
reader comparing `df8b802..6c48f4d` sees all of Workstream 4, not just this session's edits.

## Verification

All commands were run from the `diskos` repo root.

### Guard targets

```bash
make -C ui check-theme checkpunct check-spdx
```

Observed on 2026-12-06, and re-run while writing this note:

```
checkpunct: clean
check-spdx: clean
```

`check-theme` is silent on success. Exit 0. PASS.

### Host C tests under ASan/UBSan

```bash
make -C ui/tests
```

All host C test binaries built and passed. PASS. The two Python harnesses that live beside them also passed:

```bash
python3 -I ui/tests/gadget_list_test.py
python3 -I ui/tests/outseq_guard_test.py
```

### Installer and payload tests

```bash
python3 -m unittest tests/test_state.py tests/test_firmware_zip.py
cd tests && PYTHONPATH=..:. python3 -m unittest test_image_edits test_image_validation
```

PASS. The `PYTHONPATH=..:.` prefix and the `cd tests` are required because `test_image_validation` imports
`test_image_edits` as a top-level module.

### MIPS cross-build

```bash
make -C ui
```

Exit 0. The cross compiler comes from `ui/config.mk` (`/opt/mipsel-n2008-musl-cross/bin/mipsel-linux-musl-`,
GCC 11.2.0), not from `PATH`. Artifact:

```
-rwxr-xr-x. 1 moo moo 5538836 Dec  6 02:36 mq_ui
md5: 9db5b66c7df3ba39f69c8c58b9dd003b
size: 5538836
```

Two warnings appeared, both in files this session did not modify: `ui/ui.c` (`-Wmisleading-indentation` at 1694,
unused `accent_from` at 102) and `ui/weather.c:95` (`-Wformat-truncation`). None of the touched modules warned.

## Commit and push

`git status -s` before staging showed 30 modified tracked files and 2 new test files, with no stray `mq_ui` or
object files (build outputs are ignored). Then:

```bash
git add -A
git commit -F - <<'EOF'
Clean up repo, standardize checks, fix USB DAC switching
...
EOF
git push origin dev
```

Observed:

```
[dev 6c48f4d] Clean up repo, standardize checks, fix USB DAC switching
 32 files changed, 460 insertions(+), 58 deletions(-)
 create mode 100644 tests/test_firmware_zip.py
 create mode 100644 tests/test_state.py
```

```
To https://github.com/txtsamu/diskos.git
   df8b802..6c48f4d  dev -> dev
```

The commit message is grouped by workstream: repo and build cleanup, codebase standardization, Android USB DAC
detection and switching, logic bug fixes, plus a `comments.md` line.

## Side investigation: host `cosmic-applet-audio` spinning at 14.7% CPU

Unrelated to diskOS, but it happened while the build was running, so it is recorded here.

First ruled out the obvious: no leftover `diskos`, `opencode` or test processes were alive. The load was
`cosmic-applet-audio` (PID 11322) at about 14.7% CPU. It was busy-spinning because
`pipewire-pulse.service` was `inactive (dead)` after `pipewire.service` had restarted (`restart counter 2`). The
applet polls the PulseAudio compatibility socket and never backs off when it is missing.

Fix:

```bash
systemctl --user start pipewire-pulse.service
kill 11322
```

CPU returned to normal after the applet respawned against a live socket.

**Caveat:** this used `start`, not `enable`. If `pipewire-pulse` is not wanted at every login, the dead socket
can come back after the next `pipewire` restart and the applet will spin again. The reason `pipewire.service`
restarted in the first place was not investigated.

## Gotchas

- **The 4A note's `TX_DAC_SETTLE_MS` claim is now stale.** [[diskos-workstream-4a-ui-usb-route-modes-2026-12-05]]
  says the constant "does not exist in this tree". It did not exist on 2026-12-05; this session added it as
  10,000 ms in `ui/srcswitch.c:50`. Read that note as a snapshot, not current code.
- **The fast path is detection-gated.** 500 ms only applies once `ui_detect_source_mode()` already returns the
  target. A bound gadget settles fast; a gadget still coming up waits up to 10 s. Do not assume every USB DAC
  switch is now slow.
- **`dacinfo_reset()` is not unconditional on reconnect.** `main.c` only resets when the session mode is not
  Local and differs from detection. A reconnect while Local leaves the netlink cache alone on purpose.
- **The cleanup is irreversible and unrepeatable.** The 844 MB figure, the 47 scratch dirs and the 59 branches
  are session records. Nothing is left to re-measure.
- **`.gitignore` does not delete.** Adding `.claude/worktrees/` and `claude-research/` only stops them being
  tracked again; the disk reclaim came from the explicit `rm` and `git worktree remove`.
- **Guard targets are pattern-based.** A new generated file must be added to `PUNCT_EXCLUDE` / `SPDX_EXCLUDE`, or
  both checks will start failing on code nobody wrote.
- **`git status -s` hid nothing, but it is easy to misread.** 30 modified plus 2 untracked test files is the
  correct pre-commit shape; `git status --ignored -s` marks `mq_ui`, `.o` and `.d` with `!!`.
- **The cross toolchain is in `config.mk`.** Running `mipsel-linux-musl-gcc` from a shell fails unless the prefix
  is added by hand.

## What was not verified

- A full clean rebuild was run after the continuation commit (23.7 s, see the post-closeout section below). Only
  on-device behaviour remains unverified.
- No flash and no on-device USB DAC test. The 10 s settle, the re-select rebind and the reconnect reconciliation
  are host-test and compile verified, not behaviour verified against a real Android phone.
- `modes.c` has no host harness, so the `now_nonzero()` change there is compile-verified only.
- The `cosmic-applet-audio` fix was not re-checked after a reboot, and `pipewire-pulse` was not enabled.

## Post-closeout continuation (2026-12-06)

The closeout was not the end of the session. Another commit landed on `dev` between the closeout and the final
push (a parallel workstream, not this one), and one documentation commit followed:

- `07e9794` Guard serial_stop fuser against nodes that are not serial ports
- `f67fc9b` Refresh comments.md dacinfo anchors and entry counts

`f67fc9b` fixes three documentation defects the closeout left behind: the `ui/dacinfo.h` section still anchored
`L24` at the old `dacinfo_get()` declaration (that line is now `dacinfo_reset()`), `ui/dacinfo.c` still described
the removed `if(!g_uev_seen) s.rate_hz = alsa_rate();` line, and the index counts for six files were stale. The
new entries document `dacinfo_reset()`, `dacinfo_reconcile()` and the ALSA-read-on-every-call behaviour in
`dacinfo_get()`. Pushed as `07e9794..f67fc9b`.

A clean cross-build replaced the incremental one:

```
$ rm -f ui/*.o && time make -C ui
real 0m23.667s
artifact: mq_ui
md5: 9db5b66c7df3ba39f69c8c58b9dd003b
size: 5538836
cc: mipsel-linux-musl-gcc (GCC) 11.2.0
```

The Python suite was run per module (`python3 -m unittest discover -s tests -p test_X.py`) because a single
`discover` process was repeatedly killed by server restarts. All 33 modules were covered. Four failure groups
reproduce unchanged at the base commit `df8b802` in a throwaway worktree, so they are environmental and not caused
by this work:

| Module | Result | Cause |
|---|---|---|
| `test_gui_theme` | 3 errors | `ModuleNotFoundError: tkinter` (host Python 3.14 without Tk) |
| `test_windows_driver_setup` | 4 errors | same missing `tkinter` |
| `test_usbboot_transport` | 2 failures | compiled mock exits with SIGSEGV (`returncode -11`) on `case=4` |
| `test_windows_cli` | 1 failure | release spec inventory differs from the built vendor tree |

Verified clean on the final tree: `make -C ui check-theme checkpunct check-spdx` (exit 0, `checkpunct: clean`,
`check-spdx: clean`), `make -C ui/tests` (exit 0, all host C tests), `gadget_list_test.py` (PASS),
`outseq_guard_test.py` (5 tests OK).

## Related

- [[diskos-flawed-logic-audit-workstream-4-2026-12-05]]
- [[diskos-workstream-4a-ui-usb-route-modes-2026-12-05]]
- [[diskos-codebase-audit-fixes-2026-11-28]]
- [[diskos-audit-25-categories-dev-2f705ac-2026-11-28]]
- [[diskos-usb-debug-source-menu-serial-no-ethernet-2026-11-10]]

## References

No external web sources were recorded for this session. The primary references are in the repo:

- [ui/srcswitch.c](../projects/diskos/diskos/ui/srcswitch.c) for the settle budget, the `uac_bound()` fast path and
  the re-select rebind.
- [ui/dacinfo.c](../projects/diskos/diskos/ui/dacinfo.c) for `dacinfo_reconcile()`, `dacinfo_reset()` and the
  ALSA lookup.
- [ui/Makefile](../projects/diskos/diskos/ui/Makefile) for `checkpunct`, `check-spdx` and the `clean:` target.
- [diskos_installer/imagebuild.py](../projects/diskos/diskos/diskos_installer/imagebuild.py) for the `E202` /
  `E233` error codes.
