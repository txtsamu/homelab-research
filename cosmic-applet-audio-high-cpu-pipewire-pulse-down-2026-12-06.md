---
type: troubleshooting
tags: [cosmic, fedora, pipewire, pipewire-pulse, audio, cpu, iced, systemd, wayland, malloc_trim]
created: 2026-12-06
last_verified: 2026-12-06
status: current
---

# cosmic-applet-audio at 100% CPU after pipewire-pulse was killed (Fedora 44, COSMIC 1.12)

## Time estimate

| Step | Time | Basis |
|---|---|---|
| `dnf reinstall` of the COSMIC set (earlier transaction 217) | 5 s | measured, `dnf history` begin 05:50:16, end 05:50:21 |
| Version and update verification | under 1 min | estimate |
| CPU investigation (ps, stacks, strace, journals) | about 18 min | measured from log timestamps, 02:50 to 03:08 |
| Write-up | about 10 min | estimate |

Total active work in this session was roughly 30 minutes, spread over several harness restarts.

## Summary

`cosmic-applet-audio` was burning about 100% of one core. The CPU was not in audio decoding or in the GPU compositor. It was in `iced_winit::update`, which calls `malloc_trim(0)` on every processed message, and the applet was waking about 125 times per second because `pipewire-pulse.service` was dead. Each wake trimmed a fragmented heap, producing roughly 200,000 `madvise` syscalls per second.

The trigger was a mass SIGKILL of the user session at 02:50:58 (the same event the harness reported as a server restart). `pipewire.service` auto-restarted. `pipewire-pulse.service` did not, and the applet kept polling the missing PulseAudio compatibility layer with no backoff. Starting `pipewire-pulse` and restarting the applet returned it to 0.1% CPU.

This is the same failure mode recorded in the side note of [[diskos-workstream-4-cleanup-dac-standardize-commit-2026-12-06]]: the applet polls the PulseAudio socket and never backs off when the server is missing.

## Environment

- Fedora 44 Workstation, COSMIC session on Wayland.
- COSMIC 1.12.0-2.fc44 (`cosmic-applets`, `cosmic-panel`, `cosmic-session`), 28 COSMIC RPMs installed.
- PipeWire 1.6.12, WirePlumber as session manager.
- Not a VM (`systemd-detect-virt` returned `none`), so the virtualized-GPU CPU reports do not apply here.

## Part 1: reinstall verification

The original request was to reinstall COSMIC to the latest stable. That had already happened in a prior session, transaction 217, and it completed cleanly.

```bash
dnf history info 217 | head -12
```

```text
Transaction ID : 217
Begin time     : 2026-12-05 05:50:16
End time       : 2026-12-05 05:50:21
Status         : Ok
Description    : dnf -y --refresh reinstall cosmic-config-fedora cutecosmic-qt6 ...
Packages altered: 56 (Reinstall)
```

All 56 altered packages were reinstalls. The COSMIC packages resolved to 1.12.0-2.fc44. `dnf check-update --refresh` reported no COSMIC updates, and 1.12 is the current upstream stable release, so there was nothing left to upgrade or reinstall.

```bash
rpm -q cosmic-applets cosmic-panel cosmic-session
# cosmic-applets-1.12.0-2.fc44.x86_64
# cosmic-panel-1.12.0-2.fc44.x86_64
# cosmic-session-1.12.0-2.fc44.x86_64

dnf check-update --refresh | grep -i cosmic || echo NO_COSMIC_UPDATES_PENDING
# NO_COSMIC_UPDATES_PENDING
```

Reinstalling again would not have changed anything. The CPU problem below is a runtime failure mode, not a damaged package.

## Part 2: the high-CPU investigation

### Symptom

```bash
ps -eo pid,ppid,pcpu,pmem,etime,stat,cmd --sort=-pcpu | grep -i cosmic
```

```text
  53493   15335 15.0  0.0  22:00 Rl+  cosmic-applet-audio
```

The parent was `cosmic-panel` (PID 15335). Thread view showed one thread at 99.5% of a core while the rest of the tokio workers were mostly parked:

```bash
top -H -b -n1 -p 53493 | tail -n +7 | head -5
```

```text
  53493 moo 20 0 2438988 30504 22240 R 99.5 0.0 2:36.33 cosmic-+
  53566 moo 20 0 2438988 30504 22240 R 14.9 0.0 0:19.28 tokio-r+
```

The process was in state `R`, and `/proc/<pid>/syscall` returned `running`, not a blocking syscall. `wchan` was `0`. So the main thread was spinning in user space.

### What it was actually doing

`eu-stack` on the main thread:

```text
#0  __madvise
#1  malloc_trim
#2  iced_winit::update::<...cosmic_applet_audio::Audio...>
#3  iced_winit::run_instance
...
#8  cosmic_applet_audio::run
```

Eight consecutive samples all landed in `malloc_trim` or `madvise`, called from `iced_winit::update`. The applet was not stuck in an audio call. It was processing messages as fast as the loop could go, and each `update` performed `malloc_trim(0)`.

`strace -f -c -p <pid>` for about 2 seconds made the scale clear:

```text
% time     seconds  usecs/call     calls    errors syscall
------ ----------- ----------- --------- --------- ----------------
 58.10    4.970598         966      5144       235 futex
 30.30    2.592710       10370       250           epoll_pwait
  7.60    0.650088           1    394007           madvise
  3.37    0.288179       72044         4           epoll_wait
  0.54    0.046531           3     14855           write
...
                                     253           timerfd_settime
```

394,007 `madvise` calls in roughly 2 seconds. That is the cost. The `timerfd_settime` and `epoll_pwait` counts are both around 125 per second, so the event loop was waking every ~8 ms. Each wake ran `update`, which trimmed the heap and madvised thousands of freed chunks.

### What it was not

- Not audio work. `wpctl status` showed no active streams, only devices and sinks.
- Not the compositor. `cosmic-comp` was at 0.3% while the applet spun.
- Not a VM/GPU-acceleration issue. This host is bare metal with `amdgpu`; the VM reports in the references do not match.
- Not a package problem. 1.12.0 was intact and current.

### Root cause timeline

The user journal shows a mass SIGKILL of the session at 02:50:58:

```text
Dec 06 02:50:58 wireplumber.service: Main process exited, code=killed, status=9/KILL
Dec 06 02:50:58 pipewire.service: Main process exited, code=killed, status=9/KILL
Dec 06 02:50:58 pipewire-pulse.service: Main process exited, code=killed, status=9/KILL
Dec 06 02:50:58 pipewire.service: Scheduled restart job, restart counter is at 1
Dec 06 02:50:58 Started pipewire.service
```

`pipewire.service` came back immediately. `pipewire-pulse.service` had no scheduled restart job and stayed down. At 02:53 the state was:

```bash
systemctl --user is-active pipewire pipewire-pulse wireplumber
# active
# inactive
# active
```

That is the window in which the applet spun. `pipewire-pulse` was started again at 03:04:47. After that, a respawned applet sat at 0.1% CPU.

The controlled comparison matters:

| Time | pipewire-pulse | Applet instance | CPU |
|---|---|---|---|
| 02:31 to 02:55 | down from 02:50:58 | PID 53493, then respawn 117032 | 15% to 109%, spinning |
| 03:04:47 onward | active | respawn 142073 | 0.1%, idle |

Killing the applet while `pipewire-pulse` was still down did not help. The panel respawned it and it spun again (PID 117032 reached 109%). Killing it after `pipewire-pulse` was back produced an idle applet. So the applet restart is only half the fix; the missing audio server is the actual trigger.

The systemd unit is socket-activated and does have `Restart=on-failure`, but the mass kill was treated as a session stop, so no restart was scheduled. The socket stayed active, and nothing forced the service back until it was started at 03:04:47.

## Fix

Check the three audio units first. If `pipewire-pulse` is not active, start it, then restart the applet so the panel spawns a fresh one.

```bash
systemctl --user is-active pipewire pipewire-pulse wireplumber
systemctl --user start pipewire-pulse.service
pkill -f '^cosmic-applet-audio'
```

The panel respawns applets automatically, so `pkill` is enough. Verify:

```bash
ps -o pid,pcpu,etime,stat,cmd -p "$(pgrep -f '^cosmic-applet-audio' | head -1)"
```

Expected after the fix: about 0.1% CPU and a small CPU time counter, not 100% of a core.

If the whole audio stack looks unhealthy, restart it in order:

```bash
systemctl --user restart pipewire wireplumber pipewire-pulse
systemctl --user is-active pipewire wireplumber pipewire-pulse
```

## Gotchas

- `pgrep -x cosmic-applet-audio` returns nothing because the process name is longer than 15 characters. Use `pgrep -f '^cosmic-applet-audio'`.
- Killing the applet alone is not a fix while `pipewire-pulse` is down. The panel respawns it and it spins again.
- The hot spot is `malloc_trim`/`madvise`, not the audio path. A profile that only looks at audio or PipeWire CPU will miss this.
- `pipewire.service` restarting cleanly does not imply `pipewire-pulse.service` did. Check all three units.
- Do not reinstall the COSMIC packages for this. 1.12.0 was current and the RPMs were intact.

## What was not verified

- The exact retry loop and backoff point in libcosmic or `cosmic-settings-daemon` could not be read from the installed binaries (no debuginfo, user-space stack only). The correlation with `pipewire-pulse` and the matching prior note are strong, but the precise code path is inferred.
- Whether a later COSMIC release adds backoff. 1.12.0 was the newest available at the time.
- Whether other applets (network, bluetooth) have the same no-backoff behavior with a missing backend.
- The origin of the mass SIGKILL is inferred from the harness restart messages and the journal batch, not proven from a single log line.

## References

- [COSMIC 1.12 released (9to5Linux)](https://9to5linux.com/cosmic-1-12-desktop-environment-released-with-cosmic-theme-constellations)
- [pop-os/cosmic-epoch issue 1265, high CPU in a virtualized environment](https://github.com/pop-os/cosmic-epoch/issues/1265)
- [iced-rs/iced issue 2558, high CPU on Wayland from redraw events](https://github.com/iced-rs/iced/issues/2558)
- [rust-windowing/winit issue 3933, constant RedrawRequested on Wayland](https://github.com/rust-windowing/winit/issues/3933)
- [cosmic-applets 1.12.0 audio applet source](https://github.com/pop-os/cosmic-applets/blob/epoch-1.12.0/cosmic-applet-audio/src/lib.rs)
- [libcosmic rectangle tracker subscription source](https://github.com/pop-os/libcosmic/blob/master/src/widget/rectangle_tracker/subscription.rs)

## Related

- [[cosmic-volume-keys-dead-cosmic-settings-daemon-noactivesink-2026-12-04]]
- [[diskos-workstream-4-cleanup-dac-standardize-commit-2026-12-06]]
- [[fedora-43-to-44-cosmic-upgrade-2026-11-30]]
