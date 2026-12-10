---
type: how-to
tags: [prisma-access-browser, palo-alto, enterprise-browser, linux, fedora, rpm, dnf, bcc, ebpf, bpf-lsm, selinux, install, talon-sec]
created: 2026-12-11
last_verified: 2026-12-11
status: current
---

# Installing Prisma Access Browser on Fedora 44 (Linux RPM)

Palo Alto ships Prisma Access Browser (the Talon-based enterprise Chromium) for Linux as a plain RPM plus a shell one-liner that just downloads and installs it. On Fedora the install works, but there are three sharp edges that cost time if you hit them blind: the package's `%post` starts a root eBPF service that needs the BCC Python module, the `%post` can rewrite GRUB's `lsm=` list in a way that would drop SELinux, and the signing key cannot be imported during the RPM transaction so `gpgcheck=1` fails until the vendor's cron job runs once.

This note records the install on this workstation (Fedora 44 Workstation, x86_64, kernel 7.3.6-200, SELinux enforcing), the inspection that avoided the GRUB edit, and the post-install verification.

## Time estimate

Total wall clock: **about 2 minutes**, measured from the first download command to the last verification. The vendor's canned script does the same work in one step, so this is the cost of the careful path, not a penalty of doing it by hand.

| Step | Time | Kind |
|---|---|---|
| Download RPM (175 MB over the local link) | 58 s | measured (`time curl`) |
| `dnf install python3-bcc` (36 MB of packages) | 17 s | measured (`time sudo dnf`) |
| `dnf install ./prisma-access-browser-stable.rpm` (482 MB installed) | 8 s | measured (`time sudo dnf`) |
| Vendor cron job, signature check, service/repo verification | under 5 s | measured |

The 175 MB download dominates. On a slower link budget 5 to 15 minutes for that step alone; nothing else scales with network.

## Environment

- Fedora Linux 44 Workstation, `x86_64`
- Kernel `7.3.6-200.fc44.x86_64`
- SELinux `Enforcing`
- `/sys/kernel/security/lsm` = `lockdown,capability,yama,selinux,bpf,landlock,ipe,ima,evm` (note `bpf` is already present, this matters below)
- No `/etc/apparmor.d` (Fedora does not use AppArmor, the package's AppArmor branch is skipped automatically)

## 1. Read the vendor page, then bypass the one-liner

The Linux section of [Installers and Updates](https://docs.paloaltonetworks.com/prisma-browser/deployment/prisma-browser-update-mechanics#linux-deployment) offers two paths: a distribution-agnostic one-liner, and manual `.rpm` / `.deb` installs. The one-liner is:

```bash
curl -fsS https://updates.talon-sec.com/linux/prisma-access-browser/install.sh | sudo bash
```

Reading it first (always do this before piping a vendor script into a root shell) shows it is a thin wrapper:

- it picks `linux_rpm` for `ID=fedora` or `ID=rhel`, `linux_deb` for `ubuntu`/`debian`
- it downloads the latest package from `releases.talon-sec.com` into a `mktemp` file
- it runs `dnf install -y <tmpfile>` (or `rpm -ivh`), then checks the binary exists at `/opt/paloaltonetworks/pab/prisma-access-browser`

Nothing dangerous, but it gives no chance to inspect the package or to pre-install the dependency the `%post` needs. Doing the same steps by hand is barely longer.

## 2. Resolve the latest RPM from the vendor feed

The documentation's "dynamic list" is an Appcast XML feed. Query it and take the last entry (the feed is oldest first):

```bash
curl -fsS 'https://releases.talon-sec.com/api/v1/appcast.xml?appid=%7Bdfef2477-4f0e-454b-bc0d-03ce61074e4c%7D&platform=linux_rpm&architecture=x64&channel=stable' | tail -40
```

At install time the newest stable was `159.21.6.59` (Chromium 159 base, `sparkle:version=5921.659`), published 2026-12-10, 182,572,593 bytes. Then pull the redirecting "latest" URL straight into a file:

```bash
mkdir -p /tmp/opencode/prisma-browser && cd /tmp/opencode/prisma-browser
time curl -fL -o prisma-access-browser-stable.rpm \
  'https://releases.talon-sec.com/api/v1/latest?appid=%7Bdfef2477-4f0e-454b-bc0d-03ce61074e4c%7D&platform=linux_rpm&architecture=x64&channel=stable&redirect=true'
```

## 3. Inspect the package before installing

```bash
rpm -qip prisma-access-browser-stable.rpm
rpm -Kv prisma-access-browser-stable.rpm
rpm -qp --scripts prisma-access-browser-stable.rpm
rpm -qpl prisma-access-browser-stable.rpm | grep -E '^/etc|^/usr/bin|^/usr/share/appl'
```

Findings that changed the install plan:

- **Signature is `NOKEY` at this point.** `rpm -Kv` shows `Header OpenPGP V4 RSA/SHA512 signature, key ID 8f8b8dd2f5f7c303: NOKEY` plus `Header SHA256 digest: OK` / `Payload SHA256 digest: OK`. So the download is intact but not yet authenticated; the Palo Alto key is shipped inside the package itself and imported by its own cron job (step 6).
- The package is a repackaged Chromium: 639 files, 505 MB on disk (482 MiB / 481.7 MiB as dnf reports it), binary `PrismaAccessBrowser`, plus `cdk`/`edk` data-classification Lua scripts, a `chrome-management-service`, and a `chrome-sandbox`.
- `%post` creates `/etc/default/prisma-access-browser`, registers icons via `xdg-icon-resource`, registers `.desktop` files and MIME defaults, then runs two functions that matter:
  - `install_pab_protection_service` writes `/etc/systemd/system/pab-protection.service` (root, `Restart=always`), `enable`s and `start`s it. It needs the BCC Python module and, for LSM mode, BPF LSM enabled in the kernel.
  - `enable_bpf_lsm` first checks `/sys/kernel/security/lsm`; if `bpf` is absent and kernel >= 5.7, it edits `/etc/default/grub` to add `lsm=lockdown,yama,integrity,apparmor,bpf`.

**The GRUB branch is the one to avoid on Fedora.** On a kernel that does not already list `bpf` in its LSM set, that code path would set `GRUB_CMDLINE_LINUX` to an LSM list without `selinux`, which disables SELinux at boot. This machine already reports `bpf` in `/sys/kernel/security/lsm`, so `enable_bpf_lsm` returns immediately and leaves GRUB untouched. Check that before installing:

```bash
cat /sys/kernel/security/lsm
```

If `bpf` is missing and you still want the browser, do **not** let the post-install edit GRUB blindly. Add `bpf` to the *existing* list yourself (keeping `selinux` in it, e.g. `lsm=lockdown,yama,integrity,selinux,bpf`), or accept that policy-enforced protection will refuse to launch the browser.

## 4. Install the BCC dependency first

Without `bcc`, the `%post` prints an error but still writes and starts `pab-protection.service`, which then crash-loops every 10 seconds (`Restart=always`, `RestartSec=10`). Install it beforehand:

```bash
time sudo dnf install -y python3-bcc
```

That pulled `bcc`, `bcc-tools`, `python3-netaddr`, `clang21-libs`, `clang21-resource-files`, `compiler-rt21`, `libomp21-devel` (36 MB, 17 s). Python import test after install:

```bash
python3 -c "import bcc; print('bcc ok')"
```

Note the module is exposed as `bcc` even though the Fedora package is `python3-bcc`.

## 5. Install the RPM

```bash
cd /tmp/opencode/prisma-browser
time sudo dnf install -y ./prisma-access-browser-stable.rpm
```

`dnf` rather than `rpm -i` so dependency resolution runs. Transaction took 8 s for 481.8 MiB. The `%post` output during install:

```
Created symlink '/etc/systemd/system/multi-user.target.wants/pab-protection.service' → ...
Installed and started pab-protection systemd service
Checking if BPF LSM can be enabled...
BPF LSM is already enabled
error: can't create transaction lock on /usr/lib/sysimage/rpm/.rpm.lock (Resource temporarily unavailable)
error: /tmp/prismabrowser.sig.PaSgmF: key 1 import failed.
```

The lock error is expected, not a failure of the install: the `%post` tries to import the repo signing key while `dnf` still holds the rpmdb lock. That is exactly why the package ships a daily cron job (`/etc/cron.daily/prisma-access-browser`) that imports the key and writes the update repo after the fact. `dnf` also prints `Warning: skipped OpenPGP checks for 1 package from repository: @commandline` because a local file is not a repo package.

## 6. Run the vendor cron job once to import the key and finish repo setup

Rather than waiting for the 03:00 timer:

```bash
sudo /etc/cron.daily/prisma-access-browser
```

This imports the Palo Alto public key (`gpg-pubkey-50ad129e9687023e085c68e18f8b8dd2f5f7c303-67d14ebd`), leaves `/etc/yum.repos.d/prisma-access-browser.repo` in place, and flips `/etc/default/prisma-access-browser` to `repo_add_once="false"`:

```ini
[prisma-access-browser]
name=prisma-access-browser
baseurl=https://updates.talon-sec.com/linux/prisma-browser-stable/rpm/stable/x86_64
enabled=1
gpgcheck=1
gpgkey=https://updates.talon-sec.com/linux/prisma-browser-stable/linux_signing_key.pub
```

Now the signature verifies properly:

```bash
rpm -Kv prisma-access-browser-stable.rpm
# Header OpenPGP V4 RSA/SHA512 signature, key fingerprint: 50ad129e9687023e085c68e18f8b8dd2f5f7c303: OK
# Header SHA256 digest: OK
# Payload SHA256 digest: OK
```

## 7. Verify the install

```bash
rpm -q prisma-access-browser-stable        # prisma-access-browser-stable-159.21.6.59-1.x86_64
cat /opt/paloaltonetworks/pab/CHROME_VERSION_EXTRA   # stable
ls -l /usr/bin/prisma-access-browser       # -> /etc/alternatives/prisma-access-browser
systemctl is-active pab-protection         # active
systemctl is-enabled pab-protection        # enabled
ls /usr/share/applications | grep -i prisma
```

Protection service log, healthy:

```
Loading eBPF program: protector_filter_lsm.c
BPF LSM detected: LSM hooks attached automatically
Protected pid 2256322: tree converged after 2 passes
```

The update repo resolves too:

```bash
sudo dnf -q makecache --repo prisma-access-browser
sudo dnf -q repoquery --repo prisma-access-browser --available prisma-access-browser-stable
# 158.19.4.89-1, 158.19.6.108-1, 159.21.6.59-1
```

Weekly package updates are then just `sudo dnf upgrade prisma-access-browser-stable`. The browser engine component also self-updates independently, which the doc says is gradual and not policy-configurable.

## 8. `--version` does not work, and that is on purpose

```bash
/opt/paloaltonetworks/pab/PrismaAccessBrowser --version
```

does **not** print a version. The vendor strips the switch and launches the full GUI:

```
TALON_INFO ... Removed the following switches due to blocked switches: --version
Command line after modifications:
```

Get the version from `rpm -q` or `/opt/paloaltonetworks/pab/CHROME_VERSION_EXTRA` instead. Also note that command never exits, so running it in a terminal looks like a hang and leaves a browser window behind. To clean up without killing your own shell, do not `pkill -f` a pattern that appears in your own command line:

```bash
pkill -TERM -f '/opt/paloaltonetworks/pab/[P]rismaAccessBrowser'
```

The `[P]` bracket trick stops `pgrep`/`pkill` from matching the shell that runs it (a plain `pkill -f ...` matched and killed the invoking `bash -c`, exit 143).

## 9. First launch needs tenant enrollment

A freshly installed browser is not usable yet. Logs from the first launch show:

```
Failed to read JWT file
Received unexpected auth required from talon proxy.
```

That is the expected pre-enrollment state. Launch it from the app grid ("Prisma Access Browser") or `/usr/bin/prisma-access-browser`, then sign in with the organization's SSO. Either the user already has Prisma Browser access through their Prisma Access tenant, or they were given a self-service link at `https://get.pabrowser.com`. Without a tenant/license the browser installs but cannot do anything: it is a managed browser, not a general-purpose one.

## Uninstall

```bash
sudo dnf remove prisma-access-browser-stable
```

Leaves behind, by design: `/etc/yum.repos.d/prisma-access-browser.repo`, `/etc/default/prisma-access-browser`, the imported `gpg-pubkey`, `/etc/systemd/system/pab-protection.service`, `/opt/paloaltonetworks/pab`, and `~/.config/Palo Alto Networks/PrismaAccessBrowser`. Remove the repo file, the unit, and the gpg key too if you want a clean slate.

## Gotchas recap

1. `bpf` must already be in the kernel LSM list before install, or the `%post` rewrites GRUB with an `lsm=` list that omits `selinux`.
2. `python3-bcc` must exist before install, or `pab-protection` crash-loops.
3. The repo signing key cannot be imported inside the RPM transaction; run `/etc/cron.daily/prisma-access-browser` once or updates fail `gpgcheck`.
4. `--version` is blocked and launches a GUI; ask the RPM for the version.
5. A `pkill -f` on the binary path matches your own shell command; use a bracketed pattern.

## What was not verified

- Actual tenant SSO enrollment and browsing through the Prisma proxy. The browser started and the protection service attached, but no login was performed.
- A real package upgrade via the repo. `dnf repoquery` sees three versions, but no newer-than-installed version existed at the time, so the upgrade path was not exercised.
- Protection behavior under tenant policy that requires enforcement (e.g. what the browser does if `pab-protection` is stopped).
- Whether the camera/screen-share DBus portal warnings (`org.freedesktop.portal.GlobalShortcuts: No such interface`) affect anything in practice.

## References

- [Prisma Browser: Installers and Updates (Linux Deployment)](https://docs.paloaltonetworks.com/prisma-browser/deployment/prisma-browser-update-mechanics#linux-deployment) — the page this install follows
- [Linux RPM stable feed (Appcast XML)](https://releases.talon-sec.com/api/v1/appcast.xml?appid=%7Bdfef2477-4f0e-454b-bc0d-03ce61074e4c%7D&platform=linux_rpm&architecture=x64&channel=stable) — version list
- [Linux RPM "latest" redirect](https://releases.talon-sec.com/api/v1/latest?appid=%7Bdfef2477-4f0e-454b-bc0d-03ce61074e4c%7D&platform=linux_rpm&architecture=x64&channel=stable&redirect=true) — used for the download
- [Vendor install.sh](https://updates.talon-sec.com/linux/prisma-access-browser/install.sh) — inspected, not executed
- [Package repo](https://updates.talon-sec.com/linux/prisma-browser-stable/rpm/stable/x86_64) and [signing key](https://updates.talon-sec.com/linux/prisma-browser-stable/linux_signing_key.pub)

Related: [[antigravity-tarball-install-fedora-2026-12-07]], [[fedora-43-to-44-cosmic-upgrade-2026-11-30]]
