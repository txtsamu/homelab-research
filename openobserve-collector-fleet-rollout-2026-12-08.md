---
type: how-to
tags: [openobserve, opentelemetry, otel-collector, observability, k3s, kubernetes, journald, hostmetrics, nixos, homelab, fleet, kube-state-metrics]
created: 2026-12-08
last_verified: 2026-12-08
status: current
---

# OpenObserve collector across the homelab fleet

Deployed the OpenObserve collector to the k3s cluster and to every reachable Linux host, so that pod logs, Kubernetes events, host journald logs and host metrics all land in the self-hosted OpenObserve v1.2.0 instance. Also diagnosed and fixed the empty Kubernetes infrastructure page, and removed duplicated `home` rows from the Kubernetes and Hosts pages.

## Time estimate

About 60 minutes of hands-on work, measured from the timestamps in the rollout logs, plus an investigation that ran in parallel.

| Step | Time | Basis |
|---|---|---|
| Recon: hosts, endpoints, existing metrics | ~10 min | estimate, mixed with reading existing notes |
| OpenTelemetry operator install | ~2 min | 17:13:55 CRDs to operator ready |
| Collector chart install + values fixes | ~3 min | 17:14:57 install, 17:16:42 upgrade |
| Eight host agents (parallel, batches of 3) | ~5.5 min | 17:20:25 first start, 17:25:58 all active |
| `home` NixOS module, build, dry-run, switch | ~4 min | 17:28 env file, 17:31:38 service active |
| KSM label fix and verification | ~10 min | includes the 6 min lookback wait |
| Dedup: agent hostmetrics, gateway KSM, Hosts page | ~20 min | 17:49 upgrade to 18:00 verification |
| Write-up | ~15 min | estimate |

Downloads were the slow part: the collector tarball is about 115 MB per host, and the chart image is about 116 MB.

## Starting state

- OpenObserve v1.2.0 was already running in the single-node k3s cluster on `home` (`homelab/openobserve`), MetalLB service at `192.168.50.230:5080`, 30-day retention, 50Gi PVC.
- `vmagent-home` was already remote-writing Prometheus metrics to `http://openobserve.homelab.svc.cluster.local:5080/api/default/prometheus/api/v1/write`. So cluster metrics were not missing; logs, events and host-level OTLP metrics were.
- Host inventory was taken from the `node` job in ConfigMap `homelab/vmagent-home-config`: `home`, `fedora`, `nas`, `px1`, `px2`, `arm1`, `arm3`, `arm4`. `arm2` had no node-exporter. `mikrotik` is SNMP-only.
- `vps`, `zenx` and `pc` were unreachable (cloudflared tunnels closed) and were left for a later pass.

## Architecture

Two tiers, deliberately different because the hosts are heterogeneous:

1. **Kubernetes**: the official `openobserve-collector` Helm chart (v0.10.0, collector 0.166.0) on top of the OpenTelemetry operator v0.161.0. The agent DaemonSet reads pod logs from `/var/log/pods`, plus hostmetrics from `/hostfs`. The gateway runs kubeletstats, cAdvisor, cluster metrics and Kubernetes events.
2. **Hosts**: the native `otelcol-contrib` 0.166.0 binary (0.151.0 from nixpkgs on `home`) with a journald receiver and hostmetrics, exporting OTLP/HTTP. A container was tried first and rejected because the `journald` receiver shells out to `journalctl`, which the collector image does not contain.

## Step 1: prove the ingestion path

OTLP/HTTP works at `/api/{org}/v1/{signal}`. The org passcode is the intended ingestion credential, not the root password:

```bash
ssh moo@home 'E=$(kubectl -n homelab get secret openobserve -o jsonpath="{.data.ZO_ROOT_USER_EMAIL}" | base64 -d); \
  P=$(kubectl -n homelab get secret openobserve -o jsonpath="{.data.ZO_ROOT_USER_PASSWORD}" | base64 -d); \
  curl -s -u "$E:$P" http://192.168.50.230:5080/api/default/passcode'
```

The response is `{"data":{"passcode":"o2oi_...","user":"monitor@ssamu.id"}}`. Authentication for OTLP is `Basic base64(email:passcode)`. The passcode rotates when `PUT /api/default/passcode?reload=true` is called, so read it after any rotation.

A manual OTLP log POST to `/api/default/v1/logs` returned 200. Records older than 5 hours are dropped with a `partialSuccess` message (`ZO_INGEST_ALLOWED_UPTO` controls this).

## Step 2: Kubernetes collector

```bash
kubectl create ns openobserve-collector
kubectl apply -f https://github.com/open-telemetry/opentelemetry-operator/releases/download/v0.161.0/opentelemetry-operator.yaml
kubectl -n opentelemetry-operator-system rollout status deploy/opentelemetry-operator-controller-manager
```

The chart is not published at the old `openobserve.github.io/helm-charts` URL (404). Install from the repo tarball instead:

```bash
cd ~
curl -sL https://github.com/openobserve/openobserve-helm-chart/archive/refs/heads/main.tar.gz -o o2c.tar.gz
tar -xzf o2c.tar.gz
cp -r openobserve-helm-chart-main/charts/openobserve-collector ~/o2c-chart
cd ~/o2c-chart && helm dependency build   # only needed for the kube-state-metrics subchart
```

The credential is kept in a Secret and referenced with `${env:OO_AUTH}`:

```bash
kubectl -n openobserve-collector create secret generic openobserve-collector-auth \
  --from-literal=authorization="Basic $(printf '%s:%s' "$EMAIL" "$PASSCODE" | base64 -w0)"
```

`~/o2c-values.yaml` on `home`:

```yaml
k8sCluster: home

kube-state-metrics:
  enabled: false            # the cluster already has its own KSM release in ns homelab

autoinstrumentation:
  enabled: false
ebpf:
  enabled: false

exporters:
  otlphttp/openobserve:
    endpoint: http://openobserve.homelab.svc.cluster.local:5080/api/default/
    headers:
      Authorization: ${env:OO_AUTH}
  otlphttp/openobserve_k8s_events:
    endpoint: http://openobserve.homelab.svc.cluster.local:5080/api/default/
    headers:
      Authorization: ${env:OO_AUTH}
      stream-name: k8s_events

agent:
  extraEnv: &ooAuth
    - name: OO_AUTH
      valueFrom:
        secretKeyRef:
          name: openobserve-collector-auth
          key: authorization
  resources:
    requests: { cpu: 50m, memory: 96Mi }
    limits:   { cpu: 300m, memory: 384Mi }
  receivers:
    filelog/std:
      start_at: end         # default "beginning" replays old pod logs that OpenObserve rejects

gateway:
  replicas: 1
  extraEnv: *ooAuth
  resources:
    requests: { cpu: 50m, memory: 96Mi }
    limits:   { cpu: 500m, memory: 512Mi }
```

```bash
export HELM_CACHE_HOME=/tmp/helm-cache HELM_CONFIG_HOME=/tmp/helm-config HELM_DATA_HOME=/tmp/helm-data
helm upgrade --install o2c ./o2c-chart -n openobserve-collector -f o2c-values.yaml --wait --timeout 240s
```

Two collector CRs are created by the operator: `o2c-openobserve-collector-agent` (DaemonSet) and `o2c-openobserve-collector-gateway` (StatefulSet).

## Step 3: host agents

Each host gets:

- `/usr/local/bin/otelcol-contrib` (or `/var/lib/otelcol-o2/otelcol-contrib` on TrueNAS, whose `/usr/local` is read-only).
- `/etc/otelcol-o2/config.yaml`, secret-free.
- `/etc/otelcol-o2/env`, root 0600: `OO_ENDPOINT` and `OO_AUTH`.
- `/etc/systemd/system/otelcol-o2.service`, `Restart=always`, `MemoryMax=192M`, `CPUQuota=50%`.

The pipeline is journald logs to stream `host_logs` and hostmetrics to the Prometheus-compatible metric streams:

```yaml
receivers:
  journald:
    directory: /var/log/journal
    start_at: end
  hostmetrics:
    collection_interval: 30s
    scrapers: { cpu: {}, disk: {}, filesystem: {}, load: {}, memory: {}, network: {}, paging: {}, processes: {} }

processors:
  resource:
    attributes:
      - { key: host.name, value: "${env:HOST_NAME}", action: upsert }
      - { key: deployment.environment, value: homelab, action: upsert }
  batch: { timeout: 10s, send_batch_size: 2000 }

exporters:
  otlphttp/oo_metrics:
    endpoint: ${env:OO_ENDPOINT}
    headers: { Authorization: "${env:OO_AUTH}" }
  otlphttp/oo_logs:
    endpoint: ${env:OO_ENDPOINT}
    headers: { Authorization: "${env:OO_AUTH}", stream-name: host_logs }

service:
  pipelines:
    logs:    { receivers: [journald],   processors: [resource, batch], exporters: [otlphttp/oo_logs] }
    metrics: { receivers: [hostmetrics], processors: [resource, batch], exporters: [otlphttp/oo_metrics] }
```

The rollout script (`/tmp/opencode/o2deploy/deploy-native.sh` in that session, not committed) did, per host, in batches of three: detect `x86_64`/`aarch64`, download `otelcol-contrib_0.166.0_linux_<arch>.tar.gz`, install the binary, write config/env/unit, `systemctl daemon-reload`, `enable`, `restart`, then print the unit state and memory.

Hosts: `fedora`, `arm1`-`arm4`, `px1`, `px2`, `nas`. On `nas` the hostname is `truenas`.

## Step 4: `home` itself (NixOS)

The chart already covers `home`'s pod logs and host metrics, but not the OS journald. Added `hosts/home/observability.nix` to the `home-nixos` flake (commit `c5147a9`), with:

- `environment.etc."otelcol-o2/config.yaml"` from a `pkgs.writeText`, so the config stays in the Nix store and contains no credential.
- `systemd.services.otelcol-o2` using `pkgs.opentelemetry-collector-contrib` (0.151.0 in nixpkgs 26.05), `EnvironmentFile=/var/lib/otelcol-o2/env`, `Environment=HOST_NAME=home`, `MemoryMax=192M`, `CPUQuota=50%`.
- A tmpfiles rule for `/var/lib/otelcol-o2`.

The env file is created imperatively, root 0600, because it is a credential:

```bash
ssh moo@home 'sudo install -D -m 0600 /tmp/otelcol-o2.env /var/lib/otelcol-o2/env'
```

Deployment follows the existing house pattern, from GitHub:

```bash
ssh moo@home 'cd /tmp && sudo nixos-rebuild switch --flake github:txtsamu/home-nixos#home --refresh'
```

## Step 5: the empty Kubernetes page

`https://monitor.lan/web/infra/kubernetes?org_identifier=default` rendered "no data" even though metrics were present. Root cause, found by capturing the page's PromQL calls:

- The page detects clusters from `k8s_*` (kubeletstats) metrics, which carry `k8s_cluster="home"`.
- It builds the node/pod/deployment inventory from `kube_*` (kube-state-metrics) metrics, which carried no `k8s_cluster` label at all.
- Every inventory row therefore got cluster `""`, the page filtered to `home`, and showed zero rows. With exactly one detected cluster the picker locks to it, so there was no "All" escape hatch.

The `kube_*` data came from `vmagent-home`, which scrapes `kube-state-metrics.homelab.svc.cluster.local:8080` without external labels. The fix was one label on that job:

```yaml
- job_name: kube-state-metrics
  static_configs:
  - targets:
    - kube-state-metrics.homelab.svc.cluster.local:8080
    labels:
      k8s_cluster: home
```

Applied by editing ConfigMap `homelab/vmagent-home-config`, backing up the old `scrape.yml` to `/home/moo/vmagent-home-config.backup-before-k8scluster-20261208.yml`, then `kubectl apply` plus `kubectl rollout restart deploy/vmagent-home`.

The chart gateway expects `kube-state-metrics.kube-system.svc.cluster.local:8080`; that target stays broken because the existing KSM is a separate Helm release (`kube-state-metrics` v8.8.0 in `homelab`) whose cluster-scoped resources cannot be adopted by the `o2c` release. A temporary ExternalName shim was tested and removed to avoid storing two labeled copies of every `kube_*` series.

## Step 6: remove the duplicate `home`

The first verification looked right until the same physical host showed up twice in host metrics:

- `home`, from the native collector on the NixOS host.
- `o2c-openobserve-collector-agent-collector-4xxqs`, from the chart agent's `hostmetrics` receiver, because `resourcedetection`'s `system` detector set `host.name` to the collector pod's hostname.

The agent already runs `kubeletstats`, and vmagent already scrapes node-exporter, so the agent's hostmetrics was pure duplication. Two value changes fixed it:

```yaml
agent:
  receivers:
    hostmetrics: null          # drop the duplicate host metrics
  processors:
    resource:
      attributes:
        - key: host.name
          value: ${env:K8S_NODE_NAME}
          action: upsert
  service:
    pipelines:
      metrics:
        receivers: [kubeletstats]
        processors:
          - memory_limiter
          - resourcedetection
          - attributes
          - k8sattributes
          - resource
          - batch
```

The `resource` processor pins `host.name` to the node name, so kubeletstats stops reporting the pod name as a host.

The gateway's copy of the `kube_*` series was a second problem. Deleting the ExternalName shim did not stop the gateway: its HTTP keep-alive connection to the old ClusterIP stayed open, so it kept scraping the `homelab` KSM and writing a second labeled series set (`server_address`/`service_name` instead of `instance`/`job`). Deleting the gateway pod forced a new DNS lookup, the target now fails with `no such host`, and only vmagent's labeled scrape remains. The failed scrape is logged every 30s but writes no data.

The Hosts page needed one more cleanup. It builds its row list from `system_cpu_load_average_15m` over a 3-hour window and displays `k8s_node_name` as the row name. Two earlier agent pods (`...-pjlw7` and `...-4xxqs`) still had hostmetrics samples in that window tagged `k8s_node_name=home`, so the page showed three rows all named `home`: the real host plus the two dead pods. No new samples arrive now that hostmetrics is gone, but the old ones live for 3 hours. With approval, I deleted the stream:

```bash
curl -X DELETE -u "$E:$P" \
  "http://192.168.50.230:5080/api/default/streams/system_cpu_load_average_15m?type=metrics"
```

The active hosts re-reported within 30s. `system_cpu_load_average_15m` then held exactly nine `host_name` values, one `home`, and a browser re-check at 18:03 confirmed 9 rows, 9 active, one `home`. The delete drops up to 3h of load-average history; every other stream is untouched. The old pods' `system_cpu_load_average_1m`/`5m` samples remain but are unreachable from the page because the pods are not in the host list.

## Verification

Host units, all `active`, zero restarts after rollout:

| Host | Collector | Memory |
|---|---|---|
| fedora | 0.166.0 | ~70 MiB |
| arm1 | 0.166.0 | ~58 MiB |
| arm2 | 0.166.0 | ~71 MiB |
| arm3 | 0.166.0 | ~53 MiB |
| arm4 | 0.166.0 | ~50 MiB |
| px1 | 0.166.0 | ~63 MiB |
| px2 | 0.166.0 | ~61 MiB |
| nas (truenas) | 0.166.0 | ~83 MiB |
| home | 0.151.0 | ~192 MiB (at the cgroup cap, `oom_kill 0`) |

Logs in OpenObserve, `host_logs` grouped by host over 30 minutes:

```sql
SELECT host_name, count(*) AS n, max(_timestamp) AS last FROM "host_logs" GROUP BY host_name
```

Returned rows for `home`, `fedora`, `truenas`, `px1`, `px2`, `arm1`, `arm2`, `arm3`, `arm4`.

Host metrics, PromQL:

```promql
count by (host_name) (system_cpu_time)
```

Returned exactly nine hosts: `64` samples for `home` (8 cores) and `8` for each of the other eight, all with `deployment_environment="homelab"`. After Step 6 the phantom `o2c-openobserve-collector-agent-collector-*` entry is gone.

Kubernetes signals:

- `default` log stream: ~99k records from pod logs.
- `k8s_events`: 278 records.
- `k8s_node_cpu_usage`, `k8s_pod_cpu_usage`, `kube_pod_info`, `kube_deployment_spec_replicas`: present.

Page fix:

```promql
count by (k8s_cluster) (kube_node_info)
count by (k8s_cluster) (kube_pod_info)
count by (k8s_cluster) (kube_deployment_spec_replicas)
```

After the label change and the 5-minute lookback for old samples, only `k8s_cluster="home"` remains.

Duplicate check after Step 6:

```promql
count by (host_name) (system_cpu_time)
count by (host_name,k8s_node_name) (last_over_time(system_cpu_load_average_15m[3h]))
count by (k8s_cluster) (kube_node_info)
count by (k8s_cluster) (kube_pod_info)
count by (k8s_cluster) (kube_deployment_spec_replicas)
```

`system_cpu_time` returns the nine real hosts only. `system_cpu_load_average_15m` over 3h returns nine hosts with one `home`. `kube_node_info` is 1 series, `kube_pod_info` is 47 (was 94), and `kube_deployment_spec_replicas` is 43 (was 86). The Hosts page shows one `home`, and the Kubernetes page shows one node.

The Kubernetes page was also re-checked in a browser: the cluster picker offers only `home`, the tree shows 1 node, 11 namespaces, 47 pods and 43 deployments, and there is no empty cluster entry, no missing-cluster-label banner, and no "hasn't reported" card.

## Gotchas

- **Container journald does not work.** The `journald` receiver runs `journalctl`, and `otel/opentelemetry-collector-contrib` has no `journalctl`. The first deploy failed with `exec: "journalctl": executable file not found in $PATH`. Native binary fixes it.
- **OpenObserve rejects records older than 5 hours.** The chart's filelog default `start_at: beginning` replayed historical pod logs and produced thousands of `partialSuccess` warnings. `start_at: end` is required.
- **Chart repo URL is dead.** `https://openobserve.github.io/helm-charts/index.yaml` returns 404. Clone the repo tarball and `helm dependency build`.
- **Helm cache permission.** `/home/moo/.cache/helm` is root-owned on `home`. Use `HELM_CACHE_HOME=/tmp/...` or fix ownership.
- **Duplicate YAML keys silently drop settings.** Appending a second top-level `agent:` block overwrote the first, losing `extraEnv` and resources. Helm merged only the last key.
- **TrueNAS has a read-only `/usr/local`.** Install the binary under `/var/lib/otelcol-o2` there.
- **`px2` has no `sudo`.** The rollout must run directly as root when `id -u` is 0.
- **Fedora SELinux blocks execution from `/var/lib`.** Keep the binary in `/usr/local/bin` where `/usr/local` is writable; SELinux labels it `bin_t`, while a copied binary under `/var/lib` fails `EXEC` with permission denied.
- **The chart's KSM conflicts with an existing release.** Enabling `kube-state-metrics` fails with `ClusterRole "kube-state-metrics" ... cannot be imported` because the existing release owns it. Keep it disabled and label the existing vmagent scrape.
- **A deleted Service does not break an existing keep-alive scrape.** Deleting the ExternalName shim left the gateway's TCP connection to the old ClusterIP alive, so it kept writing a second `kube_*` series set. Restarting the gateway pod was required.
- **OpenObserve's Hosts page uses `k8s_node_name` as the display name.** It builds rows from `system_cpu_load_average_15m` over a 3-hour window and renders `k8s_node_name ?? host_name`. Dead agent pods that ran hostmetrics with `k8s_node_name=home` therefore look like extra `home` rows for 3 hours after they stop. Removing hostmetrics stops new ones; deleting the stream clears the old ones immediately.
- **`_search` returns 400 on metric streams.** OpenObserve v1.2.0 serves metrics through PromQL (`/api/default/prometheus/api/v1/query`), not SQL `_search`. Use PromQL for anything under `stream_type=metrics`.
- **Stream statistics lag.** `/api/default/streams` reports `doc_num: 0` for OTLP-created streams that do contain data. Do not use it as a health check.
- **The flake deploy pulled in a pending nixpkgs bump.** `main` had just taken `flake.lock: Update (#24)`, so the switch restarted k3s, caddy and other services and moved k3s from 1.35.8 to 1.35.10. The collector change itself only added the unit.

## What was not verified / open items

- `vps`, `zenx` and `pc` were unreachable and have no agent yet. Avoid the same container approach; install the native binary when their tunnels return.
- `mikrotik` cannot run a collector. It stays SNMP-scraped by `snmp-exporter`.
- The chart gateway still logs a failed scrape for `kube-state-metrics.kube-system.svc.cluster.local` every 30s. Harmless but noisy; consolidating KSM into one source is deliberate future work.
- cAdvisor/prometheus-autodiscovery on the gateway times out against the MetalLB speaker `192.168.50.200:7472`. Pre-existing, unrelated to this rollout.
- The collector agent's `failed to read usage at /hostfs/root/evomem-kb: permission denied` error, which it used to log every 30s, disappeared when its `hostmetrics` receiver was removed.
- Metrics are still double-covered in places: vmagent scrapes node-exporter and KSM, the chart scrapes kubeletstats and cAdvisor. The hostmetrics duplicate on `home` is gone after Step 6. Labels differ, but quotas and dashboards should be reviewed before adding more.
- The Hosts page's OS column is `—` for `home` because the native collector does not send `os.type`; the removed agent pods did. Cosmetic. Add `os.type=linux` to the host collector resource attributes if the column matters.
- `vmagent-home` still carries the OpenObserve basic-auth credential URL-encoded in its `-remoteWrite.url` argument, visible in the pod spec. A Secret-backed flag would be better.

## References

- [openobserve-collector Helm chart README](https://github.com/openobserve/openobserve-helm-chart/blob/main/charts/openobserve-collector/README.md)
- [OpenObserve OTLP ingestion docs](https://openobserve.ai/docs/ingestion/logs/otlp/)
- [OpenTelemetry operator releases](https://github.com/open-telemetry/opentelemetry-operator/releases)
- [opentelemetry-collector-releases v0.166.0](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.166.0)
- [hostmetrics receiver](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/receiver/hostmetricsreceiver)
- [journald receiver](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/receiver/journaldreceiver)
- [OpenObserve v1.2.0 release](https://github.com/openobserve/openobserve/releases/tag/v1.2.0)

## Related

- [[px2-perses-monitoring-added]]
- [[checkmk-k8s-deployment-monitor-lan]]
- [[home-k8s-resource-rightsizing-victoriametrics]]
- [[rancher-monitoring-kubelet-vmservicescrape-broken-relabel-2026-11-12]]
- [[k3s-workload-upgrade-pinned-tags-2026-10-09]]
