---
type: how-to
tags: [home, organization, filesystem, cleanup, nixos, moo, downloads, probes]
created: 2026-12-25
last_verified: 2026-12-25
status: current
---

# Organize `/home/moo` on `home` into the standard home layout

Request (during the Hermes update session): "spawn subagent to organize /home/moo on
moo@home too". Applied the same home layout convention as the local `~` (documented in
`~/AGENTS.md` locally and created at `/home/moo/AGENTS.md` on `home`).

History: `home` is a NixOS VM that replaced `warp-vm`; `/home/moo` had never been
reorganized, so loose backups, logs, probes, repos and research output sat at the top
level.

## Time estimate

A few minutes of wall clock. The changes were moves/symlinks on the same filesystem
(instant); the agent created the directory skeleton, checked for path references and
verified with `ls`/`git status` in one pass. Exact duration was not instrumented; the
listing timestamp after the reorg was `06:40 WIB`.

## What was loose before

```text
alerting/                                         (probe/output dir)
deploy-before-memlimits-20261106.yaml
hermes_results/                                   (root-owned, Hermes output)
home-nixos/                                       (git repo)
kuma-db-backup-20261029.sql
kuma-dump.err
logs/                                             (root-owned log dir)
o2c-chart/  o2c-src/                              (charts/source)
o2c-values.backup-before-dedup-20261208.yaml
o2c-values.yaml
perses-mariadb-backup-20261009.sql
perses-proxmox-dashboard.backup-before-host-var-20261209.json
proxmox-jobs.sqlite3                              (root-owned)
proxmox_mcp.log                                   (root-owned)
svc-before-lb-release-20261106.yaml
tiktok-mp3-deleted-2026-10-25.txt
tvshot.sh                                         (root-owned)
vm-bot/                                           (tool dir)
vmagent-home-config.backup-before-k8scluster-20261208.yml
vm-scrapeconfig-backup-20261028.yaml
vmsingle-values-backup-20261105.yaml
```

Hidden state (`.config`, `.local`, `.ssh`, `.hermes`, `.cache`, `.npm`, `.kube`,
`.headroom`, `.pki`, `.nix-defexpr`, `.nix-profile`, `.bash_history`) was left untouched.
There was no `~/code`, `~/toolchains`, `~/data`, `~/media`, `~/Downloads`, `~/Desktop`,
`~/Public`, `~/Templates`, nor `~/nfs_photos` (no remote fstab mount for it, so it was
not created).

## Steps

1. Inspect and size the loose entries:

```bash
ssh moo@home 'ls -la ~; du -sh ~/logs ~/alerting ~/o2c-chart ~/hermes_results ~/vm-bot ~/home-nixos ~/o2c-src'
```

2. Create the directory skeleton and the `Downloads` symlink:

```bash
ssh moo@home '
mkdir -p ~/code/projects ~/code/src
mkdir -p ~/toolchains/tools/probes
mkdir -p ~/data/archive ~/data/models ~/data/sessions ~/data/build ~/data/Downloads ~/data/Documents ~/data/logs
mkdir -p ~/media/Music ~/media/Pictures ~/media/Videos
mkdir -p ~/Desktop ~/Public ~/Templates
ln -s data/Downloads ~/Downloads
'
```

3. Grep for absolute-path references before moving (shell rc files, `.config`,
systemd units, `/etc/nginx`, `/etc/caddy`, `/etc/vmalert-home`, `/etc/alertmanager`,
cron, `.headroom`, `.hermes`, `.local`). None referenced the loose paths; git checkouts
stayed clean.

4. Move moo-owned items:

```bash
ssh moo@home '
mv ~/alerting ~/toolchains/tools/probes/alerting-20261029
mv ~/home-nixos ~/code/projects/home-nixos
mv ~/vm-bot ~/code/projects/vm-bot
mv ~/o2c-chart ~/code/projects/o2c-chart
mv ~/o2c-src ~/code/src/o2c-src
mv ~/o2c-values.yaml ~/o2c-values.backup-before-dedup-20261208.yaml ~/code/projects/o2c-chart/
mv ~/deploy-before-memlimits-20261106.yaml ~/data/archive/
mv ~/kuma-db-backup-20261029.sql ~/data/archive/
mv ~/perses-mariadb-backup-20261009.sql ~/data/archive/
mv ~/perses-proxmox-dashboard.backup-before-host-var-20261209.json ~/data/archive/
mv ~/svc-before-lb-release-20261106.yaml ~/data/archive/
mv ~/vmagent-home-config.backup-before-k8scluster-20261208.yml ~/data/archive/
mv ~/vm-scrapeconfig-backup-20261028.yaml ~/data/archive/
mv ~/vmsingle-values-backup-20261105.yaml ~/data/archive/
mv ~/kuma-dump.err ~/tiktok-mp3-deleted-2026-10-25.txt ~/data/logs/
'
```

5. Move root-owned items with sudo, fix ownership, and remove the empty `logs` dir:

```bash
ssh moo@home '
mkdir -p ~/toolchains/tools/probes/tvshot-20261025
sudo -n mv ~/tvshot.sh ~/toolchains/tools/probes/tvshot-20261025/tvshot.sh
sudo -n mv ~/proxmox-jobs.sqlite3 ~/data/archive/proxmox-jobs.sqlite3
sudo -n mv ~/proxmox_mcp.log ~/data/logs/proxmox_mcp.log
sudo -n mv ~/logs/f2-2026-09-10-03-28-29.log ~/logs/f2-2026-09-10-03-29-10.log ~/logs/f2-2026-10-18-15-14-28.log ~/data/logs/
sudo -n rmdir ~/logs
sudo -n chown moo:users ~/toolchains/tools/probes/tvshot-20261025/tvshot.sh ~/data/archive/proxmox-jobs.sqlite3 ~/data/logs/proxmox_mcp.log ~/data/logs/f2-2026-09-10-03-28-29.log ~/data/logs/f2-2026-09-10-03-29-10.log ~/data/logs/f2-2026-10-18-15-14-28.log
'
```

6. Write `/home/moo/AGENTS.md` with the layout convention and the hard rules (do not
recreate legacy top-level names; `~/Downloads` stays a symlink; `~/nfs_photos` is an
autofs mount on other hosts; `Desktop`/`Public`/`Templates` stay empty), noting
`~/hermes_results` as a known exception.

## Verification

Final visible top level:

```text
/home/moo
├── AGENTS.md
├── code
│   ├── projects/{home-nixos,o2c-chart,vm-bot}
│   └── src/o2c-src
├── data
│   ├── archive/             (SQL/yaml/json backups, proxmox-jobs.sqlite3)
│   ├── build/  Documents/
│   ├── Downloads
│   ├── logs/                (kuma-dump.err, tiktok-mp3-deleted-..., proxmox_mcp.log, f2-*.log)
│   ├── models/  sessions/
├── Desktop/  Public/  Templates/
├── Downloads -> data/Downloads
├── hermes_results/          (root-owned, untouched)
├── media/{Music,Pictures,Videos}
└── toolchains/tools/probes/{alerting-20261029,tvshot-20261025}
```

`ls -la ~` then showed only the standard entries plus hidden app/config state and the
`hermes_results` exception. `git -C ~/code/projects/home-nixos status -sb` → `## main...
origin/main`; `git -C ~/code/projects/vm-bot status -sb` → `## main`.

## Left untouched and why

- `~/hermes_results/` (532K, root-owned): Hermes runs as root under `/root/.hermes` and
  its root-owned skills/output hardcode `/home/moo/hermes_results`. Moving it or editing
  `/root` Hermes config was out of scope/unsafe during the update, so it is documented as
  an exception in the new remote `AGENTS.md`.
- `~/.hermes` is an older moo-owned Hermes state dir; left alone (actual agent state is
  under `/root/.hermes`).
- All hidden dotfiles/dirs (app/config state) left unchanged.
- `tvshot.sh` contents reference missing paths (`/home/moo/archive/...`,
  `/home/moo/tvcap.py`, `/home/moo/shotcap.sh`, `/home/moo/tvc2.py`,
  `/home/moo/cmd_cap.txt`) so it was moved, not edited (appears stale).
- `~/nfs_photos/` was absent and not mounted on `home`, so it was not created.

## Gotchas

- `sudo -n mv` leaves files root-owned; chown them back to `moo:users` so the user can
  edit them later.
- Moving a git checkout does not change its remotes (none of these used absolute local
  paths), but always grep for references before moving directories.
- Check for symlinks that other apps rely on before turning a real dir into a symlink
  (here `~/Downloads` did not exist, so `ln -s data/Downloads ~/Downloads` was trivial).

## Related

- [[downloads-into-data-via-symlink-2026-12-09]]
- [[home-directory-reorg-projects-logs-probes-2026-11-27]]
- [[hermes-agent-update-v1-1-1-cua-driver-nixld-2026-12-25]]
