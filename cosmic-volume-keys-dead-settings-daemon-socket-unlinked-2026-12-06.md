---
type: troubleshooting
tags: [cosmic, fedora, fedora44, wayland, audio, pipewire, volume-keys, media-keys, cosmic-settings-daemon, varlink, unix-socket, logitech]
created: 2026-12-06
last_verified: 2026-12-06
status: current
---

# COSMIC volume keys dead because the settings-daemon socket path was unlinked

## Time estimate

| Step | Time | Basis |
|---|---|---|
| Audio stack and keyboard rule-out | about 2 min | measured, first shell commands 20:19 to `wpctl`/`libinput` checks 20:21 |
| Raw evdev capture while pressing keys | about 2 min | measured, capture file written 20:21:55, keys pressed by 20:23 |
| Daemon and socket inspection | about 3 min | measured, accidental second daemon started 20:23:29 |
| Clean daemon restart (fix) | under 1 min | measured, 20:40:15 |
| Automated key-injection verification | about 1 min | measured, `wtype` run at 20:41 |
| Write-up | about 10 min | estimate |

Total wall clock from first diagnostic command to final verification: about 22 minutes
(20:19 to 20:41). Figures come from file mtimes and process start times, not a stopwatch.

## Summary

The volume up, volume down and mute keys on a Logitech wireless keyboard did nothing at
all. No on-screen display appeared and the sink volume never moved. Audio playback was fine
and `wpctl` could change volume normally.

The keys were not the problem. `libinput debug-events` showed `KEY_VOLUMEUP (115)`,
`KEY_VOLUMEDOWN (114)` and `KEY_MUTE (113)` arriving on the keyboard's event node exactly
as they should. The break was one layer above: COSMIC 1.12 routes media keys from
`cosmic-comp` to `cosmic-settings-daemon` over the varlink socket
`$XDG_RUNTIME_DIR/com.system76.CosmicSettings`, and that socket's **pathname had been
unlinked** while the original daemon kept running on the orphaned listening socket.
Existing clients stayed connected (which is why the panel applet still worked), but new
connections for volume actions failed with "no such file or directory".

The path was recreated by accident: `cosmic-settings-daemon --help` does not print help, it
starts a second daemon. That instance bound a fresh socket at the missing path and the keys
started working immediately. The final fix was to stop both processes, remove the stale
socket file and start exactly one daemon detached, following the recipe in
[[cosmic-volume-keys-dead-cosmic-settings-daemon-noactivesink-2026-12-04]].

## Environment

- Fedora Linux 44 Workstation, kernel `7.3.6-200.fc44.x86_64`, COSMIC 1.12.0-2.fc44
  (`cosmic-session`, `cosmic-comp`, `cosmic-panel`, `cosmic-osd`, `cosmic-applets`,
  `cosmic-settings-daemon`).
- Wayland session managed by greetd / `cosmic-greeter`, `XDG_CURRENT_DESKTOP=COSMIC`,
  `XDG_SESSION_TYPE=wayland`, `WAYLAND_DISPLAY=wayland-1`, `DISPLAY=:1`.
- Session uptime at diagnosis: 1 day 3 hours (started 2026-12-05 16:47:24).
- PipeWire 1.6.12 with WirePlumber; `pipewire`, `pipewire-pulse` and `wireplumber` all
  active.
- Keyboard: `Logitech Wireless Keyboard PID:4023` on `/dev/input/event3`, through a
  Logitech Nano Receiver (`046d:c534`). The mouse is a separate node, `/dev/input/event2`.
- Default sink: `Ryzen HD Audio Controller Analog Stereo` (PipeWire node 53), unmuted.

## Symptom

- Volume up / down / mute on the wireless keyboard changed nothing.
- No `cosmic-osd` volume slider appeared.
- Music and other audio played normally at the current level.
- The panel audio applet could still change volume, and `wpctl` worked.
- The same keyboard typed ordinary characters without problems, so pairing and the
  receiver were fine.

## Diagnosis

### 1. Confirm the audio stack is healthy

```bash
wpctl status
wpctl get-volume @DEFAULT_AUDIO_SINK@
systemctl --user is-active pipewire pipewire-pulse wireplumber
```

The default sink was the analog output at `0.68`, unmuted, and all three services were
`active`. `cosmic-settings-daemon` appeared in the PipeWire client list, so it had a live
connection to the audio graph.

### 2. Confirm the keys reach the kernel

`evtest` is not installed on this box, so the capture used libinput, which is already
present:

```bash
sudo libinput debug-events --show-keycodes
```

Pressing volume up, down and mute produced this on `/dev/input/event3`:

```text
event3   KEYBOARD_KEY  +4.216s  KEY_VOLUMEUP (115) pressed
event3   KEYBOARD_KEY  +4.350s  KEY_VOLUMEUP (115) released
event3   KEYBOARD_KEY  +4.644s  KEY_VOLUMEDOWN (114) pressed
event3   KEYBOARD_KEY  +4.774s  KEY_VOLUMEDOWN (114) released
event3   KEYBOARD_KEY  +5.024s  KEY_MUTE (113) pressed
event3   KEYBOARD_KEY  +5.142s  KEY_MUTE (113) released
```

Meanwhile the sink volume stayed at exactly `0.68`. So the keyboard, receiver, HID stack
and kernel were all fine. Nothing consumed the events above evdev.

### 3. Find who is supposed to consume the keys

```bash
sudo fuser -v /dev/input/event3
sudo ls -l /proc/<cosmic-settings-daemon-pid>/fd | grep /dev/input
```

Only `cosmic-comp` held the device, plus root processes (systemd, logind) and the capture
itself. The settings daemon held no evdev file descriptor at all. Combined with the prior
investigation, which found `VolumeLower` / `VolumeRaise` strings and the D-Bus name
`com.system76.CosmicSettingsDaemon` in `cosmic-comp`, this means the compositor turns the
media key into an action and sends it to the daemon over its varlink socket. The daemon is
not reading the keyboard itself on this version.

### 4. Inspect the daemon's socket

```bash
ls -la /run/user/1000/ | grep -i cosmic
sudo ss -xlp | grep CosmicSettings
```

The fingerprint that gave it away was **two** listeners on the same path, with different
socket inodes:

```text
u_str LISTEN ... /run/user/1000/com.system76.CosmicSettings 121432 * 0 users:(("cosmic-settings",pid=15331,fd=12))
u_str LISTEN ... /run/user/1000/com.system76.CosmicSettings 1986809 * 0 users:(("cosmic-settings",pid=344083,fd=10))
```

`pid=15331` was the daemon started by `cosmic-session` at login, and its socket fd dated
from 2026-12-05 16:47. But the socket *file* on disk was created at 20:23 by `pid=344083`,
the accidental second instance. A live listening socket with an unlinked pathname is
invisible to new clients: `connect()` on the path returns `ENOENT`, which is exactly the
silent failure the media keys hit.

### 5. The accident that proved the cause

While looking for a supported way to inspect the daemon, this was run:

```bash
cosmic-settings-daemon --help
```

The binary does not implement `--help`. It has no argument parsing at all, so the command
started a second daemon. Its stdout/stderr were empty and `pgrep -af cosmic-settings-daemon`
showed the new process. That instance bound a new socket at the missing path, and real key
presses immediately started working. Volume went from `0.60` to `0.70` while keys were
pressed, with the OSD visible.

## Root cause

`cosmic-settings-daemon` owns the `com.system76.CosmicSettings` varlink endpoint, and its
volume actions arrive through that socket. At some point during the session the socket
**pathname** was removed while the process kept running. Because a Unix socket stays
functional for peers that are already connected, the daemon looked healthy: the panel
applet, the OSD and the PipeWire client entry all still worked. Only new connections broke,
and volume key actions are new connections, so they failed silently.

This is a different failure from [[cosmic-volume-keys-dead-cosmic-settings-daemon-noactivesink-2026-12-04]].
There, the socket existed and returned a real error, `com.system76.CosmicSettings.Audio.NoActiveSink`,
because the daemon's PipeWire model was empty. Here the socket call never reached the daemon
at all.

## Fix

The daemon is not supervised in a way that survives a clean stop, and the session keeps
running when it exits, so the fix is a deliberate stop and a single detached restart with
the session's environment. This is the same recipe as the earlier note:

```bash
# stop every copy, including any accidental ones
pkill -TERM -f '^/usr/bin/cosmic-settings-daemon'
sleep 1

# a stale pathname makes the new process fail to bind
rm -f /run/user/1000/com.system76.CosmicSettings

# start exactly one, detached from the shell, with the session env
setsid nohup env \
  XDG_RUNTIME_DIR=/run/user/1000 \
  DISPLAY=:1 \
  WAYLAND_DISPLAY=wayland-1 \
  XDG_SESSION_TYPE=wayland \
  COSMIC_VERSION=1.12.0 \
  /usr/bin/cosmic-settings-daemon >/tmp/cosmic-settings-daemon.log 2>&1 &
```

After the restart the process list showed one daemon, the socket file existed again, and
`ss -xlp` showed a single listener on it. The session and all open applications survived.

## Verification

The daemon's audio API answered with a real sink instead of an error:

```text
$ varlinkctl call /run/user/1000/com.system76.CosmicSettings \
    com.system76.CosmicSettings.Audio.DefaultSink
{"id":53,"name":""}
```

A media key was then injected on the Wayland session with `wtype`, so the check did not
depend on the physical keyboard:

```text
$ wpctl get-volume @DEFAULT_AUDIO_SINK@
Volume: 0.65
$ wtype -k XF86AudioLowerVolume
$ wpctl get-volume @DEFAULT_AUDIO_SINK@
Volume: 0.60
$ wtype -k XF86AudioRaiseVolume
$ wpctl get-volume @DEFAULT_AUDIO_SINK@
Volume: 0.65
```

Finally the hardware keys were used: two presses of volume down and one of volume up moved
the sink from `0.70` to `0.65`, a net one step of 5%, and the OSD appeared each time. That
matches the expected step size and proves the whole path end to end.

## Gotchas

- `cosmic-settings-daemon --help` **starts a daemon**. There is no usage output and no
  singleton lock, so a second copy will happily bind the same socket path if the pathname
  is free. Useful when debugging, dangerous as a habit.
- `pgrep -a cosmic-settings-daemon` returns nothing because the process name is 21
  characters and `pgrep` matches against the 15-character `comm`. Use `pgrep -af`.
- Two `ss` listeners on the same path are not a contradiction. Check the socket inodes; one
  of them belongs to an unlinked pathname.
- The daemon dying does not take the session down, and `cosmic-session` does not respawn it
  after a clean `SIGTERM` (confirmed again here).
- `wpctl status` showing the daemon as a PipeWire client is not proof that its control
  socket is reachable. The two are independent.
- Always remove the stale socket file before restarting, or the new daemon fails to bind
  and clients get `Connection refused` instead of `ENOENT`.

## What was not verified

- What unlinked the socket pathname. Nothing in the user journal around 02:30 to 02:40 or
  20:00 onward mentions it, and the daemon logged nothing. The daemon's fd timestamps show
  some re-initialisation at 02:36, and a mass `SIGKILL` of user processes plus Xwayland
  happened at 02:50 (documented in
  [[cosmic-applet-audio-high-cpu-pipewire-pulse-down-2026-12-06]]), but neither is proven to
  be the unlink event. Whether the keys were dead since 02:36 was not checked against the
  user's memory.
- Whether `cosmic-comp` opens a new connection per key press or holds a long-lived one. The
  old daemon still had established connections from other components, so a per-press
  connect is an inference from the failure mode, not a traced syscall.
- Whether the panel applet reconnected to the new daemon automatically. The OSD and media
  keys were verified; the applet UI was not inspected during the swap.

## References

- [pop-os/cosmic-settings-daemon (`com.system76.CosmicSettings` varlink API)](https://github.com/pop-os/cosmic-settings-daemon)
- Community threads checked while narrowing the symptom, which turned out **not** to apply
  because the keys reached the kernel and the audio stack was healthy:
  - [Linux Mint forum: Volume keys not working](https://forums.linuxmint.com/viewtopic.php?t=465166)
  - [Ask Ubuntu: Keyboard volume control stopped working](https://askubuntu.com/questions/1160410/keyboard-volume-control-stopped-working)
  - [KDE Discuss: Volume buttons are detected, but still don't work](https://discuss.kde.org/t/volume-buttons-are-detected-but-still-dont-work/4342)
  - [Arch Linux forums: Issue with Volume Keys KDE](https://bbs.archlinux.org/viewtopic.php?id=293128)

## Related

- [[cosmic-volume-keys-dead-cosmic-settings-daemon-noactivesink-2026-12-04]]
- [[cosmic-applet-audio-high-cpu-pipewire-pulse-down-2026-12-06]]
- [[fedora-43-to-44-cosmic-upgrade-2026-11-30]]
- [[diskos-usb-audio-volume-keys-double-click-and-hold-2026-11-11]]
