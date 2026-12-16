---
type: investigation
tags: [fedora, fedora-44, cosmic, bloatware, audit, dnf, rpm, flatpak, cleanup]
created: 2026-12-17
last_verified: 2026-12-17
status: current
---

# Fedora 44 COSMIC bloatware audit (2026-12-17)

Read-only audit of installed software on the desktop looking for preinstalled clutter, duplicate apps, stale runtimes, and leftover package state. Nothing was removed.

## Time estimate

Total: about 5 minutes wall-clock (estimate; the session clock ran from roughly 05:20 to 05:26 WIB). All steps were local read-only queries. The four `dnf remove --assumeno` simulations together took roughly 20 seconds. No long-running builds, downloads, or reboots were involved.

## Host state at audit time

- OS: Fedora Linux 44 (Workstation Edition), kernel `7.3.8-200.fc44.x86_64` running.
- Desktop session: `COSMIC` on Wayland (not GNOME, not KDE).
- RPM database: 2,910 packages, 21.7 GB of package payload.
- Disk: `/` 475G total, 196G used, 276G available (42%).
- Flatpak: 3.6G under `/var/lib/flatpak`, two apps (`md.obsidian.Obsidian`, `io.missioncenter.MissionCenter`) from Flathub.
- Enabled extra repos: RPM Fusion, Brave, VS Code, OpenCode, Prisma Access Browser, Cloudflare WARP/cloudflared, Tailscale, Adoptium, Google Chrome, COPR helium, COPR PyCharm, local ROCm repo.

## Commands run, in order

```bash
cat /etc/os-release; uname -a
rpm -qa | wc -l
rpm -qa --qf '%{SIZE}\t%{NAME}\n' | sort -rn | head -n 45
rpm -qa --qf '%{VENDOR}\t%{NAME}\t%{SIZE}\n' | sort -awk ...   # vendor/size breakdown
dnf repolist --enabled
dnf history list --reverse
flatpak list --all --columns=application,name,size,installation,origin
flatpak info -m md.obsidian.Obsidian | grep -E '^(runtime|base)='
flatpak info -m io.missioncenter.MissionCenter | grep -E '^(runtime|base)='
du -sh /var/lib/flatpak/runtime/* /var/lib/flatpak/app/*
echo "$XDG_CURRENT_DESKTOP"; ps -eo comm= | sort | uniq -c | sort -rn
rpm -q kernel-core kernel-modules kernel-modules-core kernel-modules-extra kernel-devel kernel-devel-matched
rpm -qa --qf '%{VERSION}-%{RELEASE}\t%{SIZE}\t%{NAME}\n' | awk -F'\t' '$3 ~ /^kernel-(core|modules|modules-core|modules-extra|devel)$/ ...'
dnf autoremove --assumeno
dnf remove --assumeno <candidate groups>
lpstat -p -d; ls /etc/cups/ppd
virsh list --all
for s in cockpit.socket libvirtd.service virtqemud.socket smb.service nmb.service httpd.service; do systemctl is-enabled $s; systemctl is-active $s; done
du -sh /opt/* | sort -rh
find ~/.var/app/... -type f -printf '%TY-%Tm-%Td %p\n' | sort | tail
find ~/.config/libreoffice ~/.config/onlyoffice -type f -printf '%TY-%Tm-%Td %p\n' | sort | tail
find ~/.config/BraveSoftware ~/.mozilla/firefox -type f -printf '%TY-%Tm-%Td %p\n' | sort | tail
rpm -qa | grep -E '^(kmod|akmod|dkms)'
for p in ...; do dnf repoquery --installed --whatrequires "$p"; done
```

## Findings

Sizes are RPM `%{SIZE}` package payloads unless marked as Flatpak disk usage (`du -sh`). Flatpak's own `flatpak list` sizes count shared runtime pieces differently from `du`.

### 1. Flatpak apps and their runtimes: 3.6 GB total

Two apps are installed, both system-wide from Flathub:

| Item | Disk usage | Notes |
|---|---:|---|
| `io.missioncenter.MissionCenter` | 32 MB | Mission Center system monitor. |
| `org.gnome.Platform` runtime | 815 MB | Required only by Mission Center. |
| `md.obsidian.Obsidian` | 576 MB | Obsidian notes app. |
| `org.freedesktop.Platform` + GL + GL32 + Compat.i386 + MangoHud layer | 1,918 MB | Required by Obsidian; MangoHud layer is a 31 MB add-on. |

- Mission Center is the sole user of the 815 MB GNOME Platform runtime. Removing Mission Center and then running `flatpak uninstall --unused` would reclaim about 847 MB. Alternatives already installed: `gnome-system-monitor` (5.2 MB), `btop`, `htop`, `cpu-x`.
- Obsidian is the sole user of the Freedesktop runtime stack. Its vault (`/home/moo/data/Documents/Obsidian Vault`) was last modified 2026-06-14, config files also 2026-06-14; only `.ld.so` and `kdeglobals` showed 2026-11-28, so it may have been launched briefly without editing notes. If it is truly unused, removing it and the unused Freedesktop runtimes would reclaim about 2.5 GB.
- Removing both Flatpak apps plus unused runtimes would free roughly 3.3 to 3.4 GB. Flatpak dry-run is not supported by the installed Flatpak version (`flatpak uninstall --unused --dry-run` returns `Unknown option --dry-run`), so this was calculated from `flatpak info` metadata plus `du`.

### 2. Kernel packages: three kernels and three kernel-devel trees

Installed kernels: `7.3.6-200.fc44`, `7.3.8-200.fc44` (running), `7.3.9-200.fc44` (newest). Each full set (core + modules + modules-core + modules-extra + kernel-devel) is about 489 MB; `kernel-devel` alone is 250 MB per version.

- Removing the old `7.3.6-200.fc44` kernel set frees about 489 MB.
- `kernel-devel` is installed for all three versions (751 MB total). `kernel-devel-matched` points at `7.3.9-200.fc44`. If no out-of-tree modules are built, all three devel packages are cleanup candidates; keeping devel for only one version saves about 500 MB.
- `akmods`, `kmod`/`kmodtool` remain from the earlier NVIDIA attempt (the driver was removed in dnf history transaction 21). They are tiny, not a major source of bloat.
- Fedora 43 backgrounds (`f43-backgrounds-base` 7.4 MB + `f43-backgrounds-gnome`) are stale and already appear in `dnf autoremove`.

### 3. Orphaned dependencies: 47 packages, 52 MiB

`dnf autoremove --assumeno` proposes removing 47 packages for 52 MiB. Notable entries: `flite` 21.5 MB, `flashrom` 7 MB, `boost-*` leftovers, `f43-backgrounds-*`, `dracut-squash`, `kdump-utils`, `qt6-qtimageformats`, `wine-alsa`, `wine-pulseaudio`, `wlroots0.18`. This is the lowest-risk cleanup and should be done first.

### 4. Printing and scanning stack with no printer configured

`lpstat -p -d` reported `No destinations added` and no system default destination; `/etc/cups/ppd` is empty.

| Package group | Payload |
|---|---:|
| `hplip` + `hplip-common` | 31.5 MB |
| `gutenprint` + `gutenprint-cups` | 30.1 MB |
| `sane-backends` + scanner drivers + `sane-airscan` | 15.9 MB |
| `simple-scan` | 3.6 MB |
| `system-config-printer` + libs | 8.0 MB |
| `cups` server + filters + browsed | 9.4 MB |

Dry-run removing `hplip hplip-common gutenprint gutenprint-cups system-config-printer sane-backends-drivers-scanners sane-airscan simple-scan` proposes 20 packages and 92 MiB freed. That simulation also pulls `python3-pillow`, `net-snmp-libs`, `avahi-tools`, and `python3-olefile`; review the full list before running it. The CUPS libraries themselves are dependencies of other desktop apps and were intentionally not included in that simulation.

### 5. GNOME apps and leftovers on a COSMIC desktop

These are installed as leaf packages with no reverse dependencies, and several appear to be GNOME-era defaults rather than COSMIC components:

| Package | Payload |
|---|---:|
| `gnome-boxes` | 6.2 MB |
| `gnome-contacts` | 2.2 MB |
| `gnome-weather` | 0.8 MB |
| `gnome-clocks` | 3.5 MB |
| `gnome-connections` | 1.2 MB |
| `gnome-tweaks` | 1.5 MB |
| `gnome-extensions-app` | 0.6 MB |
| `baobab` | 1.7 MB |
| `simple-scan` | 3.6 MB |

- `gnome-boxes` has no VMs (`virsh list --all` empty) and only an empty-looking `~/.config/gnome-boxes/sources` plus `~/.local/share/gnome-boxes/images`; those directories were last touched 2026-09-07. `gnome-weather`, `gnome-clocks`, `gnome-contacts`, `gnome-connections`, `simple-scan`, and `baobab` had no config directories at all.
- Dry-run removing those nine packages proposes 65 packages and 38 MiB freed; the extra removals are mostly QEMU device/audio extras and libvirt-glib pieces, not the main libvirt/QEMU stack.
- Related user-installed virtualization stack: 106 packages, 204.4 MB (`qemu-*`, `libvirt-*`, `virt-*`, `edk2-*`, `swtpm-*`, etc.). `libvirtd.service` is inactive (though `virtqemud.socket` is active) and there are no VMs. This stack was installed deliberately on 2026-04-26 per dnf history, so treat it as idle rather than automatically preinstalled bloat.
- `cockpit` is active (`cockpit.socket` enabled and active) and only 11.8 MB across 10 packages.

### 6. Docs and locale packs: about 446 MB

Standalone removable packages (no installed package requires them):

| Package | Payload |
|---|---:|
| `nodejs22-docs` | 49.8 MB |
| `firefox-langpacks` | 48.4 MB |
| `gnome-user-docs` | 62.9 MB |
| `yelp` | 2.2 MB |
| `tesseract-tessdata-doc` | small |

That is roughly 163 MB from the four named packages, plus other docs in the 446 MB group total.

`glibc-all-langpacks` (227.2 MB) looks tempting but is not directly removable: `dnf remove --assumeno glibc-all-langpacks` fails because `glibc` requires a `glibc-langpack = 2.43-9.fc44` provider and NetworkManager is a protected package. A safe replacement would install `glibc-langpack-en` (and `glibc-langpack-id` if Indonesian locale is wanted) before removing `glibc-all-langpacks`.

### 7. Input methods and fonts

- Input-method packages total 238.7 MB across 19 packages (`ibus` 149.1 MB, `anthy-unicode` 25.6 MB, `ibus-typing-booster` 9.2 MB, `m17n-db` 2.6 MB, plus Japanese/Chinese/Korean engines and `cldr-emoji-annotation`).
- Removing `ibus` itself cascades heavily: the dry-run proposed 36 packages and 428 MiB freed, including `wl-clipboard`, `setxkbmap`, `google-noto-emoji-fonts`, `python3-pillow` dependencies, and `python3-httpx`. Do not remove the core `ibus` stack blindly. If non-Latin input is never used, smaller engine packages (`anthy-unicode`, `ibus-anthy`, `ibus-libpinyin`, `libpinyin-data`, `ibus-hangul`, `m17n-db`) are safer trims.
- `google-noto-*` and `default-fonts-*` together are 126 packages, 133.9 MB. Low priority unless disk space is tight; removing non-Latin scripts breaks fallback rendering for those scripts.
- No printer/input-method changes were made.

### 8. Stale repository configuration

Enabled repos with no matching installed RPM found:

- `google-chrome.repo`: `google-chrome-stable` not installed.
- `_copr:copr.fedorainfracloud.org:imput:helium.repo`: `helium-bin` not installed (removed in dnf history transaction 160).
- `_copr:copr.fedorainfracloud.org:phracek:PyCharm.repo`: no PyCharm files under `/opt` and no PyCharm RPM found.
- `adoptium-temurin-java-repository.repo`: `java-25-openjdk*` is the Fedora build (`VENDOR=Fedora Project`), so this repo appears unused. There may still be manually installed JDKs outside rpm; not checked.

These cost almost no disk space; they only add repo refresh noise.

### 9. Large software that looks intentional, not bloatware

These dominate the payload but match recent activity or deliberate setup, so they should not be removed as "bloatware" without asking the user:

- Third-party RPMs: `onlyoffice-desktopeditors` 1,145 MB (config touched 2026-11-27), `code` 954 MB (VS Code config touched 2026-12-14), `opencode` 789 MB (active), `brave-browser` 489 MB (profile touched 2026-12-10), `prisma-access-browser-stable` 482 MB (config touched 2026-12-11, work browser), `vesktop` 0 MB rpm size but 280 MB in `/opt` (config 2026-12-11), `cloudflared` 38.5 MB.
- Dev toolchains: ROCm/HIP 4,448.5 MB across 28 packages, Wine 1,513 MB across 8, LLVM/Clang 709 MB, LibreOffice 385 MB (config touched 2026-12-09), .NET 357 MB, Rust/Cargo 297 MB, Java 250 MB, MinGW 192 MB, ARM cross-GCC 183 MB.
- Loose `/opt` installations: `mipsel-n2008-musl-cross` 714 MB, `antigravity` 530 MB (config 2026-12-14), `OpenCode` 789 MB, `brave.com`, `paloaltonetworks`, `Vesktop`.
- Home toolchains: `~/toolchains/venvs` 20 GB, Android SDK trees about 5.8 GB, cargo cache 965 MB, Go 281 MB. These are user data/tooling, not OS bloatware.
- Both office suites are present: OnlyOffice (1,145 MB) and LibreOffice (385 MB). OnlyOffice was installed 2026-11-16 and LibreOffice config was touched 2026-12-09, so both show recent use; if only one is needed, dropping LibreOffice saves about 385 MB.
- Browsers: Firefox is default (`xdg-settings` reports `org.mozilla.firefox.desktop`) and has profile activity on 2026-12-17; Brave is the `http`/`https` handler in `~/.config/mimeapps.list` and has activity on 2026-12-10; Prisma Access Browser has activity 2026-12-11. All three look used; Prisma is likely work-mandated.
- Other idle-looking but user-installed items: `etcd` 55.6 MB (service disabled/inactive, no `~/.config/etcd`), `rclone` 118.2 MB (config directory exists), Samba packages about 20 MB (`smb.service`/`nmb.service` disabled and inactive). Verify before touching.

## Suggested cleanup order

1. `dnf autoremove` (52 MiB, 47 orphaned packages, lowest risk).
2. Remove the old `7.3.6` kernel set and prune unused `kernel-devel` versions after confirming no out-of-tree module builds (roughly 489 MB to 990 MB).
3. Decide on Mission Center (removes 847 MB with GNOME Platform runtime) and Obsidian (2.5 GB with Freedesktop runtimes if unused; last vault edit 2026-06-14).
4. Remove printerless HPLIP/Gutenprint/scanner drivers and unused GNOME leaf apps on COSMIC (about 38 to 92 MiB each group, not huge but low value).
5. Remove standalone docs/langpacks (`nodejs22-docs`, `firefox-langpacks`, `gnome-user-docs`, `yelp`) and optionally swap `glibc-all-langpacks` for the needed locale packs.
6. Delete stale repo files only if those vendors/apps are no longer wanted.

No removal commands were executed during this audit.

## Gotchas

- `rpm` install timestamps here reflect the mass Fedora 44 offline upgrade on 2026-11-30 and later package upgrades (notably 2026-12-13 and 2026-12-17), not original install dates. Use `dnf history list` to see who installed what.
- `dnf repoquery --installed --whatrequires <pkg>` returns no rows for many leaf desktop apps, but that alone does not prove they are unused; check config/data timestamps and user intent.
- File mtimes are only a weak usage proxy; a recently updated Flatpak `.ld.so` file or config directory can mean the app launched, while a missing config directory can simply mean it was never configured.
- `glibc-all-langpacks` is protected by `glibc`'s provider requirement; replace it with `glibc-langpack-*` packages instead of removing it directly.
- DNF removal simulations can pull in dependencies that other tools use; always read the full `Removing:` list from `dnf remove --assumeno` before executing.

## Not verified

- No package, Flatpak, kernel, or repo was removed; all removal sizes are from RPM metadata or `dnf --assumeno` / Flatpak metadata calculations.
- Actual usage of Mission Center, Obsidian, OnlyOffice versus LibreOffice, printers/scanners, input methods, VMs, etcd, rclone, and Samba was not confirmed with the user.
- Flatpak deduplication/hardlink accounting means `du` sums can differ from `flatpak list` sizes; the ~3.3 to 3.4 GB figure is an estimate from runtime ownership and `du`.
- Web search was used only for general background on Linux bloatware; none of its results contributed facts to this audit. All findings are from local RPM/DNF/Flatpak queries on this machine.
