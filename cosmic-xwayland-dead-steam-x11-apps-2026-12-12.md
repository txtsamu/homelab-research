---
type: troubleshooting
tags: [cosmic-desktop, cosmic-comp, xwayland, steam, fedora, wayland, x11, gaming, xorg]
created: 2026-12-12
last_verified: 2026-12-12
status: current
---

# Steam won't open on COSMIC: dead on-demand Xwayland, all X11 apps fail with `Unable to open X11 display`

Clicking Steam did nothing. Steam's own logs showed the client dying at startup with `XOpenDisplay failed` / `Unable to open X11 display, exiting`, but Steam was not broken. The COSMIC session had no running Xwayland: `DISPLAY=:1` pointed at a stale X socket, so *every* X11 program was failing, not just Steam. Starting an Xwayland on `:1` by hand restored Steam immediately.

This is a known upstream `cosmic-comp` bug (on-demand Xwayland is never respawned after it exits), not a local Steam or Fedora packaging problem. See the References section at the bottom.

## Time estimate

Total wall clock from the user's failed launch to a verified Steam window: **about 6 minutes** (20:15 to 20:21).

| Step | Time | Kind |
|---|---|---|
| Read Steam launch logs, confirm `XOpenDisplay` failure | ~2 min | measured (log timestamps 20:15:12 to 20:15:22, session clock) |
| Check session/display state, find no Xwayland and a stale socket | ~2 min | measured (20:18 to 20:19) |
| Test a spare Xwayland on `:2` | < 1 min | measured |
| Start Xwayland on `:1`, verify `xdpyinfo` | < 1 min | measured (20:19 to 20:20) |
| Launch Steam, confirm a mapped window exists | ~2 min | measured (window shown 20:20:17, verified 20:21) |
| Find and read the upstream issue | ~1 min | measured, overlapped with the above |

## Symptom

User report: "I can't open Steam." Launching it from the COSMIC app library produced no window, no error dialog visible, nothing.

`~/.local/share/Steam/.crash` was created at 20:15:22 (a 0-byte marker, a red herring). The real message was in `~/.local/share/Steam/logs/console-linux.txt`:

```
[2026-12-12 20:15:22] CSdlUpdateUI: SDL_Init failed: No available video device
[2026-12-12 20:15:22] [2026-12-12 20:15:22] Using update UI: xwin
[2026-12-12 20:15:22] CBaseLinuxUpdateUI::BaseCreateWindow: XOpenDisplay failed
[2026-12-12 20:15:22] Error: Check your DISPLAY environment variable and make sure that you have enabled X.
[2026-12-12 20:15:22] Unable to open X11 display, exiting
[2026-12-12 20:15:22] Unable to open X11 display, exitingReexecSteamLinux: exiting
```

The user journal showed the launch was a transient systemd user unit and that it exited cleanly with status 1:

```
Dec 12 20:15:22 fedora systemd[1618]: app-steam@T6PCtX8C.service: Main process exited, code=exited, status=1/FAILURE
Dec 12 20:15:22 fedora systemd[1618]: app-steam@T6PCtX8C.service: Failed with result 'exit-code'.
```

## Environment

- Fedora 44 Workstation, COSMIC desktop on Wayland (`XDG_SESSION_TYPE=wayland`, `Desktop=COSMIC`)
- `cosmic-comp-1.12.0-2.fc44`, `cosmic-session-1.12.0-2.fc44`
- `steam-1.0.0.87-4.fc44` (native Fedora package, not Flatpak)
- `xorg-x11-server-Xwayland-24.1.15-1.fc44`
- Session had been up 7 days (started 2026-12-05 16:47), single output 2560x1404
- `DISPLAY=:1`, `WAYLAND_DISPLAY=wayland-1`, `XDG_RUNTIME_DIR=/run/user/1000`, no `XAUTHORITY`

## Diagnosis

1. Confirm Steam's package and paths are intact (they were):

   ```
   $ rpm -qf /usr/bin/steam
   steam-1.0.0.87-4.fc44.x86_64
   ```

2. Check the session is still healthy. COSMIC was fine: `cosmic-comp`, `cosmic-session`, the panel and all applets were running for 7 days, and `/run/user/1000/wayland-1` existed. So this was not a dead desktop.

3. Check the X side, which is what Steam needs:

   ```
   $ echo "DISPLAY=$DISPLAY"; loginctl show-session 31 -p Type -p Desktop -p Active
   DISPLAY=:1
   Type=wayland
   Desktop=COSMIC
   Active=yes

   $ pgrep -a Xwayland
   (no output)

   $ DISPLAY=:1 xdpyinfo | head -2
   xdpyinfo:  unable to open display ":1".
   ```

4. Look at the leftover socket. `/tmp/.X11-unix/X1` existed since session start, but nothing was listening on it, and the lock file was owned by `cosmic-comp`'s own PID, which proves the compositor created the socket, not a surviving X server:

   ```
   $ ls -l /tmp/.X11-unix/X1 /tmp/.X1-lock
   srwxr-xr-x. 1 moo moo 0 Dec  5 16:47 /tmp/.X11-unix/X1
   -rw-r--r--. 1 moo moo 11 Dec  5 16:47 /tmp/.X1-lock

   $ cat /tmp/.X1-lock
        15259

   $ ps -p 15259 -o pid,cmd
     15259 cosmic-comp
   ```

5. There was no Xwayland crash record, no SELinux denial, and no OOM kill. The compositor simply had a socket with no server behind it. That matches upstream issue [#2906](https://github.com/pop-os/cosmic-comp/issues/2906): COSMIC 1.12 starts Xwayland on demand, Xwayland exits when its last X client disconnects, and `cosmic-comp` never respawns it. Every X11 app then fails until the user logs out and back in.

## Fix (manual, no logout)

The X socket lives in a world-writable directory and is owned by the user, so no root is needed. Replace the dead `:1` socket with a fresh rootless Xwayland:

```
rm -f /tmp/.X1-lock /tmp/.X11-unix/X1
XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 setsid Xwayland :1 -rootless -noreset >/tmp/opencode/xwayland-1.log 2>&1 &
sleep 1
DISPLAY=:1 xdpyinfo | head -4
```

Expected output:

```
name of display:    :1
version number:    11.0
vendor string:     The X.Org Foundation
vendor release number:    12401015
X.Org version: 24.1.15
```

Then launch Steam normally, with `DISPLAY=:1` (a menu launch already has it) or from a shell:

```
DISPLAY=:1 XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 steam
```

`-noreset` matters: it keeps Xwayland alive when Steam exits, so the display does not die again the moment the last X client disconnects.

### Guarded one-liner for next time

If the same thing happens again, use this single line. The guard refuses to touch a healthy display, so it cannot stomp on a working Xwayland:

```
DISPLAY=:1 xdpyinfo >/dev/null 2>&1 || { rm -f /tmp/.X1-lock /tmp/.X11-unix/X1; XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 setsid Xwayland :1 -rootless -noreset >/tmp/xwayland-1.log 2>&1 & }; sleep 1; DISPLAY=:1 xdpyinfo >/dev/null && echo "X11 restored"
```

Run it as `moo`, not with `sudo`. From an SSH shell, the `XDG_RUNTIME_DIR` and `WAYLAND_DISPLAY` values above are what the graphical session uses.

## Verification

1. The socket was listening again:

   ```
   $ ss -xl | grep X1
   u_str LISTEN 0 4096 /tmp/.X11-unix/X1 ...
   ```

2. Steam's whole runtime came up, including the Steam Runtime container and `steamwebhelper`, and it logged in with the existing token:

   ```
   $ tail -1 ~/.local/share/Steam/logs/steamui_login.txt
   [2026-12-12 20:20:32] [ WaitingForLibraryReady ] SetLoginState: Success - OK
   ```

   There were 17 live unix-socket connections to `/tmp/.X11-unix/X1` at that point.

3. The UI was actually mapped, not merely running. `wmctrl` cannot answer this on a foreign Xwayland (no EWMH window manager), so a small Xlib probe listed the mapped top-level windows:

   ```
   0x1c0003f mapped=1 geom=2560x1404+0+0 class=steamwebhelper/steam name=Steam
   0x1c00047 mapped=1 geom=706x830+927+287  class=steamwebhelper/steam name=Special Offers
   ```

   Both are visible, mapped Steam windows.

## Gotchas

- **`pkill -f 'Xwayland :2'` kills your own shell.** The pattern matches the shell's command line, which contains the pattern. It killed the SSH command mid-run with SIGTERM. Use `pgrep -x Xwayland` and kill a specific PID instead.
- **`wmctrl`/EWMH tools fail on a hand-started Xwayland.** There is no X window manager attached to it, so `_NET_CLIENT_LIST` does not exist. That is expected and does not mean the window is invisible. Use a direct Xlib probe if you need proof.
- **No `-auth` needed here.** This box has no `~/.Xauthority` and the local socket is world-accessible. Do not copy the workaround from the GitHub issue verbatim with `-auth ~/.Xauthority`; it does not exist here.
- **The hand-started Xwayland is not integrated with `cosmic-comp`'s XWM.** Basic windows work, but there is no X11 <-> Wayland clipboard bridging and no EWMH window management (no `_NET_CLIENT_LIST`, no X-side maximize/state semantics). Steam itself is fine. For full integration, log out and back in so `cosmic-comp` owns the Xwayland again.
- **Do not run the workaround while `xdpyinfo :1` succeeds.** The guarded one-liner handles that check for you.

## Not verified

- Whether a Proton game launches and renders after this workaround. Only the Steam client UI and login were verified.
- Behaviour after the next logout/login. Expected: `cosmic-comp` starts its own on-demand Xwayland again, and the bug can recur whenever the last X11 client exits. Fedora 44 had no newer `cosmic-comp` than `1.12.0-2.fc44` as of 2026-12-12 (`dnf check-update cosmic-comp cosmic-session` returned nothing), and issue #2906 was still open.
- Whether `cosmic-comp` would fight a manually started Xwayland if it ever tried to respawn one. It did not during this session.

## Related

- [[cosmic-bg-wl-shm-pool-protocol-error-wallpaper-stuck-2026-12-09]]: another COSMIC 1.12 session daemon that died and needed a restart; same "component dead, session alive" pattern.
- [[cosmic-volume-keys-dead-settings-daemon-socket-unlinked-2026-12-06]]: COSMIC session daemon socket left dead, similar diagnostic shape.

## References

- [pop-os/cosmic-comp issue #2906: on-demand XWayland does not respawn after it exits, X11 apps permanently fail until re-login](https://github.com/pop-os/cosmic-comp/issues/2906) : the exact bug and the manual-Xwayland workaround this session used.
- [Reddit r/pop_os: "Is there a way to restart XWayland on COSMIC DE?"](https://www.reddit.com/r/pop_os/comments/1d8ca5h/is_there_a_way_to_restart_xwayland_on_cosmic_de/) : corroborates that COSMIC has no supported Xwayland restart path and that re-login is the usual remedy.
