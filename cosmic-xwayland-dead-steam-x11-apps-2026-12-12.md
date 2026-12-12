---
type: troubleshooting
tags: [cosmic-desktop, cosmic-comp, xwayland, steam, gamescope, fedora, wayland, x11, gaming]
created: 2026-12-12
last_verified: 2026-12-12
status: current
---

# Steam won't open on COSMIC: dead on-demand Xwayland, and a manual Xwayland is invisible without XWM

Clicking Steam did nothing. Steam's logs showed `XOpenDisplay failed` / `Unable to open X11 display, exiting`, but Steam was fine. The COSMIC session had no Xwayland, so every X11 app was failing. The first fix attempt (start Xwayland by hand on `:1`) produced a live X server but no visible windows, because a foreign Xwayland has no X window manager attached inside `cosmic-comp`. The working no-logout fix was to run Steam inside nested `gamescope`, which brings its own Xwayland and XWM.

Upstream bug is still open as of 2026-12-12; see the Upstream status section below.

## Time estimate

Total wall clock from the failed launch to a visible, logged-in Steam window: **about 27 minutes**, but most of that was the failed first approach and verification.

| Step | Time | Kind |
|---|---|---|
| Read Steam logs, confirm `XOpenDisplay` failure | ~2 min | measured (20:15:12 to 20:15:22) |
| Check session, confirm no Xwayland and a stale socket | ~2 min | measured (20:18 to 20:19) |
| Start a spare Xwayland on `:2`, prove the X server works | < 1 min | measured |
| Start Xwayland on `:1`, launch Steam | ~2 min | measured (20:19 to 20:21) |
| Discover no window was actually drawn; screenshot proof | ~17 min | measured (20:21 to 20:38, includes user feedback and re-check) |
| Launch Steam inside nested gamescope, verify with screenshot | ~2 min | measured (20:39 to 20:41) |
| Relaunch without `--steam`, verify library renders | ~1 min | measured (20:42) |
| Research Big Picture cause, add `-nobigpicture`, wire app-menu wrapper | ~10 min | measured (20:56 to ~21:06, includes subagent research) |

The 17-minute detour is the lesson: a mapped X window is not proof that the compositor draws it.

## Symptom

Launching Steam from the COSMIC app library produced no window. `~/.local/share/Steam/.crash` appeared (0-byte marker, a red herring). `~/.local/share/Steam/logs/console-linux.txt` had the real error:

```
[2026-12-12 20:15:22] CBaseLinuxUpdateUI::BaseCreateWindow: XOpenDisplay failed
[2026-12-12 20:15:22] Error: Check your DISPLAY environment variable and make sure that you have enabled X.
[2026-12-12 20:15:22] Unable to open X11 display, exiting
```

The user journal showed the transient app unit exiting:

```
Dec 12 20:15:22 fedora systemd[1618]: app-steam@T6PCtX8C.service: Main process exited, code=exited, status=1/FAILURE
Dec 12 20:15:22 fedora systemd[1618]: app-steam@T6PCtX8C.service: Failed with result 'exit-code'.
```

## Environment

- Fedora 44 Workstation, COSMIC desktop on Wayland (`XDG_SESSION_TYPE=wayland`, `Desktop=COSMIC`)
- `cosmic-comp-1.12.0-2.fc44`, `cosmic-session-1.12.0-2.fc44`
- `steam-1.0.0.87-4.fc44` (native Fedora package, not Flatpak)
- `xorg-x11-server-Xwayland-24.1.15-1.fc44`, `gamescope-3.16.31-1.fc44`
- Session up 7 days, `DISPLAY=:1`, `WAYLAND_DISPLAY=wayland-1`, `XDG_RUNTIME_DIR=/run/user/1000`, no `XAUTHORITY`

## Diagnosis

1. Steam package and paths were intact:

   ```
   $ rpm -qf /usr/bin/steam
   steam-1.0.0.87-4.fc44.x86_64
   ```

2. COSMIC itself was healthy: `cosmic-comp`, `cosmic-session`, panel and applets had been running for 7 days, and `/run/user/1000/wayland-1` existed.

3. The X side was dead:

   ```
   $ pgrep -a Xwayland
   (no output)

   $ DISPLAY=:1 xdpyinfo | head -2
   xdpyinfo:  unable to open display ":1".
   ```

4. The leftover socket was created by the compositor, not by a surviving X server. `/tmp/.X1-lock` contained `cosmic-comp`'s own PID:

   ```
   $ ls -l /tmp/.X11-unix/X1 /tmp/.X1-lock
   srwxr-xr-x. 1 moo moo  0 Dec  5 16:47 /tmp/.X11-unix/X1
   -rw-r--r--. 1 moo moo 11 Dec  5 16:47 /tmp/.X1-lock

   $ cat /tmp/.X1-lock
        15259

   $ ps -p 15259 -o pid,cmd
     15259 cosmic-comp
   ```

5. No Xwayland crash record, no SELinux denial, no OOM kill. This matches upstream issue [#2906](https://github.com/pop-os/cosmic-comp/issues/2906): COSMIC starts Xwayland on demand, Xwayland exits when its last X client disconnects, and `cosmic-comp` never respawns it. All X11 apps then fail until re-login.

## Dead end: a hand-started Xwayland is not visible

Replacing the dead socket with a fresh rootless Xwayland gives a working X server:

```
rm -f /tmp/.X1-lock /tmp/.X11-unix/X1
XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 setsid Xwayland :1 -rootless -noreset >/tmp/opencode/xwayland-1.log 2>&1 &
DISPLAY=:1 xdpyinfo | head -4
```

`xdpyinfo` succeeds, and Steam starts, logs in (`SetLoginState: Success - OK`) and reports mapped windows:

```
0x1c0003f mapped=1 geom=2560x1404+0+0 class=steamwebhelper/steam name=Steam
0x1c00047 mapped=1 geom=706x830+927+287  class=steamwebhelper/steam name=Special Offers
```

But **nothing appears on screen**, confirmed by a full-screen capture with `cosmic-screenshot` that showed only the terminal. The reason: the compositor's X window manager (`XWM`) is attached to the Xwayland instance `cosmic-comp` spawned itself. A hand-started Xwayland is just another Wayland client to `cosmic-comp`; no XWM creates Wayland surfaces for its X windows, so the X server thinks the windows are mapped while the compositor draws nothing.

Killing that hand-started Xwayland and removing `/tmp/.X1-lock` and `/tmp/.X11-unix/X1` is important before logging out, otherwise the next session's `cosmic-comp` can collide with the stale display when it tries to start its own.

## Working fix without logout: nested gamescope

`gamescope` is a nested compositor with its own Xwayland and its own XWM. Run it fullscreen with the desktop UI forced:

```
DISPLAY=:1 XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 setsid gamescope -f -W 2560 -H 1404 -- steam -nobigpicture >/tmp/opencode/gamescope-steam.log 2>&1 &
```

Verified: a fullscreen 2560x1404 gamescope session rendered Hollow Knight: Silksong over the whole output, with no COSMIC panel and no window borders. The earlier `-w 1700 -h 950` version was a window, which left the panel's reserved strip visible. `-f` requests fullscreen from COSMIC; `-W 2560 -H 1404` sets the internal game resolution.

## Why Steam opened in Big Picture instead of desktop mode

The launch command contained neither `-tenfoot` nor `-gamepadui`, which are the documented flags that request Big Picture. It was still Big Picture because Steam detects the gamescope session:

- gamescope sets `GAMESCOPE_WAYLAND_DISPLAY` unconditionally, even without its `--steam` flag, and also sets `XDG_CURRENT_DESKTOP=gamescope` and `ENABLE_GAMESCOPE_WSI=1`.
- Steam's Tenfoot UI reads those variables as "running inside gamescope". On this machine it started in Big Picture even with no UI flag and no saved `StartupMode`; upstream documents that the same detection changes the Big Picture power menu and removes the normal exit path ([steam-for-linux#11241](https://github.com/ValveSoftware/steam-for-linux/issues/11241), [#14010](https://github.com/ValveSoftware/steam-for-linux/issues/14010)). Whether detection alone selects the startup UI is not vendor-documented, so treat that as inferred rather than proven.
- `--steam` is not the cause. In gamescope source, `-e/--steam` only exports `STEAM_GAMESCOPE_*` integration variables; it does not launch Steam and does not request Big Picture.
- A saved preference was also ruled out: `registry.vdf` had no `StartupMode` key and `config.vdf`/`localconfig.vdf` had no Big Picture key, checked again after Steam had exited once.

The running `steamwebhelper` confirmed the mode: `-uimode=4` in Big Picture, versus `-uimode=7` in the earlier desktop run.

## Forcing the desktop UI and fixing the app menu

`-nobigpicture` is Valve's documented flag for regular mode. The app menu now goes through `~/.local/bin/steam-cosmic`:

```bash
#!/usr/bin/env bash
set -u

if DISPLAY=:1 xdpyinfo >/dev/null 2>&1; then
    exec /usr/bin/steam -nobigpicture "$@"
fi

exec gamescope -f -W 2560 -H 1404 -- /usr/bin/steam -nobigpicture "$@"
```

It tries the native path first, so a fresh COSMIC session with a working Xwayland gets normal Steam automatically. It falls back to gamescope only while Xwayland is dead.

The desktop entry override lives at `~/.local/share/applications/steam.desktop`, a copy of `/usr/share/applications/steam.desktop` with every `Exec=/usr/bin/steam` rewritten to `Exec=/home/moo/.local/bin/steam-cosmic`. That makes the COSMIC app menu and `steam://` URLs use the wrapper. `desktop-file-validate` reports only the same cosmetic hints as the system file.

Testing the wrapper through a systemd user unit (the way the app menu launches it) started gamescope and Steam correctly:

```
$ systemd-run --user --unit=steam-cosmic-test --collect /home/moo/.local/bin/steam-cosmic
Running as unit: steam-cosmic-test.service
```

A full-screen capture then showed the Steam window rendered on COSMIC, and a Proton game (Hollow Knight: Silksong, AppId 1030300) launched from it.


## Proper fix

Log out and back in. `cosmic-comp` then starts its own on-demand Xwayland with the XWM attached, and Steam works from the normal launcher again.

The bug can recur whenever the last X11 client exits, because the compositor still does not respawn Xwayland. A possible mitigation is to keep one lightweight X11 client connected for the life of the session so Xwayland never sees zero clients, but that was not tested here. Until upstream fixes it, the gamescope command above is the fallback that does not require logging out.

## Upstream status

Checked 2026-12-12:

- [pop-os/cosmic-comp#2906](https://github.com/pop-os/cosmic-comp/issues/2906) is **open**, with zero comments, no labels, no milestone, and no linked pull request. GitHub shows no development branch or PR referencing it.
- Fedora 44 has no newer build: `cosmic-comp-1.12.0-2.fc44` is the newest in `fedora`, `updates`, and `updates-testing`. A search of `cosmic-comp` issues for "xwayland respawn" returns only this report and related Xwayland issues, no fix.

## Gotchas

- **Gamescope without `-f` is a window.** It gets a normal COSMIC toplevel, so the panel keeps its reserved strip and games are not fullscreen. Add `-f` (and drop `-w/-h`) for a fullscreen session.
- **A mapped X window does not mean it is visible.** `XGetWindowAttributes` returning `IsViewable`, and `wmctrl` finding nothing, both say nothing about whether `cosmic-comp` drew it. Use `cosmic-screenshot --interactive=false --notify=false -s <dir>` for ground truth.
- **A foreign Xwayland has no XWM.** It cannot display windows under COSMIC no matter how healthy `xdpyinfo` looks.
- **`pkill -f 'Xwayland :2'` kills your own shell.** The pattern matches the shell command line. Kill a specific PID from `pgrep -x Xwayland` instead.
- **Clean up the stale display before logout.** Kill the hand-started Xwayland and remove `/tmp/.X1-lock` and `/tmp/.X11-unix/X1`, or the next session may fight over `:1`.
- **Gamescope windows are normal COSMIC windows.** Input, focus and resizing go through the compositor, so Alt-Tab and mouse work as usual.

## Not verified

- A Proton game (Hollow Knight: Silksong) rendered fullscreen under the gamescope session with no COSMIC panel, confirmed by a 2560x1404 capture. Frame pacing, HDR and controller behaviour were not measured.
- Whether `-nobigpicture` fully restores the desktop UI inside gamescope. The flag is documented by Valve and is now in the wrapper, but the verification capture caught the game fullscreen instead of the Steam library, so the next launch still needs confirmation.
- Whether keeping a persistent X11 client prevents the bug after re-login.
- Behaviour on a fresh login after removing the hand-started Xwayland.

## Related

- [[cosmic-bg-wl-shm-pool-protocol-error-wallpaper-stuck-2026-12-09]]: another COSMIC 1.12 daemon that died while the session stayed alive.
- [[cosmic-volume-keys-dead-settings-daemon-socket-unlinked-2026-12-06]]: same "component dead, session alive" diagnostic shape.

## References

- [pop-os/cosmic-comp issue #2906: on-demand XWayland does not respawn after it exits](https://github.com/pop-os/cosmic-comp/issues/2906) : the underlying bug, still open when checked on 2026-12-12.
- [Reddit r/pop_os: "Is there a way to restart XWayland on COSMIC DE?"](https://www.reddit.com/r/pop_os/comments/1d8ca5h/is_there_a_way_to_restart_xwayland_on_cosmic_de/) : corroborates that COSMIC has no supported Xwayland restart path and that re-login is the usual remedy.
- [Valve Developer Community: Command line options (Steam)](https://web.archive.org/web/20251230201815/https://developer.valvesoftware.com/wiki/Command_line_options_(Steam)) : documents `-bigpicture`, `-tenfoot`, `-gamepadui` and `-nobigpicture`.
- [Steam Support: Steam's Big Picture mode](https://help.steampowered.com/en/faqs/view/3725-76D3-3F31-FB63) : how to exit Big Picture and the interface setting behind it.
- [steam-for-linux #11241: Incorrect power menu when running under Gamescope](https://github.com/ValveSoftware/steam-for-linux/issues/11241) : Steam's Tenfoot UI detects gamescope through `GAMESCOPE_WAYLAND_DISPLAY`, the same detection that selects the Gamepad UI.
- [steam-for-linux #14010: "Switch to Desktop" does nothing without `-steamos3`](https://github.com/ValveSoftware/steam-for-linux/issues/14010) : the inert desktop switch and the `-steamos3` workaround.
- [GamingOnLinux forum: force Steam not to start in Big Picture](https://www.gamingonlinux.com/forum/topic/5517/) : the community-documented `StartupMode` key in `registry.vdf`, checked and found absent here.
- [ArchWiki: Steam](https://wiki.archlinux.org/title/Steam) : `-tenfoot` in the display-manager recipe and the `-steamdeck` warning.
