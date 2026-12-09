---
type: how-to
tags: [fedora, home, organization, filesystem, symlink, xdg-user-dirs, downloads, brave, qbittorrent, telegram-desktop, homelab]
created: 2026-12-09
last_verified: 2026-12-09
status: current
---

# Move `~/Downloads` into `~/data/Downloads` and leave a symlink behind

`~/Downloads` held 9.0 GB and 628 entries, the single biggest loose top-level directory in the home reorg of [[home-reorg-code-toolchains-data-media-2026-12-09]]. It was moved into `~/data/` earlier that day and then moved straight back out, because browsers and desktop apps hardcode the path. The request was simply "move it back to data". A plain `mv` is the wrong tool here, so the bytes went to `~/data/Downloads` and `~/Downloads` became a symlink to it. Same layout goal, no broken app paths.

## Time estimate

About 15 minutes wall clock, and almost none of it is the move. The `mv` on a single filesystem is a metadata rename that finishes instantly. The time goes into proving no process was writing, finding every config that stores the old absolute path, and verifying afterwards.

| Step | Time | Basis |
|---|---|---|
| Inventory the directory and every config that names `/home/moo/Downloads` | ~8 min | measured: first `ls` at 21:39, greps ran through 21:50 |
| Pre-flight: open-file and cwd check | ~1 min | estimate |
| `mv` + `ln -s` + size/entry-count comparison | ~1 min | measured: link created 21:52 |
| Write-through test, AGENTS.md rule update | ~3 min | estimate |
| Write-up | ~10 min | estimate |

## Why not a plain move

Three categories of thing break when the directory disappears:

1. **XDG config.** `~/.config/user-dirs.dirs` had `XDG_DOWNLOAD_DIR="$HOME/Downloads"`.
2. **App config that stores a literal path.** Brave's `Preferences` (`savefile.default_directory`, plus `selectfile.last_directory` pointing into `Downloads/Telegram Desktop`), and qBittorrent's `qBittorrent.conf` (`SavePathHistory=/home/moo/Downloads`, `LastDir=/home/moo/Downloads`).
3. **xdg-user-dirs itself.** A missing well-known directory gets recreated on the next login, so a real move leaves an empty `~/Downloads` behind and the apps that still point at it quietly download into that empty directory. See [[#References]].

A symlink satisfies all three at once: the path resolves, the apps that store it keep working, and nothing gets recreated.

## Inventory before touching anything

```bash
ls -ld /home/moo/Downloads /home/moo/data/Downloads
grep -n "DOWNLOAD\|DIR=" ~/.config/user-dirs.dirs
grep -rIn "HOME/Downloads\|/home/moo/Downloads" ~/.config ~/.local/share/applications \
  ~/.bashrc ~/.bash_profile ~/.profile 2>/dev/null | grep -v Extensions | head -30
grep -n "DefaultSavePath\|TempPath\|Downloads" ~/.config/qBittorrent/qBittorrent.conf
python3 - <<'EOF'
import json
d = json.load(open('/home/moo/.config/BraveSoftware/Brave-Browser/Default/Preferences'))
for k in ('download', 'savefile', 'selectfile'):
    print(k, '=', json.dumps(d.get(k))[:300])
EOF
```

Relevant output:

```
XDG_DOWNLOAD_DIR="$HOME/Downloads"
savefile = {"default_directory": "/home/moo"}
selectfile = {"last_directory": "/home/moo/Downloads/Telegram Desktop"}
5:SavePathHistory=/home/moo/Downloads
42:LastDir=/home/moo/Downloads
54:General\CustomUIThemePath=/home/moo/Downloads/qbt-themev2.1/darkstylesheet.qbtheme
```

Note that Brave's `default_directory` is `/home/moo`, not `~/Downloads`: it uses the last-used picker directory, so it was already not downloading straight into `Downloads`. qBittorrent and the theme path are the real reason the path must stay resolvable.

Dead end worth recording: grepping `~/.config` recursively is mostly noise, because browser extension locales and adblock filter lists contain the word "Downloads" (`pt_BR`, `de`, `en_GB` message files, AdGuard rulesets). Filter out `Extensions/` or the signal disappears.

## Pre-flight: is anything holding the directory?

```bash
pgrep -a -i 'qbittorrent|transmission|telegram' | head
lsof +D /home/moo/Downloads 2>/dev/null | head -20
for p in /proc/[0-9]*/cwd; do t=$(readlink "$p" 2>/dev/null); case "$t" in /home/moo/Downloads*) echo "$p -> $t";; esac; done | head
```

Output: only Telegram Desktop (`~/.local/share/Telegram/Telegram`) running, zero open files under `Downloads`, zero processes with the directory as cwd. Safe to rename.

A `lsof +D` scan is slow on a big tree but this one had 628 entries, so it returned quickly. If it had been slow, `fuser -v /home/moo/Downloads` was the fallback.

## The move

```bash
before=$(find /home/moo/Downloads -mindepth 1 | wc -l)
mv /home/moo/Downloads /home/moo/data/Downloads
ln -s /home/moo/data/Downloads /home/moo/Downloads
```

Both paths are on `/dev/nvme0n1p3` (checked with `stat -c '%d %n'`), so this is a rename, not a copy: no temporary 9 GB double footprint, no partial state if it fails.

Result:

```
drwxr-xr-x. 1 moo moo 1062 Dec  8 22:29 /home/moo/data/Downloads
lrwxrwxrwx. 1 moo moo   24 Dec  9 21:52 /home/moo/Downloads -> /home/moo/data/Downloads
/home/moo/data/Downloads
9.0G	/home/moo/data/Downloads
entries via symlink: 628
```

Entry count before and after: 628 and 628. Size unchanged at 9.0G.

## Verification

Reading, writing, and app-facing paths, all through the symlink:

```bash
head -c 40 ~/Downloads/hoodik-recovery-key.txt >/dev/null && echo "readable via symlink"
touch ~/Downloads/.symlink-test-$$ && ls -l ~/data/Downloads/.symlink-test-$$ && rm ~/data/Downloads/.symlink-test-$$
readlink -f ~/Downloads
```

```
readable via symlink
-rw-r--r--. 1 moo moo 0 Dec  9 21:52 /home/moo/data/Downloads/.symlink-test-1459225
write-through OK
/home/moo/data/Downloads
```

`XDG_DOWNLOAD_DIR`, the Brave/qBittorrent settings and `user-dirs.dirs` were deliberately left untouched: they all still say `$HOME/Downloads`, which now resolves to the new location. Editing them to say `~/data/Downloads` would have been a second, unnecessary change and would break any other app that stores the original path.

## Keeping the rule honest

`~/AGENTS.md` said the opposite before this change: `~/Downloads/` is the one exception, stays at top level, do not move it again. Leaving a stale contradiction in the instructions file is worse than either state, so the rule was rewritten to describe the symlink and why it must stay a symlink:

- the layout tree now notes that `~/Downloads` is the only symlink and points at `~/data/Downloads`
- the write-target table row for downloads says `~/data/Downloads/`, reached through the symlink
- the hard rule says: keep the link, never `mv` the target without recreating the link, never replace the link with an empty directory

## Gotchas

- **Order matters.** `mv` first, then `ln -s`. Doing `ln -s` first fails, and doing `rm -rf ~/Downloads` before `mv` destroys data.
- **A symlink is invisible to naive "is it tidy" checks.** `ls -la ~` shows it, plain `ls ~` shows it as a directory, and `find ~ -maxdepth 1` reports it as `l`. Any future cleanup script that does `rm -rf` on unexpected entries would delete only the link, not the data, which is the safer failure mode.
- **`mv` inflates nothing, `cp -a` would.** If the target were on another filesystem, the symlink would have to be created after a full copy, and `cp -a` of a 9 GB tree takes minutes with no progress output unless you watch `du`.
- **Backups and syncs treat symlinks differently.** `rsync -a` copies the link, `rsync -aL` follows it. Any job that backs up `~` needs `-L` or an explicit `~/data/Downloads` path, or the download archive will be stored as a 24-byte symlink.
- **`du -sh ~` now counts nothing for Downloads.** The bytes belong to `~/data`; `du` does not follow symlinks by default. Expected, but it makes the `~` total look smaller than it is.
- **Trailing slash changes semantics.** `~/Downloads/` always resolves through the link; `~/Downloads` alone can be treated as the link itself by some tools (`tar`, `cp -d`). Prefer the trailing slash in scripts.

## Not verified

- No logout/reboot cycle, so `xdg-user-dirs-update` at login was not observed leaving the symlink alone. Documented behaviour says directories set in `user-dirs.dirs` are not recreated, and the entry still points at `$HOME/Downloads`, which exists.
- Telegram Desktop was running with its `Downloads/Telegram Desktop` folder open in the picker history but no file handles; a real in-app file save after the move was not exercised.
- No real browser download and no real qBittorrent download after the change. Both configs still name `~/Downloads`, which resolves, but that is inference rather than a test.
- No check that free-space reporting inside apps (which may `stat` the path directly) shows the same filesystem. It does, since both are on `/dev/nvme0n1p3`.

## References

- xdg-user-dirs, including the note that a deleted well-known directory is recreated on the next login and that `user-dirs.dirs` is the override: <https://www.freedesktop.org/wiki/Software/xdg-user-dirs/>
- Related context: [[home-reorg-code-toolchains-data-media-2026-12-09]]
