---
type: build-log
tags: [diskos, snowsky-disc, cross-build, mips, mq-ui, git, commit, usb-dac, srcswitch, dacinfo, spdx, cleanup]
created: 2026-12-06
last_verified: 2026-12-06
status: current
---

# diskOS Workstream 4 closeout: full cross-build, commit and push

Repo `txtsamu/diskos`, branch `dev`, base commit `df8b802`, new commit `6c48f4d`. This was the last step of the
Workstream 4 series: verify the MIPS cross-build of `mq_ui` still compiles and links after the accumulated changes,
confirm the working tree held only intentional edits, then commit and push to `origin/dev`.

The deeper content of the changes is documented in
[[diskos-flawed-logic-audit-workstream-4-2026-12-05]] and
[[diskos-workstream-4a-ui-usb-route-modes-2026-12-05]]. This note only covers the closeout verification.

## Time estimate

| Step | Time | Kind |
|---|---|---|
| Inspect status, locate cross toolchain | under 1 min | estimate |
| `make -C ui` (incremental: 30 app objects + link) | about 1 min | estimate; not separately timed |
| `git status -s`, stage, commit | under 1 min | estimate |
| `git push origin dev` | a few seconds | measured by observation |

Total: a couple of minutes of agent wall clock. A clean tree builds for much longer because all of LVGL recompiles.

## Request

1. Run `make -C ui` to prove the MIPS cross-build compiles and links cleanly. Do not re-run the Python test suite;
   it had already passed.
2. Run `git status -s` to confirm only intentional changes are present, with no stray untracked build artifacts.
3. Stage everything with `git add -A` and commit to `dev`.
4. Push to `origin/dev`.
5. Report the build artifact size and md5, the short commit hash, and the push output.

## Commands and results

### Cross toolchain

The cross compiler is not on `PATH`. It is injected by `ui/config.mk`:

```
CROSS := /opt/mipsel-n2008-musl-cross/bin/mipsel-linux-musl-
```

`mipsel-linux-musl-gcc --version` reports GCC 11.2.0. If `make` fails with `mipsel-linux-musl-gcc: not found`, check
that `ui/config.mk` still exists before touching `PATH`.

### Build

```bash
make -C ui
```

Exit 0. The link line and post-link steps produced:

```
-rwxr-xr-x. 1 moo moo 5538836 Dec  6 02:36 mq_ui
artifact: mq_ui
md5: 9db5b66c7df3ba39f69c8c58b9dd003b
size: 5538836
built: 2026-12-05T19:36:25Z
cc: mipsel-linux-musl-gcc (GCC) 11.2.0
src_md5: 242d30a36d87ea8a6feb49e1c49be61c
```

Two warnings appeared, both in files this workstream did not modify (pre-existing):

- `ui/ui.c:1694` `-Wmisleading-indentation` (`if(vol < 0) vol = 0; if(vol > VOL_MAX) vol = VOL_MAX;`) and
  `ui/ui.c:102` unused `accent_from`.
- `ui/weather.c:95` `-Wformat-truncation`.

Nothing in the modified `srcswitch`, `dacinfo`, `outroute`, `vbus`, `modes`, `session`, `main`, `usbhid` or
`chargemode` files warned. The build also ran `check-theme` as part of the `mq_ui` target.

### Tree status

`git status -s` before the commit showed exactly 30 modified tracked files plus the two new test files:

```
 M .gitignore
 M comments.md
 M diskos_installer/imagebuild.py
 M diskos_installer/state.py
 M payload/diskos-debug.sh
 M tests/test_image_edits.py
 M tests/test_image_validation.py
 M tests/test_usbdbg_script.py
 M ui/Makefile
 M ui/admit.c
 M ui/bt.c
 M ui/chargemode.c
 M ui/dac_ui.c
 M ui/dacinfo.c
 M ui/dacinfo.h
 M ui/main.c
 M ui/md5.h
 M ui/modes.c
 M ui/outroute.c
 M ui/session.c
 M ui/srcswitch.c
 M ui/srcswitch.h
 M ui/tests/dacinfo_test.c
 M ui/tests/outroute_test.c
 M ui/tests/srcswitch_test.c
 M ui/tests/vbus_test.c
 M ui/ui_round.h
 M ui/usbhid.c
 M ui/usbhid.h
 M ui/vbus.c
?? tests/test_firmware_zip.py
?? tests/test_state.py
```

No stray `mq_ui`, `.o` or `.d` files: `git status --ignored -s` marks them `!!`, so the build outputs are covered by
`.gitignore` and stayed out of the index.

### Commit

```bash
git add -A
git commit -F - <<'EOF'
Clean up repo, standardize checks, fix USB DAC switching
...
EOF
```

```
[dev 6c48f4d] Clean up repo, standardize checks, fix USB DAC switching
 32 files changed, 460 insertions(+), 58 deletions(-)
 create mode 100644 tests/test_firmware_zip.py
 create mode 100644 tests/test_state.py
```

`git rev-parse --short HEAD` returned `6c48f4d`. The chunk of the message the commit records:

- Repo/build cleanup: `.gitignore` additions for agent worktrees and research notes, `ui/Makefile` clean target,
  stale worktrees and branches removed.
- Standardization: `checkpunct` filter fix, new `check-spdx` target plus missing SPDX headers,
  `SRCSWITCH_MODE_*` constants.
- USB DAC: `srcswitch` 10 s settle budget, timeout session reconciliation, re-select rebind; `dacinfo` ALSA
  reconciliation, `ENOBUFS` rate clear and reset; `main.c` Player restart sync.
- Logic fixes: `outroute` refused usbgone try cap, `vbus_plain_charger` fail-safe on unreadable state, `modes`
  `now_nonzero`, `diskos-debug.sh` `serial_on` mkdir, `state.py` non-dict JSON guard, `imagebuild.py` coded
  zip/rootfs errors, plus `comments.md` updates.

### Push

```bash
git push origin dev
```

```
To https://github.com/txtsamu/diskos.git
   df8b802..6c48f4d  dev -> dev
```

Exit 0.

## Gotchas

- **`config.mk`, not `PATH`.** The cross prefix only exists in `ui/config.mk`, which `make -C ui` picks up via
  `-include`. Running the compiler directly from a shell will not find it unless the prefix is added by hand.
- **The build is incremental.** Objects from the earlier sessions were still present, so this run only rebuilt the
  touched app sources and relinked. A `make -C ui clean && make -C ui` is the real clean-build proof, which this
  closeout did not do.
- **Warnings are pre-existing, not new.** `ui.c` and `weather.c` warn, but neither file is in this change set.
- **`mq_ui.debug` is produced too.** The Makefile copies the unstripped binary before stripping. It is ignored
  alongside `mq_ui`.

## Not verified

- Full clean rebuild (`clean` then `make`) was not run, so only the incremental build is confirmed.
- The Python suite (`python3 -m unittest discover -s tests`) was deliberately skipped in this step, per instruction;
  its pass came from the earlier session.
- No on-device flash or runtime test of `mq_ui`. The binary is proven to link, not to behave on hardware.

## References

No external web sources were used in this closeout. The relevant in-repo references:

- [ui/Makefile](../../projects/diskos/diskos/ui/Makefile) for the build, `checkpunct` and `check-spdx` targets.
- [ui/config.mk](../../projects/diskos/diskos/ui/config.mk) for the cross prefix.
