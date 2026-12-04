---
type: troubleshooting
tags: [cosmic, fedora, pipewire, wireplumber, audio, volume-keys, media-keys, varlink, cosmic-settings-daemon, alsa]
created: 2026-12-04
last_verified: 2026-12-04
status: current
---

# COSMIC volume keys and audio applet dead: `cosmic-settings-daemon` returned `NoActiveSink`

## Summary

On a Fedora 44 / COSMIC 1.11 desktop, the keyboard volume keys and the panel
audio applet stopped controlling the output volume. Audio playback itself was
fine, and `wpctl` / `pactl` volume changes worked normally.

The cause was not PipeWire. COSMIC 1.1+ routes volume control (panel applet,
media keys, on-screen display) through the `cosmic-settings-daemon` varlink API
`com.system76.CosmicSettings.Audio`. That daemon had been running since login
(Nov 30), PipeWire was restarted twice on Dec 04 (05:49:48 and 17:07:29), and
the daemon did not reconnect. With no live PipeWire connection its internal
`active_sink_node` was `None`, so every volume method returned
`com.system76.CosmicSettings.Audio.NoActiveSink`.

Restarting just `cosmic-settings-daemon` reconnected it to the current PipeWire
instance and volume keys worked again.

## Environment

- Fedora 44, COSMIC 1.11.0 (`cosmic-session`, `cosmic-comp`, `cosmic-panel`,
  `cosmic-osd`, `cosmic-applets` all 1.11.0-2.fc44)
- PipeWire 1.6.12 with WirePlumber and `pipewire-pulse`
- Wayland session, `XDG_CURRENT_DESKTOP=COSMIC`
- Active sink: `alsa_output.pci-0000_15_00.6.analog-stereo` (Ryzen HD Audio
  Controller, ALC897 analog line-out), unmuted
- Session uptime at diagnosis: 3 days 23 hours (booted 2026-11-30 17:45)

## Symptom

- `XF86AudioLowerVolume` / `XF86AudioRaiseVolume` / `XF86AudioMute` did nothing.
- The panel audio applet did not change volume either.
- Music still played at full volume; the system was not silent.
- `wpctl set-volume @DEFAULT_AUDIO_SINK@ 35%` worked and moved the hardware
  mixer, so the audio stack was healthy.

## Diagnosis

### 1. Confirm the audio stack is healthy

```bash
systemctl --user list-units --type=service | grep -Ei 'pipewire|wireplumber|pulse'
pactl list short sinks
pactl get-default-sink
```

PipeWire, WirePlumber and `pipewire-pulse` were all active. The default sink was
the analog ALC897 output and it was unmuted at 100%.

### 2. Confirm programmatic volume control works

```bash
wpctl get-volume @DEFAULT_AUDIO_SINK@
wpctl set-volume @DEFAULT_AUDIO_SINK@ 35%
wpctl get-volume @DEFAULT_AUDIO_SINK@
amixer -c 2 sget Master
```

Result: `wpctl` moved the sink to `0.35`, and `amixer` showed the hardware
`Master` control drop from `87 [100%]` to `51 [59%]`. So PipeWire, ALSA and the
hardware volume control were all working. The fault had to be above that layer.

### 3. Find what COSMIC actually uses for volume

```bash
strings /usr/bin/cosmic-applet-audio | grep -E 'CosmicSettings.Audio|NoActiveSink'
```

The applet links the varlink interface `com.system76.CosmicSettings.Audio` and
carries the error variants `NoActiveSink`, `NoActiveSource`,
`InvalidPlayback`, `InvalidSink`, plus the string
`cosmic-settings-daemon varlink service not found`.

`cosmic-comp` carries `VolumeLower` / `VolumeRaise` and the D-Bus name
`com.system76.CosmicSettingsDaemon`, so media keys also end up at that daemon.

### 4. Call the daemon's audio API directly

```bash
varlinkctl introspect /run/user/1000/com.system76.CosmicSettings
varlinkctl call /run/user/1000/com.system76.CosmicSettings \
  com.system76.CosmicSettings.Audio.DefaultSink
```

Output:

```text
Method call com.system76.CosmicSettings.Audio.DefaultSink() failed:
com.system76.CosmicSettings.Audio.NoActiveSink
```

`SinkVolumeRaise()` failed with the same error three times. The daemon was
reachable (the socket accepted the call) but its audio model was empty.

### 5. Check whether the daemon holds a PipeWire connection

`wpctl status` did not list `cosmic-settings-daemon` among PipeWire clients.
Mapping the daemon's socket file descriptors to `ss -xp` showed only D-Bus, the
session socket, the varlink socket and the OSD/applet peers. There was no
`pipewire-0` socket.

```bash
ls -l /proc/<pid>/fd | grep -o 'socket:\[[0-9]*\]' | tr -d 'socket:[]' | sort -u \
  > /tmp/daemon_inodes.txt
ss -xp | grep -F -f /tmp/daemon_inodes.txt
```

Note: grepping `/proc/<pid>/fd` for the literal string `pipewire` proves
nothing, because socket fds appear as `socket:[inode]`. The inode-to-peer
mapping is the real check.

### 6. Correlate with PipeWire restarts

```bash
journalctl --user -b -u pipewire -u pipewire-pulse -u wireplumber --no-pager \
  | grep -Ei 'Started|Stopped'
ps -o pid,lstart,comm -p <cosmic-settings-daemon-pid>
```

The daemon started 2026-11-30 17:45:40 and had not restarted since. PipeWire
was stopped and started at 2026-12-04 05:49:48 and again at 17:07:29. The
17:07 restart immediately followed `systemctl stop waydroid-container` run by
the user. The 05:49 restart coincided with an agent session working on the
Apple Music / Waydroid setup (the sudo log shows `lxc-attach` into
`com.apple.android.music` in that window). A scan of `crontab -l`, user timers
and shell scripts under `~` found no job that restarts PipeWire, so both
restarts were one-off manual or agent-driven actions, not a scheduled task.

This is the same failure documented in
[[pipewire-native-sample-rate-usb-dac-cosmic-volume-keys]] on Fedora 43. The
1.11 symptom is the varlink `NoActiveSink` error rather than the older
"no active sink device to apply operation to" log line.

## Root cause

`cosmic-settings-daemon` owns the `com.system76.CosmicSettings.Audio` varlink
service. Its audio backend builds an internal model from a PipeWire connection
and stores the active sink in `active_sink_node`
(`audio-server/src/server.rs`). Every volume call begins with:

```rust
let Some(node_id) = model.active_sink_node else {
    return Err(Error::NoActiveSink);
};
```

When PipeWire restarted, the daemon's connection went away and its model was
never rebuilt. The reconnect loop in `cosmic-pipewire/src/lib.rs` only quits
the PipeWire main loop on a specific `BROKEN_PIPE` error on object id 0; a
normal service stop did not trigger that path, so the retry loop never ran.
The daemon stayed alive with `active_sink_node = None`, and every applet or
media-key request got `NoActiveSink`.

`cosmic-session` does supervise `cosmic-settings-daemon` (`max_restarts =
usize::MAX`, exponential backoff), but a clean `SIGTERM` exit counts as an
intentional stop and is **not** respawned.

## Fix

Two options. Re-login is the clean one; restarting just the daemon keeps the
current session and all open apps.

### Option A: log out and log back in

This restarts `cosmic-session` and every child against the current PipeWire.

### Option B: restart only `cosmic-settings-daemon` (what was done)

`cosmic-session` will not respawn it after a clean SIGTERM, so stop and start it
manually:

```bash
kill -TERM $(pgrep -f '^/usr/bin/cosmic-settings-daemon')
sleep 1
rm -f "$XDG_RUNTIME_DIR/com.system76.CosmicSettings"
setsid nohup env \
  XDG_RUNTIME_DIR=/run/user/1000 \
  DISPLAY=:1 \
  WAYLAND_DISPLAY=wayland-1 \
  XDG_SESSION_TYPE=wayland \
  COSMIC_VERSION=1.11.0 \
  /usr/bin/cosmic-settings-daemon >/tmp/cosmic-settings-daemon.log 2>&1 &
```

Remove the stale socket file first; otherwise the new process may fail to bind
and clients get `Connection refused`.

## Verification

After the restart, the daemon reappeared as a PipeWire client and the varlink
API returned a real sink:

```text
$ varlinkctl call /run/user/1000/com.system76.CosmicSettings \
    com.system76.CosmicSettings.Audio.DefaultSink
{"id":35,"name":""}

$ varlinkctl call /run/user/1000/com.system76.CosmicSettings \
    com.system76.CosmicSettings.Audio.SinkVolumeRaise
{"id":35,"volume":40,"balance":null}

$ wpctl get-volume @DEFAULT_AUDIO_SINK@
Volume: 0.40
```

Then the actual media key was injected with `wtype` (Wayland virtual keyboard)
to prove the key path, not just the API:

```text
$ wpctl set-volume @DEFAULT_AUDIO_SINK@ 0.50
$ wtype -k XF86AudioLowerVolume
$ wpctl get-volume @DEFAULT_AUDIO_SINK@
Volume: 0.45

$ wtype -k XF86AudioRaiseVolume   -> 0.50
$ wtype -k XF86AudioMute          -> 0.50 [MUTED]
$ wtype -k XF86AudioMute          -> 0.50
```

The `cosmic_osd` "varlink service not found" errors stopped after the daemon
came back; the remaining log lines were from the ~30 s gap while it was down.
The volume was restored to its original 100% afterwards.

## Why it will happen again, and what to do

Any future PipeWire restart (`systemctl --user restart pipewire`, a crash, a
Waydroid teardown that restarts the stack) can leave `cosmic-settings-daemon`
disconnected again. Until the upstream reconnect/supervision bug is fixed:

- Prefer not to restart PipeWire mid-session. If you do, restart
  `cosmic-settings-daemon` as well.
- The quick check is
  `varlinkctl call "$XDG_RUNTIME_DIR/com.system76.CosmicSettings" com.system76.CosmicSettings.Audio.DefaultSink`.
  `NoActiveSink` means the daemon is stale.
- Logging out and back in is the reliable reset.

A supervisor unit for `cosmic-settings-daemon` would conflict with
`cosmic-session` owning the process, so no permanent workaround was installed.

## Time estimate

- Diagnosis (stack checks, varlink introspection, source reading, log
  correlation): about 8 minutes of active work, measured from the first command
  to the `NoActiveSink` confirmation.
- Applying the fix (stop, remove socket, start daemon): under 1 minute.
- Verification (`wtype` key presses): a few seconds per key.
- Total wall clock: roughly 10 minutes. Times are approximate; they come from
  the session timestamps, not a stopwatch.

## What was not verified

- Why the daemon's PipeWire connection did not trigger its own reconnect loop
  was inferred from the source, not observed live. No panic or
  `pipewire service` log line was recorded for it.
- The exact command that restarted PipeWire at 05:49:48 was not found in the
  logs. No cron job, systemd user timer or shell script does it, and no
  Waydroid hook that restarts PipeWire was located. It was most likely run
  manually inside the concurrent Waydroid/Apple Music agent session.
- Whether the panel applet's UI refreshed correctly without a panel restart was
  not checked visually; the API and media keys were verified instead.
- The `DefaultSink` response still has an empty `name` field. Volume control
  works, but the applet may show a blank device label. Not investigated.

## References

- [pop-os/cosmic-applets #1508 — Audio applet loses devices and volume controls while PipeWire restarts](https://github.com/pop-os/cosmic-applets/issues/1508)
- [pop-os/cosmic-settings-daemon #193 — Audio applet shows "No output selected" after login; volume keys and OSD do nothing](https://github.com/pop-os/cosmic-settings-daemon/issues/193)
- [pop-os/cosmic-settings #2018 — Source/sink volume slider does not always reflect current PipeWire volume](https://github.com/pop-os/cosmic-settings/issues/2018)
- [pop-os/cosmic-applets #1278 — Volume slider in applet does not update when changing volume with keys](https://github.com/pop-os/cosmic-applets/issues/1278)
- [pop-os/cosmic-epoch #3688 — cosmic-settings-daemon is not supervised/restarted, breaking dependent components](https://github.com/pop-os/cosmic-epoch/issues/3688)
- [cosmic-settings-daemon source: `audio-server/src/server.rs`](https://github.com/pop-os/cosmic-settings-daemon/blob/master/audio-server/src/server.rs)
- [cosmic-settings-daemon source: `cosmic-pipewire/src/lib.rs` (reconnect loop)](https://github.com/pop-os/cosmic-settings-daemon/blob/master/cosmic-pipewire/src/lib.rs)

## Related

- [[pipewire-native-sample-rate-usb-dac-cosmic-volume-keys]]
- [[cosmic-de-install-fedora43]]
- [[fedora-43-to-44-cosmic-upgrade-2026-11-30]]
- [[fedora-pipewire-snowsky-disc-missing-falls-back-analog-2026-11-18]]
- [[diskos-usb-audio-volume-keys-double-click-and-hold-2026-11-11]]
- [[waydroid-apple-music-bitperfect-fedora-2026-12-04]]
