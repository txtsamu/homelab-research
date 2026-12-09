---
type: investigation
tags: [openobserve, victoriametrics, perses, k3s, observability, cost, removal]
created: 2026-12-09
last_verified: 2026-12-09
status: current
---

# OpenObserve trial on home: 37-hour usage, then full removal

## Why it was there

OpenObserve v1.2.0 ran in the `homelab` namespace from 2026-12-08 08:00 WIB as a metrics UI + dashboard layer, dual-written from `vmagent-home` alongside VictoriaMetrics. VictoriaMetrics stayed the source of truth; OO was a second copy with its own dashboards (8 Perses dashboards converted into 9 OO ones).

## Measured usage (VictoriaMetrics history, 2026-12-09 21:00 WIB)

Perses had 86 days of history, OO had 37 hours. Same scrape source for both.

| Metric | OpenObserve | Perses + MariaDB |
|---|---|---|
| CPU avg / peak | 0.17 / 0.18 cores (2 core limit) | 0.0004 / 0.003 |
| Memory avg / peak | 1.31 GiB / 1.43 GiB (2 GiB limit) | 66 MiB / 98 MiB |
| MariaDB memory | n/a (embedded) | 102 MiB avg / 124 MiB |
| Disk growth | +2.7 GiB/day (116 MiB/h, straight line over 37 h) | flat, 163 MiB total after 86 days |
| Data held | 3038 streams, 402.9M docs, 243 GB logical, 1.18 GB Parquet | 8 dashboards / 383 panels, 1.6 MiB schema, stores no metrics |

The fair storage comparison is against VictoriaMetrics, which holds the *same* metric stream: 3.03 GB for 86 days (~35 MB/day) versus OO's 2.7 GiB/day. Roughly 75x the bytes, 8x the RAM, 400x the CPU for identical data.

ZFS allocated 16.5 GiB to the 50 GiB zvol, well above the 4.1 GiB the filesystem reported, because compaction rewrites leave freed blocks allocated until TRIM. Either way the 50 GiB claim would have filled around day 19, before the 30 day retention ever applied.

Conclusion: a full TSDB plus dashboard server is overkill for one k3s node and a handful of dashboards. Perses already does the UI job against VictoriaMetrics for ~170 MiB and no measurable CPU.

## What was removed (2026-12-09)

| Layer | Object |
|---|---|
| k3s | deployment `openobserve`, service `openobserve` (LB 192.168.50.230:5080), secret `openobserve`, pvc `openobserve-data` |
| NAS | zvol `data/k8s-warp-iscsi/pvc-8692b5f7-2686-4fc5-a8a6-7b6b5299df05` destroyed by the PV `Delete` reclaim policy |
| vmagent | second `-remoteWrite.url`, its basicAuth flags, the `openobserve` secret volume (`k8s/vmagent-home.yaml` on fedora) |
| Caddy | route-manager route `monitor`, which also deleted the Technitium `monitor.lan` A record |
| Cloudflare | CNAME `monitor.ssamu.id` and the tunnel ingress rule to `192.168.50.230:5080` |

Untouched on purpose: VictoriaMetrics (62d retention), vmalert, kube-state-metrics, Perses, the scrape config, and the LB pool membership of .230.

## Follow-up: the collector half (same evening)

The OO rollout on 8 Dec also installed an OpenTelemetry pipeline that nobody remembered to remove with it. Both namespaces were 28h old, sitting in a broken state:

| Layer | Object |
|---|---|
| k3s / helm | release `o2c` (chart openobserve-collector-0.10.0) in `openobserve-collector`: DaemonSet agent, StatefulSet gateway, 6 services, secret `openobserve-collector-auth` |
| k3s / cluster | `opentelemetry-operator-system` namespace, 4 OTel CRDs, 2 admission webhooks, 3 ClusterRoles, 2 ClusterRoleBindings |

It exported to `http://openobserve.homelab.svc:5080/api/default/` and had been failing since the delete with `lookup openobserve.homelab.svc.cluster.local: no such host`, retrying and dropping batches (57 items in a single line of the log). Cost while broken: 130 MiB (agent) + 222 MiB (gateway) + 34 MiB (operator), about 0.034 cores, all wasted.

Removed with `helm uninstall o2c`, the two namespaces, the four CRDs, both webhooks, the RBAC and the two aggregated APIServices. Nothing else in the cluster referenced OTel: zero other collector CRs, zero Instrumentations, zero otel env vars in `homelab`.

`cert-manager` was audited at the same time and kept: it is pre-existing (Oct 9) and its only current consumer was the operator's own serving certificate, so it is now idle but available for future TLS. Left alone by choice, along with the empty `default` namespace.


## What was preserved

- `openobserve-archive/dashboards/` in this repo: all 9 OO dashboards as JSON, exported through `/api/default/dashboards` before the delete. OO had no alerts, destinations, pipelines or functions (all empty), so the dashboards are the whole state.
- `openobserve-archive/openobserve.yaml`: the exact manifest that was running.
- `openobserve-home-deploy-and-analysis.md`: the original deploy write-up, credential line redacted.

## Lessons

1. A metrics backend that stores raw samples for dashboards duplicates the TSDB you already trust. If the goal is panels, add a UI, not a second store.
2. Democratic-csi PVCs reclaim as `Delete`. `kubectl delete pvc` is the destructive step, so back up anything living only inside the volume first.
3. ZFS zvol `used` overstates a churning filesystem by 3-4x. Use `kubelet_volume_stats_used_bytes` for growth trends and the zvol figure only for capacity accounting.
4. Route-manager owns both the Caddy vhost and the Technitium record, so one `DELETE /api/routes/<name>` cleans both. The NixOS flake needs no edit for `.lan` hosts.

No external sources were used; every number here was measured on this host.
