---
type: how-to
tags: [immich, kubernetes, k3s, home, upgrade, v4, postgres, vectorchord, machine-learning, plan]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Immich v4 upgrade plan (k3s `home`)

Plan only, nothing applied yet. Written 2026-12-18 23:50 WIB and reviewed/corrected
2026-12-19 00:05 WIB against live cluster state on `home` and upstream Immich `v4.0.0`
docs, Dockerfiles, `immich-app/base-images` scripts (`major-upgrade.sh`,
`immich-docker-entrypoint.sh`), and day-0 GitHub issues/PRs.

Live `deploy/immich` runs `immich-server:v3.4.2` on PostgreSQL 14.19 (`ext4` iSCSI PVC).
Target is `ghcr.io/immich-app/immich-server:v4.0.0` (or `v4.0.1` if waiting for the
bundled `#34214` plugin-upsert fix) in Phase 1, followed by PostgreSQL 19
(`ghcr.io/immich-app/postgres:19-vectorchord1.5.0`) on a new 15Gi PVC in Phase 2.

## Time estimate

All durations below are estimates based on current DB size (2.4 GB / 432K assets) and
prior `home` Immich upgrades (`v3.2.2 -> v3.2.4`), except where marked measured.

- **Total wall-clock time (Phase 0 + Phase 1 + Phase 2 in one window):** ~30–65 minutes
  (Phase 0 + Phase 1 only: ~15–25 minutes).
- **Phase 0 (preflight, manifest sync, DB dumps, ZFS snapshots, image pre-pulls):**
  ~8–12 minutes (zero downtime; DB dumps + image pulls run in parallel).
  - Two `pg_dump` backups (~600 MB `.sql.gz` + custom `.dump`): ~2–4 minutes (estimate).
  - Pre-pulling 4 container images (`immich-server:v4.0.0`, `postgres:19-...-upgrade`,
    `postgres:19-...`, `alpine:3.20`): ~3–6 minutes (estimate, network-bound).
  - ZFS snapshots on TrueNAS: < 5 seconds (estimate).
- **Phase 1 (`immich-server` v3.4.2 -> v4.0.0 on PG14):** ~5–12 minutes total (~2–6 minutes
  downtime during `Recreate` rollout and Kysely DB migrations).
- **Phase 2 (PostgreSQL 14 -> 19 on new 15Gi PVC):** ~15–40 minutes total (full downtime
  from scale-to-0 through vector index rebuild).
  - `cp -a /old/pgdata /new/pgdata` (2.5 GB across iSCSI LUNs): ~2–5 minutes (estimate).
  - `pg_upgrade` (`14 -> 19` with `--copy-file-range` or `--copy`): ~2–6 minutes (estimate).
  - Startup vector index reindexing (`clip_index` / `face_index`): ~2–30 minutes depending
    on existing embeddings (estimate; likely on the short end since ML is disabled).

## 1. Recommendation and decision gates

Two separate phases, not one big jump:

- **Phase 1**: reconcile manifest drift, bump `immich-server` from `v3.4.2` to `v4.0.0`,
  switch deprecated ML env var to `IMMICH_CONFIG_MACHINE_LEARNING_ENABLED=false`, add
  `/cache` and `/dev/shm` `emptyDir` mounts, and keep PostgreSQL 14, valkey 9.1.2, and all
  PVCs untouched.
- **Phase 2**: migrate PostgreSQL 14 to PostgreSQL 19 on a new 15Gi `truenas-iscsi` PVC
  using upstream's standard `/var/lib/postgresql/data/19` layout (`PGDATAOLD=.../pgdata`,
  `PGDATA=.../data/19`). The current 5Gi DB PVC only has 2.4Gi free and cannot hold two
  copies for `pg_upgrade`.

Reasoning: `v4.0.0` works on PostgreSQL 14, and the PG19 move is optional in v4 (support
for Postgres < 18 is deprecated in v5 and removed in a later major). Keeping the phases
apart isolates rollback: a Phase 1 rollback only restores the PG14 dump, and a Phase 2
rollback simply points the deployment back at the untouched `immich-db-data` PVC.

### Gate A: go now on `v4.0.0` or wait for `v4.0.1`

- `v4.0.0` was published 2026-12-18 14:12 UTC (21:12 WIB). Upstream noted they are slowing
  down for the holidays.
- **Day-0 upstream issues audited against `home` (2026-12-18 23:59 WIB):**
  - **`#34214` (WILL AFFECT `home` on `v4.0.0`)**: live DB query on `home` confirmed the
    `plugin` table has `immich-plugin-core | 2.0.1 | t` (bundled and auto-imported on every
    instance even with no custom workflows/plugins). `v4.0.0` ships `immich-plugin-core@2.0.2`
    and hits `ERROR: duplicate key value violates unique constraint "plugin_name_uq"` +
    `WARN Failed to import plugin from /build/plugins/immich-plugin-core`. The server still
    boots and stays on `2.0.1`. Fix PR `#34218` / `#34226` is merged to `main` for `v4.0.1`,
    NOT included in `v4.0.0`.
  - **`#34216` (`vectors` / `pgvecto.rs` missing library in `pg_upgrade`) — CLEAR**:
    verified `\dx` across `immich`, `postgres`, and `template1` has no `vectors` extension
    (only `vchord 0.4.3` and `vector 0.8.1`), and `pgdata/postgresql.conf` /
    `postgresql.auto.conf` do not reference `vectors.so` (it was only in the PG14 image's
    `/etc/postgresql/postgresql.conf`). Still re-verified in Phase 0.
  - **`#34228` (`database user "immich" is not the install user`) — CLEAR**: verified
    `immich-db-env` `POSTGRES_USER=postgres` matches the sole cluster superuser `postgres`.
  - **`#34227` (`copy_file_range` `EINVAL` on older kernels) — FIXED UPSTREAM**: fixed in
    `immich-app/base-images` commit `5752fea` (2026-12-18 16:36 UTC, automatic fallback to
    `--copy`). **Do not pin** the stale `@sha256:03b67618...` or `@sha256:0ea64a51...`
    digests from early docs; pull the unpinned `ghcr.io/immich-app/postgres:19-vectorchord1.5.0-upgrade` tag.
  - **`#34219` (PG18 `/var/lib/postgresql/18/docker` empty cluster) — N/A**: `home` is on
    PG14 mounted at `/var/lib/postgresql/data` with explicit `PGDATA` and `PGDATAOLD`.
  - **`#34222` ("Server Offline / Unknown" with custom helmetfile/nginx headers) — N/A**:
    `home` uses Caddy + default bundled Helmet (`IMMICH_HELMET_FILE=true`); verify in UI.
  - **`#34230` (unsafe Postgres fstype rejection) — CLEAR**: `stat -f -c %T /var/lib/postgresql/data`
    reports `ext2/ext3` (ext4 iSCSI LUN), which is whitelisted by `immich-docker-entrypoint.sh`.
- **Decision**: Going now on `v4.0.0` closes the `v3.4.3` exiftool RCE (`13.59 -> 13.69+`)
  at the cost of the harmless `#34214` plugin-update log warning until `v4.0.1`. Waiting
  48–72 hours for `v4.0.1` avoids `#34214` entirely (or upgrading to `v3.4.3` first closes
  the exiftool RCE immediately with zero major-version risk).

### Gate B–D

- **Gate B (maintenance window)**: `Recreate` strategy takes Immich down for the full
  restart (~2–6 min in Phase 1). Avoid 02:00 WIB (auto DB dump + trash cleanup cron) and
  the top of every 6th hour (`0 */6 * * *` library scan cron: 00:00, 06:00, 12:00, 18:00).
- **Gate C (ZFS snapshots)**: approve creating ZFS snapshots of `data/photos` and
  `data/immich-upload` on TrueNAS (`192.168.50.10`) before Phase 1. Neither dataset has
  snapshots today.
- **Gate D (Phase 2 scheduling)**: run Phase 2 in the same window or on a separate day
  after Phase 1 soaks cleanly for 24–72 hours (recommended: separate day after verifying
  Phase 1 + next 02:00 auto backup).

## 2. Current state (verified live 2026-12-18 23:35–23:59 WIB)

- **Deployment**: `homelab/immich`, 1 replica, strategy `Recreate`, 1 pod with containers
  `server`, `postgres`, `redis`.
- **Images**:
  - `server`: `ghcr.io/immich-app/immich-server:v3.4.2` (bundled `exiftool` `13.59` at
    `/usr/src/app/server/node_modules/.pnpm/node_modules/.bin/exiftool`, NOT on `$PATH`)
  - `postgres`: `ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0`
  - `redis`: `valkey/valkey:9.1.2`
- **Live resource limits (IMPORTANT — drifted from manifest file!)**:
  - Live `deploy/immich`: `server` CPU `requests: 2 / limits: 6`, memory `3Gi / 8Gi`;
    `postgres` CPU `requests: 500m / limits: 3`, memory `768Mi / 2Gi`;
    `redis` CPU `50m / 500m`, memory `256Mi / 1Gi`.
  - `/root/k8s-manifests/immich.yaml` is **stale**: has `server` CPU `500m / 4`,
    `postgres` CPU `100m / 1`, and a stale `deployment.kubernetes.io/revision: '1'`
    annotation (live is revision `18`). **Must reconcile in Phase 0 before applying**, or
    `kubectl apply` will silently throttle CPU right during migrations and reindexing.
- **API**: `http://192.168.50.251:2283/api/server/version` returns
  `{"major":3,"minor":4,"patch":2,"featureLevel":2}`.
- **Assets**: 432,009 total, 432,008 external library assets, 0 offline, 18 trashed.
- **Database**: PostgreSQL 14.19, `data_checksums = on`, sole superuser `postgres`
  (matches `immich-db-env` `POSTGRES_USER=postgres`), DB size 2418 MB on PVC
  `immich-db-data` (5Gi static iSCSI PV, `storageClassName: <unset>`, reclaim `Retain`,
  filesystem `ext2/ext3`, 2.5G used / 2.4G free). Root of volume has only `lost+found/`
  and `pgdata/`.
- **Installed extensions**:
  - `immich` DB: `cube 1.5`, `earthdistance 1.1`, `pg_trgm 1.6`, `plpgsql 1.0`,
    `unaccent 1.1`, `uuid-ossp 1.1`, `vchord 0.4.3`, `vector 0.8.1` (no `vectors`).
  - `postgres` and `template1` DBs: `plpgsql 1.0` only.
  - `plugin` table: 1 row (`immich-plugin-core | 2.0.1 | enabled=t`).
  - `kysely_migrations` max timestamp: `2026-11-14T14:27:53.044Z`.
- **Auto DB dumps**: daily at 02:00 WIB, 14 kept, ~613 MB gzipped in
  `/usr/src/app/upload/backups`; newest is
  `immich-db-backup-20261218T020000-v3.4.2-pg14.19.sql.gz`.
- **Storage**:
  - Uploads: PVC `immich-nfs` (`192.168.50.10:/mnt/data/immich-upload`, 68G used) mounted
    at `/usr/src/app/upload` (note: `/data` also exists empty in the image).
  - External library: PVC `photos-nfs` mounted at `/mnt/photos` (NFS, 1.4T used).
  - `immich-model-cache` (3Gi RWO) is declared in `spec.template.spec.volumes` but not
    mounted by any container.
  - TrueNAS datasets `data/immich-upload` and `data/photos` have no ZFS snapshots.
- **Machine learning**: disabled via `IMMICH_MACHINE_LEARNING_ENABLED=false`, no ML container.
- **System metadata in DB**:
  - `system-flags`: `{"mountChecks": {"thumbs": true, "upload": true, "backups": true, "library": true, "profile": true, "encoded-video": true}}`
  - `system-config`: `{"job": {"sidecar": {"concurrency": 20}, "metadataExtraction": {"concurrency": 10}, "thumbnailGeneration": {"concurrency": 20}}, "ffmpeg": {"transcode": "disabled"}, "library": {"scan": {"cronExpression": "0 */6 * * *"}}}`
  - `media-location`: not set in `system_metadata`.
- **Exposure**: MetalLB LoadBalancer `192.168.50.251:2283`; Caddy on `home` terminates
  `https://immich.lan` and reverse-proxies to it. No tunnel entry.
- **Clients**: 1 Android session on app `3.3.3` (v3 line), rest browser sessions. No v2
  mobile clients.
- **Automation**: cron `e1fe68572b1c` (`immich-trash-auto-cleanup`, 02:00 WIB) runs
  `/root/.hermes/scripts/immich_trash_cleanup.py`. Audited live: it queries `asset`,
  `asset_exif`, and `library` directly via `psql` and calls `DELETE /api/assets` with
  `x-api-key` + `Content-Type: application/json` and body `{"ids": [...], "force": true}`
  (does not use login or removed search/asset response fields).
- **Node `/` disk**: 22G free on `/dev/sda2` (77% used). `/home/moo/immich-backups` holds
  1.2G of two old dumps.

## 3. Breaking changes in v4.0.0 and impact here

- **PostgreSQL 19 default (optional in v4)**: PG14 still works in Phase 1; Phase 2 moves
  to PG19 (`ghcr.io/immich-app/postgres:19-vectorchord1.5.0`).
- **`/cache` directory recommended on `immich-server`**: add a `2Gi` `emptyDir` at `/cache`
  (ephemeral, re-downloadable; avoids filling node `/` via `sizeLimit: 2Gi`).
- **Upload mount path (`/usr/src/app/upload` vs `/data`)**: upstream compose mounts
  `${UPLOAD_LOCATION}:/data` and `server/Dockerfile` declares `VOLUME /data`. Audited
  `v4.0.0` `server/src/utils/storage.ts`: `detectMediaLocation()` checks `['/data', '/usr/src/app/upload']`
  and falls back to `/usr/src/app/upload` when both exist (`targets.length === 2`).
  **Keep `/usr/src/app/upload` in Phase 1** — switching to `/data` would trigger an
  unnecessary `migrateFilePaths` across 432K rows during the v4 upgrade. Note: expect a
  harmless warning from `getBackupsStatePath()` noting both `/data` and `/usr/src/app/upload`
  exist (only relevant if enabling FUTO Backups).
- **Machine learning v2 models default**: no impact, ML stays disabled and no ML container runs.
- **System config env vars & deprecations**: `IMMICH_MACHINE_LEARNING_ENABLED` is
  deprecated in favor of `IMMICH_CONFIG_MACHINE_LEARNING_ENABLED` (confirmed in
  `docs/install/environment-variables.md`). Switch now in Phase 1 so logs stay clean and
  the UI clearly shows it locked to the new variable.
- **Layered system config (`env > config file > web UI`)**: no `IMMICH_CONFIG_FILE` is
  used, so `system-config` in DB stays authoritative except for `machineLearning.enabled`
  locked by env.
- **Mobile apps v2 dropped**: only Android `3.3.3` exists, which is compatible with v4.
- **Helmet enabled by default (`IMMICH_HELMET_FILE=true`)**: CSP, HSTS, frame, and
  cross-origin headers on by default. Same-origin Caddy proxy with no custom map styles or
  cross-origin embeds -> no expected breakage; verify in browser + `curl -skI`.
- **Form bodies rejected except where explicitly required**: `immich_trash_cleanup.py`
  already sends `Content-Type: application/json` + `x-api-key` to `DELETE /api/assets`.
- **OpenAPI 3.1 & endpoint/schema changes** (`nextCursor`/`cursor`, `resized`/`deviceId`/`deviceAssetId`
  removed, `albums`/`facets` removed from search response, `allowUpload` default `false`,
  `me` album user removed, `AssetMediaSize` drops `original`, `LibraryRemoveAsset` ->
  `LibraryOfflineAssets`, `PATCH /api/admin/config`, non-empty passwords, strict `YYYY-MM-DD`
  birthdates, nullable fields): no impact on `immich_trash_cleanup.py` or this instance.
- **`v3.4.3` exiftool RCE fix included in `v4.0.0`**: verify bundled `exiftool` reports
  `13.69` or higher using `/usr/src/app/server/node_modules/.pnpm/node_modules/.bin/exiftool -ver`.

## 4. Configuration review and target diffs

### Phase 1 manifest changes (`/root/k8s-manifests/immich.yaml`)

First reconcile live drift (remove stale `deployment.kubernetes.io/revision: '1'` from
`metadata.annotations`; preserve live CPU `requests`/`limits`: `server` `2`/`6`, `postgres`
`500m`/`3`). Then apply only these Phase 1 changes:

1. `server` container:
   - `image: ghcr.io/immich-app/immich-server:v4.0.0` (or `v4.0.1` if waiting)
   - Rename env `IMMICH_MACHINE_LEARNING_ENABLED` -> `IMMICH_CONFIG_MACHINE_LEARNING_ENABLED` (`'false'`)
   - Add `volumeMounts` entry:
     ```yaml
     - mountPath: /cache
       name: cache
     ```
2. `postgres` container:
   - Keep `image: ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0` and
     `PGDATA=/var/lib/postgresql/data/pgdata`
   - Add `volumeMounts` entry (matches upstream `shm_size: 128mb`, up from pod default 64Mi):
     ```yaml
     - mountPath: /dev/shm
       name: shm
     ```
3. `spec.template.spec.volumes`:
   - Add:
     ```yaml
     - name: cache
       emptyDir:
         sizeLimit: 2Gi
     - name: shm
       emptyDir:
         medium: Memory
         sizeLimit: 128Mi
     ```

Unchanged in Phase 1: `postgres` image & `PGDATA`, `valkey/valkey:9.1.2` & args (matches
v4 compose `valkey:9`), all PVCs, `/usr/src/app/upload` & `/mnt/photos` mounts, secrets,
Service `192.168.50.251:2283`, Caddy, live CPU/memory limits, `Recreate` strategy.

### Phase 2 manifest changes (PostgreSQL 19)

In `postgres` container and `volumes`:
- `image: ghcr.io/immich-app/postgres:19-vectorchord1.5.0`
- `PGDATA: /var/lib/postgresql/data/19` (upstream standard layout for `/var/lib/postgresql/data` mount)
- Volume `db-data`: `claimName: immich-db-data-v2`
- `replicas: 1`

`PGDATAOLD` is ONLY set on the one-shot `immich-pg19-upgrade` pod, NEVER in the Deployment.
Old PVC `immich-db-data` stays untouched for instant rollback.

---

## 5. Parallel subagent execution breakdown

This plan splits into **Waves** with strict **Synchronization Barriers** so read-only
checks, backups, image pre-pulls, and post-upgrade verifications fan out across parallel
subagents, while every stateful cutover runs serially under a single coordinator.

```mermaid
flowchart TD
    subgraph W0A["Wave 0A (Parallel Read-Only + Pre-Pulls)"]
        T0A["Agent A: DB & Cluster Preflight"]
        T0B["Agent B: Pull 4 Container Images"]
        T0C["Agent C: Backup Manifest & Reconcile Drift"]
    end

    G0{"Sync Gate 0: Preflight Clear & Disk OK"}

    subgraph W0B["Wave 0B (Serial Backup Ordering — NEVER Reorder)"]
        T0D["Step 0D: DB Dumps (sql.gz + .dump) & Verify"]
        T0E["Step 0E: TrueNAS ZFS Snapshots (After DB Dump!)"]
    end

    G1{"Gate A/B/C Approval"}

    subgraph P1["Wave 1A (Serial Coordinator Only)"]
        T1A["Apply Phase 1 Manifest & Wait Rollout"]
    end

    subgraph W1B["Wave 1B (Parallel Post-Phase-1 Verification)"]
        T1B["Agent A: API, Exiftool & Caddy/Helmet Checks"]
        T1C["Agent B: DB Counts, Config JSON & Log Audit"]
        T1D["Agent C: Trash Cleanup Script Dry-Run"]
    end

    G2{"Gate D: Proceed to Phase 2 Now or Soak 24-72h?"}

    subgraph P2A["Wave 2A (Serial Cutover — Single Writer Only)"]
        T2A["Scale to 0 + Wait Pod Gone"]
        T2B["Create 15Gi PVC immich-db-data-v2"]
        T2C["Copy /old/pgdata -> /new/pgdata"]
        T2D["Run immich-pg19-upgrade + Delete & Wait"]
        T2E["Apply Phase 2 Manifest & Wait Rollout/Reindex"]
        T2A --> T2B --> T2C --> T2D --> T2E
    end

    subgraph W2B["Wave 2B (Parallel Post-Phase-2 Verification)"]
        T2F["Agent A: PG19 Version, Extensions & Checksums"]
        T2G["Agent B: Immich API, Web & Logs Check"]
        T2H["Agent C: Trash Cleanup Script Dry-Run & Baseline Diff"]
    end

    T0A --> G0
    T0B --> G0
    T0C --> G0
    G0 --> T0D --> T0E --> G1 --> T1A
    T1A --> T1B
    T1A --> T1C
    T1A --> T1D
    T1B --> G2
    T1C --> G2
    T1D --> G2
    G2 --> T2A
    T2E --> T2F
    T2E --> T2G
    T2E --> T2H
```

### Rules for parallel execution (DO NOT VIOLATE)

1. **Never run DB dumps and ZFS snapshots in parallel**: per official Immich backup
   ordering docs, the DB dump (`Step 0D`) **must finish before** ZFS snapshots (`Step 0E`)
   so the filesystem snapshot is never older than the database dump.
2. **Never parallelize writes to `/root/k8s-manifests/immich.yaml` or `deploy/immich`**:
   only the coordinator edits the manifest and runs `kubectl apply` / `kubectl scale`.
3. **Never overlap pods mounting RWO iSCSI PVCs**: `immich-db-data` and `immich-db-data-v2`
   are `ReadWriteOnce`. Always run `kubectl wait --for=delete` before starting the next
   pod that mounts the same PVC.
4. **All subagent commands run against `home` as `root`** (either via `ssh moo@home 'sudo ...'`
   from workstation, or directly inside a `root` shell on `home` with
   `export KUBECONFIG=/etc/rancher/k3s/k3s.yaml`).

### Subagent wave task cards

| Wave | Task ID | Mode | Parallel with | Owns | Pass criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **0A** | `W0-A` | Read-only | `W0-B`, `W0-C` | DB & cluster preflight (`#34216`, `#34228`, `#34214`, fstype, asset/migration baselines, disk space, active jobs) | No `vectors` extension anywhere; superuser `postgres`; fstype `ext2/ext3`; `/` free >= 10G; no active library scan |
| **0A** | `W0-B` | Write (node cache) | `W0-A`, `W0-C` | Pre-pull all 4 container images via `k3s ctr images pull` | All 4 images present in `k3s ctr images ls -q` |
| **0A** | `W0-C` | Write (backup dir + manifest) | `W0-A`, `W0-B` | Back up live deployment + `/root/k8s-manifests/immich.yaml`; sync live CPU limits & strip stale `revision: '1'` | `kubectl -n homelab diff -f /root/k8s-manifests/immich.yaml` shows zero spec diff |
| **0B** | `W0-D` | Serial (coordinator) | None | Take `.sql.gz` and `.dump` backups, verify `gzip -t`, `pg_restore -l`, and `sha256sum` | `.sql.gz` ~600 MB passes `gzip -t`; `.dump` TOC > 1000 lines; checksums saved |
| **0B** | `W0-E` | Serial (after `W0-D`) | None | Create TrueNAS ZFS snapshots `data/photos@pre-immich-v4-20261218` & `data/immich-upload@pre-immich-v4-20261218` | Both snapshots listed by `zfs list -t snapshot` |
| **1A** | `W1-Apply` | Serial (coordinator) | None | Patch manifest for Phase 1, review `kubectl diff`, `kubectl apply`, wait rollout | Pod 3/3 Running; `rollout status` succeeds |
| **1B** | `W1-A` | Read-only | `W1-B`, `W1-C` | Verify `/api/server/version`, `/api/server/ping`, bundled `exiftool -ver`, Caddy HTTPS + Helmet CSP/HSTS headers | Version `4.0.0`, ping `pong`, exiftool `>= 13.69`, CSP & HSTS headers present |
| **1B** | `W1-B` | Read-only | `W1-A`, `W1-C` | Verify DB asset/offline/trashed counts, `system-config` byte equality, locked env var, server logs | Counts unchanged; config identical; no deprecated ML env warning; migrations clean (only known `#34214` if `v4.0.0`) |
| **1B** | `W1-C` | Read-only | `W1-A`, `W1-B` | Run `immich_trash_cleanup.py cleanup --dry-run` | Exit code 0; dry-run JSON summary matches trashed count; zero files modified |
| **2A** | `W2-Cutover` | Serial (coordinator) | None | Scale to 0 -> create `immich-db-data-v2` -> copy `pgdata` -> run `immich-pg19-upgrade` -> delete & wait -> apply Phase 2 -> wait rollout | `"Major upgrade 14 -> 19 complete"`, pod 3/3 Running, reindexing complete |
| **2B** | `W2-A` | Read-only | `W2-B`, `W2-C` | Verify `SELECT version()`, `\dx`, `pg_stat_database` checksum failures, asset counts | PG 19.x; `vchord 1.5.0` & `vector` present; no `vectors`; `checksum_failures = 0`; counts unchanged |
| **2B** | `W2-B` | Read-only | `W2-A`, `W2-C` | Verify Immich HTTP API (`/version`, `/ping`), Caddy HTTPS headers, postgres & server logs | Version `4.0.0`, ping `pong`, zero FATAL/OOM errors |
| **2B** | `W2-C` | Read-only | `W2-A`, `W2-B` | Run `immich_trash_cleanup.py cleanup --dry-run` and verify PVC bindings/mounts | Exit code 0; pod mounted on `immich-db-data-v2` at `/var/lib/postgresql/data/19` |

---

## 6. Phase 0: preflight, manifest sync, and backups

Start a root shell on `home` (or prefix each command with `ssh moo@home 'sudo bash -c "..."'`):

```bash
ssh moo@home
sudo -i
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
export BACKUP_DIR=/home/moo/immich-backups/v4-upgrade-20261218
mkdir -p "$BACKUP_DIR"
```

### Wave 0A — Run in parallel (3 independent subagents)

#### Task `W0-A`: DB & cluster preflight (read-only)

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

# 1. Node disk & PVC usage
df -h /
kubectl -n homelab exec deploy/immich -c postgres -- sh -c \
  'df -h /var/lib/postgresql/data && stat -f -c %T /var/lib/postgresql/data && ls -la /var/lib/postgresql/data'

# 2. Check #34216 (no vectors extension in any DB, no vectors.so in pgdata conf)
kubectl -n homelab exec deploy/immich -c postgres -- sh -c '
  for db in immich postgres template1; do
    echo "=== $db ==="
    psql -U postgres -d "$db" -At -c "SELECT extname, extversion FROM pg_extension ORDER BY 1;"
  done
  grep -n "shared_preload_libraries" /var/lib/postgresql/data/pgdata/postgresql.conf /var/lib/postgresql/data/pgdata/postgresql.auto.conf 2>/dev/null || true
'

# 3. Check #34228 (superuser matches POSTGRES_USER) and #34214 (plugin row baseline)
echo -n "POSTGRES_USER="; kubectl -n homelab get secret immich-db-env -o jsonpath='{.data.POSTGRES_USER}' | base64 -d; echo
kubectl -n homelab exec deploy/immich -c postgres -- psql -U postgres -d immich -c \
  "SELECT rolname, rolsuper FROM pg_roles WHERE rolsuper; SELECT id, name, version, enabled FROM plugin;"

# 4. Baseline asset counts, migration timestamp, system-config, and active DB queries
kubectl -n homelab exec deploy/immich -c postgres -- psql -U postgres -d immich -At -c "
  SELECT 'assets_total=' || count(*) FROM asset;
  SELECT 'assets_offline=' || count(*) FROM asset WHERE \"isOffline\" = true;
  SELECT 'assets_trashed=' || count(*) FROM asset WHERE status = 'trashed';
  SELECT 'max_migration=' || max(timestamp) FROM kysely_migrations;
  SELECT 'system_config=' || value FROM system_metadata WHERE key = 'system-config';
"
```

Expected:
- `/` has >= 10G free; postgres volume fstype is `ext2/ext3`.
- No `vectors` extension in `immich`, `postgres`, or `template1`; `shared_preload_libraries`
  is commented out / absent in `pgdata/postgresql.conf` and `postgresql.auto.conf`.
- `POSTGRES_USER=postgres` matches sole superuser `postgres`.
- Baseline counts recorded (`432009` total / `0` offline / `18` trashed).

#### Task `W0-B`: Pre-pull all 4 container images (zero downtime)

```bash
# Pull unpinned -upgrade tag to ensure commit 5752fea (--copy fallback fix for #34227)
k3s ctr images pull ghcr.io/immich-app/immich-server:v4.0.0
k3s ctr images pull ghcr.io/immich-app/postgres:19-vectorchord1.5.0-upgrade
k3s ctr images pull ghcr.io/immich-app/postgres:19-vectorchord1.5.0
k3s ctr images pull docker.io/library/alpine:3.20

# Verify all 4 are present in k3s containerd (k8s.io namespace is default for k3s ctr)
k3s ctr images ls -q | grep -E 'immich-server:v4\.0\.0|postgres:19-vectorchord1\.5\.0|alpine:3\.20'
```

#### Task `W0-C`: Back up live deployment + manifest, reconcile CPU/annotation drift

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
export BACKUP_DIR=/home/moo/immich-backups/v4-upgrade-20261218
mkdir -p "$BACKUP_DIR"

# Save BOTH the manifest file and the live Kubernetes Deployment object
cp -a /root/k8s-manifests/immich.yaml "$BACKUP_DIR/immich-file-v3.4.2.yaml"
kubectl -n homelab get deploy immich -o yaml > "$BACKUP_DIR/immich-live-v3.4.2.yaml"

# Inspect drift before fixing
kubectl -n homelab diff -f /root/k8s-manifests/immich.yaml || true

# Reconcile /root/k8s-manifests/immich.yaml to match live CPU limits and drop stale revision annotation
# (Pure Python 3 stdlib — PyYAML/yq/jq are not installed on home; fails loudly if any block mismatches)
python3 - <<'PY'
from pathlib import Path

p = Path("/root/k8s-manifests/immich.yaml")
txt = p.read_text()
replacements = [
    ("  annotations:\n    deployment.kubernetes.io/revision: '1'\n", ""),
    ("          limits:\n            cpu: '4'\n            memory: 8Gi\n          requests:\n            cpu: 500m\n            memory: 3Gi\n",
     "          limits:\n            cpu: '6'\n            memory: 8Gi\n          requests:\n            cpu: '2'\n            memory: 3Gi\n"),
    ("          limits:\n            cpu: '1'\n            memory: 2Gi\n          requests:\n            cpu: 100m\n            memory: 768Mi\n",
     "          limits:\n            cpu: '3'\n            memory: 2Gi\n          requests:\n            cpu: 500m\n            memory: 768Mi\n"),
]
for old, new in replacements:
    assert txt.count(old) == 1, f"Pattern mismatch (expected 1): {old!r}"
    txt = txt.replace(old, new, 1)
p.write_text(txt)
print("Reconciled /root/k8s-manifests/immich.yaml successfully")
PY

# Confirm zero spec drift before proceeding (only annotation/generation noise at most)
kubectl -n homelab diff -f /root/k8s-manifests/immich.yaml || true
```

### Wave 0B — Serial backup sequence (STRICT ORDER: DB dump first, ZFS snapshots second)

#### Step `W0-D`: Take and validate two fresh PostgreSQL dumps

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
export BACKUP_DIR=/home/moo/immich-backups/v4-upgrade-20261218
TS=$(date +%Y%m%d-%H%M)

# Confirm nightly auto-dump exists too
kubectl -n homelab exec deploy/immich -c server -- sh -c 'ls -lth /usr/src/app/upload/backups/ | head -5'

# 1. Plain SQL gzipped dump (matches Immich official restore format)
kubectl -n homelab exec deploy/immich -c postgres -- \
  pg_dump --clean --if-exists --dbname=immich --username=postgres \
  | gzip > "$BACKUP_DIR/immich-pre-v4-$TS.sql.gz"

# 2. Custom-format dump (for pg_restore inspection/selective restore)
kubectl -n homelab exec deploy/immich -c postgres -- \
  pg_dump -Fc --dbname=immich --username=postgres \
  > "$BACKUP_DIR/immich-pre-v4-$TS.dump"

# 3. Validate both dumps and record checksums
gzip -t "$BACKUP_DIR/immich-pre-v4-$TS.sql.gz"
kubectl -n homelab exec -i deploy/immich -c postgres -- pg_restore -l < "$BACKUP_DIR/immich-pre-v4-$TS.dump" | wc -l
ls -lh "$BACKUP_DIR/immich-pre-v4-$TS".*
sha256sum "$BACKUP_DIR/immich-pre-v4-$TS".* | tee "$BACKUP_DIR/SHA256SUMS"
```

Expected: `.sql.gz` ~600 MB passes `gzip -t`, `pg_restore -l` prints thousands of TOC lines.

#### Step `W0-E`: Take TrueNAS ZFS snapshots (ONLY AFTER `W0-D` completes; requires Gate C approval)

```bash
ssh -o BatchMode=yes moo@192.168.50.10 \
  "sudo -n zfs snapshot data/photos@pre-immich-v4-20261218 && sudo -n zfs snapshot data/immich-upload@pre-immich-v4-20261218"
ssh -o BatchMode=yes moo@192.168.50.10 \
  "sudo -n zfs list -t snapshot -o name,creation | grep pre-immich-v4-20261218"
```

---

## 7. Phase 1: `immich-server` v4.0.0 on PostgreSQL 14

### Wave 1A — Serial coordinator cutover

1. Save a copy of the reconciled `v3.4.2` manifest and patch `/root/k8s-manifests/immich.yaml` for Phase 1:

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
export BACKUP_DIR=/home/moo/immich-backups/v4-upgrade-20261218
cp -a /root/k8s-manifests/immich.yaml "$BACKUP_DIR/immich-reconciled-v3.4.2.yaml"

python3 - <<'PY'
from pathlib import Path

p = Path("/root/k8s-manifests/immich.yaml")
txt = p.read_text()
replacements = [
    ("        - name: IMMICH_MACHINE_LEARNING_ENABLED\n",
     "        - name: IMMICH_CONFIG_MACHINE_LEARNING_ENABLED\n"),
    ("        image: ghcr.io/immich-app/immich-server:v3.4.2\n",
     "        image: ghcr.io/immich-app/immich-server:v4.0.0\n"),
    ("        - mountPath: /mnt/photos\n          name: photos-nfs\n",
     "        - mountPath: /mnt/photos\n          name: photos-nfs\n        - mountPath: /cache\n          name: cache\n"),
    ("        - mountPath: /var/lib/postgresql/data\n          name: db-data\n",
     "        - mountPath: /var/lib/postgresql/data\n          name: db-data\n        - mountPath: /dev/shm\n          name: shm\n"),
    ("      - name: model-cache\n        persistentVolumeClaim:\n          claimName: immich-model-cache\n",
     "      - name: model-cache\n        persistentVolumeClaim:\n          claimName: immich-model-cache\n      - name: cache\n        emptyDir:\n          sizeLimit: 2Gi\n      - name: shm\n        emptyDir:\n          medium: Memory\n          sizeLimit: 128Mi\n"),
]
for old, new in replacements:
    assert txt.count(old) == 1, f"Pattern mismatch (expected 1): {old!r}"
    txt = txt.replace(old, new, 1)
p.write_text(txt)
print("Patched /root/k8s-manifests/immich.yaml for Phase 1")
PY
```

2. Review the exact diff — confirm ONLY `server` image, ML env var name, `/cache` mount,
   `/dev/shm` mount, and the two `emptyDir` volumes change (NO CPU changes, NO postgres
   image change, NO upload mount change):

```bash
kubectl -n homelab diff -f /root/k8s-manifests/immich.yaml
```

3. Apply and watch the `Recreate` rollout (brief full downtime; ~2–6 minutes):

```bash
kubectl -n homelab apply -f /root/k8s-manifests/immich.yaml
kubectl -n homelab rollout status deploy/immich --timeout=900s
kubectl -n homelab get pods -l app=immich -o wide
```

4. Watch server boot logs until migrations finish and the server listens on port 2283:

```bash
kubectl -n homelab logs deploy/immich -c server --since=15m | grep -iE "migration|schema drift|listening|plugin|error|fatal|deprecat|warn" | tail -60
```

Expected:
- `"Running migrations"` -> `"Finished running migrations"` -> `"No schema drift detected"` -> `"Immich Server is listening"`.
- Zero `FATAL` lines and zero deprecated-env warning for `IMMICH_MACHINE_LEARNING_ENABLED`.
- **Known harmless `v4.0.0` log (`#34214`)**: `ERROR: duplicate key value violates unique constraint "plugin_name_uq"` + `WARN Failed to import plugin from /build/plugins/immich-plugin-core` -> `Loaded plugin: immich-plugin-core@2.0.1`. Safe to ignore until `v4.0.1` is released.
- **Known harmless warning**: `getBackupsStatePath()` may log `Multiple paths (/data, /usr/src/app/upload) exist at the same time` because `/usr/src/app/upload` is intentionally kept.

### Wave 1B — Run in parallel (3 read-only verification subagents)

#### Task `W1-A`: HTTP API, bundled `exiftool`, and Caddy/Helmet headers

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

# 1. Direct LoadBalancer API checks
curl -fsS http://192.168.50.251:2283/api/server/version && echo
curl -fsS http://192.168.50.251:2283/api/server/ping && echo

# 2. Verify v3.4.3 exiftool RCE fix (>= 13.69) using bundled binary path
kubectl -n homelab exec deploy/immich -c server -- \
  /usr/src/app/server/node_modules/.pnpm/node_modules/.bin/exiftool -ver

# 3. Verify Caddy HTTPS + Helmet headers
curl -skI https://immich.lan/ | grep -iE '^(http/|content-security-policy|strict-transport-security|x-frame-options|cross-origin)'
```

Expected: `{"major":4,"minor":0,"patch":0,...}`, `{"res":"pong"}`, exiftool `>= 13.69`,
HTTP 200 with CSP and HSTS headers.

#### Task `W1-B`: DB integrity, config equality, env var lock, and log audit

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

# 1. Confirm server container env has only the new ML variable name
kubectl -n homelab get deploy immich -o jsonpath='{range .spec.template.spec.containers[?(@.name=="server")].env[*]}{.name}={.value}{"\n"}{end}'

# 2. Verify asset counts and system-config JSON unchanged
kubectl -n homelab exec deploy/immich -c postgres -- psql -U postgres -d immich -At -c "
  SELECT 'assets_total=' || count(*) FROM asset;
  SELECT 'assets_offline=' || count(*) FROM asset WHERE \"isOffline\" = true;
  SELECT 'assets_trashed=' || count(*) FROM asset WHERE status = 'trashed';
  SELECT 'system_config=' || value FROM system_metadata WHERE key = 'system-config';
"

# 3. Check for deprecated env or invalid config warnings
kubectl -n homelab logs deploy/immich -c server --since=15m | grep -iE 'deprecat|invalid config|IMMICH_MACHINE_LEARNING_ENABLED' || true
```

Expected: `IMMICH_CONFIG_MACHINE_LEARNING_ENABLED=false` (no old var), counts identical
(`432009` / `0` / `18`), `system-config` byte-identical, zero deprecated-env warnings.

#### Task `W1-C`: Trash cleanup script compatibility check (read-only dry-run)

```bash
python3 /root/.hermes/scripts/immich_trash_cleanup.py cleanup --dry-run --out-dir /tmp/immich-v4-trash-dryrun
```

Expected: exits `0`, prints dry-run summary matching trashed external asset count, touches
no NAS files and makes no `DELETE` API calls.

#### Manual UI smoke test (after Wave 1B passes)

- Open `https://immich.lan`, confirm version badge shows `v4.0.0` (not "Server Offline / Unknown").
- Open timeline and a photo detail view.
- Open **Administration > Settings**: confirm Machine Learning is disabled and locked to
  `IMMICH_CONFIG_MACHINE_LEARNING_ENABLED`, transcoding is `disabled`, scan cron is
  `0 */6 * * *`, and job concurrencies are `20 / 10 / 20`.
- Trigger one external library scan and confirm it completes cleanly.
- After 02:00 WIB next day, confirm `immich-db-backup-*-v4.0.0-pg14.19.sql.gz` is created
  in `/usr/src/app/upload/backups/`.

### Phase 1 Rollback (verified against official Immich CLI restore docs)

Downgrading `immich-server` over a v4-migrated DB is **not supported** (`v3.4.2` will fail
on forward migrations, so you cannot use the web UI restore before restoring the DB). Use
the official CLI restore with `DB_SKIP_MIGRATIONS=true`:

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
export BACKUP_DIR=/home/moo/immich-backups/v4-upgrade-20261218
# Set DUMP_FILE to the verified .sql.gz taken in Step W0-D
export DUMP_FILE=$(ls -t "$BACKUP_DIR"/immich-pre-v4-*.sql.gz | head -1)

# 1. Restore the v3.4.2 manifest and add DB_SKIP_MIGRATIONS=true so server won't crash/touch DB
cp -a "$BACKUP_DIR/immich-reconciled-v3.4.2.yaml" /root/k8s-manifests/immich.yaml
kubectl -n homelab apply -f /root/k8s-manifests/immich.yaml
kubectl -n homelab set env deploy/immich -c server DB_SKIP_MIGRATIONS=true
kubectl -n homelab rollout status deploy/immich --timeout=300s

# 2. Terminate connections and reset the immich database cleanly
kubectl -n homelab exec deploy/immich -c postgres -- psql -U postgres -d postgres -v ON_ERROR_STOP=1 -c "
  SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'immich' AND pid <> pg_backend_pid();
  DROP DATABASE immich;
  CREATE DATABASE immich OWNER postgres;
"

# 3. Restore dump using Immich's required search_path rewrite and single-transaction safety
gunzip --stdout "$DUMP_FILE" \
  | sed "s/SELECT pg_catalog.set_config('search_path', '', false);/SELECT pg_catalog.set_config('search_path', 'public, pg_catalog', true);/g" \
  | kubectl -n homelab exec -i deploy/immich -c postgres -- \
      psql --dbname=immich --username=postgres --single-transaction --set ON_ERROR_STOP=on

# 4. Remove DB_SKIP_MIGRATIONS and re-apply clean v3.4.2 manifest
kubectl -n homelab apply -f /root/k8s-manifests/immich.yaml
kubectl -n homelab rollout status deploy/immich --timeout=600s
curl -fsS http://192.168.50.251:2283/api/server/version && echo
```

Do not delete `$BACKUP_DIR` dumps or TrueNAS ZFS snapshots until v4 has run cleanly for
several days.

---

## 8. Phase 2: PostgreSQL 14 to 19 on a new 15Gi PVC

### Why this layout (`PGDATA=/var/lib/postgresql/data/19`, NOT `pgdata/19`)

- Current PVC `immich-db-data` (5Gi, static PV, `<unset>` StorageClass) has 2.4G free and
  cannot hold two copies of a 2.4G database for `pg_upgrade`. Creating a new 15Gi PVC on
  `truenas-iscsi` (`ALLOWVOLUMEEXPANSION=true`) gives ample room and future expandability.
- Auditing `immich-app/base-images/postgres/major-upgrade.sh`:
  - Setting `PGDATA=/var/lib/postgresql/data/19` and `PGDATAOLD=/var/lib/postgresql/data/pgdata`
    keeps `$NEW_CLUSTER` **outside** `$OLD_CLUSTER`, so `archive_old_cluster()` performs a
    single atomic `mv -T /var/lib/postgresql/data/pgdata /var/lib/postgresql/data/pgdata.bak`
    instead of moving 28 individual cluster entries one by one into `pgdata/14.bak`.
  - `/var/lib/postgresql/data/19` is upstream Immich's standard PG18+/19 layout for volumes
    mounted at `/var/lib/postgresql/data` (so `lost+found` at the volume root is never an
    issue, and future PG19 -> PG20 upgrades auto-detect without custom `PGDATAOLD`).
- Copying only `/old/pgdata` (`cp -a /old/pgdata /new/pgdata`) avoids touching `lost+found`
  on either ext4 iSCSI volume.

### Wave 2A — Serial cutover (coordinator only; full Immich downtime)

1. Scale Immich to 0 and wait for the pod to fully terminate (releases RWO `immich-db-data`):

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
kubectl -n homelab scale deploy/immich --replicas=0
kubectl -n homelab wait --for=delete pod -l app=immich --timeout=120s
```

2. Create the new 15Gi PVC on `truenas-iscsi` and confirm it is `Bound`:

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

3. Copy ONLY `pgdata` (not `lost+found`) from `immich-db-data` into `immich-db-data-v2` and
   verify size, `PG_VERSION` (`14`), and ownership (`999:999` / `postgres`):

```bash
kubectl -n homelab run immich-db-copy --rm -it --restart=Never \
  --image=docker.io/library/alpine:3.20 \
  --overrides='{
    "spec": {
      "containers": [{
        "name": "copy",
        "image": "docker.io/library/alpine:3.20",
        "imagePullPolicy": "IfNotPresent",
        "command": ["sh", "-euxc", "cp -a /old/pgdata /new/pgdata && sync && du -sh /old/pgdata /new/pgdata && cat /new/pgdata/PG_VERSION && ls -ld /new/pgdata"],
        "volumeMounts": [
          {"name": "old", "mountPath": "/old", "readOnly": true},
          {"name": "new", "mountPath": "/new"}
        ]
      }],
      "volumes": [
        {"name": "old", "persistentVolumeClaim": {"claimName": "immich-db-data"}},
        {"name": "new", "persistentVolumeClaim": {"claimName": "immich-db-data-v2"}}
      ]
    }
  }'

# Confirm copy pod is fully gone so both RWO PVCs detach cleanly
kubectl -n homelab wait --for=delete pod/immich-db-copy --timeout=120s 2>/dev/null || true
```

4. Run the `-upgrade` image against `immich-db-data-v2` (with `/dev/shm` 128Mi and 3 CPU /
   2Gi RAM matching live Postgres):

```bash
kubectl -n homelab run immich-pg19-upgrade --restart=Never \
  --image=ghcr.io/immich-app/postgres:19-vectorchord1.5.0-upgrade \
  --overrides='{
    "spec": {
      "containers": [{
        "name": "upgrade",
        "image": "ghcr.io/immich-app/postgres:19-vectorchord1.5.0-upgrade",
        "imagePullPolicy": "IfNotPresent",
        "envFrom": [{"secretRef": {"name": "immich-db-env"}}],
        "env": [
          {"name": "PGDATA", "value": "/var/lib/postgresql/data/19"},
          {"name": "PGDATAOLD", "value": "/var/lib/postgresql/data/pgdata"}
        ],
        "volumeMounts": [
          {"name": "db", "mountPath": "/var/lib/postgresql/data"},
          {"name": "shm", "mountPath": "/dev/shm"}
        ],
        "resources": {
          "requests": {"cpu": "500m", "memory": "768Mi"},
          "limits": {"cpu": "3", "memory": "2Gi"}
        }
      }],
      "volumes": [
        {"name": "db", "persistentVolumeClaim": {"claimName": "immich-db-data-v2"}},
        {"name": "shm", "emptyDir": {"medium": "Memory", "sizeLimit": "128Mi"}}
      ]
    }
  }'

kubectl -n homelab logs -f immich-pg19-upgrade
```

Watch the log until **BOTH** of these appear before hitting `Ctrl-C`:
- `[major-upgrade] LOG:  Dropping the vchord extension`
- `[major-upgrade] LOG:  Transferring 14 -> 19`
- `[major-upgrade] LOG:  Committing the new cluster`
- `[major-upgrade] LOG:  Major upgrade 14 -> 19 complete`
- `database system is ready to accept connections` (PostgreSQL 19.x started cleanly)

*(If `pg_upgrade` fails for any reason, `major-upgrade.sh` is stateless and cleans up `19.tmp`, so retrying is safe after fixing the cause. `immich-db-data` was mounted read-only and never touched.)*

5. Cleanly stop/delete the upgrade pod and **wait for full deletion** (ensures graceful
   Postgres shutdown and RWO iSCSI LUN detachment before `deploy/immich` starts):

```bash
kubectl -n homelab delete pod immich-pg19-upgrade
kubectl -n homelab wait --for=delete pod/immich-pg19-upgrade --timeout=120s
```

6. Save the Phase 1 manifest, update `/root/k8s-manifests/immich.yaml` for Phase 2, inspect
   the diff, and apply:

```bash
export BACKUP_DIR=/home/moo/immich-backups/v4-upgrade-20261218
cp -a /root/k8s-manifests/immich.yaml "$BACKUP_DIR/immich-phase1-v4.0.0-pg14.yaml"

python3 - <<'PY'
from pathlib import Path

p = Path("/root/k8s-manifests/immich.yaml")
txt = p.read_text()
replacements = [
    ("        - name: PGDATA\n          value: /var/lib/postgresql/data/pgdata\n",
     "        - name: PGDATA\n          value: /var/lib/postgresql/data/19\n"),
    ("        image: ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0\n",
     "        image: ghcr.io/immich-app/postgres:19-vectorchord1.5.0\n"),
    ("      - name: db-data\n        persistentVolumeClaim:\n          claimName: immich-db-data\n",
     "      - name: db-data\n        persistentVolumeClaim:\n          claimName: immich-db-data-v2\n"),
]
for old, new in replacements:
    assert txt.count(old) == 1, f"Pattern mismatch (expected 1): {old!r}"
    txt = txt.replace(old, new, 1)
p.write_text(txt)
print("Patched /root/k8s-manifests/immich.yaml for Phase 2")
PY

kubectl -n homelab diff -f /root/k8s-manifests/immich.yaml
kubectl -n homelab apply -f /root/k8s-manifests/immich.yaml
kubectl -n homelab rollout status deploy/immich --timeout=1800s
```

7. Watch Postgres and Immich server startup (Immich will re-enable `vchord` and rebuild
   vector indexes — allow up to 30 minutes if it pauses at `Reindexing clip_index` or
   `Reindexing face_index`):

```bash
kubectl -n homelab logs deploy/immich -c postgres --since=15m | tail -40
kubectl -n homelab logs deploy/immich -c server --since=15m | grep -iE "vchord|reindex|migration|listening|error|fatal" | tail -40
```

### Wave 2B — Run in parallel (3 read-only verification subagents)

#### Task `W2-A`: PostgreSQL 19 version, extensions, checksums, and DB counts

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

kubectl -n homelab exec deploy/immich -c postgres -- psql -U postgres -d immich -c "
  SELECT version();
  SELECT extname, extversion FROM pg_extension ORDER BY 1;
  SELECT datname, checksum_failures FROM pg_stat_database WHERE datname = 'immich';
"
kubectl -n homelab exec deploy/immich -c postgres -- psql -U postgres -d immich -At -c "
  SELECT 'assets_total=' || count(*) FROM asset;
  SELECT 'assets_offline=' || count(*) FROM asset WHERE \"isOffline\" = true;
  SELECT 'assets_trashed=' || count(*) FROM asset WHERE status = 'trashed';
  SELECT 'system_config=' || value FROM system_metadata WHERE key = 'system-config';
"
kubectl -n homelab exec deploy/immich -c postgres -- sh -c \
  'df -h /var/lib/postgresql/data && ls -la /var/lib/postgresql/data'
```

Expected: PostgreSQL `19.x`; `vchord` `1.5.0` and `vector` installed, NO `vectors`;
`checksum_failures = 0`; asset counts unchanged (`432009` / `0` / `18`); directory shows
`19/` and `pgdata.bak/`.

#### Task `W2-B`: Immich API, Caddy HTTPS/Helmet, and container health

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

kubectl -n homelab get pods -l app=immich -o wide
curl -fsS http://192.168.50.251:2283/api/server/version && echo
curl -fsS http://192.168.50.251:2283/api/server/ping && echo
curl -skI https://immich.lan/ | grep -iE '^(http/|content-security-policy|strict-transport-security)'
kubectl -n homelab get events --field-selector involvedObject.kind=Pod --sort-by=.lastTimestamp | grep immich | tail -15
```

#### Task `W2-C`: Trash cleanup dry-run and PVC binding verification

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

kubectl -n homelab get deploy immich -o jsonpath='{.spec.template.spec.volumes[?(@.name=="db-data")].persistentVolumeClaim.claimName}{"\n"}'
kubectl -n homelab get deploy immich -o jsonpath='{range .spec.template.spec.containers[?(@.name=="postgres")].env[*]}{.name}={.value}{"\n"}{end}'
python3 /root/.hermes/scripts/immich_trash_cleanup.py cleanup --dry-run --out-dir /tmp/immich-v4-pg19-trash-dryrun
```

Expected: `immich-db-data-v2`, `PGDATA=/var/lib/postgresql/data/19`, dry-run exits `0`.

### Phase 2 post-soak cleanup (ONLY after several clean days + verified `v4.0.0-pg19.x` 02:00 auto-dump)

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

# 1. Confirm new pg19 nightly dump exists
kubectl -n homelab exec deploy/immich -c server -- sh -c 'ls -lth /usr/src/app/upload/backups/ | head -5'

# 2. Reclaim ~2.4G inside immich-db-data-v2 by deleting archived PG14 cluster
kubectl -n homelab exec deploy/immich -c postgres -- rm -rf /var/lib/postgresql/data/pgdata.bak
kubectl -n homelab exec deploy/immich -c postgres -- df -h /var/lib/postgresql/data

# 3. Delete old PVC (PV has ReclaimPolicy=Retain, so backing LUN stays intact until you delete the PV)
kubectl -n homelab delete pvc immich-db-data

# 4. (Optional, once completely confident) destroy pre-upgrade ZFS snapshots on TrueNAS
ssh -o BatchMode=yes moo@192.168.50.10 \
  "sudo -n zfs destroy data/photos@pre-immich-v4-20261218 && sudo -n zfs destroy data/immich-upload@pre-immich-v4-20261218"
```

### Phase 2 Rollback (instant — old PG14 PVC was never modified)

```bash
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
export BACKUP_DIR=/home/moo/immich-backups/v4-upgrade-20261218

kubectl -n homelab scale deploy/immich --replicas=0
kubectl -n homelab wait --for=delete pod -l app=immich --timeout=120s
cp -a "$BACKUP_DIR/immich-phase1-v4.0.0-pg14.yaml" /root/k8s-manifests/immich.yaml
kubectl -n homelab apply -f /root/k8s-manifests/immich.yaml
kubectl -n homelab rollout status deploy/immich --timeout=600s
curl -fsS http://192.168.50.251:2283/api/server/version && echo
```

## 9. Risk register

- **Manifest CPU drift (caught during review)**: `/root/k8s-manifests/immich.yaml` has lower
  CPU limits (`server: 4`, `postgres: 1`) than live (`server: 6`, `postgres: 3`) and a stale
  `revision: '1'` annotation. Mitigation: Task `W0-C` reconciles the manifest before Phase 1.
- **Day-0 `#34214` (`plugin_name_uq`) on `v4.0.0`**: confirmed `immich-plugin-core@2.0.1`
  exists in live `plugin` table; `v4.0.0` will log a non-fatal upsert error and remain on
  `2.0.1`. Mitigation: accept harmless log until `v4.0.1`, or wait for `v4.0.1`.
- **Day-0 `#34227` (`copy_file_range` failure)**: fixed in `immich-app/base-images` commit
  `5752fea`. Mitigation: pull unpinned `19-vectorchord1.5.0-upgrade` tag (never use stale
  blog `@sha256` digest).
- **RWO iSCSI `Multi-Attach` deadlock during Phase 2**: starting the next pod before the
  previous pod finishes terminating locks the LUN. Mitigation: mandatory
  `kubectl wait --for=delete` after scale-to-0, `immich-db-copy`, and `immich-pg19-upgrade`.
- **DB disk space for `pg_upgrade`**: avoided by migrating onto new 15Gi `immich-db-data-v2`.
- **Node `/` disk (22G free)**: 4 images (~1.5G delta) + 2 backups (~1.2G) + `/cache`
  capped at `2Gi` leaves ~17G free. Watch `df -h /`; old pre-v3.2.4 / pre-v3.4.1 dumps in
  `/home/moo/immich-backups/` (1.2G) can be pruned if needed.
- **Downtime (`Recreate`) & cron overlap**: avoid 02:00 WIB and `0 */6 * * *` boundaries.
- **Postgres 2Gi memory limit during `pg_upgrade` and vector reindexing**: watch
  `kubectl -n homelab get events` for `OOMKilled`; bump upgrade pod limit to `4Gi` if needed.
- **Upload path `/usr/src/app/upload` vs `/data`**: keep `/usr/src/app/upload` during v4
  upgrade to avoid triggering a 432K-row `migrateFilePaths` mid-upgrade.
- **Third-party API consumers**: only `immich_trash_cleanup.py`, audited compatible with v4
  (`x-api-key` + JSON `DELETE /api/assets` + direct `psql`), verified by dry-run in Waves 1B & 2B.
- **Mobile clients**: Android `3.3.3` is compatible with v4 server.

## 10. Open questions

- Run Phase 2 in the same window or soak Phase 1 for 24–72 hours first? (Recommended: soak.)
- Go now on `v4.0.0` (accepting harmless `#34214` log until `v4.0.1`) or wait for `v4.0.1`?
- Keep `/cache` as `2Gi` `emptyDir` (wiped on pod restart) or switch later to a small PVC?
- Approved to create the two TrueNAS ZFS snapshots (`data/photos`, `data/immich-upload`)?

## References

- [Immich Blog — Migrating to v4](https://immich.app/blog/v4-migration)
- [Immich v4.0.0 Release Notes](https://github.com/immich-app/immich/releases/tag/v4.0.0)
- [Immich v4.0.0 `docker-compose.yml`](https://raw.githubusercontent.com/immich-app/immich/v4.0.0/docker/docker-compose.yml)
- [Immich v4.0.0 `server/src/utils/storage.ts`](https://raw.githubusercontent.com/immich-app/immich/v4.0.0/server/src/utils/storage.ts)
- [Immich Docs — Upgrading](https://docs.immich.app/install/upgrading/)
- [Immich Docs — Backup and restore](https://docs.immich.app/administration/backup-and-restore/)
- [Immich Docs — Environment variables](https://docs.immich.app/install/environment-variables/)
- [immich-app/base-images — `postgres/README.md`](https://github.com/immich-app/base-images/blob/main/postgres/README.md)
- [immich-app/base-images — `postgres/major-upgrade.sh`](https://github.com/immich-app/base-images/blob/main/postgres/major-upgrade.sh)
- [immich-app/base-images — `postgres/immich-docker-entrypoint.sh`](https://github.com/immich-app/base-images/blob/main/postgres/immich-docker-entrypoint.sh)
- [immich-app/base-images commit `5752fea` (`--copy` fallback for `#34227`)](https://github.com/immich-app/base-images/commit/5752fea)
- [Issue #34214 — Core plugin 2.0.2 fails to import (`plugin_name_uq`)](https://github.com/immich-app/immich/issues/34214) & [PR #34218](https://github.com/immich-app/immich/pull/34218)
- [Issue #34216 — Upgrading database image failing (`vectors` library)](https://github.com/immich-app/immich/issues/34216)
- [Issue #34227 — `copy_file_range` `EINVAL` on older kernels](https://github.com/immich-app/immich/issues/34227)
- [Issue #34228 — Non-default `POSTGRES_USER` install user mismatch](https://github.com/immich-app/immich/issues/34228)

## Related

- [[immich-upgrade-k8s-home]]
- [[immich-upgrade-v3-2-4-home]]
- [[immich-strip-ai-machine-learning-fork]]
