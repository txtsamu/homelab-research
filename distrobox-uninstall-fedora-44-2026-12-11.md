---
type: how-to
tags: [distrobox, podman, fedora, uninstall, dnf, prisma-access-browser, desktop-entry, cleanup]
created: 2026-12-11
last_verified: 2026-12-11
status: current
---

# Uninstall distrobox and clean its leftovers on Fedora 44

## Time estimate

Total wall clock: **under 2 minutes**. The package transaction is seconds (480 KiB, one package). The rest is file deletion of ~255 MB of orphaned container home data, which took a few seconds. Times here are measured from the session, not estimated, except where noted.

| Step | Time |
|---|---|
| Inspect install source and containers | ~10 s |
| `sudo dnf remove -y distrobox` | ~5 s |
| Delete leftover home, icons, stale `.desktop` entries | ~3 s |
| Verify nothing remains | ~5 s |

## Why

Distrobox had been used earlier to run the Palo Alto Prisma Access Browser, but the browser was later moved to a native RPM install (see [[prisma-access-browser-linux-install-fedora-2026-12-11]]). The `prisma` distrobox container was already gone, leaving only an orphaned home directory and desktop launchers that pointed at a container that no longer existed. Full clean was chosen.

## What was installed

On Fedora 44:

```
$ rpm -q distrobox
distrobox-1.8.2.5-1.fc44.noarch
$ which distrobox
/usr/bin/distrobox
$ distrobox --version
distrobox: 1.8.2.5
```

Installed from the Fedora `updates` repo, so `dnf remove` is the correct path. No Flatpak, no `~/.local/bin` install, no pip/pipx copy.

## Check for containers before removing the package

Removing the RPM does **not** delete containers or their home directories, so inventory them first:

```
$ distrobox list
ID  | NAME | STATUS | IMAGE

$ podman ps -a --format '{{.Names}}\t{{.Image}}'
$ sudo podman ps -a --format '{{.Names}}\t{{.Image}}'
```

`distrobox list` was empty and `podman ps -a` (rootless and rootful) showed no distrobox-created containers. The rootful list had only unrelated `tvlab-*` containers, which were left alone.

## Leftovers found

```
~/.local/share/distrobox/prisma-home/                      255 MB (orphaned container home)
~/.local/share/applications/prisma.desktop                 distrobox export stub
~/.local/share/applications/prisma-com.paloaltonetworks.PrismaAccessBrowser.desktop
~/.local/share/applications/prisma-prisma-access-browser.desktop
~/.local/share/icons/distrobox/                            arch.png, debian.png
```

The `.desktop` files were distrobox exports, visible from their Exec lines:

```
$ grep -h '^Exec=' ~/.local/share/applications/prisma*.desktop
Exec=/usr/bin/distrobox enter  prisma
Exec=/usr/bin/distrobox-enter  -n prisma  --   /usr/bin/prisma-access-browser-stable  %U
```

No `distrobox` references existed in `~/.bashrc`, `~/.zshrc`, or `~/.profile`, and there was no `~/.config/distrobox/`.

## Remove

```
sudo dnf remove -y distrobox
rm -v ~/.local/share/applications/prisma.desktop \
      ~/.local/share/applications/prisma-com.paloaltonetworks.PrismaAccessBrowser.desktop \
      ~/.local/share/applications/prisma-prisma-access-browser.desktop
rm -rf ~/.local/share/distrobox ~/.local/share/icons/distrobox
update-desktop-database ~/.local/share/applications
```

`dnf remove` also removed the binaries, man pages, bash/zsh completions and `/usr/share/licenses/distrobox` in the same transaction.

## Verify

```
$ ls /usr/bin/distrobox*
ls: cannot access '/usr/bin/distrobox*': No such file or directory
$ rpm -q distrobox
package distrobox is not installed
$ ls -d ~/.local/share/distrobox ~/.local/share/icons/distrobox
ls: cannot access ... No such file or directory
$ ls /usr/share/man/man1/distrobox* /usr/share/zsh/site-functions/_distrobox*
ls: cannot access ... No such file or directory
$ grep -rn distrobox ~/.bashrc ~/.zshrc ~/.profile
(no output)
```

Also confirmed no `distrobox` files under `/etc`, `/var/lib/dnf`, or `/usr/share/bash-completion`.

## Gotchas

- **The native Prisma install is separate.** `prisma-access-browser-stable-159.21.6.59-1.x86_64` is installed from RPM on the host, with launchers in `/usr/share/applications/`. Those were **not** touched; only the distrobox-exported stubs in `~/.local/share/applications/` were removed. The current profile lives in `~/.config/Palo Alto Networks/` (243 MB) and is unaffected by deleting the old `prisma-home` (255 MB).
- **`dnf remove` leaves container homes behind.** `~/.local/share/distrobox/<name>` survives package removal. If you only remove the RPM, stale data and broken launchers remain.
- **Exported launchers are user-level files.** `distrobox-export` writes to `~/.local/share/applications/` and `~/.local/share/icons/distrobox/`, not `/usr/share`, so package removal cannot clean them.
- **Check rootful podman too** if in doubt. `distrobox list` and rootless `podman ps` are the usual view, but a container created with a different storage config would only show under `sudo podman ps -a`.
- No reboot or session logout was needed.

## Not verified

- Whether any application shortcuts in the desktop environment's launcher cache still show the removed entries until the next login. `update-desktop-database` was run, which updates the MIME cache, but individual DE launchers may cache their own list.

## References

No external web sources were used. Facts come from the local system: `rpm -q`, `dnf history`, `distrobox --version`, and inspection of the `.desktop` files and `~/.local/share/distrobox/` contents.
