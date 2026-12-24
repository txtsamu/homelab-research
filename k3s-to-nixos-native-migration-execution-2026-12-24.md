---
type: how-to
tags: [k3s, kubernetes, nixos, nixos-26.11, quadlet, podman, home, migration, execution, agenix, restic, immich, nextcloud, forgejo, perses, victoriametrics, monitoring]
created: 2026-12-24
last_verified: 2026-12-24
status: current
---

# `home` k3s -> NixOS-native & Podman Quadlet migration execution log (2026-12-24)

Full execution record of migrating `home` (`192.168.50.200`, Proxmox VM 102 on `px1`) off single-node k3s onto declarative NixOS 26.11 modules + `quadlet-nix` Podman containers in [`txtsamu/home-nixos`](https://github.com/txtsamu/home-nixos), following [[k3s-to-nixos-native-migration-plan-2026-12-24]] and [[home-monitoring-post-migration-fix-plan-2026-12-24]].

**Outcome:** 100% migrated, k3s decommissioned, cold reboot verified (`systemctl is-system-running` = `running`, `0` failed units), **zero data loss**, **all 13 `.lan` + 9 public `*.ssamu.id` routes HTTP 200/302**, **74/74 `vmagent` targets UP**, **all 9 Perses dashboards 0 errors**, and **first 9.611 GiB Restic SFTP backup snapshot verified on TrueNAS**.

## Post-migration re-check (2026-12-24 12:50 WIB)

Fresh read-only verification after the update and plan were applied. NixOS `26.11.20261220.1fbe61b` is live on generation 96 (built 10:10 WIB, kernel `6.18.70`, uptime 2h49m), `systemctl is-system-running` = `running`, `0` failed units, `0` restarts across Forgejo, Nextcloud, Immich, Caddy, PostgreSQL, MariaDB, VictoriaMetrics, vmagent, vmalert, Alertmanager, Uptime Kuma, BookStack, Passbolt, Gowa, Memos, and CouchDB. `/var/lib/rancher`, `/var/lib/kubelet` and `/etc/rancher` are gone; only the `evomem-kb` iSCSI session remains. Root disk is 56G/98G (61%, 37G free); RAM 7.4G used, 8.1G available, swap unused. 16 Caddy `.lan` vhosts are present; all 13 app hosts checked return 200 or 302. NFS mounts (`/mnt/photos`, `/mnt/immich-upload`, `/mnt/nextcloud`) are live. PostgreSQL/MariaDB/SQLite dumps at 09:55 pass `gzip -t`; Restic has 1 snapshot and `restic check` reported `no errors were found` (13 packs); next timer 2026-12-25 03:15 WIB. vmagent has 74/74 scrape targets UP, vmalert has 5 groups / 24 rules / 0 firing alerts, Alertmanager has 0 alerts, and VictoriaMetrics reports 112,760 series.

### Open items from the re-check

1. **Forgejo mirror sync broken for all 58 mirrors (main real regression).** `journalctl -u forgejo -p err` has 260 `SyncMirrors ... failed to decrypt remote address: chacha20poly1305: message authentication failed` errors since boot, covering repository IDs 56-120 (all 58 mirrored repos). The new `/var/lib/forgejo/custom/conf/secret_key` was generated at 09:44 when the Forgejo database was set up fresh, so the old k3s `SECRET_KEY` cannot decrypt remote URLs stored in the migrated DB. Fix by either restoring the old `SECRET_KEY` (from the retained TrueNAS `csi-home-*` Forgejo zvol/snapshot if still present) into the Forgejo config, or re-entering each mirror's remote URL so Forgejo re-encrypts it with the new key. Local `/var/backups/k3s-migration-20261224` and `/var/lib/rancher` were already removed.
2. **Passbolt probe target is wrong and noisy.** `http://127.0.0.1:8084/healthcheck.json` returns HTTP 403 `Access restricted to administrators` from Passbolt 5.17 (`ForbiddenException` in the Passbolt log), so `journalctl -u passbolt -p err` has 1,072 lines since boot, including 350 `/healthcheck.json` requests. Blackbox uses the `http_any` module, so `probe_success` stays `1` even on 403 (it will still drop to 0 if the port dies); the probe is not actually validating a 200 health response. Replace the target with an authenticated/admin health check or a TCP/TLS probe, or remove the target.
3. **Nextcloud cron error loop.** `nextcloud-cron` runs every 5 minutes and fails job `OCA\Theming\Jobs\MigrateBackgroundImages` on each run (39 errors since 10:01): `/mnt/nextcloud/data/data/appdata_ocu6weksn9y1/theming/global` does not exist (`appdata_ocu6weksn9y1` exists with only `avatar`, `identityproof`, `js`; `theming` is absent). Foreground Nextcloud is healthy (`status.php` reports `installed:true`, `version 34.0.7.2`, `needsDbUpgrade:false`). Needs `occ` repair / theming re-init.
4. **8 of 18 blackbox ICMP probes are down with no alert rule.** `probe_success == 0` for `lan-14`, `lan-16`, `switch-22`, `switch-23`, `lan-53`, `lan-55`, `lan-59`, `switch-60`. The `home-nixos` vmalert group only alerts `blackbox-http == 0`, `arm4`, and `px2`; these eight are unalerted, so either prune stale LAN targets or add a rule if they matter. All 20 `blackbox-http`, 5 DNS, and 2 internet probes are `1`. Uptime Kuma has 14 active monitors: 13 latest heartbeats `1`, `samsung-tv` HTTP latest `0`.
5. **`home-nixos` checkout is dirty against `origin/main`.** On `home`, `/home/moo/home-nixos` HEAD is `c5147a9` with 59 staged changes; `git write-tree` = `8cbf0a14d3...` which equals the tree of `origin/main` (`a4f5584`). The deployed generation records `c5147a9...-dirty` instead of clean `a4f5584`. `git fetch origin && git reset --hard origin/main` (tree already identical, so no content change) would align metadata; a rebuild is not needed for that cleanup alone.
6. **Small leftovers.** `/root/.android` is still 248M; stale Caddy logs `access-kwall.lan.log` (1.3M) and `access-route.lan.log` (11K) remain; `/root` is 9.7G (5.7G `/root/.hermes`, 2.6G `/root/camofox-browser`); 10 boot-loader entries; `cgroup-exporter` logs periodic `Error getting PID group path` for transient `system.slice` units (5 lines since boot, non-fatal). `/root/age-recovery-key.txt`, `/root/evomem-backups`, `/home/moo/immich-backups`, `/root/.claude/staging-fedora`, `/root/result` and `/root/gc-roots/hermes-python` are gone.

## Time estimate

Measured wall-clock times from the 2026-12-24 execution session (start ~08:25 WIB, cold-reboot verification & disk reclaim complete 10:02 WIB):

- **Total end-to-end wall-clock time:** **~1h 37m** (measured; planned 3.5–5h).
- **Phase 0 (NixOS 26.11 upgrade + reboot):** ~12m (measured).
- **Phase 1 (PV `Retain` patch, DB logical dumps, ZFS snapshots, Restic dataset):** ~15m (measured).
- **Phase 2 (Retire dead apps/routes, move age recovery key off-box, reclaim space):** ~8m (measured).
- **Phase 3 (Encrypt 22 agenix secrets + deploy base storage/DBs/backups/Podman):** ~12m (measured).
- **Wave 4A (`cka-visual`, `uptime-kuma`, `vm-bot`, `copyparty`, `couchdb`, `memos`, `memogram`):** ~15m (measured).
- **Wave 4B (`bookstack`, `passbolt`, `gowa`, `cekping-agent` + CouchDB fix + Hermes Gowa scripts):** ~8m (`task-382` staging 2m13s + `task-416` switch 38s, measured).
- **Wave 5A (`forgejo` 17.0.4 + `perses` 0.55.1 file DB):** ~4m (`task-466` switch 45s, measured).
- **Wave 5B (`nextcloud` 34.0.7):** ~3m (`task-485` switch 1m55s + 25s DB staging, measured).
- **Wave 5C (`immich` v4.0.0 Quadlet pod + PG19 `pg_basebackup`):** ~3m (54s image pull + 50s `pg_basebackup` + 33s switch, measured).
- **Phase 6 (VictoriaMetrics 3.2 GiB TSDB copy + `vmagent`/`vmalert`/Alertmanager/exporters + Perses dashboard rewrites):** ~10m (13s TSDB rsync + 34s switch + 1m54s initial Restic backup, measured).
- **Phase 7 (`k3s` stop, `k3s.nix` removal, cold reboot, full verification, disk reclaim):** ~7m (measured).

## Before vs. After resource footprint (`home`)

| Metric | Before (k3s) | After (NixOS-native + Quadlets) |
|---|---|---|
| RAM used / available (15 GiB total) | ~13–14 GiB (157% overcommit) | **5.2 GiB used / 10 GiB available** (swap: 6 MiB) |
| Root disk `/` (98 GiB) | 81% used (~18 GiB free) | **61% used (37 GiB free)** at 12:50 re-check (staging backup removed) |
| Active iSCSI sessions | 15+ (CSI zvols + `evomem-kb`) | **1 (`evomem-kb` only)** |
| Running systemd failed units | 0 | **0 (`running`)** |
| Automated off-box backups | Manual / Immich DB only | **Nightly PG + MariaDB + SQLite + Restic SFTP -> TrueNAS (`9.611 GiB` snapshot `b4ffc2e8`)** |

## Final service architecture (`txtsamu/home-nixos` @ `fbd3d30`)

### Native NixOS services
- **Databases & Proxy:** `postgresql` 16 (`forgejo`, `nextcloud`), `mysql` / MariaDB 11.8 (`bookstack`, `passbolt`, `kuma`), `redis-nextcloud`, `nginx` (localhost `127.0.0.1:8081` Nextcloud, `127.0.0.1:8082` BookStack), `caddy` (internal TLS `.lan` reverse proxy + static `cka.lan`).
- **Apps:** `forgejo` 17.0.4 (`127.0.0.1:3500`, built-in SSH `*:2223`), `nextcloud34` 34.0.7 (`127.0.0.1:8081`, UID/GID `33:33` matching TrueNAS `/mnt/nextcloud/data`), `bookstack` 26.12.1 (`127.0.0.1:8082`), `uptime-kuma` 2.5.13 (`127.0.0.1:3001`, host MariaDB `kuma`, 14 monitors), `copyparty` 1.20.29 (`127.0.0.1:3923`, `/mnt/photos`), `perses` 0.55.1 (`127.0.0.1:8083`, file DB `/var/lib/perses/data`, 9 dashboards), `memogram` 26.10.0, `vm-bot` (`/opt/vm-bot`), `cka-visual`.
- **Monitoring:** `victoriametrics` 1.158.0 (`127.0.0.1:8428`, 62d retention, 3.2 GiB TSDB preserved), `vmagent` (`127.0.0.1:8429`, 74/74 targets UP), `vmalert-home` (`127.0.0.1:8880`, 5 groups / 24 rules, 0 OpenObserve errors), `alertmanager` 0.35.1 (`127.0.0.1:9093`, Telegram verified), `prometheus-node-exporter` (with `systemd` collector), `prometheus-blackbox-exporter` (`CAP_NET_RAW`), `prometheus-snmp-exporter`, `prometheus-pve-exporter` (single instance serving both `px1` and `px2`).

### Pinned Podman Quadlets (`quadlet-nix`)
- **`immich` Pod (`immich-pod`):** `immich-server:v4.0.0` (`127.0.0.1:2283`, custom `immich-fluent-ffmpeg-processor.js` preserved), `postgres:19-vectorchord1.5.0` (`127.0.0.1:5433`, 440,300 assets, 0 checksum failures), `valkey:9.1.2`.
- **Standalone Quadlets:** `couchdb` 3.5.3 (`127.0.0.1:5984`), `memos` 26.11.0 (`127.0.0.1:5230`), `passbolt` 5.17.0-1-ce (`127.0.0.1:8084`), `gowa` v9.8.0 (`127.0.0.1:3002`, WhatsApp session preserved), `cekping-agent` (`host` net + `NET_RAW`), `cgroup-exporter` v1.3.1 (`127.0.0.1:9306`, `--cgroupns=host --pid=host`).

### Retired workloads & routes
- Retired from k3s + Cloudflare Tunnel `83033670`: `crawl4ai`, `searxng`, `suwayomi` (`mihon.ssamu.id`), `deepseek-harness` (`ai.ssamu.id`), `hoodik` (`cloud.ssamu.id`), `cert-manager`, `route-manager`, `kubewall` (`kwall.lan`), `kube-state-metrics`.
- `/root/age-recovery-key.txt` moved to `moo@fedora:/home/moo/.config/agenix/home-recovery-key.txt` (`0600`) and shredded from `home`.

## Key execution steps & commands

### 1. Commit sequence in `txtsamu/home-nixos`
- `14db3bd` — Phase 0: NixOS 26.11 upgrade (`journald.settings.Journal`, `kube-shutdown-cleanup`).
- `a08efb0` — Phase 2: remove obsolete `observability.nix` / `scheduled-jobs.nix` / `mihon.lan`.
- `ae45f51` — Phase 3: base `storage.nix`, `databases.nix`, `backups.nix`, 22 agenix secrets.
- `0478ed6` — Wave 4A & 4B apps (`cka-visual`, `uptime-kuma`, `vm-bot`, `copyparty`, `couchdb`, `memos`, `bookstack`, `passbolt`, `gowa`, `cekping-agent`).
- `346f054` — Phase 5 (`forgejo`, `perses`, `nextcloud34`, `immich` v4 Quadlet pod + 3 new secrets).
- `bc09f2f` — Phase 6 (`monitoring-tsdb.nix`, `monitoring-exporters.nix`, `monitoring-scrape.nix`).
- `fbd3d30` — Phase 7 (remove `k3s.nix` & `kwall.lan`, allow Perses localhost proxy, `cgroup-exporter --pid=host`).

### 2. Data migration highlights (zero data loss)
- **BookStack (41 tables, 1,147 entities):** Restored verified dump `bookstack-db.sql.gz` into host MariaDB `bookstack`; LinuxServer `/config/www/{files,images,uploads}` were empty (all content in DB).
- **Passbolt (15 resources, 1 user):** Copied `/etc/passbolt/{gpg,jwt}` -> `/var/lib/passbolt/{gpg,jwt}` (`33:33`) + fresh `mariadb-dump` -> host MariaDB `passbolt`.
- **Gowa (1.6 GiB `statics` + 132 MiB `storages`):** Preserved `20001:20000` ownership; WhatsApp device `1ab642b2-862f-41b5-b1e1-ceb8155c0ba6` auto-reconnected with zero re-pairing. Updated `/root/.hermes/config.yaml`, all 11 profile configs (`/root/.hermes/profiles/*/config.yaml`), and `/root/.hermes/scripts/gowa_{archive,chat_html,digest_html}.py` to `127.0.0.1:3002` + `podman exec gowa` / `/var/lib/gowa/statics/digests`.
- **Forgejo (61 repos, 1.3 GiB):** `pg_dump -Fc` -> `pg_restore --no-owner --no-privileges --role=forgejo`, copied `/data/git/repositories` -> `/var/lib/forgejo/repositories`, extracted `INTERNAL_TOKEN` & `JWT_SECRET` into agenix (`lib.mkForce` on `services.forgejo.secrets.*`).
- **Nextcloud (142 tables, 319,210 `oc_filecache` rows):** Preserved `instanceid`, `passwordsalt`, `secret`, `datadirectory=/mnt/nextcloud/data`, `version`, `dbtableprefix=oc_`, `installed=true` in `/var/lib/nextcloud/config/config.php` (`33:33`) before switch; `nextcloud-setup.service` upgraded seamlessly `34.0.5.1` -> `34.0.7.2`.
- **Immich v4 (440,300 assets, 1.8 GiB PG19 + VectorChord):** Streamed crash-consistent `pg_basebackup -U postgres -D - -Ft -X fetch --checkpoint=fast | tar xf - -C /var/lib/immich-pg19/19` (50s, zero vector reindexing!). Updated `/root/.hermes/scripts/immich_trash_cleanup.py` and `/root/.hermes/secrets/immich-trash.env` to `podman exec immich-postgres` + `http://127.0.0.1:2283` and verified `cleanup --dry-run`.
- **VictoriaMetrics (62d history, 3.2 GiB):** Copied `/var/lib/rancher/k3s/storage/pvc-cc4e74cd-...` -> `/var/lib/private/victoriametrics/` (13s) before starting `victoriametrics.service` (`DynamicUser=true` auto-claimed ownership).
- **Perses (9 dashboards):** Exported from MariaDB -> imported into `/var/lib/perses/data` JSON file DB; archived old k8s dashboard `04` to `perses-archive/node-and-cluster-2026-12-24.json`, replaced with `04 · NixOS Services, Quadlets & Backups` (`nixos-services`), and updated `01` Overview + `08` Tunnels & Monitoring Stack to native systemd/`cgroup_exporter` queries.

### 3. k3s decommission & verification commands
```bash
# Audit & stop k3s, keeping evomem-kb iSCSI intact
ssh home 'sudo bash -se' <<'EOF'
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
kubectl get pods -A | grep -vE 'NAMESPACE|kube-system|metallb-system|democratic-csi|local-path-storage' || true
kubectl get pv -o custom-columns=NAME:.metadata.name,POLICY:.spec.persistentVolumeReclaimPolicy | grep Delete || true
systemctl stop k3s.service
pkill -f '/var/lib/rancher/k3s' || true
iscsiadm -m session   # confirmed ONLY iqn.2005-10.org.freenas.ctl:evomem-kb remained
EOF

# Build k3s-free generation & cold reboot
ssh home 'cd /home/moo/home-nixos && git add -A && sudo nixos-rebuild boot --flake /home/moo/home-nixos#home && sudo systemctl reboot'

# Reclaim dead k3s state after full cold-reboot verification (keep TrueNAS zvols/snapshots 14-30d)
ssh home 'sudo rm -rf /var/lib/rancher /var/lib/kubelet /etc/rancher && sudo nix-collect-garbage --delete-older-than 1d'
```

## Real gotchas encountered & fixed (worth remembering)

1. **NixOS 26.11 `journald.extraConfig` removed:** Switched `hosts/home/logging.nix` to `services.journald.settings.Journal`.
2. **Podman `aardvark-dns` vs Technitium DNS port 53 conflict:** Technitium binds `0.0.0.0:53`, so Podman's default bridge DNS (`10.88.0.1:53`) fails container startup. Fixed by setting `virtualisation.podman.defaultNetwork.settings.dns_enabled = false;` and running Immich in a shared Podman Pod (`virtualisation.quadlet.pods.immich`) communicating over `127.0.0.1`.
3. **Caddy `roll_keep_days` unrecognized:** Replaced with `roll_keep_for 336h` inside `logFormat`.
4. **MariaDB `services.mysqlBackup.calendar` (not `startAt`)** and **Uptime Kuma embedded MariaDB:** Uptime Kuma was running on embedded MariaDB (`kuma` DB), not SQLite; migrated cleanly to host `services.mysql` (`UPTIME_KUMA_DB_TYPE=mariadb`).
5. **CouchDB `:ro` single-file mount in `local.d`:** CouchDB's entrypoint `chown`s `/opt/couchdb/etc/local.d`; mounting a read-only agenix file directly caused exit 1. Fixed with `ExecStartPre` copying to writable `/run/couchdb-cfg` (`5984:5984`).
6. **`services.forgejo.secrets.*` priority conflict:** NixOS `forgejo.nix` defines default paths without `mkDefault`; overriding with agenix paths requires `lib.mkForce`.
7. **Nextcloud `/mnt/nextcloud/data` + UID 33:** Live Nextcloud `datadirectory` is `/mnt/nextcloud/data` (not `/mnt/nextcloud`) owned by `33:33` on TrueNAS NFS. Setting `users.users.nextcloud.uid = 33; users.groups.nextcloud.gid = 33;` matched NFS ownership with zero `chown`.
8. **Perses 0.55.1 SSRF loopback block:** Perses rejects `http://127.0.0.1:8428` in `GlobalDatasource` with HTTP 400 (`denied network`) unless `datasource.proxy.allowed_networks = [ "127.0.0.1/32" "::1/128" ];` is set in `services.perses.settings`.
9. **`cgroup_exporter` Quadlet flags & namespaces:** Needs `--config.paths=/system.slice` (not `--collect.paths`) **and** `podmanArgs = [ "--cgroupns=host" "--pid=host" ];` so all 52 `/system.slice/*.service` cgroups are visible (without `--pid=host`, `cgroup_exporter` only reported itself!).
10. **Alertmanager `envsubst` integer `chat_id`:** Using `configText` (instead of `configuration` JSON) keeps `chat_id: $TELEGRAM_CHAT_ID` unquoted so `envsubst` emits a valid YAML int64 at runtime (with `checkConfig = false;` because `amtool` validates before `envsubst`).
11. **Hermes multi-profile `config.yaml` copies:** Hermes stores separate `config.yaml` files under `/root/.hermes/profiles/*/config.yaml` (11 profiles). Updating only `/root/.hermes/config.yaml` left all 11 profiles pointing at the dead `192.168.50.240:3000/mcp` VIP, making `hermes-gateway` hang ~24s per profile (~4.5 min total) returning `503 {"error":"gateway_not_ready","state":"starting"}`. Updating all 11 profiles to `http://127.0.0.1:3002/mcp` restored fast startup and `https://agent.ssamu.id/` HTTP `302`.
12. **`nouride` dynamic agent user (`nr-nourider`) UID/GID drift:** `nouride` originally created `nr-nourider` dynamically at `995:991`, which NixOS `mutableUsers = false` wiped on rebuild; after new static system users claimed GID `991` (`memogram`), `nouride` recreated `nr-nourider` at `989:987`, causing `nouride-run` to refuse agent commands because `/srv/nouride/.nouride/workspace/private/nourider` was still owned by UID `995`. Fixed permanently (`a4f5584`) by pinning `users.users.nr-nourider` (`989`) and `users.groups.nr-nourider` (`987`) statically in `hosts/home/nouride.nix` and `chown`/`chgrp`ing existing `/srv/nouride` files.
13. **Restic symlink trap for NixOS `DynamicUser = true` services + DR completeness (`d717474`):** NixOS stores `DynamicUser` state under `/var/lib/private/<service>` with a symlink at `/var/lib/<service>`. Restic does not follow symlinks, so backing up `/var/lib/{perses,victoriametrics,technitium-dns-server,uptime-kuma}` only archived 20-byte symlinks. Fixed in `backups.nix` by targeting `/var/lib/private/*` directly and adding `/srv/nouride`, `/usr/local/lib/nouride-run`, `/usr/local/bin`, `/root/{hermes-mcp-servers,gowa-archive,hermes-workspace,.ssh,.gitconfig}` (new snapshot `e8344edf`, 13.742 GiB). Also added declarative `databases-credentials-sync.service` in `databases.nix` (using `psql` stdin heredoc for `:var` expansion) and pinned Immich (`v4.0.1` + `postgres:19-vectorchord1.5.0`) by `@sha256:` digest so all 9 Quadlets are digest-pinned.
14. **TrueNAS zvols & snapshots retention:** All `@pre-k3s-migration-20261224` ZFS snapshots and `data/k8s-warp-iscsi/*` zvols are intentionally retained on TrueNAS for 14–30 days as a rollback safety net (reclaim manually after 2027-01-07 if everything remains rock solid).

## Related

- [[k3s-to-nixos-native-migration-plan-2026-12-24]]
- [[home-monitoring-post-migration-fix-plan-2026-12-24]]
- [[home-nixos-disaster-recovery-runbook-2026-12-24]]

## References

- [Perses datasource proxy SSRF configuration (`datasource.proxy.allowed_networks`)](https://perses.dev/docs/perses/latest/configuration/configuration/)
- [NixOS 26.11 modules (`forgejo.nix`, `nextcloud.nix`, `bookstack.nix`, `victoriametrics.nix`, `vmagent.nix`, `vmalert.nix`, `alertmanager.nix`, `exporters/*.nix`)](https://github.com/NixOS/nixpkgs/tree/nixos-26.11/nixos/modules/services)
- [quadlet-nix declarative Podman Quadlet module](https://github.com/SEIAROTg/quadlet-nix)
- [treydock/cgroup_exporter](https://github.com/treydock/cgroup_exporter)
