---
type: how-to
tags: [fedora, home, organization, filesystem, venv, android-sdk, gradle, gopath, xdg-user-dirs, gtk-bookmarks, beets, nfs, autofs, cmake]
created: 2026-12-09
last_verified: 2026-12-09
status: current
---

# Collapse `~` into code/, toolchains/, data/, media/ (2026-12-09 third pass)

**Repo/branch:** executed directly in `/home/moo` on the fedora workstation. This note lives in
`~/code/homelab-research` (it moved here in this very session) on `master`.

**Request:** "organize current dir i want less dir showing" → chose *group into a few folders* and
named the day-to-day set as `projects`, `src`, `homelab-research`, `Music`, `Pictures`, `Videos`,
`Documents`, plus "for toolchains adjust so when i work on projects it still works".

**Outcome:** visible home root went from **33 directories + 9 loose files to 8 directories + 1 file**
(`CLAUDE.md`). The three earlier passes ([[home-directory-reorg-projects-logs-probes-2026-11-27]],
[[home-directory-audit-2026-11-28]]) had stopped short of the toolchains on purpose, calling
`venvs/`, `go/`, `gradle/`, `android-sdk/` "do not move". This pass moved them anyway and did the
rewiring: **144 files inside the venvs** had `/home/moo/venvs` baked into them, and three different
config systems (shell rc, XDG user dirs, GTK bookmarks) plus one Android `local.properties` had to be
repointed. Nothing was deleted.

The design constraint that drove every decision: a same-filesystem `mv` is instant but **does not
fix anything that stored the old path**. Find the stored paths first, move second, rewrite third.

## Time estimate

| Step | Time | How measured |
|---|---|---|
| Survey: `du`, reference greps across `~/.config`, projects, compose files, crontab, systemd | ~6 min wall clock | estimate, not stopwatched |
| Migration script, steps 0-9 (27 renames + 144-file sed + 6 config edits + verify) | **5 s** (`21:18:03` → `21:18:08` in the script log) | log timestamps |
| 144-file venv path rewrite alone | ~1 s (`21:18:06` → `21:18:07`) | log timestamps |
| Post-move verification (adb, java, gradle, venv pips, XDG, NFS mount) | ~20 s | approximate |

The actual file movement is a rounding error. All the effort is in finding stored paths and in the
manual checks afterwards.

## Final layout

```
~/
├── CLAUDE.md                  # stays: agent tooling reads ~/CLAUDE.md
├── code/                      # 12G   what you edit
│   ├── projects/              # diskos, immich, oxigram/, route-manager, vm-bot, wrapper-v2, vpn-samu, ...
│   ├── src/                   # oxigram, OpenRGB, gbrgb, ani-cli, llama
│   ├── homelab-research/      # this repo
│   ├── home-nixos/  nethome/  cka-lab/  debloat/  dsh-files/  local-session/
│   ├── secrets/               # unchanged permissions
│   └── beets-music/
├── toolchains/                # 27G   what builds it
│   ├── venvs/                 # beets, vllm, vllm312 (paths rewritten)
│   ├── android-sdk/           # keep, referenced by vpn-samu
│   ├── Android/               # second SDK install, parked as-is
│   ├── go/  gradle/gradle-8.9/
│   └── tools/                 # ghidra, jdk-21, probes/, sdb-dl
├── data/                      # 66G   cold and bulk
│   ├── archive/  models/  sessions/  build/
│   ├── Downloads/  Documents/
│   ├── logs/
│   └── archive/empty-dirs-2026-12-09/   # two empty leftovers, parked not deleted
├── media/Music/  media/Pictures/  media/Videos/   # 8.4G
├── nfs_photos/                # unmoved: autofs mount from /etc/fstab
└── Desktop/  Public/  Templates/   # empty XDG dirs, left in place
```

Sizes from `du -sh` after the move: `code` 12G, `toolchains` 27G, `data` 66G, `media` 8.4G.
`nfs_photos` (1.4T) is over NFS and is not local disk.

## What could break, and what was actually wired to what

This table is the useful part. Everything else is `mv`.

| Stored path | Where | Fix applied |
|---|---|---|
| `/home/moo/venvs` in **144 files** (shebangs, `bin/activate` `VIRTUAL_ENV`, `pyvenv.cfg`) | inside the venvs themselves | `sed -i` rewrite across the tree |
| `GHIDRA_INSTALL_DIR=/home/moo/tools/...` | `~/.bashrc:76` | repointed to `toolchains/tools` |
| `sdk.dir=/home/moo/android-sdk` | `code/projects/vpn-samu/local.properties` | repointed to `toolchains/android-sdk` |
| `XDG_*_DIR="$HOME/..."` for 5 dirs | `~/.config/user-dirs.dirs` | repointed to `data/` and `media/` |
| `file:///home/moo/{Documents,Downloads,Music,Pictures,Videos}` | `~/.config/gtk-3.0/bookmarks` | 5 entries repointed |
| `java_home.save` under `/home/moo/tools/` | `~/.config/ghidra/ghidra_12.1.4_PUBLIC/` | repointed |
| ~20 recent-document absolute paths | `~/.config/libreoffice/4/user/registrymodifications.xcu` | repointed (cosmetic) |
| beets default music dir is `~/Music` | `~/.config/beets/config.yaml` (did not exist) | created with `directory: /home/moo/media/Music` |

Checked and **clean** before moving: `crontab -l` (empty), `~/.config/systemd/user` (no `/home/moo`
references), `~/.config/autostart`, docker/podman compose bind mounts (none pointing into the moved
trees), running containers (none), `vllm`/`llama-server` processes (none).

## Steps, in order

### 1. Survey first, move second

```bash
cd ~ && ls -d */ | wc -l && du -sh -- * 2>/dev/null | sort -h | tail -40
findmnt -o TARGET,SOURCE,FSTYPE -n | grep /home/moo     # nfs_photos is autofs, not a plain dir
grep -n nfs_photos /etc/fstab                          # its mount point is hardcoded here
crontab -l
grep -rIn '/home/moo' ~/.config/systemd/user
```

### 2. Find every stored absolute path, before touching anything

The naive grep drowns in browser noise. Query the specific consumers instead:

```bash
find ~/projects ~/src -maxdepth 4 -name local.properties -not -path '*/build/*' \
  -exec sh -c 'echo "$1: $(grep -h sdk.dir "$1")"' _ {} \;
cat ~/.config/gtk-3.0/bookmarks
cat ~/.config/user-dirs.dirs
grep -rIn -E '^\s*-\s*/home/moo' --include='docker-compose*.y*ml' --include='compose*.y*ml' ~/projects
grep -rIl '/home/moo/venvs' ~/venvs | wc -l      # 144
```

### 3. The move script

Written to `/tmp/opencode/reorg-home-2026-12-09.sh`, log at
`/tmp/opencode/reorg-home-2026-12-09.log`, move ledger at `/tmp/opencode/reorg-home-2026-12-09.csv`
(`src,dst` per line, so reversing is a loop away). No colours, every step logged, `mv -n` so a rerun
is idempotent.

Core of it, which is reproducible by hand:

```bash
cd /home/moo
mkdir -p code toolchains data media

for d in projects src cka-lab debloat dsh-files home-nixos nethome local-session \
         secrets beets-music homelab-research; do mv -n "$d" code/; done
for d in venvs go gradle android-sdk Android tools;                       do mv -n "$d" toolchains/; done
for d in archive models sessions build Downloads Documents logs;          do mv -n "$d" data/; done
for d in Music Pictures Videos;                                           do mv -n "$d" media/; done
```

Then the venv rewrite, which is the only step that touches file contents:

```bash
while IFS= read -r f; do
  sed -i 's|/home/moo/venvs|/home/moo/toolchains/venvs|g' "$f"
done < <(grep -rIl '/home/moo/venvs' /home/moo/toolchains/venvs)
```

Then the config rewiring (backup `.bak-2026-12-09` written before each edit):

```bash
# shell rc: new toolchain locations
sed -i 's|GHIDRA_INSTALL_DIR=/home/moo/tools/|GHIDRA_INSTALL_DIR=/home/moo/toolchains/tools/|' ~/.bashrc
cat >> ~/.bashrc <<'EOF'

# toolchain locations (home reorg 2026-12-09)
export GOPATH="$HOME/toolchains/go"
export ANDROID_HOME="$HOME/toolchains/android-sdk"
export ANDROID_SDK_ROOT="$HOME/toolchains/android-sdk"
EOF

# XDG user dirs
sed -i \
 -e 's|^XDG_DOWNLOAD_DIR=.*|XDG_DOWNLOAD_DIR="$HOME/data/Downloads"|' \
 -e 's|^XDG_DOCUMENTS_DIR=.*|XDG_DOCUMENTS_DIR="$HOME/data/Documents"|' \
 -e 's|^XDG_MUSIC_DIR=.*|XDG_MUSIC_DIR="$HOME/media/Music"|' \
 -e 's|^XDG_PICTURES_DIR=.*|XDG_PICTURES_DIR="$HOME/media/Pictures"|' \
 -e 's|^XDG_VIDEOS_DIR=.*|XDG_VIDEOS_DIR="$HOME/media/Videos"|' \
 ~/.config/user-dirs.dirs

# GTK bookmarks
sed -i -e 's|/home/moo/Documents|/home/moo/data/Documents|g' \
       -e 's|/home/moo/Downloads|/home/moo/data/Downloads|g' \
       -e 's|/home/moo/Music|/home/moo/media/Music|g' \
       -e 's|/home/moo/Pictures|/home/moo/media/Pictures|g' \
       -e 's|/home/moo/Videos|/home/moo/media/Videos|g' \
       ~/.config/gtk-3.0/bookmarks

# beets: its library was EMPTY (0 items, 0 albums), so only the default dir mattered
echo 'directory: /home/moo/media/Music' > ~/.config/beets/config.yaml
```

The beets check is worth repeating before any future Music move. The DB path is absolute per item, so
a populated library would have needed an SQL rewrite:

```bash
python3 -c "import sqlite3;d=sqlite3.connect('/home/moo/.config/beets/library.db');print(d.execute('select count(*) from items').fetchone())"
```

It returned `(0,)`, which is why no DB surgery was done. `sqlite3(1)` is **not installed** on this
host; use the Python module.

### 4. Loose files

Eight root-level diagnostic scripts moved into the folder the 2026-11-28 audit had already scoped for
them (now under `toolchains/`):

```bash
mkdir -p ~/toolchains/tools/probes/2026-11-28-net-diag
cd ~ && for f in add_prune_timer.py collect_net.sh collect_net2.sh diag_tunnels.sh \
  dns_bench.py dns_one.py dns_udp.py rm_netbird.py; do
  mv -n "$f" toolchains/tools/probes/2026-11-28-net-diag/
done
```

Two empty leftover shells (`diskos/diskos`, an empty `libvirt-backup/`) were parked, not deleted:

```bash
mkdir -p ~/data/archive/empty-dirs-2026-12-09
mv -n ~/diskos ~/libvirt-backup ~/data/archive/empty-dirs-2026-12-09/
```

`CLAUDE.md` stays in the root: agent tooling reads it from `~/CLAUDE.md`.

## Verification, with the actual output

```bash
$ ls -1 ~
CLAUDE.md  code  data  Desktop  media  nfs_photos  Public  Templates  toolchains

$ echo "dirs=$(find ~ -maxdepth 1 -mindepth 1 -type d -not -name '.*' | wc -l) files=$(find ~ -maxdepth 1 -mindepth 1 -type f -not -name '.*' | wc -l)"
dirs=8 files=1
```

Toolchains still work:

```bash
$ bash -lc 'echo GOPATH=$GOPATH; echo ANDROID_HOME=$ANDROID_HOME; echo GHIDRA=$GHIDRA_INSTALL_DIR'
GOPATH=/home/moo/toolchains/go
ANDROID_HOME=/home/moo/toolchains/android-sdk
GHIDRA=/home/moo/toolchains/tools/ghidra_12.1.4_PUBLIC

$ ~/toolchains/android-sdk/platform-tools/adb version
Android Debug Bridge version 1.0.41
Version 37.0.3-16887417

$ ~/toolchains/tools/jdk-21.0.12.1+1/bin/java -version
openjdk version "21.0.12.1" 2026-08-18 LTS

$ ~/toolchains/gradle/gradle-8.9/bin/gradle --version | grep Gradle
Gradle 8.9
```

Venvs still work, and the interpreter reports its new home:

```bash
$ for v in beets vllm vllm312; do ~/toolchains/venvs/$v/bin/python -c 'import sys;print(sys.executable)'; done
/home/moo/toolchains/venvs/beets/bin/python
/home/moo/toolchains/venvs/vllm/bin/python
/home/moo/toolchains/venvs/vllm312/bin/python

$ ~/toolchains/venvs/beets/bin/pip --version
pip 25.1.1 from /home/moo/toolchains/venvs/beets/lib64/python3.14/site-packages/pip (python 3.14)
```

XDG resolution and the NFS mount:

```bash
$ xdg-user-dir DOCUMENTS ; xdg-user-dir MUSIC ; xdg-user-dir DOWNLOAD
/home/moo/data/Documents
/home/moo/media/Music
/home/moo/data/Downloads

$ findmnt -n -o TARGET,SOURCE ~/nfs_photos
/home/moo/nfs_photos 192.168.50.10:/mnt/data/photos
```

`~/toolchains/tools/probes/2026-11-28-net-diag/` holds the 8 scripts, and
`git -C ~/code/homelab-research status --porcelain` inside the moved repo was clean, so the repo
survived the move with its remote intact.

## Gotchas

- **A `mv` is instant and fixes nothing.** The 144 venv files with `/home/moo/venvs` in them are the
  proof: the environments would have "existed" and every console script inside them would have died
  with `bad interpreter`.
- **`~/go` was a ghost.** `go` is not installed on this host (`rpm -q golang` → not installed) and
  `/usr/local/go` does not exist. The `pkg/` dir was a leftover module cache, so the new `GOPATH`
  export is currently a no-op. It is there so a future `go install` lands in `toolchains/go` instead
  of recreating `~/go`.
- **Music/beets is the trap that did not fire.** beets stores absolute item paths. The library was
  empty here, so only `config.yaml` was needed. On a populated library, moving `Music` without a DB
  rewrite makes every track look missing.
- **CMake/meson build trees are path-baked.** `code/projects/*/build`, `data/build/cosmic-*` and the
  lvgl `.d` dependency files still name the old paths. Incremental builds there will reconfigure or
  fail; a clean build fixes it. Same rule the 2026-11-27 note recorded for `oxigram-build`.
- **`Desktop/`, `Public/`, `Templates/` are still here on purpose.** They are standard XDG dirs and
  empty; `xdg-user-dirs-update` at login recreates whatever `user-dirs.dirs` names. Deleting them
  without also repointing those three keys is a no-op at next login.
- **`nfs_photos/` cannot be renamed casually.** It is the autofs mount point hardcoded in
  `/etc/fstab`; renaming it needs a `sudo` edit plus `systemctl daemon-reload` and would rename the
  generated `home-moo-…automount` unit.
- **Two Android SDKs still exist** (`toolchains/android-sdk` 2.6G, `toolchains/Android/Sdk` 3.2G).
  The move kept both rather than choosing; only `android-sdk` is referenced by `vpn-samu`.
- **Same filesystem, or it is a copy.** `/home` is one btrfs subvolume, so every `mv` was a rename.
  Moving this much data across filesystems would be tens of GB of I/O instead of 5 seconds.

## What was not verified

- No project was rebuilt. `diskos`, `vpn-samu`, `oxigram`, and the `data/build` cosmic trees were
  checked for stored paths only, not compiled. CMake/meson cache breakage is predicted from how those
  tools behave, not observed here.
- No graphical app was restarted. GTK bookmarks, `user-dirs.dirs`, and the LibreOffice registry were
  edited on disk; a file manager or LibreOffice instance still running from before the move keeps its
  in-memory copy until restart.
- `toolchains/Android/Sdk` has no known consumer. It was found by grep in only one old Gradle daemon
  log, so it is parked rather than deleted; removal is still an open decision (see the 2026-11-28
  audit, finding F2).
- The 8 moved probe scripts were not executed from their new location.
- `~/.config/Code`, Ghidra's full config tree and other IDE state were not audited beyond the
  `java_home.save` hit; a stale `recently opened` entry is expected and harmless.

## Follow-up (same day): the rules are now in `AGENTS.md`

A layout that only lives in chat is a layout the next session undoes. So the same day, `~/AGENTS.md`
(the file the agent tooling reads) got a new section: *"Home directory layout: keep `~` tidy, no loose
files (2026-12-09)"*. It states the allowed top level, a table routing each kind of write into
`code/`, `toolchains/`, `data/`, `media/` or `/tmp/opencode/`, and six hard rules:

- never recreate any of the 18 collapsed top-level names (the old `~/venvs`, `~/projects`, `~/Music`
  and so on, listed in full in the AGENTS.md section);
- never move `~/nfs_photos` (autofs, `/etc/fstab`);
- leave `Desktop`/`Public`/`Templates` empty, XDG paths resolve via `user-dirs.dirs`;
- grep for stored absolute paths before any future move;
- use the existing `GOPATH`/`ANDROID_HOME`/`ANDROID_SDK_ROOT`/`GHIDRA_INSTALL_DIR` instead of hardcoding;
- anything dropped in the root during a task gets moved before the session reports done.

Two stale references inherited from the move were fixed in the same edit: the "write it up in
`~/homelab-research`" instruction pointed at a path that no longer exists, and would have recreated
exactly the loose top-level dir this session removed. It now names `~/code/homelab-research`, as does
the README index instruction.

`~/AGENTS.md` is not in a git repo, so there is no commit for it. The backup rule still applies: it is
plain markdown in the home root, next to `CLAUDE.md`.

**Correction, same day: `Downloads` was put back at the top level.** Moving it into `~/data/Downloads`
lasted under an hour. It is an XDG dir that browsers, mail clients and desktop apps hardcode, and six
different paths inside the LibreOffice registry alone pointed at it. A missing `~/Downloads` also
gets silently recreated by apps, which is the worst outcome: a second directory that the XDG config no
longer points at. So `~/Downloads` is now the one deliberate exception in the AGENTS.md rules, and the
revert was:

```bash
cd /home/moo && mv -n data/Downloads ./Downloads
sed -i 's|^XDG_DOWNLOAD_DIR=.*|XDG_DOWNLOAD_DIR="$HOME/Downloads"|' .config/user-dirs.dirs
sed -i 's|file:///home/moo/data/Downloads|file:///home/moo/Downloads|' .config/gtk-3.0/bookmarks
python3 - <<'PY'
p='/home/moo/.config/libreoffice/4/user/registrymodifications.xcu'
t=open(p).read()
open(p,'w').write(t.replace('/home/moo/data/Downloads','/home/moo/Downloads'))
PY
xdg-user-dir DOWNLOAD       # /home/moo/Downloads
```

The lesson generalises: **check whether a directory is an XDG/user-facing path before grouping it.**
`Documents`, `Music`, `Pictures`, `Videos` were safe because `user-dirs.dirs` repoints them and the
apps that matter read that file. `Downloads` was not, because more tools hardcode `$HOME/Downloads`
than read the XDG setting.

## Related

- [[home-directory-reorg-projects-logs-probes-2026-11-27]] — first tidy pass, and the source of the
  "do not move the toolchains" rule this session overrides.
- [[home-directory-audit-2026-11-28]] — the audit that scoped the probe-script move and documented
  the duplicate Android SDKs and oxigram trees.
- [[fedora43-btrfs-disk-usage-audit-steam-flatpak-orphan-2026-11-20]] — filesystem/space context.
