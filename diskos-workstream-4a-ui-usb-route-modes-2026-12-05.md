---
type: build-log
tags: [diskos, snowsky-disc, audit, bugfix, vbus, outroute, modes, usb-audio, usb-dac, timers, lvgl, host-tests]
created: 2026-12-05
last_verified: 2026-12-05
status: current
---

# diskOS Workstream 4A: UI USB / output-route / Working Mode logic audit

Repo `txtsamu/diskos`, branch `dev`, base commit `df8b802`. Scope was three owned C modules and their host
tests: `ui/vbus.c`, `ui/modes.c`, `ui/outroute.c`, `ui/tests/vbus_test.c`, `ui/tests/outroute_test.c`. Rule:
fix only concrete logic bugs, add a regression test where a host harness exists, no source comments, no
commit in the diskOS repo.

This is the narrow follow-up to the broader Workstream 4 pass
([[diskos-flawed-logic-audit-workstream-4-2026-12-05]]). It deliberately reverses that note's `vbus` Bug 1
direction, and it takes the busy-modal ceiling that the earlier pass left at 35 s.

## Time estimate

| Step | Time | Kind |
|---|---|---|
| Read the three modules, both tests, `srcswitch.c` timers and `main.c` `usb_host_attached()` | about 5 min | estimate |
| Audit each named hot spot, confirm or reject against callers | about 6 min | estimate |
| Apply four fixes and extend `vbus_test` | about 3 min | estimate |
| Rebuild, run both suites, prove the unplug test fails on the pre-fix code | about 2 min | measured: `vbus_test` 0.01 s, `outroute_test` 1.51 s |
| Cross-compile `modes.o`, write this note and push | about 4 min | estimate |

Total: about 20 min of agent wall clock. The hand-run commands under *Verification* are what a human repeats.

## Bug 1: `vbus_plain_charger()` treated an empty read as a live host

File `ui/vbus.c:38-50`. A UDC state file that opens but yields no bytes (`fgets` returns NULL, or the first
byte is NUL) left `s[0] == 0`. The pre-fix code marked that port **not plain**:

```c
if(!f){ plain = 0; continue; }
int got = fgets(s, sizeof s, f) != NULL;
fclose(f);
if(!got || strncmp(s, "not attached", 12) != 0) plain = 0;
```

That contradicts `usb_host_attached()` in `ui/main.c:285-296`, which only calls a port host-attached when a
non-empty state is not `not attached`:

```c
if(fgets(s, sizeof s, f)) on = s[0] && strncmp(s, "not attached", 12) != 0;
```

Fix, matching that semantic:

```c
if(!f) continue;
(void)fgets(s, sizeof s, f);
fclose(f);
if(s[0] && strncmp(s, "not attached", 12) != 0) plain = 0;
```

The only caller is the boot charging overlay (`ui/chargemode.c:46` and `:83`). It shows or hides the
"Charging" screen; it does **not** power USB Audio. That path uses `vbus_external_input()`
(`ui/main.c:371`, `ui/srcswitch.c:82`). So an unknown UDC state now means "no data host" in both helpers,
and the overlay appears on a dumb charger instead of being suppressed by a transient empty read. A real host
reports a non-empty state and still suppresses it.

Regression tests in `ui/tests/vbus_test.c`: added a `udc_bytes()` helper so a leading-NUL state can be
written, then checked that an empty file and a NUL-led file are both plain, that `not attached` without a
trailing newline still reads, and that a lone newline is not plain.

## Bug 2: the USB-DAC unplug watchdog retried a refused reroute forever

File `ui/outroute.c:277-295`. `usbgone_tick()` is bounded by `USBGONE_TRIES` (3), but the counter was only
incremented inside the success branch:

```c
if(outroute_pick(OUT_INTERNAL, OUTROUTE_MODE_STAY_PAUSED) == 0){
    if(!g_usbgone_tries++) E->toast("USB DAC disconnected - internal DAC");
}
```

When `outroute_pick()` is refused (`switch_blocked()`, a competing switch), `g_usbgone_tries` stays 0, so
the 1 s watchdog with a 2-miss filter retried roughly every 2 s forever. The give-up branch was unreachable
and nothing told the user to move the route by hand. Fix counts attempts, toasts once, and logs only a
reroute that actually started:

```c
if(!g_usbgone_tries) E->toast("USB DAC disconnected - internal DAC");
g_usbgone_tries++;
if(outroute_pick(OUT_INTERNAL, OUTROUTE_MODE_STAY_PAUSED) == 0){
    fprintf(stderr, "usb audio: DAC gone - back to the internal DAC (paused)\n"); fflush(stderr);
}
```

Regression test `ui/tests/outroute_test.c:555-567` (registered at `:744`): with `switch_blocked()` forced on
every tick, after 20 s there is exactly one disconnect toast, the give-up toast appears, the route stays USB
and not busy, and a second 20 s window adds no toast. Rebuilding that test against the pre-fix block fails
on the one-toast assertion (verified).

## Bug 3: the busy modal's 35 s ceiling was too tight for a USB-DAC rebind

File `ui/modes.c:208`. The modal self-destructs after `lv_tick_elaps(g_busy_t0) >= 35000`. The worst verified
USB DAC exit path is:

- `dac_exit_tick()` timeout at 30 s (`ui/srcswitch.c:106-114`);
- the gadget-gone settle `elapsed(g_dacx.gone_at) < 1500` (`ui/srcswitch.c:117`);
- the follow-on `TX_SETTLE_MS` 3200 ms (`ui/srcswitch.c:49`).

That is about 34.7 s before 100/150 ms timer granularity, inside a 35 s ceiling. The tree contains no
`TX_DAC_SETTLE_MS` (the 10 s constant named in the work request does not exist in this repo or its history),
so the safety cap was set to 45 s, which clears the 30 s exit plus the 3.2 s settle with margin. This is a
safety-margin change, not a reproduced on-device failure; there is no host harness for `modes.c`.

## Bug 4: zero-as-sentinel timestamps

- `ui/modes.c:115,277`: `g_last_switch = now_nonzero(lv_tick_get())`. 0 is the "never switched" sentinel
  used by the 3 s debounce (`g_last_switch && lv_tick_elaps(...) < 3000`); a switch at LVGL tick 0 would
  otherwise disable the guard.
- `ui/modes.c:180` and `:198`: `g_busy_note_t` and `g_busy_hold_until` used hand-rolled 0→1 guards; both
  now use `now_nonzero()`.
- `ui/outroute.c:298,357`: `now_ms() ? now_ms() : 1` called the clock twice, so a tick wrap between the two
  reads could store 0 back into a sentinel field (`g_usbw.seen`, `g_osw.quiet0`). `now_nonzero(now_ms())`
  reads once. Both fields are only seeded after a state transition, so this is defensive; no reachable
  failure was reproduced.

`g_usbw.t0`, `g_osw.t0` and `tm_t.last` are ordinary timestamps, not sentinels; `elapsed(0)` is correct and
they were left alone.

## Audited, no concrete bug

- `out_resume()` (`ui/outroute.c:222-228`): the generation / `have_track` / path guards short-circuit before
  `strcmp`, `g_osw.pos > 0` guards the seek, and `was_playing` is zeroed for `OUTROUTE_MODE_STAY_PAUSED`
  before the first tick. No double resume: every `out_run()` path stops the pick timer first.
- `route_state_save()` (`ui/outroute.c:170-191`): `mkstemp` in the target directory, `fchmod(0600)`, canonical
  one-line format, `rename`, and file removal on any failure. The restore side parses `%19s` into a 20-byte
  buffer (`OUTROUTE_MAC_LEN`), so there is no overflow.
- `player_identity()` (`ui/outroute.c:116-148`): `/proc/<pid>/stat` field 22 (`starttime`) is reached by 19
  `strtok_r` steps from field 3, `comm` uses the last `)`, and exactly one live `mq_player` is required.
- `route_state_dir()` / `outroute_restore()`: lstat + uid + 0700/0600 checks, `O_NOFOLLOW`, canonical line
  comparison, zero-byte rejection. No bug found.

## Verification

From the repo root:

```
make -C ui/tests vbus_test outroute_test
./ui/tests/vbus_test
./ui/tests/outroute_test
```

Observed:

```
PASS (0 failures)
outroute_test: ok
```

`outroute_test` printed 49 `ok` scenarios and exited 0; `vbus_test` exited 0. The cross toolchain build is
also clean:

```
make -C ui modes.o
```

`modes.c` compiles with no warnings. Pre-fix proof: compiling `outroute.c` with the old success-only
`g_usbgone_tries++` against the new `outroute_test.c` exits 1 at
`usb_audio_unplug_gives_up_when_every_try_is_refused` (the disconnect toast count is 0 because every pick
was refused), so the test pins the fix rather than the new behaviour.

## Gotchas

- The Workstream 4 note's Bug 1 wrote that an empty UDC state "could be a live host" and that the caller
  "powers USB Audio on boot". Both claims are wrong: `vbus_plain_charger()` gates only the charging
  overlay, and the boot USB Audio restore uses `vbus_external_input()`. The direction was reversed here and
  the old note carries a pointer to this one.
- `TX_DAC_SETTLE_MS` does not exist in this tree; the settle constant is `TX_SETTLE_MS` (3200 ms). Any
  future arithmetic against a 10 s settle needs re-checking against `ui/srcswitch.c`.
- `modes.c` has no host test target because it pulls in LVGL and the screen tree. Changes there are
  cross-compile-verified only.
- Parallel agents were editing the same working tree during this session: the `usbgone_tick()` and
  `on_switch_event()` bodies changed under the audit. The final tree is the state described above; re-check
  `git diff` before committing.

## What was not verified

- No on-device or flashed-image test. Host tests and a mipsel cross-compile only.
- The 45 s ceiling is a safety margin, not a reproduced failure; the 35 s value was inside the computed
  worst case by roughly 0.3 s before timer granularity.
- No commit was made in the diskOS repo.

## Related

- [[diskos-flawed-logic-audit-workstream-4-2026-12-05]]
- [[diskos-codebase-audit-fixes-2026-11-28]]
- [[diskos-audit-25-categories-dev-2f705ac-2026-11-28]]
