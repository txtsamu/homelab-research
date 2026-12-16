---
type: build-log
tags: [fedora, fedora-44, cosmic, mission-center, flatpak, native-build, meson, rust, gtk4, libadwaita, dnf, bloatware]
created: 2026-12-17
last_verified: 2026-12-17
status: current
---

# Replace Flatpak Mission Center with a native Fedora 44 build

Follow-up to [[fedora-cosmic-bloatware-audit-2026-12-17]]. The request was to remove the Flatpak apps, build and install Mission Center natively from source, remove the GNOME leftovers, keep printer/scanner and virtualization, and remove Japanese/Chinese/Korean input support.

Repository: `https://gitlab.com/mission-center-devs/mission-center`, branch `main`, commit `d209a06` (`v1.2.0-88-gd209a06`), built version `1.2.0`.

## Time estimate

| Step | Wall clock | Kind |
|---|---|---|
| Flatpak app/runtime removal and data cleanup | a few seconds | estimate (commands returned immediately) |
| Build dependencies (`dnf install`, 33 packages, 22.8 MiB download) | about 15 s | estimate (dnf showed 5 s download) |
| GNOME leftover removal (10 packages, 20 MiB) | a few seconds | estimate |
| Input-method removal (31 packages + 4 ibus libs, 427 MiB + 991 KiB) | a few seconds each | estimate |
| Meson configure (`meson setup build-meson-release -Dbuildtype=release`) | about 5 s | measured (05:38:25 to build start 05:38:30) |
| Release build (`ninja -C build-meson-release`) | 2 m 15 s | measured (05:38:30 to 05:40:45) |
| Install (`sudo ninja -C build-meson-release install`) | under 1 s | measured (05:40:50, same second) |
| Launch smoke test (`timeout 6s missioncenter`) | 6 s | measured (stayed alive, exit 124) |

Overall task wall clock was about 12 minutes including investigation and checks (estimate; timestamped build/install steps ran 05:38:25 to 05:41:07 WIB). If doing this from scratch with dependencies already installed, budget about 3 minutes for configure plus build plus install.

## 1. Remove Flatpaks

```bash
sudo flatpak uninstall --all --noninteractive
sudo flatpak uninstall --unused --noninteractive
flatpak list --columns=ref
```

This removed both apps and all runtimes: `io.missioncenter.MissionCenter`, `md.obsidian.Obsidian`, `org.gnome.Platform` 49, `org.freedesktop.Platform` 25.08 plus GL/GL32/Compat.i386/MangoHud layers. `flatpak list` is now empty.

User data under `~/.var/app` was then removed (936 MB total, including stale data for already-uninstalled Stremio 795 MB and protontricks 115 MB, plus Mission Center 5.1 MB and Obsidian 22 MB):

```bash
rm -rf ~/.var/app/com.github.Matoking.protontricks \
       ~/.var/app/com.stremio.Stremio \
       ~/.var/app/io.missioncenter.MissionCenter \
       ~/.var/app/md.obsidian.Obsidian
```

Obsidian's actual vault remains at `~/data/Documents/Obsidian Vault`.

Note: the `flatpak` RPM remains installed, and `/var/lib/flatpak` still holds about 184 MB of appstream/repo cache (`appstream` 126 MB, `repo` 51 MB, `oci` 7 MB). No Flatpak apps or runtimes remain.

## 2. Install native build dependencies

The machine already had Rust 1.100, Cargo, CMake 4.3, GCC 16.2, `glib2-devel` 2.88.4, `systemd-devel` 259, `patch`, `gettext`, and `desktop-file-utils`. Missing pieces installed from Fedora:

```bash
sudo dnf install -y meson blueprint-compiler gtk4-devel libadwaita-devel libdrm-devel mesa-libgbm-devel
```

Versions satisfied the BUILD.md minimums: GTK 4.22.5, libadwaita 1.9.4, GLib 2.88.4, Meson 1.11.2, blueprint-compiler from Fedora (so the Meson `blueprint-compiler.wrap` download was not used), Rust 1.100.0.

## 3. Remove GNOME leftovers without touching virtualization

Removing `gnome-boxes` alone cascaded into 50+ QEMU/libvirt/spice/etc. packages because DNF treated them as dependencies of `gnome-boxes`. To keep virtualization, all 117 installed packages matching `qemu*`, `libvirt*`, `virt-*`, `virtiofsd`, `edk2*`, `swtpm*`, `seabios*`, `spice*`, `gvnc*`, `gtk-vnc*`, `virglrenderer`, `rutabaga*`, `libguestfs*`, `genisoimage`, `device-mapper-multipath*`, `libblkio`, `libcacard`, `libphodav`, `libusal`, `usbredir` were marked user-installed first:

```bash
virt_pkgs=$(rpm -qa --qf '%{NAME}\n' | grep -E '^(qemu|libvirt|virt-|virtiofsd|edk2|swtpm|seabios|seavgabios|spice|usbredir|virglrenderer|rutabaga|python3-libvirt|libguestfs|gvnc|gtk-vnc|libcacard|libphodav|libblkio|libusal|genisoimage|device-mapper-multipath)' | sort -u)
sudo dnf mark user -y $virt_pkgs
dnf remove --assumeno gnome-boxes gnome-contacts gnome-weather gnome-clocks gnome-connections gnome-tweaks gnome-extensions-app baobab
sudo dnf remove -y gnome-boxes gnome-contacts gnome-weather gnome-clocks gnome-connections gnome-tweaks gnome-extensions-app baobab
```

Gotcha: the first `dnf mark user` without `-y` aborted at the confirmation prompt and changed nothing, so the dry-run still wanted to remove QEMU packages. Re-running with `-y` changed 115 package reasons (117 names selected). The dry-run then removed only 10 packages and 20 MiB: `baobab`, `folks`, `gnome-boxes`, `gnome-clocks`, `gnome-connections`, `gnome-contacts`, `gnome-extensions-app`, `gnome-tweaks`, `gnome-weather`, `libportal-gtk3`.

Kept as requested: printer/scanner stack (`hplip`, `gutenprint`, `sane-backends`, `simple-scan`, `cups`, 22 matched packages) and virtualization (`libvirt-daemon-kvm`, `qemu-kvm`, `virtiofsd`, `virt-manager-common` still installed; `virtqemud.socket` active; `cups` active). `gnome-system-monitor`, `gnome-calculator`, `gnome-calendar`, `gnome-text-editor`, `gnome-disk-utility`, `gnome-logs`, `gnome-font-viewer`, `papers`, `loupe`, and `evince` were not touched because they were outside the agreed GNOME-leftover list.

## 4. Remove Japanese/Chinese/Korean input support

Removing the IME engines cascaded into `wl-clipboard`, `setxkbmap`, `google-noto-emoji-fonts`, `gdouros-symbola-fonts`, and several Python libraries. Those utilities were marked user-installed first:

```bash
sudo dnf mark user -y wl-clipboard setxkbmap google-noto-emoji-fonts gdouros-symbola-fonts python3-httpx python3-httpcore python3-h11 python3-anyio
sudo dnf remove -y anthy-unicode ibus-anthy ibus-anthy-python kasumi-common kasumi-unicode \
  ibus-chewing ibus-hangul libhangul ibus-libpinyin libpinyin libpinyin-data \
  ibus-m17n m17n-db m17n-lib ibus-typing-booster
sudo dnf remove -y ibus-libs ibus-gtk2 ibus-gtk3 ibus-gtk4
```

Removed 31 packages (427 MiB) in the first transaction and 4 remaining ibus libraries (991 KiB) in the second. `rpm -qa | grep -E '^ibus(-|$)'` now returns nothing. `wl-clipboard`, `setxkbmap`, and `google-noto-emoji-fonts` are still installed.

## 5. Build and install Mission Center

```bash
git clone https://gitlab.com/mission-center-devs/mission-center.git ~/code/src/mission-center
cd ~/code/src/mission-center
git submodule update --init --recursive   # graph-widget, magpie, app-rummage
meson setup build-meson-release -Dbuildtype=release
ninja -C build-meson-release
sudo ninja -C build-meson-release install
```

The clone was not recursive at first, so `git submodule update --init --recursive` was required. Submodules checked out: `subprojects/graph-widget` `cd7182e`, `subprojects/magpie` `a79a49e` (v1.1.0-70), and `subprojects/magpie/platform-linux/crates/app-rummage` `f286c503`.

Meson configure found libdrm 2.4.134, gbm 26.3.2, libudev 259, pkg-config, cmake, cargo, rustc, blueprint-compiler, msgfmt, desktop-file-validate, and glib-compile-schemas. Ninja completed with `RC=0`; Cargo reported `Finished release profile [optimized] target(s) in 1m 04s` for the main crate, with the full ninja build taking 2 m 15 s.

Installed artifacts:

- `/usr/local/bin/missioncenter` (4,039,424 bytes, mode 755)
- `/usr/local/share/applications/io.missioncenter.MissionCenter.desktop` (`Exec=missioncenter`, `desktop-file-validate` clean)
- `/usr/local/share/icons/hicolor/.../io.missioncenter.MissionCenter*.svg`
- `/usr/local/share/glib-2.0/schemas/io.missioncenter.MissionCenter.gschema.xml` plus compiled schema
- `/usr/local/share/missioncenter/missioncenter.gresource`
- locale `.mo` files under `/usr/local/share/locale/`

`ldd /usr/local/bin/missioncenter | grep 'not found'` returned nothing. Launch smoke test on the running Wayland session stayed alive for the full timeout and printed `Starting Mission Center v1.2.0`:

```console
$ timeout 6s missioncenter > /tmp/opencode/mission-center-launch.log 2>&1; echo "launch_rc=$?"
launch_rc=124
$ cat /tmp/opencode/mission-center-launch.log
MissionCenter::Application-Message: 05:41:07.000: Starting Mission Center v1.2.0
```

Exit 124 means `timeout` killed a still-running app, not a crash. The build directory was 2.3 GB, so after verifying the installed binary still launched with `timeout 3s` (again exit 124), `build-meson-release/` was removed to avoid leaving a cargo target tree in `~/code/src`. The checkout, including `.git` and submodules, is 37 MB.

## Verification summary

```console
$ flatpak list --columns=ref
(empty)
$ command -v missioncenter
/usr/local/bin/missioncenter
$ rpm -q hplip gutenprint sane-backends simple-scan cups libvirt-daemon-kvm qemu-kvm virtiofsd virt-manager-common wl-clipboard setxkbmap google-noto-emoji-fonts
... all installed ...
$ systemctl is-active virtqemud.socket cups
active
active
$ rpm -qa | grep -E '^ibus(-|$)'
(no output)
```

No GNOME leftover packages from the removal list remain (`gnome-boxes`, `gnome-contacts`, `gnome-weather`, `gnome-clocks`, `gnome-connections`, `gnome-tweaks`, `gnome-extensions-app`, `baobab` all absent).

## Gotchas

- Removing `gnome-boxes` or `ibus` without first marking collateral packages user-installed would have removed virtualization pieces, `wl-clipboard`, `setxkbmap`, and emoji fonts. Always dry-run first and protect the not-bloat packages.
- `dnf mark user` still asks for confirmation in this non-interactive shell unless `-y` is passed.
- The Flatpak command itself was left installed; only apps, runtimes, and app data were removed.
- The Meson wrap for blueprint-compiler was not needed because Fedora's `blueprint-compiler` package satisfied the dependency. No network fetch to download.gnome.org was required for that wrap.
- Installing to `/usr/local` means `missioncenter` is in `PATH` and the desktop file is picked up from `/usr/local/share/applications`; no `/usr`-owned files were overwritten.

## Not verified

- The GUI was only smoke-tested for process survival, not clicked through tab by tab; screenshots were not captured.
- No printer/scanner job and no VM boot were run; only package presence and service state were checked.
- The COSMIC launcher was not visually inspected after install; `desktop-file-validate` passed and the desktop file is installed.
- `/var/lib/flatpak` cache (about 184 MB) was left in place because the `flatpak` RPM is still installed.

## References

- [Mission Center GitLab repository](https://gitlab.com/mission-center-devs/mission-center)
- [Mission Center README (raw)](https://gitlab.com/mission-center-devs/mission-center/-/raw/main/README.md)
- [Mission Center BUILD.md](https://gitlab.com/mission-center-devs/mission-center/-/blob/main/BUILD.md)
- [Fedora / upstream Meson build requirements used in BUILD.md](https://gitlab.com/mission-center-devs/mission-center/-/blob/main/BUILD.md)
