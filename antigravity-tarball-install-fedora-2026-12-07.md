---
type: how-to
tags: [antigravity, linux, fedora, electron, install, desktop-entry, asar]
created: 2026-12-07
last_verified: 2026-12-07
status: current
---

# Installing Google Antigravity from the Linux tarball on Fedora 44

Google ships Antigravity for Linux as a self-contained Electron tarball (`Antigravity-x64/`, app version 2.36.0, Electron runtime 44.9.1). There is no RPM and no installer script. The tarball has no icon file and no `.desktop` entry, so a plain `tar -xzf` gets you a running app but not a launchable icon in the app grid. This note records the install that was done on this workstation (Fedora 44 Workstation, Wayland, SELinux enforcing), including how the icon was pulled out of `app.asar` and how the Wayland `app_id` was verified.

## Time estimate

Total wall clock: **about 3 minutes**, measured from the first command to the final launcher test.

| Step | Time | Kind |
|---|---|---|
| Extract tarball to `/opt` (205 MB gz, 550 MB unpacked) | 1.3 s | measured (`time sudo tar`) |
| Symlink, extract icon from asar, write `.desktop`, validate | ~10 s | measured |
| Smoke test launch, confirm renderers/sandbox | ~15 s | measured (fixed `sleep 12`) |
| Confirm Wayland `app_id` via `WAYLAND_DEBUG=1` run | 15 s | measured (fixed 15 s `timeout`) |
| `gtk-launch` verification | ~10 s | measured (fixed `sleep 10`) |

The dominant cost is reading the 205 MB archive once, not the install logic.

## Environment

- Fedora Linux 44 Workstation, x86_64, `XDG_SESSION_TYPE=wayland`
- SELinux `Enforcing`
- `/proc/sys/user/max_user_namespaces` = 253145 (unprivileged user namespaces available)
- Passwordless sudo available for the install steps

## 1. Inspect the archive before touching anything

```bash
ls -la /home/moo/Downloads/Antigravity.tar.gz
file /home/moo/Downloads/Antigravity.tar.gz
tar -tzf /home/moo/Downloads/Antigravity.tar.gz | head -20
tar -xzOf /home/moo/Downloads/Antigravity.tar.gz Antigravity-x64/version
```

Findings:

- single top-level directory `Antigravity-x64/`, so extraction needs `--strip-components=1`
- `Antigravity-x64/version` contains `44.9.1` (Electron version); the app itself reports `2.36.0` in its logs
- `chrome-sandbox` is present but not setuid (`-rwxr-xr-x`)
- confirmed absence of any icon: `tar -tzf ... | grep -iE 'icon|\.png'` returned nothing

## 2. Extract to `/opt`

```bash
sudo mkdir -p /opt/antigravity
time sudo tar -xzf /home/moo/Downloads/Antigravity.tar.gz -C /opt/antigravity --strip-components=1
ls -la /opt/antigravity | head -20
```

`/opt` is the right place for a vendor bundle like this: root-owned, not on `PATH` by accident, and its content is a single self-contained directory. Fedora's default SELinux label for `/opt` content (`usr_t`) is fine, so no `chcon` or `semanage fcontext` step was needed.

## 3. Do NOT set the setuid bit on `chrome-sandbox`

The usual Electron-on-Linux advice is `sudo chown root:root chrome-sandbox && sudo chmod 4755 chrome-sandbox`. On Fedora 39+ that is unnecessary because unprivileged user namespaces are enabled. Verify first:

```bash
cat /proc/sys/user/max_user_namespaces    # 253145 here
```

Then launch the app once and look at the renderer command line. If the sandbox is working through user namespaces, the renderer carries `--enable-sandbox` and no error dialog appears:

```bash
pgrep -fa 'antigravity --type=renderer' | head -2
```

Observed here: `--type=renderer ... --enable-sandbox --ozone-platform=wayland ...`. No sandbox failure, no `--no-sandbox` fallback, and no AVC denial:

```bash
sudo ausearch -m avc -ts recent | grep -i antigravity
```

Also checked the app's own log, which is the first place sandbox/GPU problems show up as fatals:

```bash
cat /home/moo/.config/Antigravity/logs/main.log
```

Two harmless warnings appear and are expected for a tarball install:

- `[AutoUpdater] ... APPIMAGE env is not defined, current application is not an AppImage`
- `[IDE Wizard] /home/moo/.gemini/antigravity not found — user was not migrated, skipping.`

The auto-updater warning matters: `resources/app-update.yml` points at a generic manifest URL, and Electron's updater cannot replace an extracted tarball in place on Linux. Updating means downloading a fresh tarball and repeating this install.

## 4. Put `antigravity` on `PATH`

```bash
sudo ln -sfn /opt/antigravity/antigravity /usr/local/bin/antigravity
which antigravity     # /usr/local/bin/antigravity
```

## 5. Extract the icon out of `app.asar`

The tarball has no `.png`/`.svg`/`.ico` anywhere, but the app ships a 512x512 icon inside the asar archive at `/icon.png`. Listing asar contents and pulling one file out needs no npm install; the header is a pickled JSON blob and the file offsets are relative to the end of that header.

```bash
python3 - <<'EOF'
import json, struct
p = '/opt/antigravity/resources/app.asar'
f = open(p, 'rb')
hdr = f.read(16)
hsize = struct.unpack('<I', hdr[12:16])[0]
f.seek(16)
j = json.loads(f.read(hsize).decode('utf-8', 'ignore'))
base = 16 + hsize          # <-- note: 16, not 8
e = j['files']['icon.png']
f.seek(base + int(e['offset']))
open('/home/moo/.local/share/icons/antigravity.png', 'wb').write(f.read(e['size']))
EOF
file /home/moo/.local/share/icons/antigravity.png
```

Expected: `PNG image data, 512 x 512, 8-bit/color RGBA, non-interlaced`.

**Gotcha that cost a detour:** the first attempt used `base = 8 + hsize` and produced a file whose first bytes were `ion);\n}\n` followed by the PNG magic. The JSON payload and the data both start 8 bytes later than that formula suggests, because the archive begins with two 8-byte pickle length fields before the JSON. The quick empirical fix, if a future archive format shifts again, is to probe a few offsets and look for `\x89PNG`:

```python
for adj in (0, 4, 8, 12):
    f.seek(base + int(e['offset']) + adj)
    print(adj, f.read(8))
```

Good asar extraction libraries (`npx @electron/asar extract-file`) sidestep this, at the cost of a node dependency.

## 6. Create the desktop entry

`~/.local/share/applications/antigravity.desktop`:

```ini
[Desktop Entry]
Version=1.0
Type=Application
Name=Antigravity
GenericName=Code Editor
Comment=Google's agentic coding IDE
TryExec=/opt/antigravity/antigravity
Exec=/opt/antigravity/antigravity %U
Icon=/home/moo/.local/share/icons/antigravity.png
StartupNotify=true
StartupWMClass=Antigravity
Terminal=false
Categories=Development;IDE;
Keywords=antigravity;ide;editor;code;
```

Then:

```bash
desktop-file-validate /home/moo/.local/share/applications/antigravity.desktop   # silent, rc=0
update-desktop-database /home/moo/.local/share/applications
```

## 7. Verify the Wayland `app_id` matches the desktop file

This is the step most tarball guides skip, and it decides whether GNOME shows the right icon or a generic one. On Wayland, a window is associated with a `.desktop` file by comparing the `xdg_toplevel.set_app_id` string to the desktop file's basename. `productName` in `resources/app.asar`'s `package.json` is `Antigravity` (capital A), which would suggest the wrong name, so measure it instead of guessing:

```bash
pkill -f '^/opt/antigravity/antigravity'
WAYLAND_DEBUG=1 timeout 15 /usr/local/bin/antigravity >/tmp/opencode/wayland-debug.log 2>&1
grep -o 'set_app_id([^)]*)' /tmp/opencode/wayland-debug.log | sort -u
```

Observed:

```
set_app_id("antigravity")
```

Lowercase, matching the `package.json` `name` field, so `antigravity.desktop` is the correct basename and `Icon=` resolves. If a future version switches to `productName`, the fix is either renaming the file to `Antigravity.desktop` or launching with `--class=antigravity`.

`StartupWMClass=Antigravity` is retained for X11/XWayland sessions, where the class comes from the window title rather than the app id.

## 8. Launch from the app grid, not just the shell

```bash
gtk-launch antigravity
sleep 10
pgrep -fa '^/opt/antigravity/antigravity --type=renderer' | wc -l    # 3
pgrep -f '^/opt/antigravity/antigravity$' >/dev/null && echo "APP RUNNING"
```

`gtk-launch` exercises the same path GNOME uses to start a desktop entry. Three renderer processes (hub window plus its views) and a live main process confirm success. The app port is dynamic (`https://127.0.0.1:<port>/`), so nothing to firewall.

## Files touched

| Path | Purpose |
|---|---|
| `/opt/antigravity/` | vendor bundle (root-owned, ~550 MB on disk) |
| `/usr/local/bin/antigravity` | symlink to `/opt/antigravity/antigravity` |
| `~/.local/share/icons/antigravity.png` | icon, extracted from `app.asar` |
| `~/.local/share/applications/antigravity.desktop` | app grid entry |
| `~/.config/Antigravity/` | app state, created on first run |

## Uninstall

```bash
rm -f /usr/local/bin/antigravity
rm -f ~/.local/share/applications/antigravity.desktop
rm -f ~/.local/share/icons/antigravity.png
rm -rf /opt/antigravity
rm -rf ~/.config/Antigravity
update-desktop-database ~/.local/share/applications
```

## What was not verified

- Not signed/hashed against a vendor checksum. Google's download page does not publish one alongside the tarball as far as this session found, so integrity rests on TLS to the download host.
- Only the Wayland session was exercised. X11 behaviour, `StartupWMClass` matching, and fractional-scaling on X11 are untested.
- The login/OAuth flow and the IDE-side "wizard" were shown but not completed; the install was validated up to a rendered window.
- Auto-update was observed to be inert by design (see step 3) but was not tested by publishing a newer tarball.

## Related

- [[fedora-43-to-44-cosmic-upgrade-2026-11-30]] — host baseline this install ran on
- [[flameshot-14-to-15-local-rpm-rebuild-2026-12-04]] — another "vendor does not ship for Fedora" install path
- [[agentmemory-shared-mcp-multi-host-setup]] — MCP wiring, relevant if Antigravity is later connected to the memory server

## References

- [Google Antigravity download page](https://antigravity.google/download/) — official tarball source, no checksums published
- [Install Antigravity IDE on Linux (.tar.gz guide)](https://bysakib.com/blog/install-antigravity-ide-linux) — background on the Electron sandbox and `.desktop` steps
- [How to Install Google Antigravity on Ubuntu](https://linuxcapable.com/how-to-install-google-antigravity-on-ubuntu-linux/) — background on tarball layout and install location conventions
- [Install Antigravity 2.0 / Antigravity IDE on Linux from the official tarball (gist)](https://gist.github.com/mattezell/febc265a34f9f60058fa48d0f000364d) — notes that Electron's updater cannot replace an extracted tarball install on Linux
- [antigravity-ide-installer-linux (unofficial script)](https://github.com/zoro0x0/antigravity-ide-installer-linux) — reference for the chrome-sandbox and desktop-entry fixes
