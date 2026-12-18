---
type: how-to
tags: [immich, kubernetes, k3s, home, upgrade, v4, postgres, vectorchord, machine-learning, plan]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Immich v4 upgrade plan (k3s `home`)

Plan only, nothing applied yet. Written 2026-12-18 23:50 WIB while `deploy/immich`
runs `immich-server:v3.4.2` on PostgreSQL 14.19. Target is
`ghcr.io/immich-app/immich-server:v4.0.0`. Sources checked: Immich blog "Migrating to v4"
(2026-12-17), v4.0.0 release notes (2026-12-18 14:12 UTC), upgrading docs, environment
variable docs, backup and restore docs, and the `immich-app/base-images` postgres README.

## 1. Recommendation and decision gates

Two separate phases, not one big jump:

- **Phase 1**: bump `immich-server` from `v3.4.2` to `v4.0.0`, keep PostgreSQL 14, valkey
  9.1.2 and all data where they are.
- **Phase 2**: migrate PostgreSQL 14 to PostgreSQL 19 on a new, larger PVC. The current 5Gi
  DB volume has 2.4Gi free and the in-place `pg_upgrade` path needs room for a second copy,
  so it cannot be done on the existing PVC.

Reasoning: v4.0.0 works on PostgreSQL 14, and the PG19 move is recommended but optional in
v4 (support for versions below 18 is only deprecated in v5). Keeping the changes apart
means a Phase 1 failure is a small, understood rollback, and a Phase 2 failure leaves Phase 1
working.

Gate A, go now or wait:

- v4.0.0 was published 2026-12-18 14:12 UTC (21:12 WIB), about 2.5 hours before this plan.
- The Immich team states they are slowing down for the holidays, so a v4.0.0 bug fix may be
  slow until early January.
- One v4.0.0 bug was already filed: core plugin import fails on upgrade (#34214, closed same
  day). Not relevant here, no plugins or workflows are used.
- Going now is reasonable because v3.4.2 is missing the v3.4.3 exiftool RCE fix. For maximum
  safety wait 48 to 72 hours for a v4.0.1 and watch the issue tracker.

Gate B, maintenance window. The deployment uses `Recreate`, so Immich is down for the whole
Phase 1 restart, typically 2 to 5 minutes for 432K assets. Avoid 02:00 WIB when the DB dump
and the trash cleanup cron run, and avoid the start of an external library scan (scan cron
`0 */6 * * *`).

Gate C, approve ZFS snapshots of `data/photos` and `data/immich-upload` on TrueNAS before
touching anything. Neither dataset has any snapshot today.

Gate D, run Phase 2 in the same window or schedule it separately. It needs a final ~10 to 30
minute downtime plus index rebuild time.

## 2. Current state (measured 2026-12-18 23:35-23:50 WIB)

- Deployment `deploy/immich`, 1 replica, strategy `Recreate`, one pod with `server`,
  `postgres`, `redis` containers.
- Images: `ghcr.io/immich-app/immich-server:v3.4.2`,
  `ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0`, `valkey/valkey:9.1.2`.
- API version `{"major":3,"minor":4,"patch":2,"featureLevel":2}` at
  `http://192.168.50.251:2283/api/server/version`.
- Assets: 432,009 total, 432,008 external library assets, 0 offline, 18 trashed.
- Database: PostgreSQL 14.19, database size 2418 MB on PVC `immich-db-data` (5Gi, iSCSI,
  static PV, reclaim Retain), 2.5G used, 2.4G free. PVC has empty `storageClassName`, so
  Kubernetes will not allow on-line expansion.
- Auto database dumps: daily at 02:00, 14 kept, files ~613 MB gzipped in
  `/usr/src/app/upload/backups`; newest was
  `immich-db-backup-20261218T020000-v3.4.2-pg14.19.sql.gz`.
- Storage: uploads on NFS `192.168.50.10:/mnt/data/immich-upload` (68G used), external
  library on `/mnt/photos` (NFS, 1.4T used). TrueNAS datasets `data/immich-upload` and
  `data/photos` have no ZFS snapshots.
- Machine learning disabled via `IMMICH_MACHINE_LEARNING_ENABLED=false`, no ML container.
  PVC `immich-model-cache` (3Gi) exists but is not mounted.
- System config in DB: `ffmpeg.transcode=disabled`, library scan cron `0 */6 * * *`, job
  concurrency sidecar 20, metadataExtraction 10, thumbnailGeneration 20. No config file in
  use, no `IMMICH_CONFIG_FILE`.
- Exposure: Service LoadBalancer `192.168.50.251:2283`; Caddy on `home` terminates
  `https://immich.lan` and reverse proxies to it. No tunnel entry for Immich.
- Clients: one Android session on app 3.3.3 (v3 line), the rest are browser sessions. No v2
  mobile clients.
- Automation: cron job `e1fe68572b1c` (`immich-trash-auto-cleanup`, 02:00 WIB) runs
  `/root/.hermes/scripts/immich_trash_cleanup.py`. It sends `Content-Type: application/json`
  and calls `DELETE /api/assets` with `{"ids": [...], "force": true}`.
- Node `/` has 22G free; images and the new `/cache` emptyDir share this disk.
- Manifests: `/root/k8s-manifests/immich.yaml`, plain kubectl, no GitOps.

## 3. Breaking changes in v4.0.0 and impact here

- PostgreSQL 19 becomes default, upgrade optional in v4: current PG14 works, Phase 2 covers it.
- `/cache` directory inside the server container recommended: no mount today, add an
  `emptyDir` at `/cache`.
- Machine learning model revision defaults to v2: none, ML stays disabled, nothing downloads.
- System config env vars and deprecated variables: `IMMICH_MACHINE_LEARNING_ENABLED` is
  deprecated in favour of `IMMICH_CONFIG_MACHINE_LEARNING_ENABLED`. The old name still works
  in v4 with a warning. Switch now so the log stays clean and there is no surprise in v5.
- Layered system config (env > config file > web UI): no config file is used, so DB settings
  stay authoritative. Old masked DB settings only resurface when a config file exists.
- Mobile apps v2 unsupported: only one Android v3.3.3 session exists, fine.
- Helmet headers on by default (CSP, HSTS, frame and cross-origin policies): Immich is proxied
  same-origin through Caddy, and no custom map style is configured, so no expected impact.
  Verify after upgrade.
- Form bodies rejected except where explicitly allowed, JSON `Content-Type` required: the
  trash cleanup script already sends JSON, no other API scripts found.
- OpenAPI 3.1 and endpoint changes (`nextCursor`/`cursor` pagination, `resized` removed,
  `allowUpload` default false, `me` album user removed, `AssetMediaSize` loses `original`,
  `LibraryRemoveAsset` renamed, `PUT /api/admin/config` gains `PATCH`): no impact on Immich
  itself; the script only uses login and `DELETE /api/assets`, and the v4 spec still accepts
  `force` in `AssetBulkDeleteDto`.
- Passwords for users and shared links must be non-empty, strict `YYYY-MM-DD` birthdates,
  nullable fields: no API user or people creation happens here, so no impact.
- v3.4.3 security fix (exiftool RCE) is included in v4.0.0. Verify `exiftool -ver` inside
  the new server container is 13.69 or higher.

## 4. Configuration review

Current server env: `DB_HOSTNAME=localhost`, `REDIS_HOSTNAME=localhost`,
`IMMICH_MACHINE_LEARNING_ENABLED=false`, `TZ=Asia/Jakarta`; secretRef `immich-server-env`
holds `DB_DATABASE_NAME`, `DB_PASSWORD`, `DB_USERNAME`, `JWT_SECRET`. CPU limit 4, memory
limit 8Gi. Mounts: `/usr/src/app/upload` (PVC `immich-nfs`, NFS), `/mnt/photos` (PVC
`photos-nfs`, NFS). No `/cache`, no `/dev/shm`, no ML container.

Current postgres env: `PGDATA=/var/lib/postgresql/data/pgdata`; secretRef `immich-db-env`
holds `POSTGRES_DB`, `POSTGRES_INITDB_ARGS` (`--data-checksums`), `POSTGRES_PASSWORD`,
`POSTGRES_USER`. CPU 1, memory 2Gi. Mount `/var/lib/postgresql/data` on PVC `immich-db-data`.

Redis: `valkey/valkey:9.1.2` with `--appendonly yes`, `--maxmemory 2gb`,
`--maxmemory-policy noeviction`, mount `/data` on PVC `immich-redis-data`.

System config stored in `system_metadata` key `system-config`:

```json
{"job": {"sidecar": {"concurrency": 20}, "metadataExtraction": {"concurrency": 10}, "thumbnailGeneration": {"concurrency": 20}}, "ffmpeg": {"transcode": "disabled"}, "library": {"scan": {"cronExpression": "0 */6 * * *"}}}
```

v4 schema check: `ffmpeg.transcode=disabled` is still valid (`TranscodePolicy` enum still
contains `disabled`), job keys `sidecar`, `metadataExtraction`, `thumbnailGeneration` still
exist in the v4 `AdminConfigJobDto`, and `library.scan.cronExpression` is still valid. None
of the stored DB config needs rewriting. The only config change is the env var name.

### Manifest changes, Phase 1 (v4.0.0 on PostgreSQL 14)

Server container:

```yaml
env:
- name: DB_HOSTNAME
  value: localhost
- name: REDIS_HOSTNAME
  value: localhost
- name: IMMICH_CONFIG_MACHINE_LEARNING_ENABLED
  value: 'false'
- name: TZ
  value: Asia/Jakarta
image: ghcr.io/immich-app/immich-server:v4.0.0
volumeMounts:
- mountPath: /usr/src/app/upload
  name: upload
- mountPath: /mnt/photos
  name: photos-nfs
- mountPath: /cache
  name: cache
```

Postgres container gets an extra `/dev/shm` mount (compose now sets `shm_size: 128mb`, the
pod default is 64Mi):

```yaml
volumeMounts:
- mountPath: /var/lib/postgresql/data
  name: db-data
- mountPath: /dev/shm
  name: shm
```

Volumes to add:

```yaml
- name: cache
  emptyDir:
    sizeLimit: 2Gi
- name: shm
  emptyDir:
    medium: Memory
    sizeLimit: 128Mi
```

Unchanged in Phase 1: postgres image, `PGDATA`, valkey image and args, all PVCs, service,
limits, `Recreate` strategy. `/cache` uses `emptyDir` because it is ephemeral by design, can
be re-downloaded, and the node has 22G free; `sizeLimit` stops it filling the node. A small
PVC would also work if the cache should survive restarts.

### Manifest changes, Phase 2 (PostgreSQL 19)

Postgres container env becomes `PGDATA=/var/lib/postgresql/data/pgdata/19`, image becomes
`ghcr.io/immich-app/postgres:19-vectorchord1.5.0`, volume `db-data` claimName becomes
`immich-db-data-v2`. `PGDATAOLD` is only used by the one-shot `-upgrade` pod. Server
container config does not change in Phase 2. Old PVC `immich-db-data` stays untouched for
rollback.

### What stays exactly as it is

- Machine Learning disabled, same effective setting, new variable name only. No ML
  container, no model downloads, `immich-model-cache` untouched.
- Transcoding disabled, DB setting `ffmpeg.transcode=disabled` kept.
- Library scan cron `0 */6 * * *`, job concurrencies 20 / 10 / 20 kept.
- Database credentials, `JWT_SECRET`, DB name, checksums, timezone Asia/Jakarta untouched.
- Upload and external library NFS paths and mount points untouched.
- valkey `9.1.2` and its args untouched.
- Caddy vhost `immich.lan` and LoadBalancer `192.168.50.251:2283` untouched.
- Trash cleanup cron `e1fe68572b1c` untouched.

## 5. Phase 0: preflight and backups

All commands assume `export KUBECONFIG=/etc/rancher/k3s/k3s.yaml` on `home`.

1. Save the current manifest.

```bash
D=/root/hermes-workspace/20261218_233338_41680173
mkdir -p "$D/backup"
cp /root/k8s-manifests/immich.yaml "$D/immich-v3.4.2.yaml"
```

2. Take two fresh pre-upgrade database dumps and validate them.

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
D=/root/hermes-workspace/20261218_233338_41680173
TS=$(date +%Y%m%d-%H%M)
kubectl -n homelab exec deploy/immich -c postgres -- pg_dump --clean --if-exists --dbname=immich --username=postgres | gzip > "$D/backup/immich-pre-v4-$TS.sql.gz"
kubectl -n homelab exec deploy/immich -c postgres -- pg_dump -Fc --dbname=immich --username=postgres > "$D/backup/immich-pre-v4-$TS.dump"
gzip -t "$D/backup/immich-pre-v4-$TS.sql.gz" && ls -lh "$D/backup"
kubectl -n homelab exec -i deploy/immich -c postgres -- pg_restore -l < "$D/backup/immich-pre-v4-$TS.dump" | wc -l
sha256sum "$D/backup/immich-pre-v4-$TS".*
```

Expected: `.sql.gz` around 600 MB, thousands of TOC entries from `pg_restore -l`, no gzip
errors. The `.sql.gz` matches Immich's own restore format and can be uploaded from
Administration > Maintenance > Restore database backup if a rollback is needed. The `.dump`
is for `pg_restore`.

3. Take ZFS snapshots of both NFS datasets (needs approval; instant).

```bash
ssh moo@192.168.50.10 "sudo zfs snapshot data/photos@pre-immich-v4-20261218 && sudo zfs snapshot data/immich-upload@pre-immich-v4-20261218"
ssh moo@192.168.50.10 "sudo zfs list -t snapshot -o name,creation | grep pre-immich-v4"
```

4. Pre-pull images so the restart window stays short.

```bash
k3s ctr images pull ghcr.io/immich-app/immich-server:v4.0.0
k3s ctr images pull ghcr.io/immich-app/postgres:19-vectorchord1.5.0-upgrade
k3s ctr images pull ghcr.io/immich-app/postgres:19-vectorchord1.5.0
```

5. Confirm nothing is scanning or importing and record the baseline counts.

```bash
kubectl -n homelab exec deploy/immich -c postgres -- psql -U postgres -d immich -At -c "select count(*) from asset;"
kubectl -n homelab exec deploy/immich -c postgres -- psql -U postgres -d immich -At -c "select max(timestamp) from kysely_migrations;"
```

## 6. Phase 1: immich-server v4.0.0 on PostgreSQL 14

1. Edit `/root/k8s-manifests/immich.yaml` with exactly the Phase 1 changes above: rename the
   ML env var, bump the server image to `v4.0.0`, add `cache` and `shm` emptyDir volumes and
   mounts. Postgres, valkey, PVCs and service stay unchanged.
2. Review the rendered diff.

```bash
kubectl -n homelab diff -f /root/k8s-manifests/immich.yaml
```

3. Apply and roll.

```bash
kubectl -n homelab apply -f /root/k8s-manifests/immich.yaml
kubectl -n homelab rollout status deploy/immich --timeout=900s
kubectl -n homelab get pods -l app=immich -o wide
```

4. Watch server boot logs until migrations finish; allow up to 10 minutes.

```bash
kubectl -n homelab logs deploy/immich -c server --since=15m | grep -iE "migration|error|fatal|deprecat|warn" | tail -40
```

Expected: no `FATAL`, no deprecated variable warning for the ML flag, migrations applied
without error.

5. Verification:
   - `curl -s http://192.168.50.251:2283/api/server/version` returns major 4, minor 0, patch 0.
   - asset count still 432,009, offline still 0.
   - `kubectl -n homelab exec deploy/immich -c server -- exiftool -ver` reports 13.69 or newer.
   - `curl -skI https://immich.lan/ | grep -i content-security-policy` shows the helmet
     policy; web login works, timeline and a photo detail open.
   - Administration > Settings shows Machine Learning disabled and locked to
     `IMMICH_CONFIG_MACHINE_LEARNING_ENABLED`.
   - Settings still show transcoding disabled, scan cron `0 */6 * * *`, concurrencies 20/10/20.
   - Trigger one external library scan and confirm it completes; confirm the next 02:00 auto
     dump succeeds (`immich-db-backup-*-v4.0.0-pg14.19.sql.gz` appears).
   - Optionally run the trash cleanup script in list-only mode against v4.

6. Rollback for Phase 1. Downgrading the binary over a migrated database is not supported,
   so rollback is: revert image and env to the saved manifest, then restore the pre-upgrade
   dump. Fast path if the server will not start: restore the saved `immich-pre-v4-*.sql.gz`
   through Administration > Maintenance once `v3.4.2` is running, or use the CLI restore
   procedure from the backup docs into a clean database. Do not delete the pre-upgrade dumps
   until v4 has run clean for several days.

## 7. Phase 2: PostgreSQL 14 to 19 on a new 15Gi PVC

Why a new PVC instead of the `-upgrade` image on the current one:

- The `-upgrade` image runs `pg_upgrade` into a new cluster and keeps the old one, so it needs
  room for two copies. Current PVC: 2.5G used, 2.4G free, database 2.4G. Too tight.
- The PVC is statically provisioned with empty `storageClassName`, so it cannot be expanded in
  place. `truenas-iscsi` StorageClass has expansion enabled and is used by other apps here,
  so a new 15Gi PVC is the simple path.
- The upgrade script decides the target from `$PGDATA` and the source from `$PGDATAOLD`
  (default `$PGDATA`). The cluster lives in a subfolder (`PGDATA=.../pgdata`), so the upgrade
  run uses `PGDATA=.../pgdata/19` and `PGDATAOLD=.../pgdata`. After success the layout is
  `pgdata/19` (new) and `pgdata/14.bak` (old); the non-upgrade image then runs with
  `PGDATA=/var/lib/postgresql/data/pgdata/19`.

Steps:

1. Scale down Immich and wait for the pod to disappear.

```bash
kubectl -n homelab scale deploy/immich --replicas=0
kubectl -n homelab wait --for=delete pod -l app=immich --timeout=120s
```

2. Create the new PVC.

```bash
kubectl -n homelab apply -f - <<'EOF'
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: immich-db-data-v2
  namespace: homelab
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: truenas-iscsi
  resources:
    requests:
      storage: 15Gi
EOF
kubectl -n homelab get pvc immich-db-data-v2
```

3. Copy the old data directory into it with a throwaway pod that mounts both PVCs.

```bash
kubectl -n homelab run immich-db-copy --rm -it --restart=Never --image=docker.io/library/alpine:3.20 --overrides='{"spec":{"containers":[{"name":"copy","image":"docker.io/library/alpine:3.20","command":["sh","-c","cp -a /old/. /new/ && ls -la /new/pgdata | head -20"],"volumeMounts":[{"name":"old","mountPath":"/old"},{"name":"new","mountPath":"/new"}]}],"volumes":[{"name":"old","persistentVolumeClaim":{"claimName":"immich-db-data"}},{"name":"new","persistentVolumeClaim":{"claimName":"immich-db-data-v2"}}]}}'
```

4. Run the upgrade image against the copy. Watch the log until it prints "Major upgrade 14
   -> 19 complete"; the pod then keeps serving Postgres on the new cluster, so delete it once
   the message is logged.

```bash
kubectl -n homelab run immich-pg19-upgrade --restart=Never --image=ghcr.io/immich-app/postgres:19-vectorchord1.5.0-upgrade --overrides='{"spec":{"containers":[{"name":"upgrade","image":"ghcr.io/immich-app/postgres:19-vectorchord1.5.0-upgrade","envFrom":[{"secretRef":{"name":"immich-db-env"}}],"env":[{"name":"PGDATA","value":"/var/lib/postgresql/data/pgdata/19"},{"name":"PGDATAOLD","value":"/var/lib/postgresql/data/pgdata"}],"volumeMounts":[{"name":"db","mountPath":"/var/lib/postgresql/data"}],"resources":{"limits":{"memory":"2Gi","cpu":"1"}}}],"volumes":[{"name":"db","persistentVolumeClaim":{"claimName":"immich-db-data-v2"}}]}}'
kubectl -n homelab logs -f immich-pg19-upgrade
kubectl -n homelab delete pod immich-pg19-upgrade
```

Expected log lines: "Dropping the vchord extension", "Transferring 14 -> 19", "Committing
the new cluster", "Major upgrade 14 -> 19 complete". The script is stateless, so a failed
attempt is safe to retry on the pod.

5. Update `/root/k8s-manifests/immich.yaml` for Phase 2 (postgres image
   `19-vectorchord1.5.0`, `PGDATA=.../pgdata/19`, claimName `immich-db-data-v2`,
   `replicas: 1`).
6. Apply and watch. Startup rebuilds vector indexes and may sit at "Reindexing clip_index" or
   "Reindexing face_index". With ML disabled most face data is likely empty, but allow up to
   30 minutes.

```bash
kubectl -n homelab apply -f /root/k8s-manifests/immich.yaml
kubectl -n homelab rollout status deploy/immich --timeout=1800s
kubectl -n homelab logs deploy/immich -c postgres --since=10m | tail -40
kubectl -n homelab logs deploy/immich -c server --since=10m | grep -iE "reindex|error|fatal" | tail -20
```

7. Verification: `select version();` reports PostgreSQL 19.x; `\dx` shows vectorchord and no
   pgvecto.rs; asset count still 432,009, offline 0, trashed 18; version endpoint still
   4.0.0; timeline search, an album open and an external library scan work; next 02:00 auto
   dump completes and reads `v4.0.0-pg19.x`.
8. Cleanup after a few clean days: delete `pgdata/14.bak` inside the new PVC to reclaim ~2.4G,
   then delete PVC `immich-db-data` (PV is Retain, remove the PV only when sure).

Rollback for Phase 2: scale deployment to 0, revert manifest to the Phase 1 form (pg14
image, `PGDATA=/var/lib/postgresql/data/pgdata`, claimName `immich-db-data`, replicas 1),
apply. Old PVC and old cluster were never modified; nothing is lost.

## 8. Config checks after each phase

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
kubectl -n homelab get deploy immich -o jsonpath='{range .spec.template.spec.containers[0].env[*]}{.name}={.value}{"\n"}{end}'
kubectl -n homelab exec deploy/immich -c postgres -- psql -U postgres -d immich -At -c "select value from system_metadata where key='system-config';"
kubectl -n homelab logs deploy/immich -c server --since=15m | grep -iE "deprecat|invalid config|environment" || true
curl -skI https://immich.lan/ | grep -iE "content-security-policy|strict-transport-security"
kubectl -n homelab exec deploy/immich -c postgres -- psql -U postgres -d immich -At -c "select count(*) from asset;"
```

Expected: `IMMICH_CONFIG_MACHINE_LEARNING_ENABLED=false` and no `IMMICH_MACHINE_LEARNING_ENABLED`;
config JSON byte-identical to the value above; no deprecated variable warning; helmet
headers present; asset count unchanged.

## 9. Risk register

- Release age: v4.0.0 is hours old and upstream slows down for the holidays. Mitigation:
  Gate A, or accept manual workarounds.
- DB disk space for `pg_upgrade`: avoided by the new 15Gi PVC.
- Node disk: 22G free, images about 1G, `/cache` capped at 2Gi. Watch `df -h /`.
- Downtime: `Recreate` means a full outage in each phase. Schedule a quiet window away from
  02:00 WIB.
- Scans during upgrade: hold off library scans; the 6-hourly cron could fire mid-upgrade.
- Postgres memory limit 2Gi during `pg_upgrade` and index rebuild: watch for OOM kills.
- Helmet CSP breaking embedded or custom map setups: not applicable per current config,
  verify after upgrade.
- Third-party API consumers: only the trash cleanup script, JSON calls stay valid in v4, run
  list mode and check the next 02:00 run.
- Mobile clients: one Android app 3.3.3 session, compatible with a v4 server. No action.

## 10. Open questions

- Phase 2 in the same window as Phase 1 or on a separate day?
- `/cache` as `emptyDir` (wiped on restart) or as a small PVC (survives restart)?
- OK to create the two ZFS snapshots on TrueNAS before starting?
- Wait for v4.0.1 or go now?

## References

- https://immich.app/blog/v4-migration
- https://github.com/immich-app/immich/releases/tag/v4.0.0
- https://docs.immich.app/install/upgrading/
- https://docs.immich.app/administration/backup-and-restore/
- https://docs.immich.app/install/environment-variables/
- https://github.com/immich-app/base-images/blob/main/postgres/README.md
- https://raw.githubusercontent.com/immich-app/immich/v4.0.0/docker/docker-compose.yml

## Related

- [[immich-upgrade-k8s-home]]
- [[immich-upgrade-v3-2-4-home]]
- [[immich-strip-ai-machine-learning-fork]]
