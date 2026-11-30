---
type: how-to
tags: [fedora, upgrade, cosmic, amdgpu, mesa, dnf5, btrfs]
created: 2026-11-30
last_verified: 2026-11-30
status: current
---

# Fedora 43 to 44 upgrade, keeping COSMIC and the amdgpu stack unchanged

In-place upgrade of a Fedora 43 Workstation desktop (Ryzen 9 7950X, Radeon RX 7800 XT, COSMIC 1.11 session, btrfs root) to Fedora 44 on 2026-11-30. The goal was two constraints: the desktop environment must not change, and the graphics driver must not regress. Both held. This doc records the verification that made that decision defensible, the exact commands, and three gotchas that only showed up after the reboot.

## Time estimate

Total wall clock: about 25 minutes, of which 18m31s was the machine sitting in the offline transaction.

| Step | Time | Source |
|---|---|---|
| `dnf upgrade --refresh` (pre-upgrade patches) | ~1 min | measured, 10:19:05 to 10:20:03 |
| `dnf system-upgrade download --releasever=44` (5.0 GiB, 2873 pkgs) | 1m51s | measured, 46.3 MiB/s |
| Offline transaction (install phase) | 18m31s wall, 7m07s CPU | measured, `journalctl -u dnf5-offline-transaction` |
| Automatic reboot into Fedora 44 | ~40s | measured, transaction ended 17:44:55, boot up 17:45 |

The 24.3 GiB memory peak during the offline transaction is real and worth knowing on smaller machines.

## Why 44 and not 45

Fedora 43 reached EOL on 2026-12-01, one day after this upgrade. 44 is supported until 2027-06-02. 45 (released 2026-11-03) was only four weeks old at the time, and its update stream had known conflicts with the ROCm packages installed on this box (see the F45 thread in References). For a daily-driver desktop, 44 is the conservative pick; a second hop to 45 is available later in the cycle.

## Pre-flight: prove the desktop and driver will not move

Query the target release without touching the running system:

```bash
dnf --releasever=44 --disablerepo='*' --enablerepo=fedora,updates \
  repoquery --available --latest-limit=1 \
  cosmic-session cosmic-comp cosmic-greeter mesa-dri-drivers mesa-vulkan-drivers kernel-core
```

Result on 2026-11-30:

| Package | Fedora 43 | Fedora 44 |
|---|---|---|
| cosmic-session / comp / greeter | 1.11.0-2.fc43 | 1.11.0-2.fc44 |
| mesa-dri-drivers | 25.3.6-3.fc43 | 26.2.7-1.fc44 |
| kernel-core | 7.3.5-100.fc43 | 7.3.6-200.fc44 |

COSMIC does not change version at all, only the dist tag. That removes the desktop risk entirely. What you are checking for is any COSMIC package that *would* move major version, or a target release that dropped COSMIC packaging.

Mesa jumps a major version, from 25.3 to 26.2, which is where the driver risk lives. Two facts make it acceptable rather than exciting:

- Fedora 44 tracks the **26.2** branch, not 26.3. Both 26.3.0 and 26.3.1 already exist upstream, and `updates-testing` for F44 carries 26.2.8, so 26.2 is the deliberately held-back lane.
- 26.2.7 is the seventh bugfix release of that branch (2026-11-11), not a .0. The 26.2.0 release was mid-cycle; by .7 the RDNA3 regressions that did appear (mostly a No Man's Sky lighting bug on the 7900 XT, plus VA-API edge cases) had fixes landed.

The kernel only moves inside the 7.3 series, so `amdgpu` itself is not rebased. Firmware moves one month forward (`amd-gpu-firmware` 20261019 to 20261124), which is the only genuinely unknown component and the easiest to walk back.

Then dry-run the actual transaction before committing to it:

```bash
sudo dnf system-upgrade download --releasever=44 --assumeno
```

Expected shape on this box: 104 installs, 2749 upgrades, 20 downgrades, zero conflicts, 5 GiB. Read the install list, not just the summary: you are looking for `gnome-shell`, `gdm`, `sddm` or `nvidia*` sneaking in. None appeared here, and the display-manager symlink already pointed at `cosmic-greeter.service`.

The 20 to 33 "downgrades" are mostly `distro-sync` artifacts, where F43 had shipped an extra release bump (`fontconfig-2.17.0-5.fc43` exists, `-4.fc44` is newest). Not all of them are harmless; see the nss note below.

## Procedure

```bash
# 1. rollback insurance, snapshot at the btrfs TOP LEVEL so it survives a subvolume swap
sudo mkdir -p /mnt/btrfs-top
sudo mount -o subvolid=5 /dev/nvme0n1p3 /mnt/btrfs-top
sudo btrfs subvolume snapshot -r /mnt/btrfs-top/root /mnt/btrfs-top/root-pre-f44-20261130
sudo btrfs subvolume snapshot -r /mnt/btrfs-top/home /mnt/btrfs-top/home-pre-f44-20261130
sudo umount /mnt/btrfs-top

# 2. fully patch the current release first
sudo dnf upgrade --refresh

# 3. stage the new release
sudo dnf system-upgrade download --releasever=44

# 4. run it
sudo dnf offline reboot
```

`dnf system-upgrade download` imports the target release key (`36F612DCF27F7D1A48A835E4DBFCF71C6D9F90A6` for F44) and stages the transaction. `dnf offline reboot` is the dnf5 spelling; `dnf system-upgrade reboot` still works as an alias. With dnf5 there is no plugin to install.

Close everything first. The reboot is immediate, with no countdown.

## Post-upgrade verification (real output)

```console
$ cat /etc/fedora-release
Fedora release 44 (Forty Four)

$ uname -r
7.3.6-200.fc44.x86_64

$ rpm -q --qf '%{name} %{version}-%{release}\n' cosmic-session cosmic-greeter mesa-dri-drivers
cosmic-session 1.11.0-2.fc44
cosmic-greeter 1.11.0-2.fc44
mesa-dri-drivers 26.2.7-1.fc44

$ readlink -f /etc/systemd/system/display-manager.service
/usr/lib/systemd/system/cosmic-greeter.service

$ systemctl --failed --no-legend --no-pager
(nothing)

$ sudo dnf check
(nothing)

$ sudo dnf distro-sync --refresh
Nothing to do.
```

GPU stack:

```console
$ lsmod | grep -w amdgpu
amdgpu              24317952  40

$ vulkaninfo --summary | grep -E 'deviceName|driverName'
deviceName = AMD Radeon RX 7800 XT (RADV NAVI32)
driverName = radv
```

A `dmesg | grep -iE 'amdgpu.*(error|fail|ring|timeout)'` returns only informational lines like `ring comp_1.0.1 uses VM inv eng 8 on hub 0`, because the word "ring" matches. Those are not errors. Look for `ring ... timeout`, `GPU reset`, or `amdgpu: ... failed` instead.

## Gotchas found after reboot

**1. nss steps backwards one version.** The upgrade moved `nss` from 3.134.0-1.fc43 to 3.133.0-1.fc44, because F43 had already received the 3.134 update while F44's build had not reached `updates`. This is a genuine one-point downgrade of the TLS library, not an artifact. No package on this system depended on the newer symbol set, and the next normal update brings 3.134 to F44. Expect the same pattern whenever you upgrade shortly after a library update that has not propagated to the target branch.

**2. Node.js 22 was retired between 43 and 44, and removing the retired package breaks `node`.** F44 replaced the monolithic `nodejs` package with swappable `nodejsNN-bin` packages. `remove-retired-packages` removes `nodejs`, `nodejs-libs`, `nodejs-npm`, `nodejs-docs` and `nodejs-full-i18n` (216 MiB), and `node` stops existing.

Order matters. Install the replacement first, or the removal leaves you with no `node` at all:

```bash
sudo dnf install nodejs22-bin nodejs22-npm-bin   # keep 22.x, or nodejs24-bin for 24.x
sudo dnf install remove-retired-packages
sudo remove-retired-packages                     # no argument for a one-release hop
```

That first install fails while the old `nodejs-docs` is still present, on file conflicts under `/usr/share/doc/nodejs22/npm/docs/`. Cleanest path is: run `remove-retired-packages`, let it strip the retired stack, then install `nodejs22-bin`. Result: `node v22.23.1`, `npm 10.9.8`.

**3. The offline log says OpenPGP checks were skipped.** `journalctl -u dnf5-offline-transaction --boot=-1` ends with:

```
Warning: skipped OpenPGP checks for 2873 packages from repositories: ...
```

This is normal dnf5 behaviour: signatures are verified during `system-upgrade download` on the running system, and the offline execution phase cannot re-check them because it has no repo metadata or keys. The warning is noise for a transaction that was staged from Fedora repos; it would matter if you had hand-placed RPMs in the cache.

Minor cosmetic notes: the transaction installs `intel-media-driver` and `intel-lpmd` on an all-AMD desktop (harmless, they ride in with the Hardware Support group), and the five "Removing" entries are just the automatic pruning of the oldest kernel.

## Rollback

The snapshots are read-only subvolumes at the filesystem top level, not inside `/`:

```
root-pre-f44-20261130
home-pre-f44-20261130
```

To roll back: boot a live USB, mount the btrfs top level, rename `root` to `root-broken`, rename `root-pre-f44-20261130` to `root`, rename `home` similarly if needed, then reboot. Do not do this from the running system. Delete the snapshots once you are confident (`sudo btrfs subvolume delete <top-level path>`), because they pin every block that changed after them.

## What was not verified

- The upgrade was not tested from a cold boot with a missing `/boot` entry or a broken initramfs. Both kernels in `/boot` were regenerated successfully according to the log, but the fallback path was not exercised.
- The nss downgrade was not audited against every application's symbol requirements beyond what `dnf` resolved. If something uses a 3.134-only API, it would fail at runtime, not at upgrade time.
- COSMIC was verified by version and session file, not by clicking through every applet. `cosmic-term`, `cosmic-files` and the panel were confirmed running after boot.
- Steam, Firefox, Telegram and Vesktop were closed before the upgrade but not relaunched and exercised afterwards.

## References

- [Upgrading Fedora Linux Using DNF System Plugin](https://docs.fedoraproject.org/en-US/quick-docs/upgrading-fedora-offline/) - the canonical procedure, including `dnf offline reboot`, the `remove-retired-packages` argument rule, and the two-release support limit
- [Fedora 44 release notes](https://docs.fedoraproject.org/en-US/release-notes/f44/) - Java 21 removal, Node.js `-bin` package change, bootloader changes
- [Mesa 26.2.7 release notes](https://docs.mesa3d.org/relnotes/26.2.7.html) - confirms bugfix-only branch and the RDNA3 fixes in it
- [Fedora Linux EOL dates](https://endoflife.date/fedora) - used to justify 44 over 45
- [F45 upgrade conflicts with ROCm packages](https://discussion.fedoraproject.org/t/f45-upgrade-conflicts-using-dnf-package-manager/208288) - why this box stopped at 44 for now

Related: [[amdgpu-power-cap-floor-compute-profile]]
