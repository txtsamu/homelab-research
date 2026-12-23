---
type: how-to
tags: [nixos, home, disaster-recovery, restic, agenix, disko, nixos-anywhere, proxmox, px1, px2, truenas, nfs, iscsi, backups, postgresql, mariadb, immich]
created: 2026-12-24
last_verified: 2026-12-24
status: current
---

# Disaster recovery runbook: rebuild `moo@home` from scratch (post-k3s NixOS-native architecture)

Complete step-by-step recovery recipe if `home` (`192.168.50.200`, Proxmox VM 102 on `px1`) dies completely — corrupted disk, deleted VM, bad upgrade, or even total `px1` hardware failure (rebuild on `px2`). Written to pair with [[k3s-to-nixos-native-migration-plan-2026-12-24]] once all workloads are NixOS-native with `hosts/home/backups.nix` active.

**Core principle:** You only need **three things** to recover the entire homelab with zero data loss:
1. **`https://github.com/txtsamu/home-nixos`** (public git repo — reproduces 100% of OS, services, Quadlets, Caddy, DNS, mounts, and encrypted secrets).
2. **`/home/moo/.config/agenix/home-recovery-key.txt`** on `moo@fedora` (plus a copy in your password manager — decrypts every `secrets/*.age` file including the Restic password and SFTP SSH key).
3. **TrueNAS (`192.168.50.10`)** — holds all large media on NFS (`data/photos` 1.4T, `data/nextcloud` 163G, `data/immich-upload` 82G), the `evomem-kb` iSCSI LUN, and the nightly encrypted Restic repo (`data/backups/home-restic`, ~15 GiB deduplicated).

## Time estimate

All figures below are **estimates** (not yet timed in a live DR drill; update with measured timings after the first drill):

- **Total RTO (Recovery Time Objective — bare Proxmox VM -> all services & DBs verified):** **~45–75 minutes** (estimate).
- **RPO (Recovery Point Objective — max data loss window):** **<= 24 hours** (nightly 02:30–03:15 WIB dump + Restic cycle; Immich DB nightly 02:00 WIB on NFS; NFS media & `evomem-kb` iSCSI = **0 data loss**).
- **Step 1 (Recreate Proxmox VM 102 on `px1` or `px2` + boot NixOS ISO):** ~5–10 min (estimate).
- **Step 2 (`nixos-anywhere` + `disko` fresh install from `home-nixos`):** ~10–15 min (estimate, network/cache bound).
- **Step 3 (Rekey agenix secrets with `home-recovery-key.txt` + `nixos-rebuild switch`):** ~5 min (estimate).
- **Step 4 (`restic restore latest` from TrueNAS over 1GbE SFTP, ~15 GiB):** ~3–6 min (estimate).
- **Step 5 (Restore state dirs + logical DB restores: PG, MariaDB, Immich PG19, SQLite):** ~15–25 min (estimate; Immich PG19 ~600 MB `.sql.gz` restore + vector reindex is the slowest item).
- **Step 6 (Private `tiktok-bot` clone + cold reboot + parallel verification):** ~10–15 min (estimate).

## Where Restic runs and what lives where

| Layer | Where it runs / lives | Survives `home` VM death? | Recovery mechanism |
|---|---|---|---|
| **Backup job (`restic`)** | Runs **on `home`** as NixOS systemd timer `restic-backups-nas.timer` (03:15 WIB daily), pushing over SFTP to `192.168.50.10` | **Repo survives on TrueNAS** (`data/backups/home-restic` + ZFS snapshots) | `restic restore latest` from TrueNAS SFTP |
| **OS & service config** | `github.com/txtsamu/home-nixos` flake | **Yes** (GitHub + local clones) | `nixos-anywhere` + `disko.nix` |
| **Agenix decryption key** | `moo@fedora` (`/home/moo/.config/agenix/home-recovery-key.txt`) + password manager | **Yes** (off-host) | Rekey `secrets/*.age` to new VM's SSH host key |
| **Large media (1.65 TB)** | TrueNAS NFS (`data/photos`, `data/nextcloud`, `data/immich-upload`) | **Yes** (untouched on NAS) | Auto-mounted by `storage.nix` (0 bytes copied) |
| **Evomem KB** | TrueNAS iSCSI LUN (`iqn.2005-10.org.freenas.ctl:evomem-kb`) | **Yes** (untouched on NAS) | Auto-logged-in & mounted by `evomem.nix` (0 bytes copied) |
| **Immich DB auto-dumps** | TrueNAS NFS `/mnt/immich-upload/backups/immich-db-backup-*.sql.gz` (02:00 WIB daily) | **Yes** (untouched on NAS) | `gunzip \| sed ... \| psql` into fresh PG19 Quadlet |
| **Host DB dumps & `/var/lib/*`** | Local on `home`, backed up nightly by Restic to TrueNAS | **Yes** (in Restic repo) | `restic restore latest` -> restore files & SQL dumps |
| **Public `*.ssamu.id` tunnel** | Cloudflare remote config for tunnel `83033670` (credentials in `cloudflare-tunnel-credentials.age`) | **Yes** (remote config in Cloudflare) | Auto-reconnects on boot once agenix decrypts credentials |

```mermaid
flowchart TD
    D["home VM dead (disk/VM/px1 lost)"] --> S0{"Is /dev/sda intact?"}
    S0 -- "Yes (bad boot/OS)" --> B1["Scenario B: systemd-boot rollback or nixos-anywhere --disko-mode mount"]
    S0 -- "No (total loss)" --> S1["1. Recreate VM 102 on px1 or px2 (UEFI, virtio-scsi-pci, 100G)"]
    S1 --> S2["2. nixos-anywhere --flake home-nixos#home (disko formats /dev/sda)"]
    S2 --> S3["3. Capture new ssh_host_ed25519_key -> rekey agenix on fedora -> switch"]
    S3 --> S4["4. Stop stateful services -> restic restore latest from TrueNAS SFTP"]
    S4 --> S5["5. Copy /var/lib/* state + restore PG / MariaDB / Immich PG19 / SQLite dumps"]
    S5 --> S6["6. Restore /opt/tiktok-bot + provision-venv-* -> Cold reboot test"]
    S6 --> S7["7. Parallel Verification (3 agents: HTTP/TLS, DBs/Immich, DNS/Cron/Restic)"]
```

## Golden DR rules (DO NOT SKIP)

1. **Always use literal IPs during DR (`192.168.50.10` nas, `.20` fedora, `.30` px1, `.50` px2, `.200` home):** While `home` is down, primary LAN DNS (`Technitium` on `.200`) is offline (secondary `arm1` `.40` and `arm3` `.42` remain up, and `/etc/hosts` has static LAN names, but literal IPs eliminate DNS failure modes).
2. **Never restore raw `/var/lib/postgresql` or `/var/lib/mysql` over live DB daemons:** Always restore from the clean logical dumps in `/var/backups/postgresql/`, `/var/backups/mysql/`, `/var/backups/sqlite/`, and `/mnt/immich-upload/backups/`.
3. **Stop all stateful app units BEFORE copying `/var/lib/*` back:** Prevents newly initialized empty databases/configs (especially Nextcloud `config.php` and Forgejo `app.ini`) from racing with restored state.
4. **Never wipe TrueNAS NFS datasets or the `evomem-kb` iSCSI LUN:** They survive `home` VM loss completely untouched and remount automatically.
5. **Confirm `home` VM hardware matches `configuration.nix` + `disko.nix`:** Must use **`scsihw: virtio-scsi-pci`** (so `/dev/sda` matches `disko.nix` and initrd loads `virtio_scsi`) and **UEFI (`bios: ovmf`)** (matches `boot.loader.systemd-boot`).

---

## Scenario A: Total VM loss (rebuild `home` from scratch)

### Step 1: Recreate Proxmox VM 102 on `px1` (or `px2` if `px1` is dead)

Make sure the dead VM 102 is stopped/removed first (avoid duplicate IP `192.168.50.200` or duplicate `evomem-kb` iSCSI mounts!). Run on `px1` (`192.168.50.30`) or `px2` (`192.168.50.50`):

```bash
# Run on px1 (192.168.50.30) or px2 (192.168.50.50) as root
# Ensure a NixOS minimal ISO exists in local:iso/ (download latest nixos-26.11 minimal ISO if missing):
ISO_DIR=/var/lib/vz/template/iso
ls -lh "$ISO_DIR"/nixos-minimal-*.iso 2>/dev/null || \
  curl -fL -o "$ISO_DIR/nixos-minimal-x86_64.iso" \
    "https://channels.nixos.org/nixos-26.11/latest-nixos-minimal-x86_64-linux.iso"
ISO_FILE=$(basename "$(ls -t "$ISO_DIR"/nixos-minimal-*.iso | head -1)")

# Create VM 102 matching home's exact hardware profile (UEFI + virtio-scsi-pci + 100G /dev/sda)
qm create 102 \
  --name home \
  --memory 16384 \
  --cores 8 \
  --cpu host \
  --machine q35 \
  --bios ovmf \
  --efidisk0 local-lvm:1,efitype=4m,pre-enrolled-keys=0 \
  --scsihw virtio-scsi-pci \
  --scsi0 local-lvm:100,discard=on,ssd=1 \
  --net0 virtio,bridge=vmbr0 \
  --ide2 "local:iso/${ISO_FILE},media=cdrom" \
  --boot "order=scsi0;ide2" \
  --agent enabled=1 \
  --onboot 1

qm start 102
```

In the Proxmox noVNC console of VM 102 (booted into the NixOS minimal ISO), enable temporary root SSH with a password or your admin pubkey, and note its DHCP IP (call it `<TEMP_IP>`):

```bash
# Inside NixOS live ISO console on VM 102:
sudo -i
passwd root
ip -4 addr show
```

### Step 2: Install NixOS cleanly with `nixos-anywhere` + `disko` (from `moo@fedora`)

This partitions `/dev/sda` declaratively via `hosts/home/disko.nix`, installs NixOS `home-nixos#home`, and reboots into `192.168.50.200`.

```bash
# Run from moo@fedora (replace <TEMP_IP> with the ISO's DHCP IP):
TEMP_IP=<TEMP_IP>

nix run github:nix-community/nixos-anywhere -- \
  --flake github:txtsamu/home-nixos#home \
  --build-on-remote \
  "root@${TEMP_IP}"
```

*(After `nixos-anywhere` finishes, detach the ISO on `px1`/`px2` with `qm set 102 --ide2 none,media=cdrom` if it booted back into the ISO, then let VM 102 boot from `scsi0`.)*

Clear stale SSH host keys on `moo@fedora` and confirm `home` is reachable at `192.168.50.200`:

```bash
ssh-keygen -R 192.168.50.200
ssh-keygen -R home
ssh -o StrictHostKeyChecking=accept-new moo@192.168.50.200 'hostname && nixos-version && df -h /'
```

*(Note: on this first boot, services that depend on `/run/agenix/*` secrets will not decrypt yet until Step 3 rekeys agenix for the new VM's SSH host key. That is expected!)*

### Step 3: Rekey agenix secrets for the new VM's SSH host key (from `moo@fedora`)

```bash
# Run from moo@fedora:
# 1. Capture the NEW home VM's Ed25519 SSH host public key
NEW_HOST_KEY=$(ssh-keyscan -t ed25519 192.168.50.200 2>/dev/null | awk '{print $2, $3}')
echo "New host key: $NEW_HOST_KEY"

# 2. Clone/update home-nixos and update `home = "..."` in secrets/secrets.nix
cd /tmp/opencode
[ -d home-nixos ] || git clone git@github.com:txtsamu/home-nixos.git
cd home-nixos && git checkout main && git pull

python3 - "$NEW_HOST_KEY" <<'PY'
import re, sys
from pathlib import Path
p = Path("secrets/secrets.nix")
txt = p.read_text()
new_txt, n = re.subn(r'home = "ssh-ed25519 [^"]+";', f'home = "{sys.argv[1]}";', txt, count=1)
assert n == 1, "Could not locate home public key in secrets/secrets.nix"
p.write_text(new_txt)
PY

# 3. Rekey ALL secrets/*.age using the off-host recovery key on moo@fedora
nix run github:ryantm/agenix -- -r -i /home/moo/.config/agenix/home-recovery-key.txt

# 4. Format, commit & push so home can pull and decrypt all secrets
nix fmt && nix flake check
git add secrets/
git commit -m "chore(dr): rekey agenix secrets for rebuilt home VM"
git push origin main

# 5. Switch home to the rekeyed commit & verify /run/agenix populated + NAS mounts active
ssh moo@192.168.50.200 '
  sudo nixos-rebuild switch --flake github:txtsamu/home-nixos#home --refresh
  sudo ls -la /run/agenix
  df -h /mnt/photos /mnt/immich-upload /mnt/nextcloud /root/evomem-kb
'
```

**Pass criteria:** Every agenix secret is decrypted under `/run/agenix/`; `/mnt/photos`, `/mnt/immich-upload`, `/mnt/nextcloud`, and `/root/evomem-kb` are mounted and show existing data.

### Step 4: Stop stateful services & restore latest Restic snapshot from TrueNAS

```bash
ssh moo@192.168.50.200 'sudo bash -se' <<'EOF'
# 1. Stop all stateful apps BEFORE restoring files/DBs (keep postgresql & mysql running for SQL restore in Step 5)
for svc in \
  forgejo phpfpm-nextcloud phpfpm-bookstack couchdb uptime-kuma memos memogram \
  vm-bot perses victoriametrics vmagent vmalert-home alertmanager \
  technitium-dns-server tiktok-bot hermes-gateway hermes-mcp \
  immich-server immich-valkey immich-postgres passbolt gowa hoodik copyparty; do
  systemctl stop "${svc}.service" 2>/dev/null || true
done

# 2. Restore the latest Restic snapshot into a staging directory (/tmp/dr-restore)
RESTIC_REPO="sftp:moo@192.168.50.10:/mnt/data/backups/home-restic"
RESTIC_OPTS="-o sftp.command='ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -i /run/agenix/restic-ssh-key moo@192.168.50.10 -s sftp'"

install -d -m 0700 /tmp/dr-restore
restic -r "$RESTIC_REPO" \
  --password-file /run/agenix/restic-password \
  -o "sftp.command=ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -i /run/agenix/restic-ssh-key moo@192.168.50.10 -s sftp" \
  snapshots --latest 5

restic -r "$RESTIC_REPO" \
  --password-file /run/agenix/restic-password \
  -o "sftp.command=ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -i /run/agenix/restic-ssh-key moo@192.168.50.10 -s sftp" \
  restore latest --target /tmp/dr-restore

ls -lh /tmp/dr-restore/var/backups /tmp/dr-restore/var/lib
EOF
```

### Step 5: Restore app state directories & logical databases

```bash
ssh moo@192.168.50.200 'sudo bash -se' <<'EOF'
set -euo pipefail
SRC=/tmp/dr-restore

# 1. Restore file-based state directories (preserving permissions/ownership)
for dir in \
  /var/lib/forgejo \
  /var/lib/nextcloud \
  /var/lib/bookstack \
  /var/lib/couchdb \
  /var/lib/uptime-kuma \
  /var/lib/memos \
  /var/lib/memogram \
  /var/lib/passbolt \
  /var/lib/gowa \
  /var/lib/hoodik \
  /var/lib/perses \
  /var/lib/victoriametrics \
  /var/lib/technitium-dns-server \
  /opt/tiktok-bot \
  /root/.hermes; do
  if [ -d "${SRC}${dir}" ]; then
    mkdir -p "$dir"
    rsync -aHAX "${SRC}${dir}/" "${dir}/"
  fi
done

# 2. Restore clean atomic SQLite backups over any live-copied DB files
[ -f "$SRC/var/backups/sqlite/uptime-kuma.db" ] && cp -a "$SRC/var/backups/sqlite/uptime-kuma.db" /var/lib/uptime-kuma/kuma.db
[ -f "$SRC/var/backups/sqlite/memos.db" ]       && cp -a "$SRC/var/backups/sqlite/memos.db" /var/lib/memos/memos_prod.db

# 3. Restore PostgreSQL databases (Forgejo + Nextcloud) from clean logical dumps
for db in forgejo nextcloud; do
  dump=$(ls -t "$SRC"/var/backups/postgresql/${db}*.sql.gz 2>/dev/null | head -1 || true)
  if [ -n "$dump" ]; then
    echo "Restoring PostgreSQL DB: $db from $dump"
    sudo -u postgres psql -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS ${db}; CREATE DATABASE ${db} OWNER ${db};"
    zcat "$dump" | sudo -u postgres psql -v ON_ERROR_STOP=1 -d "$db"
  fi
done

# 4. Restore MariaDB databases (BookStack + Passbolt) from clean logical dumps
for db in bookstack passbolt; do
  dump=$(ls -t "$SRC"/var/backups/mysql/${db}*.sql.gz 2>/dev/null | head -1 || true)
  if [ -n "$dump" ]; then
    echo "Restoring MariaDB DB: $db from $dump"
    mariadb -e "DROP DATABASE IF EXISTS \`${db}\`; CREATE DATABASE \`${db}\`;"
    zcat "$dump" | mariadb "$db"
  fi
done

# 5. Restore Immich PostgreSQL 19 from latest nightly auto-dump on TrueNAS NFS (/mnt/immich-upload/backups)
IMMICH_DUMP=$(ls -t /mnt/immich-upload/backups/immich-db-backup-*.sql.gz | head -1)
echo "Restoring Immich PG19 from $IMMICH_DUMP"
systemctl start immich-postgres.service
until podman exec immich-postgres pg_isready -U postgres >/dev/null 2>&1; do sleep 2; done
podman exec immich-postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 -c "
  SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'immich' AND pid <> pg_backend_pid();
  DROP DATABASE IF EXISTS immich;
  CREATE DATABASE immich OWNER postgres;
"
gunzip --stdout "$IMMICH_DUMP" \
  | sed "s/SELECT pg_catalog.set_config('search_path', '', false);/SELECT pg_catalog.set_config('search_path', 'public, pg_catalog', true);/g" \
  | podman exec -i immich-postgres psql --dbname=immich --username=postgres --single-transaction --set ON_ERROR_STOP=on

# 6. Clean up staging dir so / stays clean
rm -rf /tmp/dr-restore
EOF
```

### Step 6: Rebuild Python venvs / out-of-store checkouts & cold reboot test

`provision.nix` automatically populates `/opt/hermes-source`, `/root/camofox-browser`, and all 4 Python venvs (`/opt/hermes-venv`, `/opt/proxmox-venv`, `/opt/headroom-proxy/venv`, `/opt/tiktok-bot-venv`) — and Step 5 already restored `/opt/tiktok-bot` (private repo + runtime cookies/DB) and `/root/.hermes` from Restic!

```bash
# Trigger provisioning units, then perform a FULL cold reboot to verify clean boot from scratch
ssh moo@192.168.50.200 '
  sudo systemctl start provision-src-hermes provision-src-camofox provision-venv-hermes provision-venv-proxmox provision-venv-headroom provision-venv-tiktok-bot
  sudo systemctl reboot
'
```

### Step 7: Parallel DR verification (3 read-only agents after reboot)

```bash
# Agent DR-1: Systemd health, mounts, DNS, Caddy .lan + public *.ssamu.id
ssh moo@192.168.50.200 '
  set -e
  systemctl is-system-running
  systemctl --failed
  iscsiadm -m session
  df -h / /mnt/photos /mnt/immich-upload /mnt/nextcloud /root/evomem-kb
  dig +short @127.0.0.1 immich.lan
  for h in nextcloud.lan immich.lan uptime.lan bookstack.lan copyparty.lan perses.lan dns.lan note.lan cka.lan gowa.lan forgejo.lan couchdb.lan hoodik.lan passbolt.lan; do
    printf "%-18s %s\n" "$h" "$(curl -sk -o /dev/null -w "%{http_code}" https://$h/)"
  done
'

# Agent DR-2: Critical data integrity checks (Immich, Forgejo, Nextcloud, Passbolt, Evomem)
ssh moo@192.168.50.200 '
  set -e
  curl -fsS http://127.0.0.1:2283/api/server/version && echo
  sudo podman exec immich-postgres psql -U postgres -d immich -At -c "SELECT count(*) FROM asset;"
  curl -fsS http://127.0.0.1:3500/api/v1/version && echo
  sudo -u nextcloud nextcloud-occ status
  curl -fsS http://127.0.0.1:8084/healthcheck.json | head -c 200; echo
  curl -fsS http://127.0.0.1:7700/health && echo
'

# Agent DR-3: Observability, Telegram bots, and fresh Restic backup test
ssh moo@192.168.50.200 '
  set -e
  curl -fsS http://127.0.0.1:8429/api/v1/targets | jq ".data.activeTargets | group_by(.health) | map({health: .[0].health, count: length})"
  systemctl is-active vm-bot memogram tiktok-bot hermes-gateway cloudflared-tunnel-83033670-b996-49b7-8174-1032db860685
  sudo systemctl start restic-backups-nas.service
  systemctl status restic-backups-nas.service --no-pager
'
```

*(Also verify `https://photos.ssamu.id`, `https://git.ssamu.id`, `https://nc.ssamu.id`, `https://vault.ssamu.id`, `https://note.ssamu.id`, `https://obsidian.ssamu.id` externally from `moo@fedora` to confirm tunnel `83033670` reconnected cleanly.)*

---

## Scenario B: Bad upgrade or unbootable OS with `/dev/sda` data still intact

If `home` fails to boot after a NixOS change (disk NOT lost):

1. **First choice — systemd-boot generation rollback (30 seconds):** Open Proxmox console on VM 102, hold `Space` during boot, pick the previous known-good NixOS generation, then revert the offending commit in `home-nixos`.
2. **Second choice — `nixos-anywhere --disko-mode mount` (preserves `/var/lib/*`):** Boot VM 102 from the NixOS ISO and re-install the OS **without formatting `/dev/sda`**:
   ```bash
   nix run github:nix-community/nixos-anywhere -- \
     --flake github:txtsamu/home-nixos#home \
     --disko-mode mount \
     --build-on-remote \
     "root@${TEMP_IP}"
   ```

---

## Quarterly 15-minute DR drill (keep DR real)

Run once per quarter from `moo@fedora` (zero downtime, read-only against production):

```bash
# 1. Verify off-host recovery key can decrypt restic-password.age locally
age -d -i /home/moo/.config/agenix/home-recovery-key.txt /tmp/opencode/home-nixos/secrets/restic-password.age >/dev/null && echo "AGENIX RECOVERY KEY OK"

# 2. Run a full Restic integrity check & list latest 5 snapshots
ssh moo@home 'sudo restic -r sftp:moo@192.168.50.10:/mnt/data/backups/home-restic --password-file /run/agenix/restic-password -o "sftp.command=ssh -o BatchMode=yes -i /run/agenix/restic-ssh-key moo@192.168.50.10 -s sftp" check --read-data-subset=5%'

# 3. Verify TrueNAS ZFS snapshots exist on data/backups/home-restic, data/photos, data/immich-upload, data/nextcloud
ssh moo@nas 'sudo zfs list -t snapshot -o name,creation | tail -n 20'
```

## Pre-requisites checklist (make sure these are in place BEFORE disaster strikes)

- [ ] `/home/moo/.config/agenix/home-recovery-key.txt` exists on `moo@fedora` (mode `0600`) AND a copy is stored in your password manager (in case `fedora` and `home` both fail).
- [ ] `hosts/home/backups.nix` is deployed and `restic-backups-nas.timer` + `postgresqlBackup` + `mysqlBackup` + `sqlite-backup` are running green nightly.
- [ ] TrueNAS has scheduled ZFS snapshots enabled on `data/backups/home-restic`, `data/photos`, `data/immich-upload`, `data/nextcloud`, and `data/evomem-kb`.
- [ ] `vmalert` has an active Telegram alert if `restic-backups-nas.service` fails.

## Related

- [[k3s-to-nixos-native-migration-plan-2026-12-24]]
- [[immich-v4-upgrade-plan-2026-12-18]]
- [[warp-vm-nixos-migration-retrospective]]
- [[agenix-technitium-admin-password-fix]]

## References

- [nixos-anywhere documentation (`--flake`, `--disko-mode mount`, `--build-on-remote`, `--extra-files`)](https://github.com/nix-community/nixos-anywhere)
- [disko documentation (declarative partitioning)](https://github.com/nix-community/disko)
- [agenix documentation (`-r` rekey with off-host identity)](https://github.com/ryantm/agenix)
- [NixOS Manual: `services.restic.backups`, `services.postgresqlBackup`, `services.mysqlBackup`](https://nixos.org/manual/nixos/stable/options#opt-services.restic.backups)
- [Immich official CLI database backup & restore documentation](https://immich.app/docs/administration/backup-and-restore/)
