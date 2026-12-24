---
type: how-to
tags: [k3s, kubernetes, nixos, home, migration, plan, cleanup, nixos-26.11, agenix, caddy, storage, iscsi, nfs, caddy-logs, quadlet-nix, restic, backups, parallel-subagents]
created: 2026-12-24
last_verified: 2026-12-24
status: current
---

# Migrate `home` k3s workloads to NixOS-native services (parallelized plan + audit)

Plan and audit only. **Nothing was changed** on `home` or in `home-nixos` on 2026-12-24; all host recon was read-only SSH plus online/repo verification. Reviewed and hardened on 2026-12-24 against live `home-nixos` modules, local project repos (`vm-bot`, `route-manager`), prior homelab docs (`warp-vm-nixos-migration-retrospective.md`, `openobserve-removal-and-usage-comparison-2026-12-09.md`, `home-vm-reboot-hangs-k3s-killall-self-stop-2026-11-28.md`, `immich-v4-upgrade-plan-2026-12-18.md`), and NixOS 26.11 module/packaging docs so every phase can be executed safely by parallel subagents with zero data loss and maximum reproducibility.

Baseline: `home` runs single-node k3s `v1.35.10+k3s1` (105 days old) on NixOS `26.05.20261129.9aa1957` (generation 81, flake rev `c5147a967d8948564b153f4cd70085bad0899fcd`), from repo `https://github.com/txtsamu/home-nixos`. 44 pods / 56 containers across 33 active `homelab` workloads plus platform namespaces. 8 CPU cores, ~15.5 GiB usable RAM, 8 GiB swapfile, 98G root disk at 75% used (24G free), kernel `6.18.60`.

## Time estimate

Every duration below is an **estimate** (no migration step has been executed yet); storage volumes are **measured** from recon.

| Phase | Sequential baseline (original plan) | Parallelized + wave-batched (this plan) | What saves time |
|---|---|---|---|
| **Phase 0:** Fix reboot deadlock + NixOS 26.11 upgrade | 1–2 hours | **45–90 min** | Pre-eval/build via CI or `dry-build` before reboot window |
| **Phase 1:** Audit, `Retain` guard, parallel exports/dumps, ZFS snapshots | 1.5–3 hours | **30–60 min** | 4 parallel read-only/dump subagents; serial ZFS snapshot barrier |
| **Phase 2:** Dead workloads, OpenObserve/otelcol removal, cache/GC reclaim | 30–60 min | **20–30 min** | Confirmed OpenObserve decommissioned Dec 9; single cleanup wave |
| **Phase 3:** Host plumbing (`storage.nix`, `backups.nix`, `quadlet-nix`, `copyparty` flake, shared DBs, `proxy.nix`, agenix) | 1–2 hours | **1–1.5 hours** | Parallel module drafting + secret prep; single `nixos-rebuild test` -> `switch` |
| **Phase 4:** Simple apps (Wave 4A native/static + Wave 4B Quadlet/PHP, 12 apps incl. `vm-bot`) | 2–4 hours | **1.5–2.5 hours** | Parallel module authoring in git worktrees; **2 wave rebuilds** instead of 12; parallel verification |
| **Phase 5:** DB-coupled apps (Wave 5A Forgejo + Perses, 5B Nextcloud, 5C Immich v4 Quadlet) | 4–8 hours | **2–3.5 hours** | Immich v4 via `quadlet-nix` (avoids PG19 collision & nixpkgs lag); Perses file DB; Nextcloud on localhost Nginx behind Caddy |
| **Phase 6:** Observability (VM stack + native node/blackbox/snmp/pve exporters) | 2–4 hours | **1–1.5 hours** | Native exporter modules verified; 1 multi-module `pve` exporter for `px1`+`px2`; parallel scrape/alert verification |
| **Phase 7:** Final sweep + k3s teardown + reboot verify | 1–2 hours | **45–60 min** | Pre-audited external refs + clean `/var/lib/<app>` state (zero CSI LUNs left) |
| **Total wall-clock** | **14–28 hours** | **~8–12 hours** | **~45–55% faster**, strictly safer and more reproducible |

## Critical review findings fixed in this plan

The initial draft had eight real failure modes that would have caused outages, port collisions, or data loss if run as written:

1. **Memos `26.11.0` CalVer downgrade trap (DATA LOSS):** Live Memos runs `26.11.0` (CalVer). Upstream forbids downgrading a `26.11` SQLite DB to SemVer `0.25.3` / `0.31.0` (which `nixos-26.05` ships). After Phase 0, check `nixos-26.11`'s `memos` version; if `< 26.11.0`, run Memos via `quadlet-nix` pinned to `docker.io/neosmemo/memos:26.11.0@sha256:...` (or `pkgs.unstable.memos` if `>= 26.11.0`).
2. **Forgejo `16.0.7` downgrade trap + missing SSH port `:2223`:** `forgejo-lts` (`15.0.14`) is an unsupported downgrade from live `16.0.7`. Must migrate forward to `pkgs.forgejo` (`17.0.x`) after verified `pg_dump`. Also open and configure Forgejo SSH on `:2223` (used by live `forgejo-app` Service `192.168.50.249:2223`).
3. **NixOS singleton DB collisions (`services.postgresql` & `services.mysql`):**
   - NixOS runs **one** `services.postgresql` cluster per host. Live runs PG 16 (Forgejo, Nextcloud) AND PG 19 + `vchord 1.5.0` (Immich). Enabling `services.immich` alongside Forgejo/Nextcloud collides on the singleton PG cluster. **Fix:** Pin host `services.postgresql.package = pkgs.postgresql_16` (or `postgresql_18` via logical dump/restore) for **Forgejo + Nextcloud**, and run **Immich v4 + `postgres:19-vectorchord1.5.0` + `valkey:9.1.2`** in an isolated `quadlet-nix` Podman network with pinned digests.
   - NixOS runs **one** `services.mysql` (MariaDB `11.8`). BookStack (`11.8.9`) matches directly; Passbolt (`10.11`) officially supports MariaDB `>= 10.6` including `11.8` via logical `mysqldump` restore; **Perses** (only 8 dashboards / 1.6 MiB schema) moves to **file DB** (declarative JSON/YAML in git) so it needs zero DB server at all.
4. **Caddy vs Nginx port 80/443 collision + 3-way port `8080` collision:** Original plan mapped BookStack, Nextcloud, and Perses all to `127.0.0.1:8080`, and missed that `services.nextcloud` enables `services.nginx` on `:80/:443` (colliding with Caddy). **Fix:** Explicit **Port Registry** below; keep `services.nginx` bound strictly to `127.0.0.1:8081` (Nextcloud) and `127.0.0.1:8082` (BookStack) behind Caddy so we keep NixOS's maintained Nextcloud/BookStack Nginx rules without port conflicts or manual Caddy rewrite drift.
5. **Phase 0 reboot deadlock (`k3s-shutdown-cleanup`):** Major NixOS upgrades (`26.05 -> 26.11`) should use `nixos-rebuild boot` + reboot (not live `switch`). However, `hosts/home/k3s.nix` still has the unfixed `k3s-shutdown-cleanup` self-stop deadlock (`k3s-killall.sh` globs `/etc/systemd/system/k3s*.service`, hanging shutdown for 240s; see `home-vm-reboot-hangs-k3s-killall-self-stop-2026-11-28.md`). **Fix:** Rename the unit to `kube-shutdown-cleanup` in Phase 0 BEFORE rebooting.
6. **Hidden external references outside the flake (Retrospective §1):**
   - `forgejo`, `couchdb`, `hoodik`, and `passbolt` have **no** `.lan` Caddy vhost in `proxy.nix` — they are reached via MetalLB VIPs (`192.168.50.239`–`.251`) and/or Cloudflare Tunnel `*.ssamu.id` ingress rules (`git.ssamu.id`, etc.) managed outside `tunnel.nix`.
   - `/root/.hermes/scripts/` (`immich_trash_cleanup.py`, `gowa_chat_digest.sh`, `gowa_archive.sh`, etc.) and `/root/.hermes/config.yaml` call `kubectl` and/or MetalLB VIPs.
   - `vm-bot` hardcodes `KUMA_METRICS_URL=http://uptime-kuma.homelab.svc.cluster.local:3001/metrics` and `KUMA_UI_URL=http://192.168.50.247:3001`.
   - Uptime Kuma monitors may probe MetalLB VIPs or ClusterIPs.
   - **Fix:** Mandatory Phase 1 Cross-Reference Audit before any cutover, updating every caller as each wave cuts over.
7. **Missing workloads & resolved open questions:**
   - **`vm-bot`** was missing from Phases 4–7. Its source exists locally at `/home/moo/code/projects/vm-bot` (Node.js/TypeScript; build with `pkgs.buildNpmPackage`).
   - **`route-manager`** source exists locally at `/home/moo/code/projects/route-manager` (retire after static vhosts land in `proxy.nix`).
   - **`memogram`** is upstream `github.com/usememos/telegram-integration` (`pkgs.memogram` or pinned release binary / `quadlet-nix`).
   - **Telegram single-consumer lock (`409 Conflict`):** Both `vm-bot` and `memogram` MUST have their k3s Deployment scaled to `0` (`kubectl wait --for=delete`) BEFORE starting the native systemd unit.
   - **OpenObserve (`192.168.50.230:5080`)** was already deliberately removed on 2026-12-09 (`openobserve-removal-and-usage-comparison-2026-12-09.md`). Removing `observability.nix` (`otelcol-o2.service`) and `vmalert`'s stale OpenObserve remote-write in Phase 2 immediately stops ~217k error lines/day.
   - **All 3 Prometheus exporters verified native in NixOS 26.11:** `services.prometheus.exporters.{blackbox,snmp,pve}` exist; **one** `pve` exporter serves both `px1` and `px2` via multi-module `pve.yml`.
   - **Copyparty has an official NixOS flake module** (`github:9001/copyparty`, `copyparty.nixosModules.default`).
8. **Data-loss guards & zero-backup gap:**
   - 9 of 22 iSCSI PVs (`truenas-iscsi`) have `reclaimPolicy: Delete` — deleting a PVC destroys the TrueNAS zvol immediately! **Patch ALL 22 PVs to `Retain` in Phase 1** before touching any workload.
   - Add declarative **`hosts/home/backups.nix`** (`services.postgresqlBackup`, `services.mysqlBackup`, SQLite `.backup` timer, `services.restic.backups` to TrueNAS + `vmalert` failure alert) so the migrated homelab has real automated backups for the first time.
   - Move small/medium app state (~16.1 GiB total across all 22 iSCSI + 5 local-path PVs, or ~14.6 GiB without `deepseek-harness`) cleanly into standard NixOS `/var/lib/<service>` directories (backed up to TrueNAS by `restic`) instead of writing 20 fragile `iscsi-login-*.service` units for old `csi-home-*` LUNs. Keep big media on zero-copy TrueNAS NFS (`/mnt/photos`, `/mnt/immich-upload`, `/mnt/nextcloud`) and keep the old `Retain` TrueNAS zvols untouched for 14–30 days as a cold rollback net.

## Speedup & reproducibility levers (verified online)

1. **Wave-batched rebuilds + parallel git worktrees:** Parallel subagents author independent `hosts/home/apps/<app>.nix` modules simultaneously in separate git worktrees (zero merge conflicts), then a single coordinator merges the wave's imports into `configuration.nix` / `proxy.nix` / `secrets.nix` and runs **one `nixos-rebuild test`** -> parallel verification -> **`nixos-rebuild switch`**. Cuts ~25 rebuild cycles down to **6–7**.
2. **`nixos-rebuild test` before `switch` (auto-rollback safety):** `test` activates without modifying systemd-boot entries; if a firewall/network/mount change breaks SSH, a Proxmox VM reboot automatically reverts to the last working generation. Use `nixos-rebuild boot` + reboot for Phase 0's major release jump (`26.05 -> 26.11`).
3. **Offline pre-build / CI closure caching:** Run `nix flake check` and `nixos-rebuild dry-build --flake .#home` (or build on the workstation with `--build-host` / push to GitHub CI) *before* starting a live cutover window so the live switch only activates already-built store paths (seconds instead of minutes). Use `nh os test` / `nix-output-monitor` (`nom`) if installed for faster feedback.
4. **`quadlet-nix` (`github:SEIAROTg/quadlet-nix`) over `virtualisation.oci-containers`:** Maps containers, networks, and volumes natively to Podman Quadlet systemd units (`.container`, `.network`, `.volume`) with proper `After=`/`Requires=` ordering (critical for Immich `postgres` -> `immich-server`) and no imperative `podman network create` hacks. Always pin images by immutable `@sha256:` digest.
5. **Upstream `copyparty` flake (`github:9001/copyparty`):** Gives a full declarative `services.copyparty` module instead of hand-rolled systemd units.
6. **Declarative backup pipeline (`backups.nix`):** `services.postgresqlBackup` + `services.mysqlBackup` (`singleTransaction = true`) + SQLite `.backup` oneshot -> `services.restic.backups` to TrueNAS (NFS or SFTP) with `pruneOpts` and periodic `restic check`, plus scheduled TrueNAS ZFS snapshots.
7. **Caddy native log rotation:** Add `log { output file /var/log/caddy/access-<site>.log { roll_size 10MB; roll_keep 5; roll_keep_days 14 } }` inside `proxy.nix` so `/var/log/caddy/` never grows unbounded again.

## NixOS update status (checked online 2026-12-24)

| Item | Value |
|---|---|
| Host running | `26.05.20261129.9aa1957` (flake nixpkgs rev `9aa1957a9779`, 2026-11-29) |
| Latest `nixos-26.05` channel | rev `d2459b10f99a`, 2026-12-21 (**EOL after 2026-12-31**) |
| Latest `nixos-26.11` channel | rev `1fbe61b5b277`, 2026-12-20 ("Zokor", supported until **2027-06-30**) |
| Key 26.11 changes affecting `home` | Nix 2.35; PG default moves to 18 for `stateVersion >= 26.11` (keep `system.stateVersion = "26.05"` and pin `services.postgresql.package` explicitly); OpenSSH adds hybrid ML-DSA-44/Ed25519 host key; firewall `rpFilter` defaults to `loose`; `nextcloud34`/`nextcloud35` available; PHP-FPM sandboxing tightened; `nixos-rebuild boot` + reboot recommended over live `switch` |
| Repo `flake.nix` inputs | `nixpkgs` (`nixos-26.05` -> bump to `nixos-26.11`), `disko`, `agenix`; add `quadlet-nix`, `copyparty` (and optionally `nixpkgs-unstable` with `follows` kept clean) in Phase 3 |

## Master parallel subagent execution architecture

**Pipelined concurrency model (capped at max 4 parallel workers):** Once `W1-D` locks the NixOS 26.11 package versions and container digests, **Nix module authoring for Phases 4–6 runs in parallel in 4 balanced batches** (each owning strictly disjoint leaf files under `hosts/home/apps/*.nix`) *at the same time* as Phase 2 cleanup, Phase 3 plumbing, Podman image pre-pulls, and live pre-sync `rsync` passes. Live cutovers remain strictly wave-by-wave under a single **Coordinator** (`4A -> 4B -> 5A -> 5B -> 5C -> 6 -> 7`), giving maximum speed with zero merge conflicts and minimal per-app downtime (~10–20s delta syncs).

```mermaid
flowchart TD
    subgraph P0["Phase 0: Prep & NixOS 26.11 (Serial Coordinator)"]
        P0A["Fix k3s-shutdown-cleanup -> kube-shutdown-cleanup"]
        P0B["Bump flake to nixos-26.11 + nix flake check + dry-build"]
        P0C["nixos-rebuild boot + reboot + verify gen"]
        P0A --> P0B --> P0C
    end

    subgraph P1A["Wave 1A: Parallel Audit, Guards & Exports (4 Agents)"]
        A1["Agent 1A: Patch all 22 PVs Retain + k3s/Helm YAML export"]
        A2["Agent 1B: External ref audit (Hermes, DNS, Kuma)"]
        A3["Agent 1C: Parallel DB dumps (PG + MariaDB + Kuma + Memos)"]
        A4["Agent 1D: Lock 26.11 pkg versions + capture image digests"]
    end

    B1{"Sync Gate 1: All DB Dumps Verified & Digests Locked"}
    P1B["Wave 1B (Serial): TrueNAS ZFS Snapshots AFTER DB Dumps"]

    subgraph PIPELINE["Pipelined Parallel Track (Max 4 Workers — Zero Shared-File Overlap)"]
        direction LR
        subgraph P2["Wave 2: Cleanup & Reclaim (2 Agents)"]
            A2A["Agent 2A: Delete dead k3s + deepseek-harness + stale DNS/CF"]
            A2B["Agent 2B: Move age key to fedora + drop observability/scheduled-jobs + GC"]
        end
        subgraph P34["Parallel Authoring & Pre-Staging (4 Workers, Disjoint Leaf Files)"]
            B3A["Worker A: storage.nix + backups.nix + databases.nix"]
            B3B["Worker B: Wave 4A apps (cka, kuma, vm-bot, copyparty, couchdb, memos+memogram)"]
            B3C["Worker C: Wave 4B+5 apps (bookstack, passbolt, gowa, hoodik, cekping, forgejo, perses, nextcloud, immich)"]
            B3D["Worker D: monitoring-{tsdb,exporters,scrape}.nix + background Podman image pre-pulls"]
        end
    end

    G3["Phase 3 Coordinator: Wire flake/proxy/secrets -> nixos-rebuild test -> switch"]

    subgraph CUTOVERS["Serial Wave Cutovers (Coordinator) + Parallel 3-Agent Verification"]
        G4A["Wave 4A Cutover -> Parallel 3-Agent Verify"]
        G4B["Wave 4B Cutover (+ retire route-manager) -> Parallel 3-Agent Verify"]
        G5["Wave 5A (Forgejo+Perses) -> 5B (Nextcloud) -> 5C (Immich v4) -> Parallel 3-Agent Verify"]
        G6["Wave 6 Monitoring Cutover -> Parallel 4-Agent Perses Fix & Verify"]
        G7["Phase 7 Final Sweep -> k3s Teardown -> Cold Reboot Verify"]
        G4A --> G4B --> G5 --> G6 --> G7
    end

    P0C --> P1A
    A1 --> B1
    A2 --> B1
    A3 --> B1
    A4 --> B1
    B1 --> P1B --> PIPELINE --> G3 --> G4A
```

### Subagent dispatch protocol (`opencode_run` / `deepseek-v4.1-flash`)

1. **Max 4 concurrent subagents per wave:** Prevents saturating SSH ControlMaster, TrueNAS I/O, or `home`'s 8 vCPUs / 15.5 GiB RAM (prior Perses runs proved >4 heavy concurrent agents can OOM small services).
2. **Strict file-ownership separation (zero merge conflicts):**
   - **Coordinator ONLY** edits shared files (`flake.nix`, `hosts/home/configuration.nix`, `hosts/home/proxy.nix`, `hosts/home/secrets.nix`, `secrets/secrets.nix`) and runs `nixos-rebuild`, `kubectl scale/delete`, and Cloudflare Tunnel API updates.
   - **Worker subagents ONLY** create/edit their assigned disjoint leaf files (e.g., `hosts/home/apps/<app>.nix`, `hosts/home/apps/monitoring-{tsdb,exporters,scrape}.nix`) or execute read-only recon/dumps/verifications.
3. **Mandatory structured handoff from every authoring subagent:** Every `opencode_run` worker MUST return a compact handoff block so the Coordinator can wire shared files mechanically without re-reading every module:
   - `files_written`: list of leaf `.nix` paths formatted with `nixfmt`
   - `imports`: lines to add to `hosts/home/configuration.nix`
   - `proxy_upstreams`: exact `<site>.lan = "127.0.0.1:<port>"` entries matching the Port Registry
   - `agenix_secrets`: secret names + expected file format (`KEY=VALUE` env file vs raw file)
   - `firewall_ports`: any non-loopback ports (e.g., Forgejo TCP `2223`)
   - `cf_tunnel_updates`: `<host>.ssamu.id -> http://127.0.0.1:<port>` entries for tunnel `83033670`
4. **Two-pass `rsync` + background image pre-pulls:** Before stopping large stateful pods (`forgejo-data` 1.3G, `gowa-statics` 1.6G, `nextcloud-app-data` 894M, `vmsingle` 3.1G), a background worker runs a live pre-sync `rsync` while the pod is still serving, and pre-pulls all pinned `quadlet-nix` container images into `podman` on `home`. At cutover time, the Coordinator stops the pod and runs a 5–15 second delta `rsync --delete`, cutting downtime to seconds.

### Hard rules for parallel subagents (DO NOT VIOLATE)

1. **One writer for host state & shared Nix files:** Never run two `nixos-rebuild` calls, two mutations on the same k3s Deployment, or two subagents writing the same `.nix` file.
2. **DB dumps ALWAYS finish BEFORE TrueNAS ZFS snapshots:** Never run `pg_dump`/`mariadb-dump` in parallel with `zfs snapshot` — snapshots must be taken *after* logical dumps complete so filesystem state is never older than DB state.
3. **Patch ALL PVs to `Retain` before touching any Deployment/PVC:** 9 `truenas-iscsi` PVs default to `reclaimPolicy: Delete`. Never delete a PVC or tear down k3s until every PV is verified `Retain`.
4. **Never overlap RWO iSCSI mounts or Telegram bot consumers:** Before mounting an iSCSI volume elsewhere or starting native `vm-bot` / `memogram`, scale the k3s Deployment to `0` and run `kubectl -n homelab wait --for=delete pod -l app=<name> --timeout=120s`.
5. **Never downgrade a database:** Verify target NixOS package version `>=` live version (Forgejo `>= 16.0.7`, Nextcloud `>= 34.0.5`, Memos `>= 26.11.0`, CouchDB `>= 3.5.3`, Immich `>= 4.0.0`, MariaDB `>= 11.8`). If nixpkgs lags, use `quadlet-nix` with pinned `@sha256:` digest or `nixpkgs-unstable`.
6. **Scale to 0 first, keep old k3s objects + TrueNAS zvols for 14–30 days:** During Phases 4–6, scale migrated k3s Deployments to `replicas=0` rather than deleting PVCs/zvols immediately.
7. **Every command runs with `rtk` locally or over `ssh moo@home 'sudo bash -s'`:** Set `export KUBECONFIG=/etc/rancher/k3s/k3s.yaml` on `home`.

### Subagent wave task cards

| Wave | Task ID | Mode | Parallel with | Owns (strictly disjoint) | Pass criteria |
|---|---|---|---|---|---|
| **0** | `W0-Upgrade` | Serial (coord) | None | Rename `k3s-shutdown-cleanup` -> `kube-shutdown-cleanup`, bump `nixpkgs` to `nixos-26.11`, `nixos-rebuild boot` + reboot | Clean reboot (no 240s hang), `nixos-version` shows `26.11`, `systemctl --failed` = 0, all active pods Running |
| **1A** | `W1-A` | Write (backup + PV patch) | `W1-B`, `W1-C`, `W1-D` | Patch all 22 iSCSI PVs to `Retain`; export k3s YAML, CRDs, Helm values, PV->IQN map, `/root/k8s-manifests` | 0 PVs with `reclaimPolicy: Delete`; `/var/backups/k3s-export-20261224.yaml` mode `0600` non-empty |
| **1A** | `W1-B` | Read-only | `W1-A`, `W1-C`, `W1-D` | Cross-reference audit: grep `/root/.hermes`, `/opt/*`, `/srv/*`, Technitium DNS for `192.168.50.23-25`, `10.43.`, `.svc.cluster.local`, `kubectl` | Complete caller map written to `/var/backups/external-refs-audit.txt` |
| **1A** | `W1-C` | Write (backups) | `W1-A`, `W1-B`, `W1-D` | Parallel logical dumps of all DBs (`forgejo`, `nextcloud`, `immich`, `bookstack`, `passbolt`, `perses`, Uptime Kuma embedded MariaDB `kuma`, Memos SQLite) + `gzip -t` + `sha256sum` | All dumps verified non-empty, valid integrity checks, `SHA256SUMS` recorded |
| **1A** | `W1-D` | Read-only | `W1-A`, `W1-B`, `W1-C` | Query exact `nixos-26.11` package versions + record live container `@sha256:` digests for all Quadlet apps | Version compatibility matrix & digest lock table returned to Coordinator |
| **1B** | `W1-ZFS` | Serial (after `W1-C`) | None | Create TrueNAS ZFS snapshots of `data/photos`, `data/immich-upload`, `data/nextcloud`, `data/k8s-warp-iscsi` | All snapshots present in `zfs list -t snapshot` |
| **2** | `W2-A` | Write (k3s/DNS/CF) | `W2-B` | Delete `crawl4ai`, `searxng`, `suwayomi`, retired `deepseek-harness`, `kuma-tool`, `ghcr-pull-secret`, `cert-manager`, stale DNS & CF rules (`ai.ssamu.id`, `mihon.ssamu.id`) | Dead objects removed; zero impact on active apps |
| **2** | `W2-B` | Write (host/fedora) | `W2-A` | Move `/root/age-recovery-key.txt` to `moo@fedora` (`0600`) + `shred -u` on `home`; remove `observability.nix`, `scheduled-jobs.nix`, `mihon.lan`, stale GC roots & caches; run `nix-collect-garbage` | Key verified on `fedora`; `otelcol-o2` gone; `df -h /` >= 27G free |
| **3–6 Auth** | `WA-Plumb` | Code (leaf files) | `WB-4A`, `WC-4B5`, `WD-MonPre` | Author disjoint leaf files: `hosts/home/storage.nix`, `hosts/home/backups.nix` (SFTP `restic`), `hosts/home/databases.nix` (PG16 + MariaDB + Nginx `:8081/:8082`) | `nixfmt --check` clean; structured handoff returned |
| **3–6 Auth** | `WB-4A` | Code (leaf files) | `WA-Plumb`, `WC-4B5`, `WD-MonPre` | Author disjoint Wave 4A leaf files: `apps/{cka-visual,uptime-kuma,vm-bot,copyparty,couchdb,memos}.nix` (incl. `memogram`) | `nixfmt --check` clean; structured handoff returned |
| **3–6 Auth** | `WC-4B5` | Code (leaf files) | `WA-Plumb`, `WB-4A`, `WD-MonPre` | Author disjoint Wave 4B & 5 leaf files: `apps/{bookstack,passbolt,gowa,hoodik,cekping-agent,forgejo,perses,nextcloud,immich}.nix` | `nixfmt --check` clean; structured handoff returned |
| **3–6 Auth** | `WD-MonPre` | Code + Pre-Pull | `WA-Plumb`, `WB-4A`, `WC-4B5` | Author 3 disjoint monitoring files `apps/monitoring-{tsdb,exporters,scrape}.nix` (keeping `cgroup_exporter`) AND pre-pull all pinned Quadlet images into `podman` on `home` | `nixfmt --check` clean; `podman images` shows all pinned Quadlet digests cached |
| **3** | `W3-Apply` | Serial (coord) | None | Wire `flake.nix` (`quadlet-nix`, `copyparty`), `proxy.nix` log rotation, `secrets.nix` + agenix `.age` files, import `storage`/`backups`/`databases`; `nixos-rebuild test` -> `switch` | NFS mounted, PG/MariaDB active, TrueNAS `restic` dataset ready, existing k3s apps unaffected |
| **4A** | `W4A-Cut` | Serial (coord) | None | Stop k3s bots (`vm-bot`, `memogram`) & Wave 4A pods; restore Kuma MariaDB + Memos/CouchDB/cka state; import Wave 4A in `configuration.nix` + `proxy.nix`; `nixos-rebuild test` -> `switch`; update CF tunnel `up`/`copy`/`note`/`obsidian` | All 6 native units active; old k3s apps at 0 replicas |
| **4A** | `W4A-Ver` | Parallel (3 read-only) | Each other | Verify `.lan` + `*.ssamu.id` HTTP/TLS, CouchDB `_up`, `vm-bot` `/monitors`, `memogram` log (0 `409 Conflict`), Uptime Kuma 14 monitors on MariaDB | All functional checks & write tests pass |
| **4B** | `W4B-Cut` | Serial (coord) | None | Pre-sync `gowa-statics` (1.6G); stop Wave 4B pods + `route-manager`; delta sync + restore BookStack/Passbolt MariaDB; import Wave 4B & remove `route-manager` glob; `nixos-rebuild test` -> `switch`; update `gowa_*.sh` & CF tunnel `book`/`vault`/`cloud` | All 5 native/Quadlet units active; `route-manager` retired |
| **4B** | `W4B-Ver` | Parallel (3 read-only) | Each other | Verify BookStack, Passbolt `/healthcheck.json`, Gowa session + `gowa_chat_digest.sh` dry-run, Hoodik login, `cekping-agent` (`NET_RAW`) logs, `caddy validate` | All functional checks pass; 0 `route-manager` snippets left |
| **5A–C** | `W5-Cut` | Serial (coord, 3 sub-waves) | Background pre-sync `rsync` | Pre-sync `forgejo-data` (1.3G) & `nextcloud-app` (894M) before stop; cut over **5A** (Forgejo 16->17 + SSH `:2223` + `git.ssamu.id`, Perses file DB) -> **5B** (Nextcloud 34 + `nc.ssamu.id`) -> **5C** (Immich v4 Quadlet + `photos.ssamu.id` + update `immich_trash_cleanup.py`) | Each DB app passes row-count equality + write test + `.lan`/`*.ssamu.id` check before next sub-wave |
| **5** | `W5-Ver` | Parallel (3 read-only) | Each other | Verify Forgejo SSH `:2223` & HTTPS, Perses 8 dashboards, Nextcloud `occ status` + WebDAV, Immich 432K assets + trash script dry-run, and trigger full `postgresqlBackup`/`mysqlBackup`/`restic-backups-nas` run | Zero data drift; `restic snapshots` shows fresh backup on TrueNAS |
| **6** | `W6-Cut` | Serial (coord) | Pre-sync 3.1G `vmsingle` | Live pre-sync + stopped delta `rsync` 3.1G `vmsingle` -> `/var/lib/victoriametrics`; import `monitoring-{tsdb,exporters,scrape}.nix`; `nixos-rebuild test` -> `switch`; scale down k3s obs (keeping native `cgroup_exporter`) | All native monitoring units active; 19 scrape jobs UP |
| **6** | `W6-Perses` | Parallel (4 agents) | Each other | Execute [[home-monitoring-post-migration-fix-plan-2026-12-24]] Wave M2+M3: fix Perses `01`/`02`/`08`, replace `04` k8s with `04 · NixOS Services, Quadlets & Backups`, verify `03`/`05`/`06`/`07`, fire Alertmanager -> Telegram test alert | 0 `EMPTY` / 0 `ERR` across all 8 Perses dashboards; Telegram test alert received |
| **7** | `W7-Tear` | Serial (coord) | None | Zero-pod + zero-caller sweep -> `k3s-killall.sh` + `:csi-` iSCSI logout -> remove `k3s.nix` + `kwall.lan` -> `nixos-rebuild boot` + cold reboot -> verify all services & backups -> reclaim `/var/lib/rancher` after 48–72h soak | Clean reboot; `systemctl --failed` = 0; `df -h /` ~35–40G free; all `.lan` + `*.ssamu.id` + backups green |

---

## Measured baseline snapshot (storage & MetalLB VIPs)

Preserved from the 2026-12-24 read-only recon on `home`:

- **Resource footprint:** `430–1293m` CPU, `6.7–8.5 GiB` RAM used (~15.5 GiB physical + 8 GiB swapfile at 3.8G/8G used). Top pods: `immich` ~1.25 GiB, `uptime-kuma` ~0.6 GiB, `vmsingle` ~0.4 GiB, `deepseek-harness` ~0.33 GiB, `vmagent` ~0.2 GiB. Root disk 70G/98G used (24G free): `/var/lib/rancher/k3s` 24G (containerd 18G, local-path 4.8G, datastore 30M), `/nix/store` 14G, `/root` 16G, `/var/log` 1.5G.
- **NFS PVs (static, `Retain`, RWX — zero copy):** `192.168.50.10:/mnt/data/immich-upload` (82G), `/mnt/data/nextcloud` (163G), `/mnt/data/photos` (1.4T).
- **iSCSI PVs (22 total: 13 old `Retain` + 9 `truenas-iscsi` `Delete` -> patch ALL to `Retain` in `W1-A`; 21 mounted, ~11.3 GiB used):** `bookstack` (app 7.2M, db 1.2G), `copyparty` config 76K, `couchdb` 2.0M, `forgejo` (data 1.3G, db 75M), `immich` (redis 138M, `db-data-v2` 5.2G; unmounted orphans `immich-db-data` 5Gi & `immich-model-cache` 3Gi), `nextcloud` (app 894M, db 456M, redis 72K), `uptime-kuma` 171M, `dsh-workspace` 44K, `gowa` (data 132M, statics 1.6G), `hoodik` 35M, `memos` 1.4M, `passbolt` (db 155M, gpg 36K, jwt 32K). Host-side `evomem-kb` iSCSI LUN is independent of k3s (keep untouched).
- **local-path PVs (5, `Delete`, 4.8 GiB total under `/var/lib/rancher/k3s/storage`):** `vmsingle` 3.1G, `dsh-state` 1.5G, `perses-mariadb-data` 163M, `memogram-data` 8K, `kubewall-data` 8K.
- **MetalLB VIPs (pool `192.168.50.224–251`, 13 allocated):** `.239` cka-visual, `.240` gowa, `.241` bookstack, `.242` copyparty, `.243` couchdb, `.244` memos, `.245` deepseek-harness, `.246` passbolt, `.247` uptime-kuma, `.248` hoodik, `.249` forgejo (`:3500` web, `:2223` ssh), `.250` nextcloud, `.251` immich.

## Conflict-free native port & routing registry

Every migrated service gets a **unique, non-colliding port** (resolving the original plan's 3-way `:8080` collision and Caddy/Nginx `:80/:443` conflict). Services accessed by LAN clients or remote Cloudflare Tunnel bind `127.0.0.1` behind Caddy on `192.168.50.200:443` (or explicit firewall ports where non-HTTP like Forgejo SSH `:2223`).

| Service | Target Runtime | Listen Address & Port | Caddy `.lan` Vhost | Public `*.ssamu.id` (`home` tunnel `83033670`) / Notes |
|---|---|---|---|---|
| **Caddy** (existing) | `services.caddy` | `:80`, `:443`, `127.0.0.1:8099` | All `.lan` sites | TLS internal CA + native log rotation |
| **Technitium DNS** (existing) | `services.technitium-dns-server` | `:53`, `127.0.0.1:5380` | `dns.lan` | Keep as-is |
| **cka-visual** | Caddy `file_server` | (served by Caddy) | `cka.lan` | LAN only; static files under `/var/www/cka-visual` |
| **Uptime Kuma** | `services.uptime-kuma` | `127.0.0.1:3001` | `uptime.lan` | **`up.ssamu.id`** (was `.247:3001` -> `127.0.0.1:3001`); scraped by `vm-bot` |
| **Copyparty** | `copyparty.nixosModules.default` | `127.0.0.1:3923` | `copyparty.lan` | **`copy.ssamu.id`** (was `.242:3923` -> `127.0.0.1:3923`); mounts `/mnt/photos` |
| **Memos** | `services.memos` (if `>=26.11`) else `quadlet-nix` | `127.0.0.1:5230` | `note.lan` | **`note.ssamu.id`** (was `.244:5230` -> `127.0.0.1:5230`); `memogram` hits `:5230` |
| **Memogram** | `systemd.services.memogram` (`pkgs.memogram`) | outbound only | none | Telegram `@notesamu_bot` — stop k3s pod BEFORE start! |
| **vm-bot** | `systemd.services.vm-bot` (`buildNpmPackage`) | outbound only | none | Source at `/home/moo/code/projects/vm-bot`; stop k3s pod BEFORE start! |
| **CouchDB** | `services.couchdb` (if `>=3.5.3`) else `quadlet-nix` | `127.0.0.1:5984` | `couchdb.lan` (new) | **`obsidian.ssamu.id`** (was `.243:5984` -> `127.0.0.1:5984`) |
| **Gowa** | `quadlet-nix` (pinned digest) | `127.0.0.1:3002` | `gowa.lan` | LAN only; update `/root/.hermes/scripts/gowa_*.sh` (was `.240:3000`) |
| **Hoodik** | `quadlet-nix` (pinned digest) | `127.0.0.1:5443` | `hoodik.lan` (new) | **`cloud.ssamu.id`** (was `.248:80` -> `127.0.0.1:5443`) |
| **Passbolt** | `quadlet-nix` + host `services.mysql` | `127.0.0.1:8084` | `passbolt.lan` (new) | **`vault.ssamu.id`** (was `.246:80` -> `127.0.0.1:8084`); MariaDB `11.8` supported |
| **BookStack** | `services.bookstack` + `services.nginx` + `services.mysql` | `127.0.0.1:8082` (Nginx) | `bookstack.lan` | **`book.ssamu.id`** (was `.241:80` -> `127.0.0.1:8082`); add `serverAliases = [ "book.ssamu.id" ]` |
| **Nextcloud** | `services.nextcloud` (`34`/`35`) + `services.nginx` + host PG + Redis | `127.0.0.1:8081` (Nginx) | `nextcloud.lan` | **`nc.ssamu.id`** (was `.250:80` -> `127.0.0.1:8081`); add `serverAliases = [ "nc.ssamu.id" ]` & `trusted_domains` |
| **Perses** | `services.perses` (file DB!) | `127.0.0.1:8083` | `perses.lan` | LAN only; 8 dashboards declarative; queries `http://127.0.0.1:8428` |
| **Forgejo** | `services.forgejo` (`17.x`) + host PG | `127.0.0.1:3500` + `0.0.0.0:2223` (SSH) | `forgejo.lan` (new) | **`git.ssamu.id`** (was `.249:3500` -> `127.0.0.1:3500`); open TCP `2223` in firewall |
| **Immich v4** | `quadlet-nix` (`server` + `pg19-vchord` + `valkey` on private podman net) | `127.0.0.1:2283` (server), `127.0.0.1:5433` (pg19 for trash script) | `immich.lan` | **`photos.ssamu.id`** (was `.251:2283` -> `127.0.0.1:2283`); update `immich_trash_cleanup.py` |
| **cekping-agent** | `quadlet-nix` (pinned digest `sha256:7384...`) | outbound only | none | Lightweight outbound agent |
| **deepseek-harness** | **RETIRE (Phase 2)** | none | none | **Delete `ai.ssamu.id`** (was `.245:3080`) + k3s deploy/svc; reclaims 1.5G `dsh-state` |
| **VictoriaMetrics** | `services.victoriametrics` | `127.0.0.1:8428` | none (internal) | 62d retention, `/var/lib/victoriametrics` |
| **vmagent** | `services.vmagent` | `127.0.0.1:8429` | none (internal) | Static scrape configs; remoteWrite -> `http://127.0.0.1:8428/api/v1/write` |
| **vmalert** | `services.vmalert` | `127.0.0.1:8880` | none (internal) | 5 rule groups + backup-failure alert; remove OpenObserve remote-write |
| **Alertmanager** | `services.prometheus.alertmanager` | `127.0.0.1:9093` | none (internal) | Telegram receiver via agenix `EnvironmentFile`; escape `$` as `$$` |
| **Exporters** | `services.prometheus.exporters.{node,blackbox,snmp,pve}` | `127.0.0.1:9100`, `9115`, `9116`, `9221` | none (internal) | Single `pve` exporter with `px1` & `px2` modules in agenix `pve.yml` |

### Verified Cloudflare Tunnel topology (audited live via SSH + CF API, 2026-12-24)

Checked every homelab host (`home`, `nas`, `px1`, `px2`, `arm1`–`arm4`, `vpz`) over SSH plus read-only Cloudflare API (`GET /cfd_tunnel/*/configurations`):

- **`home` tunnel (`83033670-b996-49b7-8174-1032db860685`, `remote_config=True`, 4 conns):** runs **locally on `home`** via `services.cloudflared` (`tunnel.nix`). Owns **all 10 live `*.ssamu.id` app routes** (`note`, `git`, `book`, `up`, `photos`, `cloud`, `copy`, `obsidian`, `vault`, `nc`) plus 2 dead rules to remove in Phase 2 (`ai.ssamu.id -> .245:3080`, `mihon.ssamu.id -> .248:4567`) and 3 non-k3s routes untouched by this migration (`agent.ssamu.id -> 127.0.0.1:9120`, `nouride.ssamu.id -> localhost:18254`, `warp.ssamu.id -> ssh://192.168.50.200`).
  - **Key takeaway:** Because this tunnel runs **on `home` itself**, binding migrated apps strictly to **`127.0.0.1:<port>`** works cleanly for BOTH Caddy `.lan` AND public `*.ssamu.id` — no extra LAN firewall ports needed (except Forgejo SSH `:2223`)! Update each wave's origins on tunnel `83033670` via Cloudflare API (`PUT /cfd_tunnel/83033670-b996-49b7-8174-1032db860685/configurations`) as each wave cuts over.
- **`armbian` HA tunnel (`d8ad15d5-2aae-4a1b-89c9-e7a71c87d898`, 5 replicas on `px1`, `arm1`, `arm2`, `arm3`, `arm4`):** routes ONLY `ssh.ssamu.id -> 192.168.50.20`, `arm1.ssamu.id -> 192.168.50.40`, `winx.ssamu.id -> rdp://192.168.50.15:3389` — **zero k3s workloads**, completely unaffected.
- **`nas` & `px2`:** no `cloudflared` running. **`vpz` / `vpx` / `pc`:** host-specific SSH tunnels only, unaffected.

---

## Phased execution runbook (with exact commands & verification)

All commands below are **runbook templates for the migration window**, not executed during this audit. Unless noted, workstation commands run in `~/code/projects/home-nixos` (or `/tmp/opencode/home-nixos`) and host commands run via `ssh moo@home 'sudo bash -s'` (with `export KUBECONFIG=/etc/rancher/k3s/k3s.yaml`).

---

### Phase 0: Fix reboot deadlock + NixOS 26.11 upgrade (do BEFORE 2026-12-31)

**Goal:** Get onto supported NixOS 26.11 (`Zokor`, supported until 2027-06-30) and fix the `k3s-shutdown-cleanup` deadlock so reboots never hang for 240s. Do not bundle app migrations into this PR.

#### Step 0.1 — Fix `k3s-shutdown-cleanup` deadlock and bump flake to `nixos-26.11` (workstation)

```bash
cd /tmp/opencode/home-nixos
rtk git checkout -b chore/nixos-26.11-upgrade

# 1. Fix k3s-shutdown-cleanup self-stop deadlock (matches k3s*.service glob in k3s-killall.sh)
sed -i 's/systemd\.services\.k3s-shutdown-cleanup/systemd.services.kube-shutdown-cleanup/' hosts/home/k3s.nix

# 2. Bump nixpkgs branch from nixos-26.05 to nixos-26.11 (DO NOT change system.stateVersion!)
sed -i 's|nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";|nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";|' flake.nix

# 3. Refresh lock, format, check, and dry-build closure
nix flake update
nix fmt
nix flake check --show-trace
```

#### Step 0.2 — Review 26.11 breaking changes & push PR

Check the diff and confirm `system.stateVersion = "26.05"` is untouched, `checks.formatting` passes, and CI builds the `home` toplevel cleanly. Merge the PR to `main`.

#### Step 0.3 — Deploy via `nixos-rebuild boot` + reboot (host `home`)

> [!IMPORTANT]
> Use `nixos-rebuild boot` followed by a clean reboot (NOT live `switch`) for a major NixOS release upgrade (`26.05 -> 26.11`). Previous generation 81 stays in systemd-boot for instant rollback.

```bash
ssh moo@home 'sudo nixos-rebuild boot --flake github:txtsamu/home-nixos#home --refresh'
# Verify new generation was registered in systemd-boot before rebooting:
ssh moo@home 'sudo nixos-rebuild list-generations | head -5'
# Trigger clean reboot (watch from Proxmox px1 or poll SSH; should return in ~30-60s, NOT hang 240s):
ssh moo@home 'sudo systemctl reboot'
```

#### Step 0.4 — Verify Phase 0 (host `home`)

```bash
ssh moo@home '
  set -e
  nixos-version
  uptime
  systemctl is-system-running
  systemctl --failed
  sudo k3s kubectl get nodes -o wide
  sudo k3s kubectl get pods -A --field-selector=status.phase!=Running
  ls -la /run/agenix
  for h in nextcloud.lan immich.lan uptime.lan bookstack.lan copyparty.lan perses.lan dns.lan note.lan; do
    printf "%-18s %s\n" "$h" "$(curl -sk -o /dev/null -w "%{http_code}" https://$h/)"
  done
'
```

**Pass criteria:** `nixos-version` starts with `26.11`; `systemctl is-system-running` = `running`; `0 loaded units listed` failed; all active k3s pods Running; all `.lan` sites respond; clean shutdown recorded in `last -x | head -5` (no hard stop).

**Phase 0 Rollback:** Select generation `81` in Proxmox console (`systemd-boot`) or run `sudo nix-env --switch-generation 81 -p /nix/var/nix/profiles/system && sudo /nix/var/nix/profiles/system/bin/switch-to-configuration boot && sudo systemctl reboot`.

---

### Phase 1: Parallel audit, `Retain` PV guard, full exports/DB dumps, then ZFS snapshots

#### Wave 1A — Run 4 subagents in parallel

##### Task `W1-A`: Patch ALL 22 iSCSI PVs to `Retain` + full k3s/Helm/PV export

```bash
ssh moo@home 'sudo bash -se' <<'EOF'
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
BACKUP_DIR=/var/backups/k3s-migration-20261224
install -d -m 0700 "$BACKUP_DIR"

# 1. CRITICAL DATA-LOSS GUARD: patch EVERY PV with Delete policy to Retain
for pv in $(kubectl get pv -o jsonpath='{range .items[?(@.spec.persistentVolumeReclaimPolicy=="Delete")]}{.metadata.name}{"\n"}{end}'); do
  echo "Patching PV $pv -> Retain"
  kubectl patch pv "$pv" -p '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}'
done
kubectl get pv -o custom-columns=NAME:.metadata.name,CLAIM:.spec.claimRef.name,POLICY:.spec.persistentVolumeReclaimPolicy,SC:.spec.storageClassName \
  | tee "$BACKUP_DIR/pv-reclaim-audit.txt"

# 2. Export all cluster objects (contains raw Secrets -> mode 0600 root-only!)
umask 077
kubectl get all,configmap,secret,pvc,pv,ingress,sa,role,rolebinding,networkpolicy -A -o yaml > "$BACKUP_DIR/k3s-export-20261224.yaml"
kubectl get crd -o yaml > "$BACKUP_DIR/k3s-crds-20261224.yaml"

# 3. Export all Helm releases & values
mkdir -p "$BACKUP_DIR/helm"
helm list -A -o json > "$BACKUP_DIR/helm/releases.json"
helm list -A --short | while read -r rel; do
  ns=$(helm list -A | awk -v r="$rel" '$1==r {print $2; exit}')
  helm get values -n "$ns" "$rel" -a > "$BACKUP_DIR/helm/${ns}_${rel}-values.yaml"
done

# 4. Record PV -> IQN -> block device mapping & archive manifests
iscsiadm -m session -P 3 > "$BACKUP_DIR/iscsi-sessions.txt" 2>&1 || true
lsblk -f > "$BACKUP_DIR/lsblk.txt"
tar czf "$BACKUP_DIR/k8s-manifests-and-routes.tgz" /root/k8s-manifests /var/lib/route-manager 2>/dev/null || true
chmod 0600 "$BACKUP_DIR"/* 2>/dev/null || true
ls -lh "$BACKUP_DIR"
EOF
```

##### Task `W1-B`: External reference & caller audit (read-only)

```bash
ssh moo@home 'sudo bash -se' <<'EOF'
OUT=/var/backups/k3s-migration-20261224/external-refs-audit.txt
mkdir -p "$(dirname "$OUT")"
{
  echo "=== 1. Hermes scripts & config referencing k3s/VIPs/kubectl ==="
  grep -rnE 'kubectl|192\.168\.50\.2[345][0-9]|10\.43\.|\.svc\.cluster\.local' /root/.hermes/ /opt/ /srv/ 2>/dev/null || true

  echo "=== 2. Active systemd units & timers referencing k3s/VIPs ==="
  grep -rnE 'kubectl|192\.168\.50\.2[345][0-9]|10\.43\.' /etc/systemd/system/ 2>/dev/null || true

  echo "=== 3. Active MetalLB Services & Ports ==="
  KUBECONFIG=/etc/rancher/k3s/k3s.yaml kubectl get svc -A -o wide

  echo "=== 4. Uptime Kuma monitors pointing at k3s VIPs/ClusterIPs ==="
  KUBECONFIG=/etc/rancher/k3s/k3s.yaml kubectl -n homelab exec deploy/uptime-kuma -- \
    sh -c 'node -e "const fs=require(\"fs\"); console.log(\"check sqlite monitor URLs during dump\")"' 2>/dev/null || true

  echo "=== 5. Live Technitium lan zone records ==="
  dig +short @127.0.0.1 AXFR lan 2>/dev/null || ls -la /var/lib/technitium-dns-server/zones/ 2>/dev/null || true
} | tee "$OUT"
EOF
```

Also audit Cloudflare Tunnel `*.ssamu.id` ingress rules (via Cloudflare dashboard or API token from workstation) and record which `*.ssamu.id` hostnames point to `192.168.50.239`–`.251`, and which host runs their `cloudflared` daemon (so we know whether migrated apps must bind `192.168.50.200` / go through Caddy or `127.0.0.1`).

##### Task `W1-C`: Parallel logical dumps of ALL databases + integrity verification

```bash
ssh moo@home 'sudo bash -se' <<'EOF'
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
DUMP_DIR=/var/backups/k3s-migration-20261224/db-dumps
install -d -m 0700 "$DUMP_DIR"
umask 077

# Run independent DB dumps concurrently, then wait & check every exit code
pids=()

# 1. Forgejo PostgreSQL
(kubectl -n homelab exec deploy/forgejo-db -- sh -c 'pg_dump -U "$POSTGRES_USER" -d "${POSTGRES_DB:-forgejo}" -Fc' \
  > "$DUMP_DIR/forgejo.pg.dump") & pids+=($!)

# 2. Nextcloud PostgreSQL
(kubectl -n homelab exec deploy/nextcloud-postgres -- sh -c 'pg_dump -U "$POSTGRES_USER" -d "${POSTGRES_DB:-nextcloud}" -Fc' \
  > "$DUMP_DIR/nextcloud.pg.dump") & pids+=($!)

# 3. Immich PostgreSQL 19 (plain sql.gz matching official restore format + custom dump)
(kubectl -n homelab exec deploy/immich -c postgres -- \
  pg_dump --clean --if-exists --dbname=immich --username=postgres \
  | gzip > "$DUMP_DIR/immich.pg19.sql.gz") & pids+=($!)

# 4. BookStack MariaDB
(kubectl -n homelab exec deploy/bookstack-db -- sh -c 'mariadb-dump -u root -p"$MYSQL_ROOT_PASSWORD" --single-transaction --routines --triggers "${MYSQL_DATABASE:-bookstack}"' \
  | gzip > "$DUMP_DIR/bookstack.mariadb.sql.gz") & pids+=($!)

# 5. Passbolt MariaDB
(kubectl -n homelab exec deploy/passbolt-db -- sh -c 'mariadb-dump -u root -p"$MYSQL_ROOT_PASSWORD" --single-transaction --routines --triggers "${MYSQL_DATABASE:-passbolt}"' \
  | gzip > "$DUMP_DIR/passbolt.mariadb.sql.gz") & pids+=($!)

# 6. Perses MariaDB + JSON dashboard export via API
(kubectl -n homelab exec deploy/perses-mariadb -- sh -c 'mariadb-dump -u root -p"$MYSQL_ROOT_PASSWORD" --single-transaction "${MYSQL_DATABASE:-perses}"' \
  | gzip > "$DUMP_DIR/perses.mariadb.sql.gz" \
  && curl -fsS http://10.43.155.107:8080/api/v1/dashboards > "$DUMP_DIR/perses-dashboards.json" \
  && curl -fsS http://10.43.155.107:8080/api/v1/datasources > "$DUMP_DIR/perses-datasources.json" \
  && curl -fsS http://10.43.155.107:8080/api/v1/projects > "$DUMP_DIR/perses-projects.json") & pids+=($!)

# 7. Memos SQLite + Uptime Kuma embedded MariaDB (NOTE: Kuma uses embedded MariaDB `kuma`, NOT SQLite — kuma.db is 0 bytes!)
(kubectl -n homelab exec deploy/memos -- sh -c 'tar czf - -C /var/opt/memos .' > "$DUMP_DIR/memos-data.tgz") & pids+=($!)
(kubectl -n homelab exec deploy/uptime-kuma -- sh -c 'mariadb-dump -S /app/data/run/mariadb.sock --single-transaction kuma' \
  | gzip > "$DUMP_DIR/uptime-kuma.mariadb.sql.gz") & pids+=($!)

fail=0
for pid in "${pids[@]}"; do wait "$pid" || fail=1; done
[ "$fail" -eq 0 ] || { echo "ONE OR MORE DUMPS FAILED" >&2; exit 1; }

# Verify archive integrity & record checksums
for f in "$DUMP_DIR"/*.gz "$DUMP_DIR"/*.tgz; do gzip -t "$f"; done
sha256sum "$DUMP_DIR"/* | tee "$DUMP_DIR/SHA256SUMS"
ls -lh "$DUMP_DIR"
EOF
```

*(Note: verify actual Deployment names `nextcloud-postgres`, `bookstack-db`, `passbolt-db`, `perses-mariadb` against `kubectl -n homelab get deploy` on `home` if any differ slightly.)*

##### Task `W1-D`: Lock NixOS 26.11 package versions & record pinned container digests (read-only)

```bash
ssh moo@home 'sudo bash -se' <<'EOF'
# 1. Inspect exact package versions in our pinned nixos-26.11 flake
for pkg in forgejo forgejo-lts nextcloud33 nextcloud34 nextcloud35 immich bookstack couchdb copyparty memos memogram perses uptime-kuma victoriametrics prometheus-alertmanager prometheus-node-exporter prometheus-blackbox-exporter prometheus-snmp-exporter prometheus-pve-exporter; do
  ver=$(nix eval --raw "github:txtsamu/home-nixos#nixosConfigurations.home.pkgs.${pkg}.version" 2>/dev/null || echo "N/A")
  printf "%-30s %s\n" "$pkg" "$ver"
done

# 2. Record exact live image digests for every container-only workload
echo "=== Live container image digests ==="
KUBECONFIG=/etc/rancher/k3s/k3s.yaml kubectl -n homelab get pods -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{range .status.containerStatuses[*]}  {.name}: {.image} -> {.imageID}{"\n"}{end}{end}'
EOF
```

#### Sync Gate 1 -> Wave 1B (Serial): TrueNAS ZFS snapshots (ONLY AFTER `W1-C` completes!)

```bash
TS=pre-k3s-migration-20261224
ssh -o BatchMode=yes moo@192.168.50.10 "
  sudo -n zfs snapshot data/photos@${TS} &&
  sudo -n zfs snapshot data/immich-upload@${TS} &&
  sudo -n zfs snapshot data/nextcloud@${TS} &&
  sudo -n zfs snapshot -r data/k8s-warp-iscsi@${TS} &&
  sudo -n zfs list -t snapshot -o name,creation | grep ${TS}
"
```

**Pass criteria:** All 4 dataset/recursive snapshots listed; 0 PVs have `reclaimPolicy: Delete`; every dump passes `gzip -t` and checksum verification.

---

### Phase 2: Dead workloads, OpenObserve removal & disk reclaim (parallel)

Reclaiming ~3.5–4 GiB now gives comfortable headroom (~28 GiB free on `/`) for all native `/var/lib/<service>` state before k3s is removed.

#### Task `W2-A`: Clean dead k3s workloads & stale DNS records

```bash
ssh moo@home 'sudo bash -se' <<'EOF'
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

# 1. Remove dead scaled-0 apps + retired deepseek-harness (confirmed 2026-12-24)
for d in crawl4ai searxng suwayomi deepseek-harness; do
  kubectl -n homelab delete deploy,svc "$d" --ignore-not-found
done
kubectl -n homelab delete secret crawl4ai-env searxng-settings suwayomi-env ghcr-pull-secret --ignore-not-found
kubectl -n homelab delete configmap kuma-tool --ignore-not-found

# 2. Remove zero-replica old ReplicaSets in homelab
kubectl -n homelab get rs -o jsonpath='{range .items[?(@.spec.replicas==0)]}{.metadata.name}{"\n"}{end}' \
  | xargs -r kubectl -n homelab delete rs

# 3. Uninstall unused cert-manager (confirmed 0 Issuers/Certificates/Ingress)
helm uninstall -n cert-manager cert-manager || true
EOF
```

Also remove stale Technitium A records (`mihon`, `bastion`, `grafana`, `jellyfin`, `openwebui`, `syncyomi`) via Technitium web UI (`https://dns.lan`) or API, and delete the two dead rules (`ai.ssamu.id`, `mihon.ssamu.id`) from Cloudflare Tunnel `83033670` (keep `dsh-state` archived in `/var/lib/rancher/k3s/storage` until Phase 7 reclaim).

#### Task `W2-B`: Remove dead NixOS modules (`observability.nix`, `scheduled-jobs.nix`), `mihon.lan`, move age recovery key off-host, and reclaim caches/GC roots

1. Move `/root/age-recovery-key.txt` off `home` to `moo@fedora` (`0600`) and shred the copy on `home` (confirmed 2026-12-24):
   ```bash
   # Run from moo@fedora:
   install -d -m 0700 /home/moo/.config/agenix
   ssh moo@home 'sudo cat /root/age-recovery-key.txt' > /home/moo/.config/agenix/home-recovery-key.txt
   chmod 0600 /home/moo/.config/agenix/home-recovery-key.txt
   # Verify non-empty key matches public recipient age1ttah86... before deleting on home:
   age-keygen -y /home/moo/.config/agenix/home-recovery-key.txt
   ssh moo@home 'sudo shred -u /root/age-recovery-key.txt'
   ```
2. In `home-nixos` PR `chore/cleanup-dead-modules`:
   - Remove `./observability.nix` import from `hosts/home/configuration.nix` and delete `hosts/home/observability.nix` (OpenObserve `192.168.50.230:5080` was deliberately removed 2026-12-09).
   - Delete commented-out `hosts/home/scheduled-jobs.nix` and `hosts/home/tg-notify.py`.
   - Remove `"mihon.lan"` from `hosts/home/proxy.nix`.
   - Merge and deploy: `ssh moo@home 'sudo nixos-rebuild switch --flake github:txtsamu/home-nixos#home --refresh'`
3. Reclaim dead host files, stale GC roots, and regenerable caches:

```bash
ssh moo@home 'sudo bash -se' <<'EOF'
# Remove dead OpenObserve host env + Checkmk leftovers + removed-site Caddy logs
rm -rf /var/lib/otelcol-o2 /var/lib/check_mk_agent /var/lib/cmk-agent /var/log/check_mk_agent
rm -f /var/log/caddy/access-{rancher,monitor,bastion,grafana,jellyfin,openwebui}.lan.log

# Remove stale GC roots & regenerable caches (~3.5 GiB reclaim)
rm -f /home/moo/result /root/result /root/gc-roots/hermes-python
rm -rf /root/.hermes/cache /root/.cache /home/moo/.cache
nix-collect-garbage -d

# Verify free disk space (target: >= 27 GiB free)
df -h /
systemctl --failed
EOF
```

*(Security hygiene check during Phase 2: move `/root/age-recovery-key.txt` off-host or rotate/rekey if unintended; rotate credentials leaked in `vmalert` OpenObserve args and `suwayomi-env`.)*

---

### Phase 3: Host plumbing (parallel authoring -> single batched rebuild)

#### Parallel Authoring (3 subagents in separate `home-nixos` git worktrees)

##### Task `W3-A`: `hosts/home/storage.nix` + `hosts/home/backups.nix`

- **`hosts/home/storage.nix`**:
  - Move `boot.supportedFilesystems = [ "nfs" ];` and `services.rpcbind.enable = true;` out of `k3s.nix` into `storage.nix` (so removing `k3s.nix` in Phase 7 never breaks NFS!).
  - Move `/mnt/photos` from `tiktok-bot.nix` into `storage.nix`, and add `/mnt/immich-upload` and `/mnt/nextcloud`:
    ```nix
    fileSystems = let
      nfsOpts = [ "_netdev" "nofail" "x-systemd.automount" "x-systemd.idle-timeout=0" ];
    in {
      "/mnt/photos" = { device = "192.168.50.10:/mnt/data/photos"; fsType = "nfs4"; options = nfsOpts; };
      "/mnt/immich-upload" = { device = "192.168.50.10:/mnt/data/immich-upload"; fsType = "nfs4"; options = nfsOpts; };
      "/mnt/nextcloud" = { device = "192.168.50.10:/mnt/data/nextcloud"; fsType = "nfs4"; options = nfsOpts; };
    };
    ```
- **`hosts/home/backups.nix`** (delivers **zero-data-loss** goal natively; **SFTP recommended over NFS**):
  - **Why SFTP (`sftp:moo@192.168.50.10:/mnt/data/backups/home-restic`) over a permanent NFS mount:** (1) backup repo is NOT permanently mounted read-write on `home` (protects against local `rm -rf` or compromised service wiping backups); (2) zero boot/automount fragility or NFS export upkeep; (3) easily saturates 1GbE on `home`'s 8 vCPUs; (4) pairing with a dedicated TrueNAS ZFS dataset (`data/backups/home-restic`) + scheduled TrueNAS ZFS snapshots gives immutable rollback protection even against accidental `restic forget --prune`.
  - Create dataset on TrueNAS once: `ssh moo@nas 'sudo zfs create -p data/backups/home-restic && sudo chown moo:moo /mnt/data/backups/home-restic'` and configure a dedicated SSH key in agenix (`restic-ssh-key.age`).
  - `services.postgresqlBackup`: `enable = true; backupAll = false; databases = [ "forgejo" "nextcloud" ]; location = "/var/backups/postgresql"; startAt = "*-*-* 02:30:00";`
  - `services.mysqlBackup`: `enable = true; singleTransaction = true; databases = [ "bookstack" "passbolt" "kuma" ]; location = "/var/backups/mysql"; startAt = "*-*-* 02:45:00";`
  - `systemd.services.sqlite-backup` + timer (`02:50:00`): runs `sqlite3 <db> ".backup '/var/backups/sqlite/<app>.db'"` cleanly for `memos` and `gowa` (never raw-copies live WAL SQLite files; Uptime Kuma uses MariaDB `kuma` above).
  - `services.restic.backups.nas`: runs at `03:15:00` (after all DB dumps finish!), backs up `/var/backups`, `/var/lib/{forgejo,nextcloud,bookstack,couchdb,uptime-kuma,memos,memogram,passbolt,gowa,hoodik,victoriametrics,technitium-dns-server}`, `/opt/tiktok-bot`, `/root/.hermes` to `sftp:moo@192.168.50.10:/mnt/data/backups/home-restic`, with `passwordFile = config.age.secrets.restic-password.path`, `extraOptions = [ "sftp.command='ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -i ${config.age.secrets.restic-ssh-key.path} moo@192.168.50.10 -s sftp'" ]`, `initialize = true`, `pruneOpts = [ "--keep-daily 14" "--keep-weekly 8" "--keep-monthly 6" ]`, `checkOpts = [ "--read-data-subset=5%" ]`.

##### Task `W3-B`: Flake inputs (`quadlet-nix`, `copyparty`) + `hosts/home/databases.nix`

- Add flake inputs with `.inputs.nixpkgs.follows = "nixpkgs"`:
  - `quadlet-nix.url = "github:SEIAROTg/quadlet-nix";`
  - `copyparty.url = "github:9001/copyparty";`
  - Enable `virtualisation.podman = { enable = true; autoPrune.enable = true; defaultNetwork.settings.dns_enabled = true; };` and `virtualisation.quadlet.enable = true;`.
- Create **`hosts/home/databases.nix`**:
  - `services.postgresql`: `enable = true; package = pkgs.postgresql_16;` (explicitly pinned so future NixOS upgrades never auto-jump major PG versions unexpectedly; set `ensureDatabases` / `ensureUsers` as Wave 5 apps land).
  - `services.mysql`: `enable = true; package = pkgs.mariadb;` (MariaDB 11.8 for BookStack + Passbolt).
  - `services.nginx`: bind strictly to `127.0.0.1` (`defaultHTTPListenPort = 8081; defaultListenAddresses = [ "127.0.0.1" ];`) so Nginx NEVER touches `:80` or `:443` when Nextcloud/BookStack enable it.

##### Task `W3-C`: `proxy.nix` log rotation + agenix secrets bootstrap

- Update `hosts/home/proxy.nix` generator so every virtualHost gets bounded native Caddy access logs:
  ```nix
  log {
    output file /var/log/caddy/access-${name}.log {
      roll_size 10MB
      roll_keep 5
      roll_keep_days 14
    }
  }
  ```
- Create purpose-built agenix secrets under `secrets/*.age` (using the live `home` + `recovery` recipients in `secrets/secrets.nix`, never dumping raw k8s Secret YAML into git):
  ```bash
  # Example pattern (run on a host with recovery key or as root on home with /etc/ssh/ssh_host_ed25519_key):
  nix run github:ryantm/agenix -- -e secrets/restic-password.age -i /etc/ssh/ssh_host_ed25519_key
  ```
  Secrets to create for Waves 3–6: `restic-password`, `vm-bot-env`, `memogram-env`, `couchdb-admin-ini`, `bookstack-env`, `passbolt-env`, `gowa-env`, `hoodik-env`, `forgejo-db-pass`, `nextcloud-db-pass`, `immich-env`, `alertmanager-env`, `pve-exporter-yml`, `snmp-exporter-yml`.

#### Coordinator Apply & Verify (Phase 3)

```bash
# On workstation: merge W3-A/B/C, validate formatting & eval
nix fmt && nix flake check --show-trace
rtk git push origin main

# On home: TEST first (auto-reverts on reboot if network/mounts fail!), then SWITCH
ssh moo@home 'sudo nixos-rebuild test --flake github:txtsamu/home-nixos#home --refresh'
ssh moo@home '
  set -e
  caddy validate --config /etc/caddy/caddy_config
  systemctl is-active caddy postgresql mysql podman.socket
  ls -ld /mnt/photos /mnt/immich-upload /mnt/nextcloud
  ss -tlnp | grep -E ":80 |:443 |:5432 |:3306 "
'
ssh moo@home 'sudo nixos-rebuild switch --flake github:txtsamu/home-nixos#home --refresh'
```

**Pass criteria:** Caddy binds `:80/:443`; PostgreSQL & MariaDB bound to `127.0.0.1`/Unix sockets only; all 3 NFS mounts readable; existing k3s apps still reachable through Caddy.

---

### Phase 4: Simple apps (12 apps in 2 parallelized waves — 2 rebuilds total)

#### Wave 4A: `cka-visual`, `uptime-kuma`, `vm-bot`, `copyparty`, `couchdb`, `memos` + `memogram`

1. **Parallel Authoring (6 git worktrees, zero shared file conflicts):**
   - `hosts/home/apps/cka-visual.nix`: static files served directly by Caddy `file_server` for `cka.lan`.
   - `hosts/home/apps/uptime-kuma.nix`: `services.uptime-kuma` on `127.0.0.1:3001`, configured for host MariaDB (`UPTIME_KUMA_DB_TYPE=mariadb`, DB `kuma` in `services.mysql` — live Kuma uses embedded MariaDB, NOT SQLite!).
   - `hosts/home/apps/vm-bot.nix`: `pkgs.buildNpmPackage` from `vm-bot` repo (or pinned flake input/tarball), `EnvironmentFile = config.age.secrets.vm-bot-env.path`, `KUMA_METRICS_URL=http://127.0.0.1:3001/metrics`, `KUMA_UI_URL=https://uptime.lan`, hardened systemd unit (`DynamicUser`, `ProtectSystem=strict`, `MemoryMax=128M`).
   - `hosts/home/apps/copyparty.nix`: `services.copyparty` via upstream flake on `127.0.0.1:3923`, mounting `/mnt/photos` with `RequiresMountsFor = "/mnt/photos"`.
   - `hosts/home/apps/couchdb.nix`: `services.couchdb` (if 26.11 version `>= 3.5.3`; else `quadlet-nix` pinned `couchdb:3.5.3@sha256:...`), `extraConfigFiles = [ config.age.secrets.couchdb-admin-ini.path ]`, bound to `127.0.0.1:5984`.
   - `hosts/home/apps/memos.nix`: if 26.11 `memos >= 26.11.0`, use `services.memos` on `127.0.0.1:5230` (do NOT enable buggy `openFirewall` option); otherwise use `quadlet-nix` pinned to `docker.io/neosmemo/memos:26.11.0@sha256:...` with `/var/lib/memos:/var/opt/memos`. Plus `systemd.services.memogram` using `pkgs.memogram` (pointing `SERVER_ADDR=http://127.0.0.1:5230`, `DATA=/var/lib/memogram/data.txt`, `EnvironmentFile = config.age.secrets.memogram-env.path`).

2. **Serial Coordinator Cutover (Wave 4A):**
   ```bash
   ssh moo@home 'sudo bash -se' <<'EOF'
   export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

   # 1. Stop Telegram bots & stateful writers BEFORE copying final state (prevents 409 Conflict & SQLite corruption)
   for d in vm-bot memogram uptime-kuma memos couchdb copyparty cka-visual; do
     kubectl -n homelab scale deploy/"$d" --replicas=0
   done
   for d in vm-bot memogram uptime-kuma memos couchdb copyparty cka-visual; do
     kubectl -n homelab wait --for=delete pod -l app="$d" --timeout=120s 2>/dev/null || true
   done
   kubectl -n homelab wait --for=delete pod -l app.kubernetes.io/name=vm-bot --timeout=120s 2>/dev/null || true

   # 2. Extract cka-visual ConfigMap, copy final state from Phase 1 dumps or paused PVC mount into /var/lib/<app>
   install -d -m 0755 /var/www/cka-visual
   kubectl -n homelab get cm cka-visual -o json | jq -r '.data | to_entries[] | "\(.key)\t\(.value)"' \
     | while IFS=$'\t' read -r k v; do printf '%s' "$v" > "/var/www/cka-visual/$k"; done

   # Restore Uptime Kuma (MariaDB `kuma` DB!) & Memos SQLite from consistent dumps
   install -d -m 0750 /var/lib/uptime-kuma /var/lib/memos /var/lib/memogram /var/lib/couchdb
   zcat /var/backups/k3s-migration-20261224/db-dumps/uptime-kuma.mariadb.sql.gz | mariadb kuma
   tar xzf /var/backups/k3s-migration-20261224/db-dumps/memos-data.tgz -C /var/lib/memos
   # Copy memogram-data from local-path PVC directly (8K):
   MEMOGRAM_SRC=$(find /var/lib/rancher/k3s/storage -maxdepth 1 -type d -name '*memogram-data*' | head -1)
   [ -n "$MEMOGRAM_SRC" ] && cp -a "$MEMOGRAM_SRC"/. /var/lib/memogram/
   EOF

   # 3. Coordinator merges Wave 4A imports + Caddy upstreams in proxy.nix, pushes, tests & switches
   ssh moo@home 'sudo nixos-rebuild test --flake github:txtsamu/home-nixos#home --refresh'
   # Verify ownership of /var/lib/{uptime-kuma,memos,memogram,couchdb} matches NixOS service users, restart if needed
   ssh moo@home 'sudo nixos-rebuild switch --flake github:txtsamu/home-nixos#home --refresh'
   ```
   *(For CouchDB, copy `/opt/couchdb/data` out of its iSCSI PVC before scaling down or via a short-lived read-only helper pod before `nixos-rebuild test`. Update Cloudflare Tunnel `83033670` origins for Wave 4A: `up.ssamu.id -> 127.0.0.1:3001`, `copy.ssamu.id -> 127.0.0.1:3923`, `note.ssamu.id -> 127.0.0.1:5230`, `obsidian.ssamu.id -> 127.0.0.1:5984`.)*

3. **Parallel Verification (Wave 4A — 3 read-only subagents):**
   - **Agent V4A-1 (HTTP/TLS):** `curl -skI https://{cka,uptime,copyparty,note,couchdb}.lan/` all 200/302; `curl -fsS http://127.0.0.1:5984/_up` returns `{"status":"ok"}`.
   - **Agent V4A-2 (Bots & Logs):** `journalctl -u vm-bot -u memogram --since "5 min ago"` shows zero `409 Conflict` and `Memogram started` / `vm-bot` connected; test `/monitors` in Telegram.
   - **Agent V4A-3 (Data & Resources):** Confirm Uptime Kuma monitor count matches pre-migration; create & delete a test memo via `note.lan`; verify `copyparty.lan` lists `/mnt/photos`; check `systemctl --failed` = 0.

#### Wave 4B: `bookstack`, `passbolt`, `gowa`, `hoodik`, `cekping-agent` (+ retire `route-manager`)

1. **Parallel Authoring (5 git worktrees):**
   - `hosts/home/apps/bookstack.nix`: `services.bookstack` with `services.mysql` DB `bookstack`, `hostname = "bookstack.lan"`, Nginx vhost bound strictly to `127.0.0.1:8082` with `serverAliases = [ "book.ssamu.id" ]`, `APP_KEY_FILE` & `DB_PASSWORD_FILE` from agenix (preserve live `APP_URL` value from k8s secret/env!).
   - `hosts/home/apps/passbolt.nix`: `quadlet-nix` container pinned to `passbolt/passbolt:5.17.0-1-ce@sha256:...` bound to `127.0.0.1:8084`, talking to host MariaDB `11.8` (`services.mysql` DB `passbolt`) or dedicated Quadlet MariaDB container, bind-mounting `/var/lib/passbolt/{gpg,jwt}`.
   - `hosts/home/apps/gowa.nix`: `quadlet-nix` container pinned to `go-whatsapp-web-multidevice:v9.8.0@sha256:...` on `127.0.0.1:3002`, bind-mounting `/var/lib/gowa/{data,statics}`.
   - `hosts/home/apps/hoodik.nix`: `quadlet-nix` container pinned to `hudik/hoodik:v2.6.1@sha256:...` on `127.0.0.1:5443`, bind-mounting `/var/lib/hoodik`.
   - `hosts/home/apps/cekping-agent.nix`: `quadlet-nix` container pinned to live digest `sha256:7384...` with `Network=host`, `AddCapability=NET_RAW` (required for ICMP ping checks!), and `EnvironmentFile = config.age.secrets.cekping-env.path`.
   - Remove `route.lan`, `import /var/lib/route-manager/*.caddy`, and `caddy-routes-reload.{path,service}` from `proxy.nix` once `cka.lan`, `gowa.lan`, `note.lan` are all static in `proxy.nix`.

2. **Serial Coordinator Cutover (Wave 4B):**
   - Scale k3s `bookstack-app`, `passbolt`, `gowa`, `hoodik`, `cekping-agent`, `route-manager` to `0` (`kubectl wait --for=delete`).
   - Copy files from paused PVCs (via single read-only helper pod or temporary iSCSI mount) into `/var/lib/{bookstack,passbolt,gowa,hoodik}`.
   - Restore `bookstack.mariadb.sql.gz` and `passbolt.mariadb.sql.gz` into host MariaDB (`zcat ... | sudo mariadb bookstack`).
   - Deploy via `nixos-rebuild test` -> verify -> `nixos-rebuild switch`.
   - **Update external callers & Cloudflare Tunnel `83033670`:** update `/root/.hermes/scripts/gowa_chat_digest.sh` and `gowa_archive.sh` from `192.168.50.240:3000` -> `http://127.0.0.1:3002`, and update tunnel `83033670` origins: `book.ssamu.id -> 127.0.0.1:8082`, `vault.ssamu.id -> 127.0.0.1:8084`, `cloud.ssamu.id -> 127.0.0.1:5443`.

3. **Parallel Verification (Wave 4B — 3 read-only subagents):**
   - **Agent V4B-1:** `curl -skI https://{bookstack,gowa,passbolt,hoodik}.lan/`; Passbolt `curl -fsS http://127.0.0.1:8084/healthcheck.json` all green.
   - **Agent V4B-2:** Confirm Gowa WhatsApp device session stays logged in (no QR re-pair needed) + dry-run `gowa_chat_digest.sh`; confirm `cekping-agent` logs healthy heartbeats.
   - **Agent V4B-3:** Confirm BookStack uploads/images load and login works; confirm Hoodik encrypted vault loads; confirm `route-manager` unit/glob removed cleanly and `caddy validate` succeeds.

---

### Phase 5: Database-coupled apps (parallel authoring, 3 serial sub-waves)

Author all 4 modules in **parallel git worktrees** first (`hosts/home/apps/{forgejo,perses,nextcloud,immich}.nix`), run `nix flake check`, then cut over in 3 isolated sub-waves so blast radius stays minimal:

#### Sub-wave 5A: Forgejo (`16.0.7 -> 17.x`) + Perses (file DB)

- **Forgejo:**
  - `services.forgejo = { enable = true; package = pkgs.forgejo; stateDir = "/var/lib/forgejo"; database = { type = "postgres"; createDatabase = true; }; settings.server = { HTTP_ADDR = "127.0.0.1"; HTTP_PORT = 3500; START_SSH_SERVER = true; SSH_PORT = 2223; DOMAIN = "git.ssamu.id"; ROOT_URL = "https://git.ssamu.id/"; }; };`
  - Open TCP `2223` in `networking.firewall.allowedTCPPorts`.
  - Scale k3s `forgejo-app` to `0`, take a fresh `pg_dump -Fc`, copy `forgejo-data` (1.3G: git repos, avatars, attachments, `app.ini` secrets like `SECRET_KEY` and `INTERNAL_TOKEN`!) into `/var/lib/forgejo`, restore `pg_dump` into host PG `forgejo` DB (`sudo -u postgres pg_restore -d forgejo --clean --if-exists`), run `nixos-rebuild test` -> `switch`.
  - Update Cloudflare Tunnel `git.ssamu.id` origin from `192.168.50.249:3500` -> `http://127.0.0.1:3500` (or `https://forgejo.lan`).
  - **Verify:** `journalctl -u forgejo` shows clean 16 -> 17 migration; `curl -fsS http://127.0.0.1:3500/api/v1/version`; test `git ls-remote ssh://git@192.168.50.200:2223/samu/diskos.git` and pull-mirror sync; verify repo row count matches pre-migration.

- **Perses (file DB — 100% declarative!):**
  - `services.perses = { enable = true; listenAddress = "127.0.0.1"; port = 8083; settings.database.file = { folder = "/var/lib/perses/data"; extension = "json"; }; };`
  - Import the exported `perses-projects.json`, `perses-datasources.json`, and `perses-dashboards.json` (8 dashboards / 383 panels) via Perses API (temporarily pointing datasource at `http://192.168.50.200` / `vmsingle` until Phase 6, then `http://127.0.0.1:8428`), repoint `perses.lan -> 127.0.0.1:8083`, scale k3s `perses` & `perses-mariadb` to `0`.
  - **Verify:** All 8 dashboards open on `https://perses.lan` with live graphs.

#### Sub-wave 5B: Nextcloud (`34.0.5` -> native `nextcloud34` or `nextcloud35`)

- **Nextcloud:**
  - Use `services.nextcloud.package = pkgs.nextcloud34;` (exact major match; bump to `nextcloud35` later as its own change!).
  - Point `datadir = "/mnt/nextcloud";`, `home = "/var/lib/nextcloud";`, `database.createLocally = false;` (or pre-create DB/user cleanly and restore dump BEFORE starting `nextcloud-setup.service`!), `configureRedis = true;`, `config.trustedProxies = [ "127.0.0.1" "::1" ];`.
  - Bind `services.nginx.virtualHosts."nextcloud.lan" = { listen = [ { addr = "127.0.0.1"; port = 8081; } ]; serverAliases = [ "nc.ssamu.id" ]; };`, include both `nextcloud.lan` and `nc.ssamu.id` in `trusted_domains`, repoint Caddy `nextcloud.lan -> 127.0.0.1:8081`, and update tunnel `83033670` `nc.ssamu.id -> http://127.0.0.1:8081`.
  - **CRITICAL:** Preserve `passwordsalt`, `secret`, and `instanceid` from live `config/config.php`! Do NOT let `maintenance:install` wipe or overwrite `config.php`.
  - Scale k3s `nextcloud` to `0`, take fresh `pg_dump -Fc`, restore into host PG `nextcloud` DB, copy app/config metadata (894M `nextcloud-app-data`) preserving ownership (`nextcloud:nextcloud`), run `nixos-rebuild test` -> `switch`, then run `sudo nextcloud-occ upgrade` if prompted and `sudo nextcloud-occ status`.
  - **Verify:** `sudo nextcloud-occ status` (`installed: true`, `maintenance: false`); WebDAV upload/delete test; check `https://nextcloud.lan` + `*.ssamu.id` if exposed.

#### Sub-wave 5C: Immich v4 (`quadlet-nix` isolated stack)

- **Why `quadlet-nix` instead of `services.immich`:** Live Immich is `v4.0.0` on `postgres:19-vectorchord1.5.0` + `valkey:9.1.2`, while NixOS 26.11 lags on `v3.4.x` AND `services.immich` collides with the singleton host `services.postgresql` used by Forgejo/Nextcloud. Running Immich v4 as a declarative `quadlet-nix` stack (3 units on a private `immich.network`) gives 100% version parity, zero DB collision, zero `mediaLocation` path migration, and pinned `@sha256:` reproducibility.
- **Cutover steps (Coordinator, outside 02:00 / `0 */6` scan windows):**
  1. Scale k3s `deploy/immich` to `0` and `kubectl -n homelab wait --for=delete pod -l app=immich --timeout=120s`.
  2. Copy `/var/lib/postgresql/data/19` (5.2G) from `immich-db-data-v2` into `/var/lib/immich-pg19/19` (or mount `immich-db-data-v2` read-only via a 1-shot copy pod / host iSCSI copy — keeping `immich-db-data-v2` untouched as instant rollback!). Verify `cat /var/lib/immich-pg19/19/PG_VERSION` = `19`.
  3. Deploy `hosts/home/apps/immich.nix` (`immich.network`, `immich-postgres.container` pinned `ghcr.io/immich-app/postgres:19-vectorchord1.5.0@sha256:...` with `ShmSize=128m` + `127.0.0.1:5433:5432`, `immich-valkey.container` pinned `valkey/valkey:9.1.2@sha256:...`, `immich-server.container` pinned `ghcr.io/immich-app/immich-server:v4.0.0@sha256:...` with `/mnt/immich-upload:/usr/src/app/upload`, `/mnt/photos:/mnt/photos`, `RequiresMountsFor=/mnt/immich-upload /mnt/photos`, `127.0.0.1:2283:2283`, `IMMICH_CONFIG_MACHINE_LEARNING_ENABLED=false`).
  4. Update `/root/.hermes/scripts/immich_trash_cleanup.py` so it connects to `127.0.0.1:5433` (instead of `kubectl -n homelab exec deploy/immich -c postgres -- psql`) and `http://127.0.0.1:2283` (instead of `192.168.50.251:2283`).
  5. Repoint `immich.lan -> 127.0.0.1:2283`, update tunnel `83033670` `photos.ssamu.id -> http://127.0.0.1:2283`, run `nixos-rebuild test` -> `switch`.

#### Parallel Verification (Wave 5 — 3 read-only subagents)

```bash
# Agent V5-1: Immich API, PG19 checksums, asset count baseline (432,009), & trash cron dry-run
ssh moo@home 'sudo bash -se' <<'EOF'
curl -fsS http://127.0.0.1:2283/api/server/version && echo
curl -fsS http://127.0.0.1:2283/api/server/ping && echo
podman exec immich-postgres psql -U postgres -d immich -At -c "
  SELECT 'pg_ver=' || version();
  SELECT 'assets_total=' || count(*) FROM asset;
  SELECT 'assets_offline=' || count(*) FROM asset WHERE \"isOffline\" = true;
  SELECT 'checksum_failures=' || coalesce(sum(checksum_failures),0) FROM pg_stat_database;
"
python3 /root/.hermes/scripts/immich_trash_cleanup.py cleanup --dry-run --out-dir /tmp/immich-native-trash-dryrun
EOF

# Agent V5-2: Forgejo + Nextcloud + Perses functional checks
ssh moo@home 'sudo bash -se' <<'EOF'
curl -fsS http://127.0.0.1:3500/api/v1/version && echo
sudo -u nextcloud nextcloud-occ status
curl -skI https://nextcloud.lan/ | head -5
curl -fsS http://127.0.0.1:8083/api/v1/dashboards | jq length
EOF

# Agent V5-3: Trigger & verify automated backup pipeline end-to-end!
ssh moo@home 'sudo bash -se' <<'EOF'
systemctl start postgresqlBackup.service mysqlBackup.service sqlite-backup.service
systemctl start restic-backups-nas.service
systemctl status restic-backups-nas.service --no-pager
EOF
```

---

### Phase 6: Observability stack & post-migration monitoring fixes (1 wave rebuild + Perses dashboard rewrites)

> [!IMPORTANT]
> Full per-job scrape rewrite (`26 -> 19` jobs, **9 `blackbox-http` VIP->localhost rewrites**), exact `vmalert` rules, `cgroup_exporter` retention for per-systemd-unit CPU/RAM, and parallel **8-dashboard Perses fix plan** (including replacing dead 143-panel k8s Dashboard `04` with `04 · NixOS Services, Quadlets & Backups` + automated proxy verification harness) live in [[home-monitoring-post-migration-fix-plan-2026-12-24]]. Follow that runbook for Phase 6 execution!

#### Parallel Authoring (3 disjoint files -> `hosts/home/apps/monitoring-{tsdb,exporters,scrape}.nix`)

1. **Agent W6-A (`hosts/home/apps/monitoring-tsdb.nix` — TSDB + Alerting):**
   - `services.victoriametrics`: `enable = true; listenAddress = "127.0.0.1:8428"; stateDir = "victoriametrics"; retentionPeriod = "62d";`
   - `services.vmalert.instances.home`: copy the 20 surviving rules (drop `metallb`) + add the 4 new `home-nixos` rules (`SystemdUnitFailed`, `BackupServiceFailed`, `HomeServiceHttpDown`, `NfsMountMissing`). Point `datasource.url = "http://127.0.0.1:8428"`, `notifier.url = "http://127.0.0.1:9093"`. **DROP** the broken OpenObserve remote-write flag and credentials!
   - `services.prometheus.alertmanager`: `listenAddress = "127.0.0.1"; port = 9093; environmentFile = config.age.secrets.alertmanager-env.path;` preserving the Telegram receiver (remember to escape literal `$` as `$$` because NixOS runs `envsubst` on alertmanager config!).
2. **Agent W6-B (`hosts/home/apps/monitoring-exporters.nix` — Exporters):**
   - `services.prometheus.exporters.node`: `enable = true; listenAddress = "127.0.0.1"; port = 9100; enabledCollectors = [ "systemd" ];`
   - `services.prometheus.exporters.blackbox`: `enable = true; listenAddress = "127.0.0.1"; port = 9115; configFile = ./blackbox.yml;`
   - `services.prometheus.exporters.snmp`: `enable = true; listenAddress = "127.0.0.1"; port = 9116; configurationPath = config.age.secrets.snmp-exporter-yml.path;`
   - `services.prometheus.exporters.pve`: `enable = true; listenAddress = "127.0.0.1"; port = 9221; configFile = config.age.secrets.pve-exporter-yml.path;` (**single instance** with `px1` and `px2` module blocks replacing both k3s `pve-exporter` and `pve-exporter-px2`!).
   - **`cgroup_exporter` (`quadlet-nix`, `127.0.0.1:9306`):** Keep `treydock/cgroup_exporter:v1.3.1` (pinned digest, `/sys/fs/cgroup:ro`) so Perses retains per-systemd-unit CPU/RAM metrics after cAdvisor is dropped!
3. **Agent W6-C (`hosts/home/apps/monitoring-scrape.nix` — `vmagent` static scrape rewrite):**
   - `services.vmagent`: `enable = true; remoteWrite.url = "http://127.0.0.1:8428/api/v1/write";`
   - Rewrite 26 live jobs -> 19 native jobs per [[home-monitoring-post-migration-fix-plan-2026-12-24]]: repoint the **9 `blackbox-http` VIP/ClusterIP targets** to `127.0.0.1:<port>` (preserving `name` labels), drop the 7 k3s-only jobs (`cadvisor`, `kubernetes-nodes`, `kube-state-metrics`, `coredns`, `cert-manager`, `metallb`, `metallb-controller`), keep `cgroup` + all fleet `node`/`smartctl`/`cloudflared` targets.

#### Serial Coordinator Cutover (Phase 6)

```bash
ssh moo@home 'sudo bash -se' <<'EOF'
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

# 1. Stop k3s vmsingle & vmagent cleanly so TSDB flushes to disk
kubectl -n homelab scale statefulset/vmsingle-victoria-metrics-single-server --replicas=0
kubectl -n homelab scale deploy/vmagent-home deploy/vmalert deploy/alertmanager --replicas=0
kubectl -n homelab wait --for=delete pod -l app.kubernetes.io/name=vmsingle --timeout=120s 2>/dev/null || true

# 2. Copy 3.1G VictoriaMetrics history out of local-path PVC (preserves full 62d history)
VM_SRC=$(find /var/lib/rancher/k3s/storage -maxdepth 1 -type d -name '*vmsingle*' | head -1)
test -n "$VM_SRC"
install -d -m 0750 /var/lib/victoriametrics
rsync -aHAX --info=progress2 "$VM_SRC"/ /var/lib/victoriametrics/
EOF

# 3. Deploy native observability stack & point Perses datasource to http://127.0.0.1:8428
ssh moo@home 'sudo nixos-rebuild test --flake github:txtsamu/home-nixos#home --refresh'
ssh moo@home 'sudo nixos-rebuild switch --flake github:txtsamu/home-nixos#home --refresh'

# 4. Scale down remaining k3s observability pods (node-exporter, blackbox, snmp, pve, cgroup, kube-state-metrics, kubewall)
ssh moo@home 'sudo bash -se' <<'EOF'
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
for d in blackbox-exporter pve-exporter pve-exporter-px2 snmp-exporter kube-state-metrics; do
  kubectl -n homelab scale deploy/"$d" --replicas=0 2>/dev/null || true
done
EOF
```

#### Parallel Verification (Phase 6 — 3 read-only subagents)

```bash
# Agent V6-1: Verify all vmagent scrape targets are UP & historical data exists
ssh moo@home '
  curl -fsS http://127.0.0.1:8429/api/v1/targets | jq ".data.activeTargets | group_by(.health) | map({health: .[0].health, count: length})"
  curl -fsS "http://127.0.0.1:8428/api/v1/query?query=count(up)" | jq .
'

# Agent V6-2: Verify vmalert loaded all rule groups + zero OpenObserve errors
ssh moo@home '
  curl -fsS http://127.0.0.1:8880/api/v1/groups | jq ".data.groups | map({name, rules: (.rules|length)})"
  journalctl -u vmalert-home --since "5 min ago" | grep -iE "openobserve|error|fail" || echo "CLEAN"
'

# Agent V6-3: Verify Alertmanager status + Perses dashboards rendering from 127.0.0.1:8428
ssh moo@home '
  curl -fsS http://127.0.0.1:9093/api/v2/status | jq .cluster.status
  curl -sk -o /dev/null -w "perses.lan HTTP %{http_code}\n" https://perses.lan/
'
```

---

### Phase 7: Final audit & k3s decommission (ONLY after all waves soak cleanly)

#### Step 7.1 — Mandatory pre-teardown zero-consumer sweep (Retrospective §4)

```bash
ssh moo@home 'sudo bash -se' <<'EOF'
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

echo "=== 1. Check for ANY remaining non-platform running pods ==="
kubectl get pods -A --field-selector=status.phase=Running

echo "=== 2. Confirm ZERO PVs still have Delete reclaim policy ==="
kubectl get pv -o jsonpath='{range .items[?(@.spec.persistentVolumeReclaimPolicy=="Delete")]}{.metadata.name}{"\n"}{end}'

echo "=== 3. Check for any lingering host callers to k3s/VIPs ==="
grep -rnE 'kubectl|192\.168\.50\.2[345][0-9]|10\.43\.' /root/.hermes/ /opt/ /srv/ 2>/dev/null || echo "CLEAN"
EOF
```

**Gate:** Do NOT proceed if any unexpected pod or caller appears.

#### Step 7.2 — Clean k3s shutdown & CSI iSCSI logout

```bash
ssh moo@home 'sudo bash -se' <<'EOF'
# Stop k3s cleanly and detach ONLY :csi- iSCSI sessions (DO NOT touch evomem-kb!)
systemctl stop k3s.service
k3s-killall.sh || true
iscsiadm -m session 2>/dev/null \
  | sed -n 's/^tcp: \[[0-9]*\] \([^ ,]*\),[0-9]* \(iqn[^ ]*\) .*/\1 \2/p' \
  | grep ':csi-' \
  | while read -r portal target; do
      iscsiadm -m node -p "$portal" -T "$target" --logout || true
    done
# Confirm ONLY evomem-kb remains logged in:
iscsiadm -m session
EOF
```

#### Step 7.3 — Remove `k3s.nix` from `home-nixos` & verify clean reboot

1. In `home-nixos` PR `chore/decommission-k3s`:
   - Remove `./k3s.nix` from `hosts/home/configuration.nix` and delete `hosts/home/k3s.nix` (NFS + `rpcbind` already live in `storage.nix`; `openiscsi` lives in `evomem.nix`).
   - Remove `"kwall.lan"` from `hosts/home/proxy.nix` (and delete `kwall.lan` DNS record).
   - Verify `nix flake check`, merge & push.
2. Deploy with `nixos-rebuild boot` and perform a **real reboot test** (proves clean shutdown, NFS automounts, `evomem-kb` iSCSI mount, Quadlet containers, databases, Caddy, DNS, and backups all come up automatically from cold boot):
   ```bash
   ssh moo@home 'sudo nixos-rebuild boot --flake github:txtsamu/home-nixos#home --refresh'
   ssh moo@home 'sudo systemctl reboot'
   ```
3. Post-reboot full verification:
   ```bash
   ssh moo@home '
     set -e
     systemctl is-system-running
     systemctl --failed
     iscsiadm -m session
     df -h / /mnt/photos /mnt/immich-upload /mnt/nextcloud /root/evomem-kb
     for h in nextcloud.lan immich.lan uptime.lan bookstack.lan copyparty.lan perses.lan dns.lan note.lan cka.lan gowa.lan forgejo.lan couchdb.lan hoodik.lan passbolt.lan; do
       printf "%-18s %s\n" "$h" "$(curl -sk -o /dev/null -w "%{http_code}" https://$h/)"
     done
   '
   ```
4. **Reclaim disk space (ONLY after 48–72h soak; keep `/var/backups/k3s-migration-20261224` and TrueNAS `Retain` zvols for 14–30 days):**
   ```bash
   ssh moo@home 'sudo bash -se' <<'EOF'
   # Archive local-path storage if anything still needed, then remove containerd/k3s/kubelet (~20+ GiB freed)
   rm -rf /var/lib/rancher /var/lib/kubelet /etc/rancher /var/iscsi
   nix-collect-garbage -d
   df -h /
   EOF
   ```
   After 14–30 days of verified native operation + clean `restic` backups, explicitly delete the old TrueNAS `data/k8s-warp-iscsi/*` zvols (including orphan `immich-db-data`) and old pre-migration snapshots, and move/shred `/var/backups/k3s-migration-20261224/k3s-export-20261224.yaml` (contains raw k8s Secrets).

---

## Cleanup audit (reference)

### Safe to remove now (Phase 2)
- k3s scaled-0 dead apps: `crawl4ai`, `searxng`, `suwayomi`, Secrets `crawl4ai-env`/`searxng-settings`/`suwayomi-env`/`ghcr-pull-secret`, ConfigMap `kuma-tool`, old 0-replica ReplicaSets, `cert-manager` Helm release (0 Issuers/Certs/Ingress).
- NixOS dead modules: `hosts/home/observability.nix` (`otelcol-o2.service`, confirmed dead since OpenObserve removal 2026-12-09), `hosts/home/scheduled-jobs.nix` + `tg-notify.py`, `mihon.lan` Caddy route.
- Stale Technitium A records: `mihon`, `bastion`, `grafana`, `jellyfin`, `openwebui`, `syncyomi` (verify `proxmox.lan`).
- Stale GC roots & caches (~3.5 GiB): `/home/moo/result`, `/root/result`, `/root/gc-roots/hermes-python`, `/root/.hermes/cache` (1.5G), `/root/.cache` (270M), `/home/moo/.cache` (367M), removed-site Caddy logs (~7.7M), `/var/lib/check_mk_agent`, `/var/lib/cmk-agent`, `/var/log/check_mk_agent`, `/var/lib/otelcol-o2`.
- Tiny host leftovers (~10–13M): `/home/moo/alerting`, `/home/moo/logs`, stale `/home/moo/proxmox-jobs.sqlite3` & `proxmox_mcp.log`, `/home/moo/o2c-*`, `/home/moo/perses-mariadb-backup-20261009.sql`, `/home/moo/kuma-db-backup-20261029.sql`, `/root/k3s-upgrade-backups-20261009`, stale `checkmk-*` manifests.

### Needs owner confirmation before deleting
- **`deepseek-harness`**: zero logs in 7d (last Nov 29), 1.5G `dsh-state` + VIP `.245`; retire in Phase 2 or migrate via `quadlet-nix` (rotate access token if kept).
- **`/root/age-recovery-key.txt`** (189B, 0600): `secrets/secrets.nix` states recovery key should stay off-host — verify & remove/rotate.
- **`immich-db-data`** orphan PV (5Gi, `Retain`) & two older dumps in `/home/moo/immich-backups`: keep until native Immich v4 soaks 14–30 days.
- **`/root/evomem-backups`** (1.4G) & old `evomem-{archive,proposed,bridge}`: confirm superseded by `/root/evomem-kb`.
- **`/root/.claude/staging-fedora`** (179M), **`/root/.android`** (248M), **`/root/.gradle`** (150M).
- **Keep (verified live):** `caddy`, `technitium-dns-server`, `cloudflared`, `evomem`, `headroom-proxy`, `hermes-gateway`, `hermes-mcp`, `proxmox-mcp-plus`, `camofox-browser`, `tiktok-bot`, `nouride`, `iscsid` (for `evomem-kb`), `rpcbind`, `qemu-guest-agent`, `provision-*`, `/root/.npm` (active MCP `npx`), `/root/camofox-browser`, `/root/archive`, `/root/dns-backups`, `/root/hermes-workspace`.

---

## Confirmed decisions (2026-12-24)

1. **`deepseek-harness`: RETIRE in Phase 2** (delete k3s deploy/svc and Cloudflare Tunnel rule `ai.ssamu.id`; reclaims 1.5G `dsh-state` + VIP `.245`).
2. **`*.ssamu.id` Cloudflare Tunnel topology: VERIFIED via SSH across all 9 hosts + Cloudflare API** — all 10 live app hostnames (`note`, `git`, `book`, `up`, `photos`, `cloud`, `copy`, `obsidian`, `vault`, `nc`) plus 2 dead ones (`ai`, `mihon`) run on **`home`'s own local `cloudflared` (`83033670`)**, so binding migrated apps to `127.0.0.1:<port>` serves both Caddy `.lan` and `*.ssamu.id` cleanly. The 5-node `armbian` HA tunnel (`px1`, `arm1`–`arm4`) only handles `ssh`/`arm1`/`winx` and has zero k3s workloads.
3. **`restic` backup target: SFTP (`sftp:moo@192.168.50.10:/mnt/data/backups/home-restic`)** into a dedicated TrueNAS ZFS dataset with scheduled ZFS snapshots (recommended over permanent RW NFS mount for blast-radius/ransomware isolation and zero boot/automount fragility).
4. **`/root/age-recovery-key.txt`: MOVE to `moo@fedora`** (`/home/moo/.config/agenix/home-recovery-key.txt`, mode `0600`) and `shred -u` on `home` in Phase 2.

## Related

- [[home-monitoring-post-migration-fix-plan-2026-12-24]]
- [[home-nixos-disaster-recovery-runbook-2026-12-24]]
- [[immich-v4-upgrade-plan-2026-12-18]]
- [[openobserve-removal-and-usage-comparison-2026-12-09]]
- [[warp-vm-nixos-migration-retrospective]]
- [[warp-vm-nixos-migration-plan]]
- [[home-vm-reboot-hangs-k3s-killall-self-stop-2026-11-28]]
- [[memos-k3s-deploy-on-home]]
- [[forgejo-create-pull-mirror-with-temporary-admin-token-2026-11-12]]
- [[home-k8s-resource-rightsizing-victoriametrics]]
- [[k3s-swap-nixos-correct-setup]]
- [[rancher-full-decommission-k3s-home]]
- [[agenix-technitium-admin-password-fix]]

## References

NixOS 26.11 release, upgrade, and fast-deploy practices:
- [NixOS 26.11 "Zokor" release announcement](https://nixos.org/blog/announcements/2026/nixos-2611/)
- [nixos-26.05 channel git-revision](https://channels.nixos.org/nixos-26.05/git-revision)
- [nixos-26.11 channel git-revision](https://channels.nixos.org/nixos-26.11/git-revision)
- [NixOS options manual (stable)](https://nixos.org/manual/nixos/stable/options)
- [NixOS Wiki: `nixos-rebuild` (`test` / `boot` / `build-vm`)](https://wiki.nixos.org/wiki/Nixos-rebuild)
- [Nixcademy: Remote builds with `--build-host` and `--target-host`](https://nixcademy.com/posts/nixos-rebuild-remote/)
- [home-nixos PR #29 (update-flake-lock)](https://github.com/txtsamu/home-nixos/pull/29)

Containers, flakes, and declarative backups:
- [quadlet-nix (Podman Quadlet NixOS module)](https://github.com/SEIAROTg/quadlet-nix)
- [Copyparty official repository & NixOS flake module (`9001/copyparty`)](https://github.com/9001/copyparty)
- [NixOS `postgresqlBackup` & `mysqlBackup` & `restic` modules (NixOS Manual)](https://nixos.org/manual/nixos/stable/options#opt-services.restic.backups)
- [Caddy `log` directive (`roll_size`, `roll_keep`, `roll_keep_days`)](https://caddyserver.com/docs/caddyfile/directives/log)

Verified NixOS modules & app compatibility:
- [forgejo.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/misc/forgejo.nix) & [Forgejo release/upgrade notes](https://codeberg.org/forgejo/forgejo/releases)
- [nextcloud.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/web-apps/nextcloud.nix) & [nextcloud.md](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/web-apps/nextcloud.md)
- [Nextcloud behind Caddy on NixOS (`services.nginx` port isolation vs `php_fastcgi`)](https://caddy.community/)
- [immich.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/web-apps/immich.nix), [nixpkgs issue #491953](https://github.com/NixOS/nixpkgs/issues/491953), & [NixOS wiki: Immich](https://wiki.nixos.org/wiki/Immich)
- [bookstack.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/web-apps/bookstack.nix)
- [couchdb.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/databases/couchdb.nix)
- [memos.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/misc/memos.nix), [usememos/memos CalVer & SQLite migration baseline](https://www.usememos.com/docs/install/upgrade), & [usememos/telegram-integration (Memogram)](https://github.com/usememos/telegram-integration)
- [perses.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/perses.nix) & [Perses configuration docs](https://perses.dev/docs/perses/latest/configuration/configuration/)
- [uptime-kuma.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/uptime-kuma.nix)
- [Passbolt MariaDB compatibility requirements (>= 10.6)](https://www.passbolt.com/docs/hosting/install/) & [nixpkgs package request #227484](https://github.com/NixOS/nixpkgs/issues/227484)
- [victoriametrics.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/databases/victoriametrics.nix), [vmagent.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/vmagent.nix), [vmalert.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/vmalert.nix), [alertmanager.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/prometheus/alertmanager.nix)
- [Prometheus exporters (`node.nix`, `blackbox.nix`, `snmp.nix`, `pve.nix`) in nixpkgs](https://github.com/NixOS/nixpkgs/tree/nixos-26.11/nixos/modules/services/monitoring/prometheus/exporters)
- [prometheus-pve-exporter multi-module `pve.yml` configuration](https://github.com/prometheus-pve/prometheus-pve-exporter)
- [go-whatsapp-web-multidevice (Gowa)](https://github.com/aldinokemal/go-whatsapp-web-multidevice) & [Hoodik](https://github.com/hudikhq/hoodik)
- [k3s issue #11493](https://github.com/k3s-io/k3s/issues/11493) & [Kubernetes v1.33 nftables GA](https://kubernetes.io/blog/2025/04/23/kubernetes-v1-33-release/)
