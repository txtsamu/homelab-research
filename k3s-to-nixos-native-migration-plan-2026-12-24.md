---
type: how-to
tags: [k3s, kubernetes, nixos, home, migration, plan, cleanup, nixos-26.11, agenix, caddy, storage, iscsi, nfs, caddy-logs]
created: 2026-12-24
last_verified: 2026-12-24
status: current
---

# Migrate `home` k3s workloads to NixOS-native services (plan + cleanup audit)

Plan and audit only. **Nothing was changed** on `home` or in the repo on 2026-12-24; all work was read-only SSH recon plus online verification. This note stands alone: it records the live state, the per-app target, the concrete migration order, the cleanup candidates, and the NixOS update status.

Baseline: `home` runs a single-node k3s `v1.35.10+k3s1` (105 days old) on NixOS `26.05.20261129.9aa1957` (generation 81, flake rev `c5147a967d8948564b153f4cd70085bad0899fcd`), from repo `https://github.com/txtsamu/home-nixos` (local clone at `/tmp/opencode/home-nixos` during the session). 44 pods / 56 containers across 33 active `homelab` workloads plus platform namespaces. 8 CPU cores, ~15.5 GiB usable RAM, 8 GiB swapfile, 98G root disk at 75% used (24G free), kernel `6.18.60`.

## Time estimate

Every figure below is an **estimate**; no migration step has been timed because no migration step was run. Sizes come from measured recon (NFS dataset usage, iSCSI usage, local-path usage, database dump sizes).

- **Total hands-on effort:** roughly 12-24 hours spread across several evenings, plus one NixOS upgrade window (1-2 hours estimated) and one final k3s teardown window (1-2 hours estimated).
- **Phase 0, NixOS 26.11 upgrade:** 1-2 hours estimated (flake input bump, rebuild, service checks, rollback if needed). Do this before 2026-12-31.
- **Phase 1, freeze/export/backup:** 1.5-3 hours estimated. PostgreSQL/MariaDB/SQLite logical dumps plus file copies; largest single item is Immich DB (~5.2 GiB used on `immich-db-data-v2`, manual dumps already ~2.3 GiB).
- **Phase 2, dead-app removal and low-risk cleanup:** 30-60 minutes estimated. Metadata only, no data copies.
- **Phase 3, host plumbing (Caddy vhosts, NFS/iSCSI mounts, agenix secrets):** 1-2 hours estimated, plus one rebuild.
- **Phase 4, simple apps (uptime-kuma, cka-visual, copyparty, memos, couchdb, hoodik, gowa, bookstack, passbolt):** 2-4 hours estimated total, ~10-20 minutes each for the native-module ones.
- **Phase 5, database-coupled apps (forgejo, nextcloud, immich, perses):** 4-8 hours estimated total. Data copy volumes are modest on the root disk (NFS data stays on the NAS), except iSCSI LUN reads of a few GiB.
- **Phase 6, observability (vmsingle, vmagent, vmalert, alertmanager, exporters):** 2-4 hours estimated. Scrape config rewrite away from Kubernetes service discovery is the fiddly part. `vmsingle` currently holds ~3.1 GiB on local-path.
- **Phase 7, k3s teardown:** 1-2 hours estimated. Most of `/var/lib/rancher/k3s` (24 G, includes 18 G containerd images) can be reclaimed after verifying nothing is left, but expect the real reclaim to be several G, not 24 G, because 5 G of local-path data must be preserved first.

## NixOS update status (checked online 2026-12-24)

| Item | Value |
|---|---|
| Host running | `26.05.20261129.9aa1957` (flake nixpkgs rev `9aa1957a9779`, 2026-11-29) |
| Latest `nixos-26.05` channel | rev `d2459b10f99a`, 2026-12-21 |
| Latest `nixos-26.11` channel | rev `1fbe61b5b277`, 2026-12-20 |
| NixOS 26.11 "Zokor" release | 2026-12-03; supported until 2027-06-30 |
| NixOS 26.05 "Yarara" EOL | **after 2026-12-31** (7 days away from 2026-12-24) |
| Repo `flake.nix` input | `github:NixOS/nixpkgs/nixos-26.05` |
| Open PR #29 | automated `update-flake-lock` bumped nixpkgs to `9412c284` (2026-12-20) and disko; CI `action_required`, unmerged |

The host is three weeks behind the current 26.05 channel, and 26.05 stops receiving security updates on 2026-12-31. Upgrade to 26.11 as its own change (change the flake input branch, run `nix flake check`, rebuild, test services, keep the previous generation for rollback). Do not bundle it with the migration. Review 26.11 backward-incompatibilities against the host's modules (k3s, agenix, disko, caddy, postgresql, technitium) first.

## Current state (verified read-only)

### Config repo and host conventions

- `flake.nix` pins `nixpkgs` (`nixos-26.05`), `disko`, and `agenix`; defines `nixosConfigurations.home`; `checks.formatting` runs `nixfmt --check`.
- Deploy path: `nixos-rebuild switch --flake github:txtsamu/home-nixos#home --refresh`. CI builds the toplevel and runs `nix flake check`.
- `hosts/home/configuration.nix` imports `secrets.nix`, `dns.nix`, `proxy.nix`, `tunnel.nix`, `evomem.nix`, `mcp.nix`, `camofox.nix`, `headroom.nix`, `tiktok-bot.nix`, `k3s.nix`, `provision.nix`, `logging.nix`, `observability.nix`, `nouride.nix`. `./scheduled-jobs.nix` is **commented out** and dead.
- **Critical gap:** the k3s layer is not in the flake. `k3s.nix` only enables `services.k3s` with extra flags. Workloads, Secrets, ConfigMaps, Services, Helm releases, MetalLB, cert-manager, and democratic-csi are imperative live cluster state. The repo cannot rebuild them. Export everything before teardown.
- Patterns to reuse:
  - `evomem.nix` lines 40-78: declarative iSCSI discovery/login oneshot + `fileSystems` entry with `_netdev,nofail,x-systemd.requires,x-systemd.after,x-systemd.device-timeout=30`.
  - `tiktok-bot.nix` lines 38-47 and live `/etc/fstab`: `/mnt/photos` NFS4 mount with `_netdev,nofail,x-systemd.automount,x-systemd.idle-timeout=0`.
  - `proxy.nix` lines 43-80: map-generated `services.caddy.virtualHosts`.
  - `secrets/secrets.nix`: 4 age secrets (tunnel credentials, Technitium admin password, proxmox MCP config, camofox API key), two recipients; materialized under `/run/agenix`.
  - `provision.nix`: out-of-store venvs/source checkouts; provisioning units are no-ops once paths exist, so a rebuild is not a restore.
  - Hardening examples in `evomem.nix`, `headroom.nix`, `nouride.nix`, `observability.nix` (`MemoryMax`, `CPUQuota`, `NoNewPrivileges`, dynamic users).

### Workload inventory

Active `homelab` workloads (33 pods): `alertmanager`, `blackbox-exporter`, `bookstack-app` + `bookstack-db`, `cekping-agent`, `cka-visual`, `copyparty`, `couchdb`, `deepseek-harness`, `forgejo-app` + `forgejo-db`, `gowa`, `hoodik`, `immich` (server + postgres + valkey), `kube-state-metrics`, `memogram`, `memos`, `nextcloud` (app + postgres + redis), `passbolt` + `passbolt-db`, `perses` + `perses-mariadb`, `pve-exporter`, `pve-exporter-px2`, `route-manager`, `snmp-exporter`, `uptime-kuma`, `vm-bot`, `vmagent-home`, `vmalert`, `vmsingle-victoria-metrics-single-server` (StatefulSet), plus DaemonSets `node-exporter` and `cgroup-exporter`.

Inactive deployments (`replicas: 0`, Services still present, PVCs missing): `crawl4ai`, `searxng`, `suwayomi`. `mihon.lan` still proxies to the dead suwayomi Service `10.43.206.59:4567`.

Platform: MetalLB `v0.15.2` (imperative; pool `192.168.50.224-251`, 13 VIPs allocated), cert-manager `v1.21.2` (Helm; zero Issuers/Certificates/Ingress, likely vestigial), democratic-csi `v1.9.5` (Helm; 22 iSCSI PVs, 21 active sessions), local-path-provisioner, metrics-server, CoreDNS, kubewall (Helm; 114 Caddy hits in 30 days, zero in last 7).

### Storage map

| Backing | Where | Apps / sizes |
|---|---|---|
| NFS PVs (static, `Retain`, RWX) | `192.168.50.10:/mnt/data/immich-upload` (82G/1.6T), `/mnt/data/nextcloud` (163G/1.7T), `/mnt/data/photos` (1.4T/2.9T) | immich, nextcloud, copyparty (photos) |
| iSCSI PVs (22 total: 13 old `Retain` without storageClassName, 9 `truenas-iscsi` `Delete`; 21 mounted, ~11.3 GiB used) | TrueNAS `192.168.50.10:3260` via democratic-csi, datasets `data/k8s-warp-iscsi` / snapshots, prefix `csi-home-` | bookstack (app 7.2M, db 1.2G), copyparty config 76K, couchdb 2.0M, forgejo (data 1.3G, db 75M), immich (redis 138M, db-data-v2 5.2G; orphan `immich-db-data` 5Gi and `immich-model-cache` 3Gi unmounted), nextcloud (app 894M, db 456M, redis 72K), uptime-kuma 171M, dsh-workspace 44K, gowa (data 132M, statics 1.6G), hoodik 35M, memos 1.4M, passbolt (db 155M, gpg 36K, jwt 32K) |
| local-path PVs (5, `Delete`, 4.8G total) | `/var/lib/rancher/k3s/storage` on root disk | perses-mariadb-data 163M, memogram-data 8K, dsh-state 1.5G, vmsingle volume 3.1G, kubewall-data 8K |
| Host-side iSCSI | `evomem-kb` via its own login unit, independent of k3s | keep untouched |

Both `local-path` and `truenas-iscsi` are marked as default StorageClasses, which is unusual and worth fixing if k3s were kept. Two iSCSI PVs are retained but unmounted (`immich-db-data`, `immich-model-cache`).

### Exposure, DNS, and routes

- No Kubernetes Ingress exists. MetalLB VIPs `.239-.251`: cka-visual `.239`, gowa `.240`, bookstack `.241`, copyparty `.242`, couchdb `.243`, memos `.244`, deepseek-harness `.245`, passbolt `.246`, uptime-kuma `.247`, hoodik `.248`, forgejo `.249`, nextcloud `.250`, immich `.251`.
- Host Caddy (NixOS `services.caddy`, `local_certs`) terminates `.lan` TLS on `192.168.50.200:80/443`. Static upstreams in `proxy.nix`: nextcloud `.250:80`, immich `.251:2283`, uptime `.247:3001`, bookstack `.241:80`, copyparty `.242:3923`, mihon `10.43.206.59:4567` (dead), perses `10.43.155.107:8080`, dns `127.0.0.1:5380`, route `10.43.200.80:80`, plus TLS-passthrough `nas .10`, `px1 .30:8006`, `px2 .50:8006`, `kwall 10.43.240.25:8443`.
- `route-manager` (local image `localhost/route-manager:0.2.0`, hostPath `/var/lib/route-manager`) writes `/var/lib/route-manager/routes.caddy`, imported by `proxy.nix` via glob, and reloads Caddy through `caddy-routes-reload.path`. Current dynamic routes: `cka.lan -> .239:80`, `gowa.lan -> .240:3000`, `note.lan -> .244:5230`. It updates Technitium via API using `TECHNITIUM_TOKEN` and `API_TOKEN`.
- Technitium zone `lan` (serial 56) has A records for the `.lan` names pointing to `.200` (or `.10` for `nas.lan`, `.40`/`.42` for DNS arms). No wildcard: unknown names return NXDOMAIN. Stale records with no live Caddy site: `bastion`, `grafana`, `jellyfin`, `openwebui`, `syncyomi`; `mihon` has a dead backend; `proxmox.lan` may be intentional. Public `*.ssamu.id` exposure is handled elsewhere (cloudflared config locally is only a 404 catch-all; public routing unverified).

### Observability

- `vmsingle` on local-path 10Gi PVC (3.1G used), retention 62 days, ~96k series.
- `vmagent-home` (hostNetwork) has 26 scrape jobs, remote-writes only to `vmsingle`; several jobs use Kubernetes SD (cAdvisor, nodes, pods, cert-manager, MetalLB controller). After k3s, rewrite to static host targets and drop Kubernetes-only jobs.
- `vmalert` has 5 rule groups / 21 alerts, notifies in-cluster Alertmanager, and also remote-writes to a nonexistent `openobserve.homelab.svc.cluster.local:5080` (logging repeated DNS failures; credentials embedded in its command line).
- Alertmanager delivers Telegram alerts via `vm-bot` secret token. `vmalert`/`alertmanager`/`vmsingle` are healthy with no active alerts.
- Host `otelcol-o2.service` (NixOS, `observability.nix`) reads journald/hostmetrics and exports to `http://192.168.50.230:5080/api/default/...`, which is unreachable (`no route to host`, ~217k error lines/day, ~565k/week). No `openobserve` workload exists in k3s. Either that endpoint was retired or moved; decide before migration.

### Resource footprint

Node samples `430-1293m` CPU and `6.7-8.5Gi` memory used. Top pods: immich ~1.25Gi, uptime-kuma ~0.6Gi, vmsingle ~0.4Gi, deepseek-harness ~0.33Gi, vmagent ~0.2Gi. Memory limits sum to ~28.7GiB, nearly double physical RAM, so limits are not a real cap. Root disk 70G/98G used: `/var/lib/rancher/k3s` 24G (containerd 18G, local-path 4.8G, datastore 30M), `/nix/store` 14G, `/root` 16G, `/var/log` 1.5G.

No automated backups exist anywhere (no CronJobs, no backup timer; only logrotate/tmpfiles/k3s-image-prune/nix-gc/fstrim timers). Manual Immich dumps live in `/home/moo/immich-backups` (~2.3G), plus `/home/moo` YAML/SQL point-in-time backups.

## Migration approach and decision rules

Choose the lightest option that preserves the app, in this order:

1. **Native NixOS module** when one exists in nixpkgs (Forgejo, Nextcloud, Immich, BookStack, CouchDB, Memos, Perses, Uptime Kuma, VictoriaMetrics stack, node-exporter).
2. **Plain `systemd.services.<name>`** when a package exists but no module (copyparty, memogram).
3. **`virtualisation.oci-containers` (Podman)** when upstream is container-only and there is no usable native package (Passbolt server, Gowa, Hoodik, deepseek-harness, cekping-agent, vm-bot, cgroup-exporter). Pin image tags by digest; image tags are external mutable inputs otherwise.
4. **`containers.<name>` (systemd-nspawn NixOS guest)** only if full isolation is worth the weight.
5. **Keep k3s** only if a workload genuinely needs Kubernetes. Nothing here does today; single node means no HA anyway.

Cross-cutting rules:

- **Secrets:** move every Kubernetes Secret/ConfigMap value into agenix `secrets/*.age` (declare in `secrets.nix` and `hosts/home/secrets.nix`) or a root-owned `EnvironmentFile` like `/var/lib/otelcol-o2/env`. Never put tokens in the Nix store. Rotate credentials that are exposed in `vmalert` args and the `suwayomi` last-applied annotation.
- **Routing:** convert static and dynamic `.lan` vhosts to `proxy.nix` maps pointing at native `127.0.0.1:<port>` upstreams; remove the `/var/lib/route-manager/*.caddy` import and `caddy-routes-reload` path unit once `route-manager` is retired. Keep DNS names on `.200`; no zone rewrite needed beyond adding/removing hostnames.
- **Storage:** serve NFS paths directly via `fileSystems` mounts; copy local-path data out before deleting it; decide per iSCSI LUN between direct host iSCSI mount (reuse the `evomem.nix` pattern) or logical dump/restore into new host dirs or new NAS datasets. Never mount the same filesystem read-write from two places.
- **Logs:** add retention/rotation for `/var/log/caddy/access-*.log` (currently unbounded, ~180M total; immich log 63M, perses 55M).
- **Hardening:** copy the `evomem.nix`/`nouride.nix` sandbox pattern and set explicit `MemoryMax`/`CPUQuota` per service.

## Per-app target matrix

Version column is live image/version from inventory; nixpkgs columns are verified online against 26.05 (`d2459b10`) and unstable (`23bf3288`) unless noted.

| App | Live | Target | Verified native options / notes | Risk / gap |
|---|---|---|---|---|
| Forgejo + Postgres | forgejo `16.0.7`, postgres `16.15-alpine` | `services.forgejo` + `services.postgresql` | `services.forgejo.enable`, `database.type` (`sqlite3\|mysql\|postgres`), `database.host/port/name/user/passwordFile`; `createDatabase=true` requires db user = service user = db name; `services.forgejo.secrets` loads file paths via `LoadCredential`; nixpkgs has forgejo-lts 15.0.14 and forgejo 17.0.4 | live 16.0.7 vs packaged 15/17; verify data-dir migration and version path before cutover |
| Nextcloud + Postgres + Redis | nextcloud `34.0.5-apache`, postgres 16.15, redis 7.4.11 | `services.nextcloud` (native DB and Redis) | `services.nextcloud.enable`, `hostName`, `home`, `datadir`, `secrets`, `config.dbtype/dbname/dbuser/dbpassFile/dbhost`, `database.createLocally`, `configureRedis`, `caching.redis`, `phpPackage`, `maxUploadSize`; 26.05 default is `nextcloud33` 33.0.12, `nextcloud35` 35.0.4 available | **live is v34**; packaged versions 33/35 only. Upgrading 31->33 directly is unsupported per 26.05 notes; 34->35 is one step but must verify after 26.11 upgrade. Do not rerun `maintenance:install` or delete `config.php` |
| Immich + Postgres + valkey + ML | `immich-server:v4.0.0`, postgres 19-vectorchord 1.5.0, valkey 9.1.2 | `services.immich` **or** keep server in `oci-containers` | module verified (`enable`, `mediaLocation`, `secretsFile`, `settings`, `machine-learning.enable`, `database.*`, `redis.*`); nixpkgs 26.05 has immich `2.7.5`, unstable `3.4.3` | **major version lag:** native module is far behind live v4.0.0; use container target for now or wait for packaging. NFS `mediaLocation` needs pre-created directory, correct ownership, and `systemd.services.immich-server.unitConfig.RequiresMountsFor`; changing `mediaLocation` on an existing DB can require reset (see issue #491953, wiki). Module auto-provisions its own Postgres/pgvector; existing v4 PG19 + `vchord` DB must be migrated/verified |
| BookStack + MariaDB | bookstack `v26.09.2-ls294`, mariadb `11.8.9` | `services.bookstack` + `services.mysql` (mariadb) | module exists (`enable`, `package`, `hostname`, `dataDir`, `settings.DB_HOST/DB_PORT/DB_PASSWORD_FILE/APP_KEY_FILE/APP_URL`); `services.bookstack.nginx` defaults to null, so point Caddy `php_fastcgi` at the module's FPM pool socket or enable its nginx vhost; `database.createLocally` removed, use `services.mysql.ensureDatabases/ensureUsers`; package 26.12.1/26.09.3 | container `/config` layout differs from native `dataDir`; migrate DB dump and uploads; verify PHP/LS image env vars |
| CouchDB | `couchdb:3.5.3` | `services.couchdb` | `enable`, `databaseDir`, `bindAddress`, `port`, `extraConfig`, `extraConfigFiles`, `argsFile`, `user/group`; package 3.5.1/3.5.2 | do not put admin password in `adminPass` (store string); use `extraConfigFiles` pointing at secret file |
| Copyparty | `copyparty/ac:1.20.26` | `systemd.services.copyparty` using `pkgs.copyparty` | package only (no module); 1.20.19 / 1.20.29; NFS photos mount direct | service unit + config/upgrade path manual |
| Memos | `neosmemo/memos:26.11.0` | `services.memos` | module verified (`enable`, `dataDir`, `settings`, `environmentFile`, `user/group`); nixpkgs 26.05 `0.25.3`, unstable `0.31.0` | **live tag 26.11.0 vs packaged 0.25.3/0.31.0:** schema/version compatibility unverified. Module `openFirewall` references nonexistent `cfg.port` (bug); open port manually or route via Caddy |
| Memogram | `localhost/memogram:26.11.3-dev.b0ceb70` (pull Never) | `systemd.services.memogram` with `pkgs.memogram` | package only (0.5.0 / 26.10.0) | upstream says it requires Memos 26.10/26.11; native 26.05 memos is 0.25.3, so do not pair those. Local custom image source not found on host, need source to rebuild |
| Perses + MariaDB | perses `v0.55.0`, mariadb 11.8.9 | `services.perses` + `services.mysql` (or file DB) | module verified (`enable`, `port`, `listenAddress`, `settings` freeform YAML with `_secret`, `extraOptions`); Perses supports file DB or MySQL/MariaDB, not Postgres; package 0.54.0/0.55.1 | dashboard data in MariaDB; migrate 163M DB or switch to file DB and re-import dashboards; config has auth disabled |
| Uptime Kuma | `louislam/uptime-kuma:2.5.8` | `services.uptime-kuma` | module verified (`enable`, `appriseSupport`, `settings` env map); defaults `127.0.0.1:3001`, sqlite at `/var/lib/uptime-kuma`; no `openFirewall` option; package 2.5.13 | verify live DB backend and copy `/app/data` into new dataDir; expose via Caddy |
| Passbolt + MariaDB | passbolt `5.17.0-1-ce`, mariadb 10.11 | `virtualisation.oci-containers` (pinned digest) + native MariaDB or container | no nixpkgs package/module for server (only `go-passbolt-cli`); use `services.mysql` for DB | container compose equivalent needed; config via env secrets; data volumes gpg/jwt/db |
| Gowa | `go-whatsapp-web-multidevice:v9.8.0` | `oci-containers` (pinned) or systemd with upstream Go binary | no nixpkgs package/module | keep WhatsApp session PVC data and static dirs; verify device session survives host/path move |
| Hoodik | `hudik/hoodik:v2.6.1` | `oci-containers` (pinned) | no nixpkgs package/module | container-only upstream |
| cka-visual | `nginx:1.27-alpine` serving CM `cka-visual` | Caddy `file_server` or drop / minimal systemd | no nixpkgs package/module; content is static CM | easiest: recreate static files under Nix `services.caddy` site or `/var/www`; inspect CM content first |
| deepseek-harness | `node:24-bookworm`, local `dsh` script, privileged, 2 PVCs | `oci-containers` or systemd; unstable package `deepseek-harness 0.2.3-alpha.4` exists in unstable only | no module; absent in 26.05 | uncertain usage (zero pod logs 7d, last Nov 29, 1.5G local-path `dsh-state`); confirm retired before migrating; startup log contains access token, rotate if kept |
| cekping-agent | `cekping-agent:latest` | `oci-containers` (pin digest from live `sha256:7384...`) | no package/module | mutable `:latest`; pin digest; outbound agent |
| vm-bot | `localhost/vm-bot:0.5.1` (pull Never) | systemd service from source or `oci-containers` | no package/module; source not found on host | needs source location; depends on Uptime Kuma metrics URL and PVE token |
| route-manager | `localhost/route-manager:0.2.0`, hostPath `/var/lib/route-manager` | **retire**; replace 3 dynamic routes with static Caddy vhosts | no nixpkgs package/module | if UI still wanted, port to native systemd service with same `/var/lib/route-manager` data and Technitium token; otherwise remove import/glob/path unit |
| VictoriaMetrics single | `victoriametrics:v1.155.0`, 10Gi local-path | `services.victoriametrics` | module verified (`enable`, `listenAddress`, `stateDir`, `retentionPeriod`, `prometheusConfig`, `extraOptions`); 26.05 package 1.158.0 | copy 3.1G data dir from `.../storage` to new `stateDir`; check retention; verify data compatibility |
| vmagent | `vmagent:v1.155.0`, hostNetwork, CM `vmagent-home-config` | `services.vmagent` | module verified (`remoteWrite.url`, `prometheusConfig`, `openFirewall`, `extraArgs`); 1.158.0 | rewrite 26 scrape jobs: keep static node/blackbox/snmp/pve/dns/self targets; drop Kubernetes SD jobs (cadvisor, kube-state-metrics, cert-manager, MetalLB controller, coredns) or replace with host metrics |
| vmalert | `vmalert:v1.155.0` | `services.vmalert` | module verified; options moved under `services.vmalert.instances.<name>.{enable,settings,rules}`; `settings` needs `datasource.url`; 1.158.0 | copy 5 rule groups into `instances`; remove broken OpenObserve remote-write and rotate embedded credentials |
| Alertmanager | `alertmanager:v0.34.2` | `services.prometheus.alertmanager` | module verified (`configuration`/`configText`, `environmentFile`, `listenAddress`, `port`, `webExternalUrl`); config runs through envsubst, escape `$` as `$$`; package 0.31.1/0.35.1 | keep Telegram receiver; move token to agenix/EnvironmentFile; verify config syntax |
| node-exporter | `prometheus/node-exporter:v1.12.1` | `services.prometheus.exporters.node` | module verified; 1.11.1/1.13.1 | replaces DaemonSet/hostPort 9100 |
| cgroup-exporter | `treydock/cgroup_exporter:v1.3.1` (privileged) | `oci-containers` or drop | no package/module | scraped as job `cgroup`; keep only if useful after k3s |
| blackbox-exporter | `prometheus/blackbox-exporter:v0.29.1` | check `services.prometheus.exporters.blackbox` (not verified in this pass) or `oci-containers` | not in subagent verification table | candidate native module need verification before use |
| pve-exporter / pve-exporter-px2 | `prometheus-pve-exporter:3.10.2` | check `services.prometheus.exporters.pve` (not verified) or `oci-containers` | not in subagent verification table | two instances with different secrets |
| snmp-exporter | `prometheus/snmp-exporter:v0.31.0` | check `services.prometheus.exporters.snmp` (not verified) or `oci-containers` | not in subagent verification table | MikroTik module/auth file |
| kube-state-metrics | `v2.20.0` | **drop** | Kubernetes-specific; package only | no longer meaningful without k3s |
| kubewall | `kubewall:0.0.23` | **drop** (candidate) | no package/module; Kubernetes dashboard | 114 hits in 30d, zero last 7d; remove with k3s unless still needed for another cluster |
| metrics-server, CoreDNS, local-path-provisioner, MetalLB, cert-manager, democratic-csi | platform | **drop** with k3s | no native equivalents needed | cert-manager already unused (0 certs/issuers); democratic-csi replaced by native mounts; MetalLB VIPs die with cluster |
| crawl4ai, searxng, suwayomi | scaled 0, PVCs absent | **delete** | dead deployments, Services, Secrets, old ReplicaSets | remove dead `mihon.lan` route and `suwayomi-env` secret (contains literal proxy creds; rotate if ever real) |

## Storage migration plan

### NFS (no data copy)

`immich-upload`, `nextcloud`, and `photos` already live on TrueNAS. Native services can mount them directly on the host, e.g. in a new `hosts/home/storage.nix`:

```nix
fileSystems."/mnt/photos" = {
  device = "192.168.50.10:/mnt/data/photos";
  fsType = "nfs4";
  options = [ "_netdev" "nofail" "x-systemd.automount" "x-systemd.idle-timeout=0" ];
};
```

Add `/mnt/immich-upload` and `/mnt/nextcloud` the same way. Keep `boot.supportedFilesystems = [ "nfs" ]` and `services.rpcbind.enable = true` (currently in `k3s.nix`, move to storage module if k3s is removed). Quiesce pods before first host mount to avoid concurrent writers.

### iSCSI LUNs (per-app decision needed)

Two paths, choose per volume:

1. **Direct host reattach (least copy work).** Export the mapping of PVC -> PV -> target IQN (`sudo k3s kubectl get pv -o yaml`, `sudo iscsiadm -m session -P 3`, `lsblk -f`). After stopping the consuming pod and logging out the CSI session (`iscsiadm -m session`, logout `:csi-` sessions from inside the `k3s-shutdown-cleanup` preStop recipe), log in the LUN directly on the host with a oneshot like `evomem.nix` and mount ext4 by UUID with `_netdev,nofail`. Mount into new native state dirs and update the service config to point there.
2. **Logical export/import (safer, more work).** Dump databases (`pg_dump`/`mysqldump`), `rsync` or `tar` file data to a new NAS dataset over NFS or local disk, then restore into native state dirs. Recommended for databases regardless, because raw LUN reuse freezes the app's old directory layout and secrets.

Do both where cheap: logical DB dumps always, direct LUN mount or file copy for large data (`gowa-data/statics`, `nextcloud-app-data`, `forgejo-data`, `hoodik-data`). Keep the original LUNs (`Retain` PVs and TrueNAS snapshots) until native services have been validated for a retention period. The orphan `immich-db-data` (5Gi, Retain, no pod) should be kept until the v4 upgrade backup is verified, then released explicitly (deleting the PVC alone leaves the PV and zvol).

### local-path (copy out)

- `vmsingle` 3.1G at `/var/lib/rancher/k3s/storage/pvc-cc4e..._homelab_server-volume-vmsingle...` -> new `services.victoriametrics.stateDir`.
- `dsh-state` 1.5G -> native dir or drop if `deepseek-harness` is retired.
- `perses-mariadb-data` 163M -> MariaDB dump/restore.
- `memogram-data` 8K and `kubewall-data` 8K -> negligible.

Stop the writer, then copy with `cp -a` or `rsync -aHAX`; verify counts/sizes and ownership.

## Routing and secrets migration

1. Replace `route-manager` routes in `proxy.nix` `httpUpstreams`: add `cka.lan`, `gowa.lan`, `note.lan` with native upstream ports.
2. Repoint all static upstreams to native listeners (usually `127.0.0.1:<port>`), e.g. `bookstack.lan -> 127.0.0.1:8080`, `immich.lan -> 127.0.0.1:2283`, `nextcloud.lan -> 127.0.0.1:8080`, `copyparty.lan -> 127.0.0.1:3923`, `uptime.lan -> 127.0.0.1:3001`, `perses.lan -> 127.0.0.1:8080`, `dns.lan -> 127.0.0.1:5380`. Remove `import /var/lib/route-manager/*.caddy` and the `caddy-routes-reload` path/service once no snippets remain. Remove `mihon.lan` and add/delete stale DNS records in Technitium (`bastion`, `grafana`, `jellyfin`, `openwebui`, `syncyomi`; check `proxmox`).
3. Secrets to move into `secrets/*.age` or root-owned env files (names only): app env secrets for bookstack, copyparty, couchdb, deepseek-harness, forgejo, gowa session config, hoodik, immich, memos, nextcloud, passbolt, perses, pve exporters, snmp, uptime-kuma, vm-bot, route-manager; `alertmanager` Telegram token (`vm-bot` key); Technitium token; registry pull secret is not needed natively. Inspect each secret's keys on the host and create purpose-built agenix secrets rather than dumping whole Kubernetes Secrets into the store.
4. Rotate credentials found embedded in `vmalert` args (OpenObserve basic auth) and `suwayomi` last-applied annotation (proxy creds). If `deepseek-harness` is kept, rotate the access token printed in its startup log.

## Phased execution plan

All commands below are **proposed for the migration window**, not run during this audit.

### Phase 0, NixOS 26.11 upgrade (before 2026-12-31)

1. Branch/PR in `home-nixos`: change `nixpkgs.url` to `github:NixOS/nixpkgs/nixos-26.11`, refresh lock, run `nix flake check --show-trace` and build toplevel in CI.
2. Read 26.11 release notes backward-incompatibilities for every imported module.
3. Deploy with `nixos-rebuild switch --flake github:txtsamu/home-nixos#home --refresh`; verify k3s, Caddy, Technitium, agenix secrets, tunnel, Hermes, evomem, observability before continuing. Roll back by selecting generation 81 if needed.

### Phase 1, freeze, export, and back up

```bash
sudo k3s kubectl get all,configmap,secret,pvc,pv,ingress,sa,role,rolebinding -A -o yaml > /var/backups/k3s-export-20261224.yaml
sudo k3s kubectl get crd -o yaml > /var/backups/k3s-crds-20261224.yaml
cd /home/moo && tar czf /var/backups/k8s-manifests-20261224.tgz /root/k8s-manifests /var/lib/route-manager
```

Store the export root-only and remember it contains raw Secret values; move it off-host encrypted or delete after migrating secrets. Export Helm values (`helm get values -n <ns> <release>`). Take fresh logical dumps per database and verify a restore on a scratch DB. Snapshot TrueNAS datasets/LUNs before any writes. Record PV -> app -> target IQN/LUN mapping. Keep a rollback point for every app until verified.

### Phase 2, delete dead workloads and low-risk cleanup

```bash
for d in crawl4ai searxng suwayomi; do sudo k3s kubectl -n homelab delete deploy,svc,secret "$d"; done
```

Also remove dead ReplicaSets, `mihon.lan` Caddy vhost, stale Technitium records, and (after confirming no future use) uninstall cert-manager and remove its vmagent scrape job. Delete `Route-manager` only after `cka.lan`, `gowa.lan`, `note.lan` are static in `proxy.nix`. Apply the safe NixOS cleanup items listed below.

### Phase 3, host plumbing

Add `hosts/home/storage.nix` (NFS mounts, direct iSCSI mounts if chosen), add secrets with agenix, update `proxy.nix` map to native upstreams and static route-manager replacements, remove route-manager glob/reload unit. Rebuild, verify Caddy config (`caddy validate`), mounts, and that existing k3s apps still work through Caddy.

### Phase 4, simple apps first

Order: `cka-visual` (static), `uptime-kuma`, `copyparty`, `memos` + `memogram`, `couchdb`, `bookstack`, `passbolt`, `gowa`, `hoodik`, `cekping-agent`. One module/PR per app, migrate data, switch Caddy upstream, verify HTTP + logs + data, keep old k3s Deployment scaled to 0 for a retention window rather than deleting immediately.

### Phase 5, database-coupled apps

`forgejo`, `perses` (+ MariaDB or file DB), `nextcloud`, `immich`. For each: dump DB, stop app, copy file data, restore into native DB, start native service, run health checks and a write test, repoint Caddy, then scale down old k3s workload. Immich is the riskiest: live v4.0.0 vs nixpkgs lag; either keep `oci-containers` pinned `v4.0.0` (plus native Postgres/valkey or containerized DB) or wait for packaging. Do not change `mediaLocation` casually on the existing v4 DB.

### Phase 6, observability

Stand up native `services.victoriametrics`, `services.vmagent`, `services.vmalert`, `services.prometheus.alertmanager`, `services.prometheus.exporters.node` (and blackbox/snmp/pve if modules verified). Copy vmsingle data, rewrite scrape configs to static targets, copy rules, move Telegram token to secret, remove OpenObserve remote-write. Decide `otelcol-o2`: if OpenObserve at `192.168.50.230` is retired, remove `observability.nix` import and `/var/lib/otelcol-o2/env`; if it moved, fix endpoint. Verify alerts/rules and dashboards via Perses.

### Phase 7, decommission k3s (only after all consumers are native)

1. Confirm no pods remain, unmount CSI/NFS volumes cleanly, run the `k3s-shutdown-cleanup` recipe before stopping k3s (it waits for shims, runs `k3s-killall.sh`, logs out `:csi-` iSCSI sessions), then `systemctl disable --now k3s`.
2. Remove `./k3s.nix` from `configuration.nix`; remove firewall ports 6443/10250, `systemd.services.k3s.path`, `/var/iscsi` tmpfiles rule, `k3s-image-prune`, `k3s-shutdown-cleanup` once no CSI sessions remain. Keep `openiscsi` and NFS support only if native mounts use them.
3. Archive/keep `/var/lib/rancher/k3s/storage` and TrueNAS LUNs for the retention period, then delete `/var/lib/rancher` and `/var/lib/kubelet`; remove stray MetalLB/cert-manager/democratic-csi Helm state and namespaces. Revisit the 8G swapfile after kubelet is gone (swap was at 3.8G/8G used during recon).
4. Verify boot, Caddy sites, DNS, backups, monitoring. Keep previous NixOS generation for rollback.

## Cleanup audit

### Unused k3s apps and resources

**Safe now (low risk, metadata only):**
- Deployments `crawl4ai`, `searxng`, `suwayomi` (replicas 0, Services without endpoints, PVCs absent, leftover Secrets `crawl4ai-env`, `searxng-settings`, `suwayomi-env`, old ReplicaSets). Remove `mihon.lan` Caddy route and DNS record. No storage reclaim.
- Unreferenced `homelab/kuma-tool` ConfigMap, `homelab/ghcr-pull-secret` (no ServiceAccount uses it), old Helm history Secrets.
- Tiny host one-offs (~10-13MB total, all unreferenced): `/home/moo/alerting`, `/home/moo/logs`, stale `/home/moo/proxmox-jobs.sqlite3` and `/home/moo/proxmox_mcp.log` (active copies live at filesystem root `/proxmox-jobs.sqlite3`, `/proxmox_mcp.log`), `/home/moo/perses-mariadb-backup-20261009.sql`, `/home/moo/o2c-chart` / `o2c-src` / `o2c-values*.yaml`, `/home/moo/kuma-db-backup-20261029.sql`, old YAML rollback snapshots in `/home/moo` (low priority), removed-site Caddy logs (`access-rancher.lan.log` 7.47M, `monitor`, `bastion`, `grafana`, `jellyfin`, `openwebui`; ~7.7MB), `/root/k3s-upgrade-backups-20261009`, stale `checkmk-*` manifests in `/root/k8s-manifests`.

**Needs confirmation:**
- `deepseek-harness`: zero logs last 7d, last pod log Nov 29, but running; 1.5G local-path `dsh-state` plus VIP `.245` reclaimable if retired. Its startup log has an access token; rotate if kept.
- `immich-db-data` orphan PV (5Gi logical, Retain, unmounted since `immich-db-data-v2` created Dec 18): keep until pre-v4 rollback need passes, then release PVC + PV + TrueNAS zvol explicitly.
- `cert-manager`: 3 pods, zero Issuers/Certificates/Ingress; uninstall Helm release and remove vmagent job if no internal cert issuance is planned. Tens of MB estimated.
- `kubewall`: 114 Caddy hits/30d, none last 7d; drop with k3s if not used.
- Idle-looking but **not** proven unused: `couchdb` (active direct-IP logs), `passbolt` (13.6k log lines/7d), `hoodik` (39k/7d), `forgejo` (26k/7d), `bookstack` (quiet externally since Nov 28 but live DNS/data). Keep until owner confirms.
- Rancher/Fleet namespace leftovers (objects like `kube-root-ca.crt`, `default` SA in namespaces that no longer exist, e.g. `cattle-*`, `fleet-*`, `p-*`, `user-9xknj`): negligible storage, needs API/etcd-level cleanup care.
- Platform that stays for now: democratic-csi (21 active iSCSI mounts; snapshot sidecar unused), local-path-provisioner (4.8G data), MetalLB (13 VIPs allocated), full observability stack (all 26 scrape jobs up; no unused monitoring component found), `k3s-image-prune.timer` (all 45 images referenced).

### Unused NixOS modules and config

**Safe to remove (verified):**
- `hosts/home/scheduled-jobs.nix` + `hosts/home/tg-notify.py`: import already commented out; no units/timers exist; ~22 KiB repo. Its own header says it was rolled back on 2026-11-06.
- Stale GC roots `/home/moo/result`, `/root/result`, `/root/gc-roots/hermes-python` (pin old system/Python): remove then `nix-collect-garbage`; ~1.38 GiB store reclaim.
- Regenerable caches `/root/.hermes/cache` (1.5G pnpm/uv), `/root/.cache` (270M), `/home/moo/.cache` (367M including old huggingface models): ~2.1 GiB, delete when no package install/update runs.
- Removed-site Caddy logs (~7.4 MiB), Checkmk leftovers `/var/lib/check_mk_agent`, `/var/lib/cmk-agent`, `/var/log/check_mk_agent` (~20 KiB), broken boot entries 77/79 (missing store paths), empty stray dirs `/root/.camoufox` and `/root/camoufox`.

**Needs confirmation:**
- `observability.nix` / `otelcol-o2.service`: exports to unreachable `192.168.50.230:5080`; ~217k error lines/day, ~565k/week, ~34,779 s CPU since Dec 8. If OpenObserve is retired, remove import and `/var/lib/otelcol-o2/env`; if moved, fix endpoint.
- `/root/age-recovery-key.txt` (189 bytes, root 0600, Sep 23) exists on the host while `secrets/secrets.nix` says the recovery identity is deliberately held off-host. Decision needed: move off-host/delete or rotate/rekey if unintentional.
- `/root/evomem-backups` (1.4G) and old evomem artifacts (`evomem-archive` 69M, `evomem-proposed` 24K, `evomem-bridge` 57M): active evomem uses `/root/evomem-kb`, not these; confirm superseded.
- `/home/moo/immich-backups` (2.3G): keep recent `v4-upgrade-20261218` until verified; two older dumps (591M + 565M) are candidates to remove after retention decision.
- `/root/.claude/staging-fedora` (179M old session JSONL; active staging is `/root/.hermes/claude-staging`), `/root/.android` (248M), `/root/.gradle` (150M).
- `/root/hermes-workspace` old session snapshots (607M total, 143 sessions; directory active), `/root/archive` (587M, deliberately assembled Dec 23), `/root/gowa-archive` (325M), `/root/dns-backups` (41M, recent), `/root/.npm` (1.3-1.7G, active `mikrotik-mcp`/`notion-mcp-server` npx processes run from it), `/root/camofox-browser` (2.6G, active auto-update jobs).
- Stale repo comments: `README.md` mentions nonexistent `vpn.nix`; `configuration.nix` module list outdated; `evomem.nix` comment about old `/usr/local/bin/evomem` no longer applies.

**Keep (verified live):** all other NixOS modules/services (`caddy`, `technitium-dns-server`, `cloudflared` tunnel, `evomem`, `headroom-proxy`, `hermes-gateway`, `hermes-mcp`, `proxmox-mcp-plus`, `camofox-browser`, `tiktok-bot`, `nouride`, `k3s`, `iscsid`, `rpcbind`, `qemu-guest-agent`, `provision-*`), all 4 agenix secrets, all current firewall ports (22, 53/tcp+udp, 80, 443, 5380, 6443, 7700, 8787, 8811, 9377, 10250, 53443 all have live listeners/purposes), all timers, all 12 enabled Hermes cron jobs, and large active state (`/var/lib/rancher`, `/root/.hermes`, `/var/log/pods`, Technitium logs, `/opt`, `/srv/nouride`).

## Unverified items and open questions

- No migration step was executed, so all time estimates and reclaim numbers are estimates from measured sizes.
- Nextcloud live is v34 while nixpkgs 26.05 packages v33/v35; exact upgrade path after 26.11 upgrade must be checked.
- Immich native module (2.7.5/3.4.3) lags live v4.0.0; whether 26.11's nixpkgs catches up was not verified.
- Memos live 26.11.0 vs nixpkgs 0.25.3/0.31.0 and memogram 26.10 compatibility not tested; custom `memogram:26.11.3-dev` and `vm-bot:0.5.1` source locations were not found on host.
- Whether `deepseek-harness` is still wanted; whether OpenObserve at `192.168.50.230` is retired or moved; whether `kubewall` is still used.
- Public `*.ssamu.id` routing via cloudflared was not verified locally (tunnel config in repo is a catch-all 404); LAN `.lan` names only.
- `blackbox-exporter`, `pve-exporter`, `snmp-exporter` native NixOS exporter modules were not confirmed in the verification pass; check before choosing `oci-containers`.
- TrueNAS snapshots/backup policy beyond what k3s sees was not audited; iSCSI LUN raw reuse versus logical export is a decision per volume.

## Related

- [[immich-v4-upgrade-plan-2026-12-18]]
- [[warp-vm-nixos-migration-plan]]
- [[home-vm-reboot-hangs-k3s-killall-self-stop-2026-11-28]]
- [[home-k8s-resource-rightsizing-victoriametrics]]
- [[k3s-swap-nixos-correct-setup]]
- [[rancher-full-decommission-k3s-home]]
- [[agenix-technitium-admin-password-fix]]
- [[technitium-dns-cloudflare-quad9-doh-2026-12-18]]

## References

NixOS release/update status:
- [NixOS 26.11 release announcement](https://nixos.org/blog/announcements/2026/nixos-2611/)
- [nixos-26.05 channel git-revision](https://channels.nixos.org/nixos-26.05/git-revision)
- [nixos-26.11 channel git-revision](https://channels.nixos.org/nixos-26.11/git-revision)
- [home-nixos PR #29 (update-flake-lock)](https://github.com/txtsamu/home-nixos/pull/29)
- [NixOS options manual (stable)](https://nixos.org/manual/nixos/stable/options)

Nixpkgs module sources checked (26.05, commit d2459b10):
- [forgejo.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/misc/forgejo.nix)
- [nextcloud.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/web-apps/nextcloud.nix) and [nextcloud.md](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/web-apps/nextcloud.md)
- [NixOS 26.05 release notes](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/doc/manual/release-notes/rl-2605.section.md)
- [immich.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/web-apps/immich.nix) and [nixpkgs issue #491953](https://github.com/NixOS/nixpkgs/issues/491953)
- [bookstack.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/web-apps/bookstack.nix)
- [couchdb.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/databases/couchdb.nix)
- [memos.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/misc/memos.nix)
- [perses.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/perses.nix) and [Perses configuration docs](https://perses.dev/docs/perses/latest/configuration/configuration/)
- [uptime-kuma.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/uptime-kuma.nix)
- [victoriametrics.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/databases/victoriametrics.nix)
- [vmagent.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/vmagent.nix)
- [vmalert.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/vmalert.nix)
- [alertmanager.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/prometheus/alertmanager.nix)
- [node exporter module](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/monitoring/prometheus/exporters/node.nix)
- [nfs.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/tasks/filesystems/nfs.nix)
- [iscsi initiator.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/networking/iscsi/initiator.nix)
- [oci-containers.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/virtualisation/oci-containers.nix)
- [nixos-containers.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/virtualisation/nixos-containers.nix)
- [caddy default.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/web-servers/caddy/default.nix)
- [technitium-dns-server.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/networking/technitium-dns-server.nix)
- [postgresql.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/databases/postgresql.nix)
- [mysql.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/databases/mysql.nix)
- [k3s module (rancher/default.nix)](https://github.com/NixOS/nixpkgs/blob/d2459b10/nixos/modules/services/cluster/rancher/default.nix)

Package/upstream sources:
- [memogram package.nix](https://github.com/NixOS/nixpkgs/blob/d2459b10/pkgs/by-name/me/memogram/package.nix) and [Memogram README](https://github.com/usememos/telegram-integration)
- [deepseek-harness unstable package.nix](https://github.com/NixOS/nixpkgs/blob/23bf3288/pkgs/by-name/de/deepseek-harness/package.nix)
- [go-whatsapp-web-multidevice (Gowa)](https://github.com/aldinokemal/go-whatsapp-web-multidevice)
- [Hoodik](https://github.com/hudikhq/hoodik)
- [Passbolt server](https://github.com/passbolt/passbolt_api) and [package request #227484](https://github.com/NixOS/nixpkgs/issues/227484)
- [kubewall](https://github.com/kubewall/kubewall)

Technical facts:
- [Kubernetes v1.33 release (kube-proxy nftables GA)](https://kubernetes.io/blog/2025/04/23/kubernetes-v1-33-release/)
- [k3s server CLI flags](https://docs.k3s.io/cli/server)
- [k3s known issues](https://docs.k3s.io/known-issues)
- [k3s issue #11493](https://github.com/k3s-io/k3s/issues/11493) (closed `NOT_PLANNED`)
- [NixOS wiki: Immich](https://wiki.nixos.org/wiki/Immich)
- [NixOS wiki: NFS](https://wiki.nixos.org/wiki/NFS)
- [NixOS wiki: Podman](https://wiki.nixos.org/wiki/Podman)
- [NixOS wiki: NixOS Containers](https://wiki.nixos.org/wiki/NixOS_Containers)
- [NixOS wiki: PostgreSQL](https://wiki.nixos.org/wiki/PostgreSQL)
- [NixOS wiki: MySQL](https://wiki.nixos.org/wiki/Mysql)
- [Fractal-Tess immich-flake](https://github.com/Fractal-Tess/immich-flake/blob/main/modules/nixos.nix)
