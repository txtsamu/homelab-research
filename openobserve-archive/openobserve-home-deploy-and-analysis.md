# OpenObserve on home: deploy report and replacement analysis

Date: 2026-12-08 WIB
Host: home (NixOS 26.05, 192.168.50.200, k3s v1.35.8+k3s1, 8 vCPU, 15.9 GiB RAM)
Namespace: `homelab`

## 1. What was deployed

| Object | Value |
|---|---|
| Deployment | `openobserve` (1 replica, Recreate) |
| Image | `docker.io/openobserve/openobserve:v1.2.0` (latest stable, released 2026-11-24) |
| PVC | `openobserve-data`, 50Gi, `storageClassName: truenas-iscsi` |
| Service | LoadBalancer, MetalLB IP `192.168.50.230`, port 5080 |
| Secret | `openobserve` (root credentials) |
| Resources | requests 200m / 512Mi, limits 2 CPU / 2Gi |
| Probes | `/healthz` readiness + liveness |
| Env | `ZO_DATA_DIR=/data`, `ZO_TELEMETRY=false`, `ZO_COMPACT_DATA_RETENTION_DAYS=30` |

Manifest: `openobserve.yaml` in this workspace.

Credentials: user `monitor@ssamu.id`, password `<redacted: secret deleted 2026-12-09>`. Stored in the `openobserve` secret and in `openobserve-creds.txt` in this workspace.

Note: the plain `v1.2.0` image was chosen over the `-simd` variants on purpose. The CPU exposes `avx2` but no `avx512f`, so the SIMD build would fall back without gain.

### Access paths

| Path | Status | Evidence |
|---|---|---|
| `http://192.168.50.230:5080` (LAN, direct) | Working | `/healthz` returns 200 |
| `https://monitor.lan` (Caddy, internal CA) | Working | 200 via Caddy, DNS A record auto-created by route-manager |
| `https://monitor.ssamu.id` (Cloudflare tunnel) | Working | `/healthz` 200 over the public edge, UI 200 after 308 to `/web/` |
| `http://192.168.50.230:5080/api/default/streams` | Working | authenticated JSON list |

Caddy route was added through `route-manager` (the app that owns `/var/lib/route-manager/*.caddy` and the Technitium A record), so no NixOS rebuild was needed:

```
POST /api/routes  {"name":"monitor","upstream":"192.168.50.230:5080"}
-> {"route":{...},"host":"monitor.lan","dns":"created"}
```

Cloudflare side:

- Tunnel `83033670-b996-49b7-8174-1032db860685` config version 7 to 8, appended `monitor.ssamu.id -> http://192.168.50.230:5080` before the catch-all 404.
- DNS: CNAME `monitor` to `83033670-b996-49b7-8174-1032db860685.cfargotunnel.com`, proxied.
- cloudflared confirmed the new config in its log at 07:51:30 (`Updated to new configuration ... version=8`).

### Functional verification

- Health: `/healthz` = 200 on all three paths.
- Auth: `POST /auth/login` with the credentials returns `{"status":true}`.
- Log ingest: `POST /api/default/smoke/_json` returned `successful:1`, and the record is queryable:
  `SELECT * FROM "smoke"` returns `{"_timestamp":1796691108462744,"level":"info","message":"openobserve smoke test"}`.
- UI: `/` returns 308 to `/web/`, which loads (200).

## 2. Check of the VictoriaMetrics setup on home

What exists and runs (all on home's k3s, namespace `homelab`):

| Component | Form | Detail |
|---|---|---|
| `vmsingle-victoria-metrics-single-server` | StatefulSet (helm, victoria-metrics-single) | `--retentionPeriod=62d`, `--storageDataPath=/storage`, PVC 10Gi `local-path`, also runs its own scraper (`--promscrape.config=/scrapeconfig/scrape.yml`, 15 jobs) |
| `vmagent-home` | Deployment | 8 scrape jobs from ConfigMap `vmagent-home-config`, remote-writes to vmsingle, plus the OpenObserve URL added today |
| `vmalert` | Deployment | `-rule=/rules/*.yml`, 21 rules, notifies `alertmanager` |
| `alertmanager` | Deployment | ConfigMap `alertmanager-config`, 6 receiver/route entries |
| `perses` + `perses-mariadb` | Deployments | 8 dashboards, 383 panels total |
| `pve-exporter`, `pve-exporter-px2`, `blackbox-exporter`, `snmp-exporter`, `node-exporter`, `kube-state-metrics` | Deployments | exporters |

### px2 coverage, verified

The px2 gap from the 7 December postmortem is closed in the newer vmagent config. Live proof:

- `up{host="px2"}` = 1 for `instance="192.168.50.50:9100"` (node exporter)
- `up{host="px2"}` = 1 for `pve-exporter-px2.homelab.svc.cluster.local:9221` (PVE API)
- vmagent target `blackbox-http-px2`: up, 14,693 scrapes, 0 failed

### Finding: two scrapers are active

`vmsingle` scrapes on its own (15 jobs, older ConfigMap, px1 only) and `vmagent-home` scrapes 8 jobs (newer config, includes px2) and remote-writes into vmsingle. Overlapping targets therefore produce two interleaved sample streams for the same series, roughly doubling sample density and storage for those jobs. Nothing is corrupted, but it is wasted work and it is confusing: two config files, two truths.

Recommendation: keep one. Either drop `--promscrape.config` from the vmsingle helm values so it becomes storage-only with vmagent as the sole scraper, or drop vmagent. Given vmagent holds the current px2 config, removing vmsingle's own scraping is the cleaner move.

### Storage headroom for metrics

- Current data: 2.7 GiB in `/storage/data`, 76,052 series, 1.1M label-value pairs.
- PVC: 10Gi on `local-path`, currently 27 percent used after 85 days with 62d retention, so it has stabilized.
- The PVC cannot be expanded (`allowVolumeExpansion: false` on `local-path`), so any growth means migrate to a new PVC.

## 3. Can OpenObserve replace Perses and VictoriaMetrics?

Short answer: it can replace VictoriaMetrics as the metrics store, and it can co-exist with Perses or replace it, but not without rework of dashboards. The two halves of that sentence have very different costs.

### Proven here, not theory

Metrics path works end to end. I added a second remote-write destination to `vmagent-home` pointing at OpenObserve and let it run:

- vmagent logged one protocol downgrade (`received unsupported media type ... Downgrading protocol from VictoriaMetrics to Prometheus remote write`), then began writing normally.
- OpenObserve created 1,006 metric streams and answered `count(up)` = 11, matching the live target set.
- No errors since.

Prometheus-compatible query API, all four endpoints return 200 on the deployed instance:

| Endpoint | Result |
|---|---|
| `/api/default/prometheus/api/v1/query` | 200, real data |
| `/api/default/prometheus/api/v1/query_range` | 200 |
| `/api/default/prometheus/api/v1/labels` | 200 |
| `/api/default/prometheus/api/v1/series` | 200 |
| `/api/default/prometheus/api/v1/metadata` | 200 |

### Component by component

| Piece | Replaceable? | Why |
|---|---|---|
| VictoriaMetrics as storage | Yes | Native Prometheus remote write ingestion, PromQL, automatic downsampling, Parquet on object storage in HA mode |
| vmagent | Yes | Same remote-write endpoint, just a URL change. Note the first request is rejected because vmagent opens with the VictoriaMetrics protocol and has to downgrade |
| Perses as the dashboard layer | Keep it | Perses is a Prometheus-datasource client. Point it at `http://192.168.50.230:5080/api/default/prometheus` and all 8 dashboards keep working unchanged, because the query, range, label and series endpoints are compatible |
| vmalert (21 rules) | Rebuild | OpenObserve has its own alert engine: scheduled, real-time, composite, and a PromQL query mode. The 21 rules and the alertmanager routing would be re-created as OpenObserve alerts and destinations. No YAML import |
| alertmanager routing | Rebuild | OpenObserve destinations cover email, webhook, Slack, Teams, PagerDuty, Opsgenie, ServiceNow, Jira, Discord. The current 6 route/receiver entries would be re-entered |
| Perses dashboards, if Perses itself is dropped | Expensive | OpenObserve imports Grafana, Datadog, Kibana and CloudWatch dashboards. There is no Perses importer. That is 8 dashboards and 383 panels rebuilt by hand, or re-authored in OO's own builder |

### Gotcha that will bite when wiring alerts

OpenObserve blocks webhook destinations that resolve to loopback or private addresses, for SSRF protection. Every notifier in this homelab is on the LAN. A self-hosted deployment needs `ZO_SKIP_SSRF_CHECKS=true` (any private address) or `ZO_SSRF_ALLOW_LOOPBACK=true` (loopback only) before any local webhook destination will work.

### Recommendation

Keep the split, adopt OpenObserve for what VictoriaMetrics cannot do:

1. **Now**: use OpenObserve for logs and traces, which the VictoriaMetrics stack has no answer for. Ship journald, k3s container logs, and cloudflared logs into it. This is where the value is today.
2. **Metrics**: either leave metrics on vmsingle, or move the store to OpenObserve and repoint Perses at its Prometheus endpoint. Both are one-URL changes. Removing vmsingle would save 355Mi of RAM and the separate 10Gi PVC.
3. **Do not** attempt to replace Perses with OpenObserve dashboards unless you accept rebuilding 383 panels. There is no import path from Perses.
4. **Alerting stays in vmalert** for now. Re-creating 21 rules is real work with no upside until you need log-based or trace-based alerts, which OpenObserve does better than PromQL-only vmalert.

Verdict in one line: OpenObserve can be the metrics backend, but not a drop-in replacement for the dashboard and alerting layers you already have.

## 4. Resource check

### Measured, right now

| Item | Value |
|---|---|
| home node CPU | 539m of 8000m (6 percent) |
| home node RAM | 8,591Mi of 15.9Gi (53 percent), 7.4Gi available, 3.3Gi swap in use |
| home root disk | 30Gi free of 98G (68 percent used) |
| openobserve pod | 5 to 36m CPU, 273 to 280Mi RSS with 1,006 streams and 76k series ingested |
| vmsingle pod | 17m CPU, 355Mi RSS |
| vmagent | 4m CPU, 35Mi RSS |
| vmalert + alertmanager | 1m / 0m CPU, 22Mi / 32Mi RSS |
| perses + mariadb | 1m / 1m CPU, 74Mi / 107Mi RSS |
| k8s requests on node | CPU 2,360m (29 percent), memory 8,274Mi (51 percent) |
| k8s limits on node | CPU 17,300m (216 percent), memory 26,204Mi (164 percent), overcommitted |

### Verdict: enough, with two caveats

**RAM is the constraint, not CPU.** OpenObserve idles at about 280Mi and its limit is 2Gi, so it fits inside the 7.4Gi available. But the node already swaps 3.3Gi, and memory limits are overcommitted at 164 percent. A single node running OpenObserve plus compaction plus query load can spike; if it ever gets OOM-killed, the fix is raising the home VM's RAM (it is a qemu guest, so that is a Proxmox edit plus reboot) rather than trimming limits.

**Local disk is the constraint for storage.** Root has only 30Gi free. That is why the OpenObserve PVC sits on `truenas-iscsi` (TrueNAS pool, 1.5TiB with 17 percent used) rather than `local-path`. Do not move it to local-path later, and do not point OpenObserve at a local volume. With `ZO_COMPACT_DATA_RETENTION_DAYS=30` and 50Gi, there is comfortable room for logs.

**vmsingle storage**: 10Gi PVC, 2.7Gi used, no expansion allowed. Adequate at 62d retention, but if you also start sending raw logs or longer retention to it, or if series count climbs, it will need a fresh PVC, not a resize.

## 5. Open items

| # | Item | Note |
|---|---|---|
| 1 | Decide the dual remote-write | Metrics are currently being written to both vmsingle and OpenObserve, doubling metric storage for the test. Revert with `kubectl patch deploy -n homelab vmagent-home --type=json -p='[{"op":"remove","path":"/spec/template/spec/containers/0/args/4"}]'` and delete the `default` metrics streams in OpenObserve if the trial ends |
| 2 | Single scraper | Drop `--promscrape.config` from vmsingle helm values so vmagent is the only scraper |
| 3 | Ship logs | journald from home, px1, px2, TrueNAS, plus k3s container logs. That is the real reason to run OpenObserve here |
| 4 | SSRF env | Add `ZO_SKIP_SSRF_CHECKS=true` before creating any LAN webhook destination |
| 5 | Data persistence | Single-node mode with local disk has no replication. The PVC is on TrueNAS, so it survives pod loss but not dataset loss. Object storage mode (`ZO_LOCAL_MODE_STORAGE`) is the next step if this becomes load-bearing |
| 6 | Backup | OpenObserve metadata lives in SQLite inside the PVC. Snapshot the dataset, not just the parquet files |

## 6. References

- OpenObserve quickstart and env vars: https://openobserve.ai/docs/quickstart/
- Architecture, single-node vs HA: https://openobserve.ai/docs/architecture/
- Prometheus remote write ingestion: https://openobserve.ai/docs/reference/api/ingestion/metrics/prometheus/
- Metrics features and PromQL support: https://openobserve.ai/docs/features/metrics/
- Alerts and destinations (includes the SSRF note): https://openobserve.ai/docs/user-guide/analytics/alerts/ and https://openobserve.ai/docs/user-guide/account-administration/management/alert-destinations/
- Dashboard migration (Grafana, Datadog, Kibana, CloudWatch only): https://openobserve.ai/docs/migration/migrate-from-grafana-to-openobserve/dashboards-and-alerts.md
- Docker Hub tags, v1.2.0 released 2026-11-24: https://hub.docker.com/r/openobserve/openobserve/tags
