---
type: build-log
tags: [diskos, snowsky-disc, audit, bugfix, vbus, outroute, modes, usb-dac, plain-charger, timers, lvgl, host-tests]
created: 2026-12-05
last_verified: 2026-12-05
status: current
---

# diskOS Workstream 4: flawed-logic audit and three verified fixes

Repo `txtsamu/diskos`, branch `dev`, base commit `df8b802`. The workstream was a targeted logic audit of a set of
owned files: `ui/vbus.c`, `ui/modes.c`, `ui/outroute.c`, the payload scripts, and the installer's `state.py` /
`imagebuild.py`. The rule was to fix only concrete, reproducible bugs, add a regression test for each, and not to
copy speculative refactors into the tree.

Three bugs were verified and fixed. Everything else that looked suspicious either could not happen on this device
or was already fixed before this session.

## Time estimate

| Step | Time | Kind |
|---|---|---|
| Read the owned sources and tests, run the baseline suites | about 4 min | estimate |
| Audit candidates against git history (`git log -L`) | about 3 min | estimate |
| Write the three fixes and their regression tests | about 4 min | estimate |
| Cross-compile `modes.o`, rebuild `vbus_test` / `outroute_test`, run all suites | about 1 min | measured: `vbus_test` 0.010 s, `outroute_test` 1.518 s, payload+installer 11.621 s |
| Prove the new tests fail on the pre-fix code | about 1 min | measured |
| Write this note and push | about 3 min | estimate |

Total: about 15 min of agent wall clock. The hand-run re-verification commands below are what a human would repeat.

## Bug 1: `vbus_plain_charger()` failed open on an unreadable UDC state

> **Reversed later the same day.** Workstream 4A changed this to treat an empty/unreadable UDC state as "no
> attached host", matching `usb_host_attached()` in `ui/main.c`. The caller analysis below is wrong:
> `vbus_plain_charger()` only gates the charging overlay and does not power USB Audio on (that path uses
> `vbus_external_input()`). See
> [[diskos-workstream-4a-ui-usb-route-modes-2026-12-05]] for the current behaviour and tests.

File `ui/vbus.c:40-46`. The function treats "plain charger" as "every UDC state file says `not attached`". Two
error paths skipped the state entirely:

```c
if(!f) continue;
if(fgets(s, sizeof s, f) && strncmp(s, "not attached", 12) != 0) plain = 0;
```

A UDC state file that exists but cannot be opened, or can be opened but returns no bytes, left `plain` at 1. The
caller uses this as "the port has no external power, so it is safe to power USB Audio on boot". Failing open there
is the wrong direction: an empty or unreadable state could be a live host.

Fix: fail closed. An unopenable file or a failed `fgets` marks the port not plain:

```c
if(!f){ plain = 0; continue; }
int got = fgets(s, sizeof s, f) != NULL;
fclose(f);
if(!got || strncmp(s, "not attached", 12) != 0) plain = 0;
```

Regression test `ui/tests/vbus_test.c:43-48`: an empty state file (`udc("c_state", NULL)`) must return 0, a state
with no trailing newline must still read as plain, and a lone newline must return 0. The pre-fix binary fails the
first assertion:

```
FAIL: an empty UDC state is unreadable, not a plain charger
FAIL (1 failures)
```

The no-UDC-at-all case still returns 1 (plain). That is deliberate and already covered by the older test, so it was
not changed.

## Bug 2: the USB-DAC unplug watchdog could retry forever

File `ui/outroute.c:283-293`. `usbgone_tick()` is meant to give up after `USBGONE_TRIES` (3) attempts and tell the
user to pick the internal DAC manually. But the counter was only incremented inside the success branch:

```c
if(outroute_pick(OUT_INTERNAL, OUTROUTE_MODE_STAY_PAUSED) == 0){
    if(!g_usbgone_tries++) E->toast("USB DAC disconnected - internal DAC");
}
```

When `outroute_pick` fails (player busy, `switch_blocked()`, a competing switch), `g_usbgone_tries` stayed 0. The
watchdog runs every 1 s and needs two misses, so it retried every ~2 s indefinitely, re-showing "USB DAC
disconnected" each time, and the "Couldn't leave the USB DAC" branch was unreachable. The DAC being physically gone
is the trigger; the retry bound has to count attempts, not successes.

Fix: increment before the attempt, toast the disconnect once, and only log the successful reroute:

```c
if(!g_usbgone_tries) E->toast("USB DAC disconnected - internal DAC");
g_usbgone_tries++;
if(outroute_pick(OUT_INTERNAL, OUTROUTE_MODE_STAY_PAUSED) == 0){
    fprintf(stderr, "usb audio: DAC gone - back to the internal DAC (paused)\n"); fflush(stderr);
}
```

Regression test `ui/tests/outroute_test.c:555-567`, a fake clock with `switch_blocked()` forced on every tick: after
20 s there must be exactly one "USB DAC disconnected" toast, the give-up toast must appear, the route must still be
USB and not busy, and a second 20 s window must add no toast. The pre-fix code fails the one-toast assertion because
it re-toasts every retry.

## Bug 3: `g_last_switch` used 0 both as a timestamp and as "never switched"

File `ui/modes.c:115` and `ui/modes.c:280`. The variable is a debounce timestamp, and two guards treat 0 as "no
switch yet":

```c
if(srcswitch_status().state != SRCSWITCH_STATE_IDLE ||
   (g_last_switch && lv_tick_elaps(g_last_switch) < 3000)) { ui_toast("Switching..."); return; }
```

The assignments were raw `lv_tick_get()`. LVGL's tick starts at 0, so a switch started in the first millisecond
after boot would store 0 and silently disable the 3 s guard, allowing a second switch request through. The repo has
`now_nonzero()` in `ui/now.h` for exactly this. Fix: `#include "now.h"` and assign
`g_last_switch = now_nonzero(lv_tick_get())` at both sites. The declaration stays 0, which is the intended "never
switched" sentinel.

There is no host harness for `modes.c` (it pulls in LVGL and the whole screen tree), so this one has no unit test.
It cross-compiles clean into `modes.o`; the change is two assignments plus one include.

## Audited and deliberately left alone

- `ui/outroute.c` `g_usbw.seen` and `g_osw.quiet0`: both are only seeded on a state transition that cannot occur at
  LVGL tick 0 in practice (the USB route needs a user action or boot restore, and `quiet0` needs a playing-to-idle
  transition). The guard was not rewritten because no reachable failure was demonstrated.
- `ui/modes.c` busy-modal 35 s ceiling: `srcswitch` emits `SRCSWITCH_EV_SETTLE_RESTART` when the DAC exit hands over
  to the follow-on switch (`ui/srcswitch.c:62`), and the modal is already refreshed by the event path. No failure was
  reproduced, so the timeout was not changed.
- `payload/diskos-debug.sh`: reviewed the configfs build/teardown, `serial_alive` PID reuse check via `/proc/<pid>/cmdline`,
  and the two bounded retry loops. No verified bug. The `for _g in uac_demo storage_demo adb_demo; do` gadget loop is
  untouched and `gadget_list_test.py` still matches it against `ui/main.c`.
- `payload/S99usbserial`: three tries, exit 2 stops retries, detached subshell. No bug.
- `diskos_installer/state.py`: every handle uses `with`; the bad-magic `os.unlink()` at `state.py:253` runs after the
  `with open(dst + ".tmp", "rb")` block closes, so the Windows unlink-while-open problem is not present (it was
  fixed earlier in `24a08e5`).
- `diskos_installer/imagebuild.py`: the `os.unlink(partial)` at `imagebuild.py:1285` runs in the `except` after the
  `with open(partial, "r+b")` block has closed (or before it opened). The rest of the writes use context managers.
  No bug.

## Verification

Cross-compile and host tests, from the repo root:

```
make -C ui modes.o
make -C ui/tests vbus_test outroute_test
./ui/tests/vbus_test
./ui/tests/outroute_test
```

Observed:

```
PASS (0 failures)
outroute_test: ok
```

Payload and installer suites:

```
python3 -m unittest tests/test_usbdbg_script.py
python3 -I ui/tests/gadget_list_test.py
cd tests && PYTHONPATH=..:. python3 -m unittest \
  test_windows_flash test_image_edits test_image_validation \
  test_sd_guards test_ota_option test_windows_build
```

Observed:

```
Ran 23 tests in 2.678s
OK
PASS stock gadget names match: uac_demo storage_demo adb_demo
COMPLETE gadget_list_test.py
Ran 67 tests in 8.818s
OK (skipped=11)
```

Optional prefix that matters here: the installer tests need `PYTHONPATH=..:.` when run from `tests/`, and
`test_image_validation` imports `test_image_edits` as a top-level module, so run them from inside `tests/`, not from
the repo root.

Pre-fix proof: rebuilding the two C tests against `git show HEAD:ui/vbus.c` and `git show HEAD:ui/outroute.c` fails
the new assertions (`an empty UDC state is unreadable...`, `usb_audio_unplug_gives_up_when_every_try_is_refused`),
so the tests are genuine regression tests rather than tests written to the new behaviour.

## What was not verified

- No on-device or flashed-image test. This was a host and cross-compile audit only.
- `modes.c` has no test, so the `now_nonzero` change is compile-verified, not behaviour-verified.
- The working tree also held uncommitted changes from other parallel agents in `ui/admit.c`, `ui/bt.c`,
  `ui/chargemode.c`, `ui/dacinfo.*`, `ui/session.c`, `ui/usbhid.*`, `ui/Makefile` and `.gitignore`. Those were not
  touched or staged, and no commit was made in the diskOS repo for this workstream.

## Related

- [[diskos-audit-25-categories-dev-2f705ac-2026-11-28]]
- [[diskos-codebase-audit-fixes-2026-11-28]]
- [[diskos-usb-debug-source-menu-serial-no-ethernet-2026-11-10]]
