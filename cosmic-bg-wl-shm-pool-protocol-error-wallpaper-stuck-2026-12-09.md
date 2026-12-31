---
type: troubleshooting
tags: [cosmic-desktop, cosmic-bg, cosmic-session, fedora, wayland, wallpaper, wl_shm, journald, oom, system76]
created: 2026-12-09
last_verified: 2026-12-31
status: current
---

# COSMIC wallpaper won't change: `cosmic-bg` stuck in a wl_shm_pool protocol-error loop

On Fedora 44 with COSMIC 1.12, "set as wallpaper" did nothing: the image was stored in the config, but the desktop never showed it. The cause was not the image and not the settings app. `cosmic-bg` (the wallpaper daemon) had received a fatal Wayland protocol error (`wl_shm_pool: error 2: invalid wl_shm_pool size`) and instead of exiting, it sat in a loop printing `Protocol error 2 on object wl_shm_pool@N` to stderr. Its Wayland connection was dead, so no wallpaper could be drawn regardless of what was picked. Killing the process (it is respawned automatically) fixed it instantly.

This is a known upstream bug, not a local misconfiguration. See the references at the bottom.

## Time estimate

Total wall clock in the session: **about 12 minutes**, from the first diagnostic command (20:58) to the final verified state (21:10).

| Step | Time | Kind |
|---|---|---|
| Read config, confirm image is valid (PNG 1920x1080, 3.9 MiB) | < 1 min | measured |
| Find the journal flood, quantify it (150,100 lines) | ~3 min | measured (timestamps in journal) |
| Identify which process was writing the flood | ~4 min | measured (strace + pipe inode mapping) |
| Restart `cosmic-bg`, confirm respawn + clean state | ~1 min | measured |
| Reproduce a wallpaper change end to end (test image, then restore) | ~2 min | measured (3 s settle per write) |
| Apply `rotation_frequency: 0` mitigation and re-verify | ~1 min | measured |

## Symptom

User report: an image (`~/Pictures/ado-1920.png`, 1920x1080 PNG) could not be set as the wallpaper. The Settings wallpaper picker accepted it, the config files contained the path, but the desktop kept showing something else.

## Environment

- Fedora 44 Workstation, COSMIC desktop on Wayland (`XDG_CURRENT_DESKTOP=COSMIC`, `XDG_SESSION_TYPE=wayland`)
- `cosmic-bg-1.12.0-2.fc44`, `cosmic-settings-1.12.0-2.fc44`, `xdg-desktop-portal-cosmic-1.12.0-2.fc44`
- Single output `DP-2` (card1, AMD Navi 32), 2560x1440 at scale 1.15 → logical 2226x1252, fractional scale 138
- Session started by `cosmic-session` (PID parent), `cosmic-bg` runs inside `cosmic-bg.scope`, not a `.service`

## What was ruled out first

- The image is fine: `file` and `identify` both read it happily.
  ```
  /home/moo/Pictures/ado-1920.png: PNG image data, 1920 x 1080, 8-bit/color RGB, non-interlaced
  /home/moo/Pictures/ado-1920.png PNG 1920x1080 1920x1080+0+0 8-bit sRGB 3.92034MiB
  ```
- File permissions are normal (`-rw-r--r-- moo moo`), the file is not on a weird mount.
- The wallpaper config already pointed at the image, in all three places COSMIC keeps it:
  ```
  ~/.config/cosmic/com.system76.CosmicBackground/v1/all        (shared/seed)
  ~/.config/cosmic/com.system76.CosmicBackground.Dark/v1/all   (used, theme is dark)
  ~/.config/cosmic/com.system76.CosmicBackground.Light/v1/all
  ```
  Each contained `source: Path("/home/moo/Pictures/ado-1920.png")`, `filter_by_theme: true`, `scaling_mode: Zoom`.
- The picker had also recorded it as a custom image:
  ```
  $ od -c ~/.config/cosmic/com.system76.CosmicSettings.Wallpaper/v1/custom-images
  0000000   [  \n                   "   /   h   o   m   e   /   m   o   o
  0000020   /   P   i   c   t   u   r   e   s   /   a   d   o   -   1   9
  0000040   2   0   .   p   n   g   "   ,  \n   ]
  ```
- `cosmic-bg` was running and holding ~57 MB RSS, so it had not crashed outright.
- No coredumps (`coredumpctl list cosmic-bg` → none), no OOM events for it, `/dev/shm` 1% used, fd count low (23).

So the config was right and the daemon was alive. The missing piece was that the daemon's *connection* was dead.

## The actual finding: a journal flood from `cosmic-bg`

`journalctl --user -b` had **150,100** copies of one line, all with the same object id, starting at 20:56:27:

```
cosmic-session[15136]: Protocol error 2 on object wl_shm_pool@704
```

Counts per 30 s window were flat at 10,000 (journald rate limit), so it was a tight loop, not a one-off.

That line is logged by `cosmic-session`, not by the failing client, so the first job was to find which child was writing it. Two commands did it:

```
sudo -n timeout 6 strace -f -tt -e trace=read -s 120 -p 15136 2>&1 | grep -a 'Protocol error' | head -5
# 21:04:01 read(49, "Protocol error 2 on object wl_shm_pool@704\n...", 8192) = 1262
```

`read` on fd 49 of `cosmic-session` delivered the text, so map that fd to a pipe inode and then to the writer:

```
readlink /proc/15136/fd/49
# pipe:[4031655]
for p in /proc/[0-9]*; do pid=${p#/proc/}; for f in $p/fd/*; do
  [ "$(readlink $f 2>/dev/null)" = "pipe:[4031655]" ] && echo "pid=$pid comm=$(cat $p/comm) fd=${f##*/}";
done; done
# pid=15136 comm=cosmic-session fd=49
# pid=915713 comm=cosmic-bg fd=2
```

Confirmed: `cosmic-bg` was writing it to **stderr**, `cosmic-session` was relaying it to the journal. Corroborated by I/O counters, `cosmic-bg` was pushing ~84 KB/s to stderr while every other session process sat at 0.

Note that `cosmic-bg` logs nothing to the journal on its own (its stderr is a pipe into `cosmic-session`, and its tracing filter only emits at INFO+ with errors going through the same pipe), so there was no direct error record. Everything had to be inferred from the relay.

## Proof that the daemon, not the config, was broken

A fresh `cosmic-bg` on the *same* config worked perfectly. Run with protocol tracing:

```
cd /tmp/opencode && WAYLAND_DEBUG=1 timeout 4 cosmic-bg > bg.out 2> bg.err
```

The log shows the pool being created and a working buffer attached (this is the healthy path, 2226x1252 logical at fractional scale 1.15):

```
zwlr_layer_surface_v1#16.configure(272753, 2226, 1252)
wp_fractional_scale_v1#18.preferred_scale(138)
 -> wl_shm#8.create_pool(new id wl_shm_pool#19, fd 21, 11147808)
 -> wl_shm_pool#19.resize(22295616)
 -> wl_shm_pool#19.create_buffer(new id wl_buffer#20, 0, 2559, 1439, 10236, 1)
 -> wl_surface#15.commit()
```

Zero `Protocol error` lines in that run. So the wedged instance was the problem, not the image and not the config.

## Fix

`cosmic-bg` is a supervised child of `cosmic-session` inside `cosmic-bg.scope` (there is no `cosmic-bg.service`). Killing it is enough; it comes straight back with a fresh connection:

```
pkill -x cosmic-bg
```

In this session: killed PID 915713, `cosmic-session` respawned PID 1438458 within ~3 s, and it immediately re-applied the wallpaper and rewrote its per-output state:

```
$ cat ~/.local/state/cosmic/com.system76.CosmicBackground/v1/wallpapers
[
    ("DP-2", Path("/home/moo/Pictures/ado-1920.png")),
]
```

Verification that the flood is gone and the new process is healthy:

```
journalctl --user --since "21:04:30" --no-pager | grep -c wl_shm_pool   # 0
ps -o pid,etime,rss,comm -p $(pgrep -x cosmic-bg)                      # quiet, 42 MB
```

Then an end-to-end test of the thing the user actually wanted to do: write a different image into the Dark config, confirm `cosmic-bg` picks it up, then write the original back. It worked both ways, with no protocol errors and the state file following each change:

```
# while pointed at /tmp/opencode/test-bg.png (1280x720 magenta)
[("DP-2", Path("/tmp/opencode/test-bg.png"))]
# after restoring the Ado config
[("DP-2", Path("/home/moo/Pictures/ado-1920.png"))]
```

The wallpaper was already stored correctly before the restart; it just was not being drawn. Restoring the config was a no-op for the user's intent.

## Mitigation applied: stop the rotation timer

The upstream bug is the wallpaper rotation timer: with a single static image and `rotation_frequency: 300`, every 300 s tick starts a fade, each fade allocates a new shm pool per output, and cleanup depends on frame callbacks. While the screen is blanked or locked there are no frame callbacks, so pools stack up; `SlotPool` doubles on demand and the size eventually overflows the signed 32-bit `wl_shm_pool` size, which produces exactly `invalid wl_shm_pool size`. That is also why this session's failure appeared when the screen came back on.

With one image there is nothing to rotate to, so the timer is pure risk. Set it to zero in all three configs:

```
for f in ~/.config/cosmic/com.system76.CosmicBackground{,.Dark,.Light}/v1/all; do
  sed -i 's/rotation_frequency: 300,/rotation_frequency: 0,/' "$f"
done
```

Verified after the change: configs read `rotation_frequency: 0`, `journalctl | grep -c wl_shm_pool` → 0, state still maps `DP-2` to the Ado image.

Caveat: COSMIC Settings may write `rotation_frequency: 300` back the next time the wallpaper settings page is used, so re-check the value if the problem returns.

## Recurrence 2026-12-31: same loop seen as "CPU temp high"

The bug came back, this time reported as "why is CPU temp quite high, what process uses it". On this 32-thread Ryzen 9 7950X (performance governor, ~5.2 GHz), the same `wl_shm_pool` spin loop was burning roughly three cores and pushing CPU package temps up. The process names in `ps %CPU` were misleading because that column is a lifetime average; `top -b -n1` showed the real instantaneous load:

```
$ top -b -n1 -o %CPU | head -n 14
    PID USER      PR  NI    VIRT    RES    SHR S  %CPU  %MEM     TIME+ COMMAND
  19063 moo       20   0   13180  11760   4700 R 100.0   0.0  17:31.37 cosmic-session
 172933 moo       20   0 3166444  85744  78400 R  98.1   0.1  18:05.90 cosmic-bg
    852 root      20   0  314460 151136 148352 R  88.7   0.2  17:04.40 systemd-journald
```

`cosmic-session` was relaying the flood, `cosmic-bg` was producing it, and `systemd-journald` was draining it. The queue was the same line many times per second:

```
$ journalctl _PID=19063 --since '10 min ago' --no-pager | sed -E 's/^[A-Za-z]+ [0-9]+ [0-9:]+ [^ ]+ [^ ]+ //' | sort | uniq -c | sort -rn | head -n 3
 250000 Protocol error 2 on object wl_shm_pool@417
```

The first occurrence was 08:35:47, and by 08:46:47 there were 292,760 copies (about 27k lines/min). `sensors` before the fix:

```
Tctl:         +79.5°C
Tccd1:        +74.4°C
Tccd2:        +50.2°C
```

The Dark theme config had `rotation_frequency: 300` again; COSMIC Settings had written it back, exactly as the caveat above warned. Light and shared configs were still 0.

Fix applied, same as before plus re-applying the config mitigation:

```
pkill -x cosmic-bg
sed -i 's/rotation_frequency: 300,/rotation_frequency: 0,/' ~/.config/cosmic/com.system76.CosmicBackground.Dark/v1/all
grep -H rotation_frequency ~/.config/cosmic/com.system76.CosmicBackground*/v1/all
```

`cosmic-bg` respawned as PID 653541 within 3 s. After 5 s of settle time the journal produced zero new `Protocol error 2` lines, `top` showed no runaway processes and `97.7%` idle CPU, and the temperatures dropped:

```
Tctl:         +60.4°C
Tccd1:        +52.6°C
Tccd2:        +46.2°C
```

The GPU was never the hot part: `amdgpu` edge was 43-48 °C, well under the 100 °C crit. The 74 °C Tctl on a 7950X under light boost is not dangerous by itself (Tjmax is 95 °C), but here it was caused entirely by the idle spin loop, not by Brave or Firefox.

## Permanent local mitigation (2026-12-31): watchdog + config guard

Fedora's latest package is still `cosmic-bg-1.12.0-2.fc44` (no upstream fix shipped), so to stop this recurring without waiting on an update, two user units were installed and enabled:

- `~/.local/bin/shm-watchdog.sh` + `~/.config/systemd/user/shm-watchdog.service`: follows the journal for `invalid wl_shm_pool size|Protocol error 2 on object wl_shm_pool`. On the first match it samples every direct child of `cosmic-session` for 1 second, excludes `cosmic-comp`, `cosmic-session` and `Xwayland`, and kills the busiest child only if it is at or above 50% of one core. `cosmic-session` respawns the killed child. It logs to `~/.local/state/shm-watchdog.log` only. This is the v2 watchdog from pop-os/cosmic-files#2195, with the journal scope widened to plain `journalctl -f` so it sees both system and user journal entries. The unit description avoids the literal `wl_shm_pool` string so it cannot match its own start message.
- `~/.local/bin/cosmic-bg-config-guard.sh` + `cosmic-bg-config-guard.path`: watches the three `CosmicBackground` config directories/files and rewrites any non-zero `rotation_frequency:` back to `0`, covering COSMIC Settings writing `300` back.

Enable and test:

```
chmod +x ~/.local/bin/shm-watchdog.sh ~/.local/bin/cosmic-bg-config-guard.sh
systemctl --user daemon-reload
systemctl --user enable --now shm-watchdog.service cosmic-bg-config-guard.path
```

Verification in this session:

```
$ sed -i 's/rotation_frequency: 0,/rotation_frequency: 300,/' ~/.config/cosmic/com.system76.CosmicBackground.Dark/v1/all; sleep 3; grep rotation_frequency .../Dark/v1/all
    rotation_frequency: 0,
$ cat ~/.local/state/cosmic-bg-config-guard.log
2026-12-31T08:56:03+07:00 reset rotation_frequency to 0 in /home/moo/.config/cosmic/com.system76.CosmicBackground.Dark/v1/all

$ logger -t watchdog-test 'Protocol error 2 on object wl_shm_pool@999'; sleep 4; cat ~/.local/state/shm-watchdog.log
2026-12-31T08:55:59+07:00 start live=1
2026-12-31T08:56:08+07:00 trigger: Protocol error 2 on object wl_shm_pool@999
2026-12-31T08:56:08+07:00 cpu: cosmic-notifica/19270=0% ... cosmic-bg/653541=0% ...
2026-12-31T08:56:08+07:00 no child above 50% cpu: no action
```

Both units were `active` (watchdog `running`, path unit `waiting`) after the tests. The kill path itself was not exercised in this session because no real child was spinning at 50%+ CPU; only trigger detection and the no-busy-child branch ran.

Reported this recurrence, the Settings rewrite caveat, and the watchdog/config-guard backstop on the existing upstream issue: https://github.com/pop-os/cosmic-bg/issues/155#issuecomment-8241223744

## Gotchas

- The journal line names `cosmic-session`, not the failing client. Any direct child can be the source. Identify it by mapping `cosmic-session`'s read fd to the pipe inode and then to the writer's fd 2 (commands above). Do not trust `pgrep` + guesswork; the numbers in the upstream thread show people mis-attributing this to `cosmic-files-applet`.
- Do not restart the session for this. `pkill -x cosmic-bg` is safe and self-healing; a logout is only needed to reclaim `cosmic-session`'s memory after a long flood.
- The flood rate is capped by journald (about 10,000 lines per 30 s here, 150,100 total for 8 minutes). Other reports hit 400k+ kept lines and `cosmic-session` RSS of 16-86 GB ending in an OOM kill of the whole session, so treat this as urgent, not cosmetic.
- `cosmic-bg --version` is not supported; the binary just starts a second daemon and blocks. Do not use it as a liveness check (this session tripped over that once).
- `WAYLAND_DEBUG=1` on a manual `cosmic-bg` is the cheapest way to see what the healthy path looks like (configure size, fractional scale, pool size, buffer stride) before blaming the image.

## Not verified

- Visual confirmation of the wallpaper on the actual display. Both screenshots taken during the session were dominated by maximized browser windows, so the background was not visible in a capture. The evidence is indirect but strong: `cosmic-bg` created and committed a `wl_buffer` for `DP-2`, wrote `DP-2 → /home/moo/Pictures/ado-1920.png` into its state, and the protocol error count stayed at 0.
- Why the first attempt at 20:56:27 was the moment it flipped. It matches the documented trigger (screen comes back after blank/lock, pools already stacked from earlier ticks), but this session did not replay a lock/unlock cycle to reproduce it deliberately.
- Whether the Fedora 44 build will pick up the upstream fixes. The spin loop itself is fixed in `calloop-wayland-source` (`c52f3fe`, "Stop ignoring non-IO errors") but as of this note that is not in a released crate version, so cosmic-bg 1.12.0 still spins instead of exiting.
- No watchdog was installed. The upstream thread has a systemd user service that watches the journal for `wl_shm_pool` and kills the busiest session child; that is the next step if this recurs.

## References

- [pop-os/cosmic-bg#155 — cosmic-bg spins and floods the journal after a fatal wl_shm_pool protocol error](https://github.com/pop-os/cosmic-bg/issues/155) (primary source: symptom, pool-doubling root cause, `rotation_frequency: 0` workaround, the `calloop-wayland-source` fix)
- [pop-os/cosmic-files#2195 — same fatal wl_shm_pool loop in a session child, `cosmic-session` buffering](https://github.com/pop-os/cosmic-files/issues/2195) (identification method and watchdog notes)
- [cosmic-bg source, `src/main.rs`](https://github.com/pop-os/cosmic-bg/blob/master/src/main.rs) (fade subsurface, `SlotPool::new`, reload path, stderr logging)
- [Smithay/calloop-wayland-source@c52f3fe — Stop ignoring non-IO errors](https://github.com/Smithay/calloop-wayland-source/commit/c52f3fe) (the upstream fix for the spin, unreleased at time of writing)

Related notes: [[homelab-research]] session notes on the same workstation; see also the Fedora/COSMIC desktop install notes in this repo.
