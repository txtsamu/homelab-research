---
type: how-to
tags: [monitoring, perses, victoriametrics, vmagent, vmalert, alertmanager, uptime-kuma, cekping-agent, cgroup-exporter, blackbox, snmp, pve-exporter, nixos, home, migration, plan, parallel-subagents]
created: 2026-12-24
last_verified: 2026-12-24
status: current
---

# Post-migration monitoring fix plan for `home` (k3s -> NixOS-native)

Companion runbook to [[k3s-to-nixos-native-migration-plan-2026-12-24]] (Phase 6 & post-cutover) and [[home-nixos-disaster-recovery-runbook-2026-12-24]]. Audited live on 2026-12-24 against `home`'s `vmagent-home-config` (26 scrape jobs), `vmalert-rules` (5 groups / 21 alerts), Uptime Kuma embedded MariaDB (14 active monitors), and all 8 Perses dashboards (383 panels documented in [[perses-dashboards-audit-and-expansion-2026-11-05]] and [[perses-proxmox-dashboard-host-selector-2026-12-09]]).

**Nothing was changed** during this audit; all commands below are ready for Phase 6 / post-migration execution using parallel subagents.

## Time estimate

All durations below are **estimates** (based on the measured 30-min parallel 4-subagent Perses audit run in [[perses-dashboards-audit-and-expansion-2026-11-05]]):

- **Total wall-clock time (parallelized across 4 subagents):** **~1.5–2.5 hours** (vs ~4–6 hours sequentially).
- **Wave M1 (Scrape rewrite + exporters + `cgroup_exporter` + `vmalert` rules):** ~30–45 min (parallel module authoring -> 1 `nixos-rebuild test`/`switch`).
- **Wave M2 (Parallel Perses dashboard rewrites across 4 subagents + proxy verification harness):** ~30–45 min.
- **Wave M3 (Uptime Kuma MariaDB check, `cekping-agent` `NET_RAW`, `vm-bot`, Telegram alert fire drill):** ~20–30 min.

## Current live monitoring inventory (verified 2026-12-24)

*(Already retired before this plan — do NOT migrate: **Checkmk** removed 2026-10-29, **OpenObserve** + `otelcol-o2` removed 2026-12-09.)*

| Tool | Current State on `home` | What Breaks After k3s Removal | Post-Migration Native Target |
|---|---|---|---|
| **VictoriaMetrics (`vmsingle`)** | StatefulSet, 3.1 GiB on local-path, 62d retention | Pod/PVC disappears; DNS `vmsingle-*.svc.cluster.local:8428` dies | `services.victoriametrics` on `127.0.0.1:8428`, `/var/lib/victoriametrics` (copy 3.1G data) |
| **`vmagent-home`** | Deployment, 26 scrape jobs | 7 k3s-only jobs die; 11 jobs reference `*.svc.cluster.local`; **9 `blackbox-http` targets point at MetalLB VIPs `.240`–`.251` / Perses ClusterIP!** | `services.vmagent` on `127.0.0.1:8429`, rewritten static scrape config (19 clean jobs + self-scrapes) |
| **`vmalert`** | Deployment, 5 rule groups / 21 alerts | `metallb` rule (`MetalLBPoolNearlyFull`) becomes dead; broken OpenObserve remote-write spams DNS errors; zero alerts for systemd units, backups, HTTP probes, or NFS mounts | `services.vmalert.instances.home` on `127.0.0.1:8880`, drop `metallb` + OpenObserve, add 4 NixOS-native rules |
| **Alertmanager** | Deployment, Telegram via `vm-bot` secret, `emptyDir` silences | DNS `alertmanager.homelab.svc.cluster.local:9093` dies | `services.prometheus.alertmanager` on `127.0.0.1:9093`, persistent silences, agenix `EnvironmentFile` (`$$` escaped) |
| **Exporters on `home`** | `node-exporter` (DS), `blackbox-exporter`, `snmp-exporter`, `pve-exporter` (`px1`), `pve-exporter-px2` (`px2`), `cgroup-exporter` (DS), `kube-state-metrics` | All in-cluster exporter Service DNS dies; `kube-state-metrics` obsolete; dropping `cgroup-exporter` would blind per-service CPU/RAM! | Native `services.prometheus.exporters.{node,blackbox,snmp,pve}` (1 `pve` instance for `px1`+`px2`!) + **keep `cgroup-exporter`** (`quadlet-nix`) for per-systemd-unit CPU/RAM; drop `kube-state-metrics` |
| **Fleet exporters (remote)** | `node_exporter` on `nas`, `fedora`, `px1`, `px2`, `arm1`–`arm4`; `smartctl_exporter` on `nas:9633`; `cloudflared` metrics on `px1:20241`, `arm1:20241` | None break! Add `home` `cloudflared` metrics too | Keep scraping all remote LAN IPs unchanged |
| **Perses (`perses.lan`)** | v0.55.0 + MariaDB, **8 dashboards / 383 panels** (stored ONLY in DB!) | Datasource points at `vmsingle-*.svc.cluster.local:8428`; **Dashboard `04` (143 panels) is 100% k8s/CoreDNS/MetalLB/cert-manager**; Dashboard `01` has 2 pod panels; Dashboard `08` has k8s container-memory panels | `services.perses` on `127.0.0.1:8083` with **file DB** (git-tracked JSON!), datasource `http://127.0.0.1:8428`, rewrite `01`, replace `04` (`nixos-services`), rewrite `08`, verify all 8 via proxy harness |
| **Uptime Kuma (`uptime.lan`, `up.ssamu.id`)** | v2.5.8, **embedded MariaDB (`kuma` DB, NOT SQLite!)**, 14 active monitors, Telegram `@txtcybr_bot` | Raw `kuma.db` is 0 bytes (must dump embedded MariaDB!); monitor #10 still named `pihole` (points to `.200`) | `services.uptime-kuma` on `127.0.0.1:3001` backed by host `services.mysql` (`UPTIME_KUMA_DB_TYPE=mariadb`, included in `mysqlBackup`); keep all 14 monitors, optionally rename #10 -> `home` |
| **`vm-bot`** | Local Node/TS Telegram bot (`/monitors`, `/down`, `/monitor`) | Hardcodes `KUMA_METRICS_URL=http://uptime-kuma.homelab.svc.cluster.local:3001/metrics` and `KUMA_UI_URL=http://192.168.50.247:3001` | Native `systemd.services.vm-bot` (`127.0.0.1:3001/metrics`, `https://uptime.lan`) |
| **`cekping-agent`** | Outbound ping agent to `cekping.id:50051` | Needs `Network=host` + `AddCapability=NET_RAW` for raw ICMP pings (see [[cekping-agent-podman-quadlet-deploy]]) | `quadlet-nix` pinned to live digest `sha256:7384...` with `Network=host`, `AddCapability=NET_RAW`, agenix `EnvironmentFile` |

## Parallel subagent execution architecture

```mermaid
flowchart TD
    subgraph M1["Wave M1: Parallel Config & Exporter Authoring (3 Agents — Disjoint Files)"]
        M1A["Agent M1-A: monitoring-scrape.nix (19-job rewrite + 9 blackbox-http VIP fixes)"]
        M1B["Agent M1-B: monitoring-exporters.nix (node/blackbox/snmp/pve + cgroup-exporter)"]
        M1C["Agent M1-C: monitoring-tsdb.nix (victoriametrics + vmalert +4 rules + Alertmanager)"]
    end

    G1["Coordinator: Wire imports -> nixos-rebuild test -> switch -> verify all targets UP"]

    subgraph M2["Wave M2: Parallel Perses Dashboard Fix & Verification (4 Agents)"]
        M2A["Agent M2-A: Update datasource -> 127.0.0.1:8428 + fix 01 Overview & 02 Services"]
        M2B["Agent M2-B: Archive 04 k8s -> build new 04 NixOS Services, Quadlets & Backups"]
        M2C["Agent M2-C: Rewrite 08 Tunnels & Monitoring Stack (cgroup slices + home cloudflared)"]
        M2D["Agent M2-D: Proxy-verify untouched 03 Hosts, 05 NAS, 06 Proxmox, 07 MikroTik"]
    end

    G2["Coordinator: Commit declarative Perses JSON to home-nixos + run full 8-dashboard harness"]

    subgraph M3["Wave M3: Parallel Alerting & Uptime Verification (3 Agents)"]
        M3A["Agent M3-A: Fire synthetic Alertmanager -> Telegram test alert + check backup rule"]
        M3B["Agent M3-B: Verify Uptime Kuma 14 monitors + vm-bot /monitors + cekping-agent"]
        M3C["Agent M3-C: Confirm 0 dead k8s targets, 0 OpenObserve logs, 62d VM history intact"]
    end

    M1A --> G1
    M1B --> G1
    M1C --> G1
    G1 --> M2A
    G1 --> M2B
    G1 --> M2C
    G1 --> M2D
    M2A --> G2
    M2B --> G2
    M2C --> G2
    M2D --> G2
    G2 --> M3A
    G2 --> M3B
    G2 --> M3C
```

---

## Wave M1: Exact scrape jobs, exporters & alert rule changes

### 1. Complete `vmagent` scrape job migration map (26 live jobs -> 19 native jobs)

| Live Job | Action | Exact Native Target / Fix |
|---|---|---|
| `kubernetes-nodes-cadvisor`, `kubernetes-nodes`, `kube-state-metrics`, `coredns`, `cert-manager`, `metallb`, `metallb-controller` | **DROP (7 jobs)** | Replaced by native `node` (`systemd` collector) + `cgroup` (`cgroup_exporter`) |
| `node` | **KEEP (8 hosts)** | `192.168.50.{200,20,10,30,40,42,43,50}:9100` — enable `systemd` collector on `home` (`services.prometheus.exporters.node.enabledCollectors = [ "systemd" ];`) |
| `smartctl` | **KEEP** | `192.168.50.10:9633` (TrueNAS) |
| `cloudflared` | **EXTEND** | `192.168.50.30:20241`, `192.168.50.40:20241`, **plus `127.0.0.1:20241`** (`home` `cloudflared` metrics if enabled in `tunnel.nix`) |
| `victoriametrics`, `perses`, `vmagent`, `vmalert`, `alertmanager` | **REPOINT** | `127.0.0.1:8428`, `127.0.0.1:8083`, `127.0.0.1:8429`, `127.0.0.1:8880`, `127.0.0.1:9093` |
| `pve` + `pve-px2` | **CONSOLIDATE** | Single native `services.prometheus.exporters.pve` at `127.0.0.1:9221` with `px1` and `px2` modules in agenix `pve.yml`; **preserve `job="pve"` and `host="px1"`/`"px2"` labels** so Dashboard `06 · Proxmox VE` works unchanged! |
| `snmp-mikrotik`, `snmp-if_mib` | **REPOINT** | `replacement: 127.0.0.1:9116` (native `services.prometheus.exporters.snmp`, target `192.168.50.1`) |
| `blackbox-icmp`, `blackbox-icmp-px2`, `blackbox-internet`, `blackbox-dns`, `blackbox-http-px2` | **REPOINT** | `replacement: 127.0.0.1:9115` (native `services.prometheus.exporters.blackbox`) — keep all targets & `name` labels identical! |
| **`blackbox-http`** | **REPOINT 9 VIP TARGETS + ADD 3** | Update exporter to `127.0.0.1:9115` AND rewrite the 9 k3s targets below (keeping the **exact same `name` label** so 62d SLA history in Dashboard `02` stays continuous!): |
| **`cgroup`** | **KEEP (`quadlet-nix`)** | `127.0.0.1:9306` (`treydock/cgroup_exporter:v1.3.1` pinned digest, mounts `/sys/fs/cgroup:ro`) — gives per-systemd-unit CPU/memory for Dashboards `04` & `08`! |
| **`uptime-kuma` (NEW, optional)** | **ADD** | `127.0.0.1:3001/metrics` (with Kuma API key from agenix) for correlating Kuma monitor status in VictoriaMetrics |

#### Exact `blackbox-http` target rewrites (9 changed + 3 added, 8 remote unchanged)

| Target `name` label (preserve!) | Old k3s VIP / ClusterIP | New NixOS-Native Target |
|---|---|---|
| `bookstack` | `http://192.168.50.241` | `http://127.0.0.1:8082` |
| `copyparty` | `http://192.168.50.242:3923` | `http://127.0.0.1:3923` |
| `couchdb` | `http://192.168.50.243:5984` | `http://127.0.0.1:5984/_up` |
| `uptime-kuma` | `http://192.168.50.247:3001` | `http://127.0.0.1:3001` |
| `forgejo` | `http://192.168.50.249:3500` | `http://127.0.0.1:3500` |
| `nextcloud` | `http://192.168.50.250` | `http://127.0.0.1:8081/status.php` |
| `immich` | `http://192.168.50.251:2283` | `http://127.0.0.1:2283/api/server/ping` |
| `gowa` | `http://192.168.50.240:3000` | `http://127.0.0.1:3002` |
| `perses` | `http://perses.homelab.svc.cluster.local:8080` | `http://127.0.0.1:8083` |
| `memos` *(new)* | *(not probed)* | `http://127.0.0.1:5230/healthz` |
| `passbolt` *(new)* | *(not probed)* | `http://127.0.0.1:8084/healthcheck.json` |
| `hoodik` *(new)* | *(not probed)* | `http://127.0.0.1:5443` |
| Remote/host targets *(unchanged)* | `https://192.168.50.30:8006`, `https://192.168.50.50:8006`, `https://192.168.50.10`, `http://192.168.50.1`, `http://192.168.50.{40,42,43,200}:5380`, `http://192.168.50.200:7700` | Keep identical |

### 2. `vmalert` rule updates (21 live alerts -> 24 native alerts)

- **Keep unchanged (20 rules across 4 groups):** `arm4` (7 rules), `arm1` (`Arm1DiskFull`), `hosts` (`HostDiskFull`, `NasPoolFull`, `DiskCrcErrorsRising`, `DiskBadSectors`, `DiskSmartFailed`, `HostRebooted`, `HostNodeExporterDown`, `TechnitiumDnsDown`), `px2` (4 rules).
- **Delete (1 dead k3s group):** `metallb` (`MetalLBPoolNearlyFull`).
- **Add new group `home-nixos` (4 critical alerts):**

```yaml
- name: home-nixos
  rules:
    - alert: SystemdUnitFailed
      expr: node_systemd_unit_state{host="home",state="failed"} == 1
      for: 2m
      labels: { severity: warning, host: home }
      annotations:
        summary: "NixOS systemd unit failed on home: {{ $labels.name }}"

    - alert: BackupServiceFailed
      expr: node_systemd_unit_state{host="home",name=~"(restic-backups-nas|postgresqlBackup|mysqlBackup|sqlite-backup)\\.service",state="failed"} == 1
      for: 1m
      labels: { severity: critical, host: home }
      annotations:
        summary: "Homelab backup failed on home: {{ $labels.name }}"

    - alert: HomeServiceHttpDown
      expr: probe_success{job="blackbox-http"} == 0
      for: 3m
      labels: { severity: warning }
      annotations:
        summary: "HTTP probe down: {{ $labels.name }} ({{ $labels.instance }})"

    - alert: NfsMountMissing
      expr: absent(node_filesystem_avail_bytes{host="home",mountpoint="/mnt/photos"}) or absent(node_filesystem_avail_bytes{host="home",mountpoint="/mnt/immich-upload"}) or absent(node_filesystem_avail_bytes{host="home",mountpoint="/mnt/nextcloud"})
      for: 3m
      labels: { severity: critical, host: home }
      annotations:
        summary: "Critical TrueNAS NFS mount missing on home"
```

---

## Wave M2: Perses 8-dashboard post-migration fix plan (parallelizable)

All 8 Perses dashboards move out of MariaDB into **declarative file DB JSON** (`/var/lib/perses/data` / provisioned from `home-nixos`), eliminating the single-point-of-failure DB risk documented in [[perses-dashboards-audit-and-expansion-2026-11-05]].

| # | Dashboard ID | Panels | Impact of k3s Removal | Owner Agent & Exact Fix |
|---|---|---|---|---|
| 01 | `homelab-overview` | 28 | 2 k8s panels (`pods running / unhealthy`) go blank | **Agent M2-A:** Replace pod stats with `count(node_systemd_unit_state{host="home",state="active"})`, `sum(node_systemd_unit_state{host="home",state="failed"}) or vector(0)`, and Restic backup status; update global datasource URL to `http://127.0.0.1:8428` |
| 02 | `services-probes` | 21 | 9 HTTP probes red until `blackbox-http` rewritten | **Agent M2-A:** Verify all probes green with rewritten `127.0.0.1` targets + new `memos`/`passbolt`/`hoodik` probes; confirm 7d SLA history continuous |
| 03 | `hosts-node-exporter` | 39 | None (pure `node_exporter`) | **Agent M2-D:** Run proxy harness to confirm 0 `EMPTY` / 0 `NaN` |
| 04 | `node-and-cluster` | 143 | **100% dead** (KSM, cAdvisor, kubelet, CoreDNS, MetalLB, cert-manager) | **Agent M2-B:** Export & archive old `node-and-cluster.json` into `homelab-research/perses-archive/`; replace with **`04 · NixOS Services, Quadlets & Backups`** (`nixos-services`) using `node_systemd_unit_state`, `cgroup_exporter` (top services by CPU/RAM/OOM), NFS & `evomem-kb` mount usage, and backup unit states |
| 05 | `nas-storage` | 42 | None (TrueNAS `node_exporter` + `smartctl`) | **Agent M2-D:** Run proxy harness to confirm 0 `EMPTY` / 0 `NaN` |
| 06 | `proxmox` | 30 | None if `pve` job preserves `host="px1"`/`"px2"` | **Agent M2-D:** Verify `var-host=All`, `px1`, `px2` dropdowns via proxy |
| 07 | `network-router` | 36 | None once `snmp-exporter` moves to `127.0.0.1:9116` | **Agent M2-D:** Run proxy harness to confirm MikroTik interfaces & health green |
| 08 | `tunnels-and-stack` | 36 | Monitoring-pods table & memory panels query k8s `container=~"vmsingle\|..."` | **Agent M2-C:** Rewrite monitoring-service memory/CPU panels to `cgroup_exporter` (`system.slice/(victoriametrics\|vmagent\|vmalert-home\|alertmanager\|perses).service`) + `process_resident_memory_bytes{job=~"victoriametrics\|vmagent\|vmalert\|alertmanager\|perses"}`; add `home` `cloudflared` panel |

### Automated Perses verification harness (run after Wave M2)

Always test every panel query through Perses's browser-facing proxy (`POST https://perses.lan/proxy/globaldatasources/victoriametrics/api/v1/query`), not VictoriaMetrics directly:

```bash
# Run from moo@fedora against https://perses.lan (verifies all dashboards, flags EMPTY / NaN / HTTP errors)
python3 - <<'PY'
import json, re, ssl, time, urllib.parse, urllib.request

ctx = ssl._create_unverified_context()
base = "https://perses.lan"

def get_json(path):
    with urllib.request.urlopen(urllib.request.Request(base + path), context=ctx, timeout=15) as r:
        return json.loads(r.read().decode())

def query_vm(expr):
    expr = re.sub(r'\$__range', '1h', expr)
    expr = re.sub(r'\$(host|guest|disk|interface|service|job|namespace)', '.*', expr)
    data = urllib.parse.urlencode({"query": expr}).encode()
    req = urllib.request.Request(base + "/proxy/globaldatasources/victoriametrics/api/v1/query", data=data)
    with urllib.request.urlopen(req, context=ctx, timeout=15) as r:
        return json.loads(r.read().decode())

dashes = get_json("/api/v1/projects/default/dashboards")
bad = []
for d in sorted(dashes, key=lambda x: x["spec"]["display"]["name"]):
    title = d["spec"]["display"]["name"]
    panels = d["spec"].get("panels", {})
    ok = empty = err = 0
    for pid, p in panels.items():
        for q in p.get("spec", {}).get("queries", []):
            expr = q.get("spec", {}).get("plugin", {}).get("spec", {}).get("query")
            if not expr:
                continue
            try:
                res = query_vm(expr)
                series = res.get("data", {}).get("result", [])
                if not series:
                    empty += 1
                    bad.append((title, pid, "EMPTY", expr[:80]))
                else:
                    ok += 1
            except Exception as e:
                err += 1
                bad.append((title, pid, f"ERR:{e}", expr[:80]))
            time.sleep(0.15)
    print(f"{title:45s} ok={ok:3d} empty={empty:2d} err={err:2d}")

if bad:
    print("\n--- Issues to inspect ---")
    for row in bad[:40]:
        print(" ", row)
PY
```

---

## Wave M3: Alerting fire drill, Uptime Kuma & `cekping-agent` verification

Run 3 read-only/verification checks in parallel after Wave M1 + M2 land:

```bash
# Agent M3-A: Verify vmalert rules loaded + fire a real synthetic Telegram test alert through Alertmanager
ssh moo@home '
  set -e
  curl -fsS http://127.0.0.1:8880/api/v1/groups | jq ".data.groups | map({name, rules: (.rules|length)})"
  curl -fsS -X POST http://127.0.0.1:9093/api/v2/alerts -H "Content-Type: application/json" -d "[{
    \"labels\": {\"alertname\": \"PostMigrationTestAlert\", \"severity\": \"warning\", \"host\": \"home\"},
    \"annotations\": {\"summary\": \"NixOS-native Alertmanager -> Telegram test OK\"}
  }]"
  sleep 3
  curl -fsS http://127.0.0.1:9093/metrics | grep -E "alertmanager_notifications_(total|failed_total).*telegram"
'

# Agent M3-B: Verify Uptime Kuma (14 monitors on host MariaDB), vm-bot, and cekping-agent
ssh moo@home '
  set -e
  sudo mariadb kuma -e "SELECT COUNT(*) AS active_monitors FROM monitor WHERE active = 1;"
  curl -sk -o /dev/null -w "uptime.lan HTTP %{http_code}\n" https://uptime.lan/
  systemctl is-active uptime-kuma vm-bot cekping-agent
  journalctl -u cekping-agent --since "5 min ago" --no-pager | tail -n 10
  journalctl -u vm-bot --since "5 min ago" --no-pager | tail -n 10
'

# Agent M3-C: Confirm 0 down vmagent targets, 0 OpenObserve logs, and 62d TSDB history preserved
ssh moo@home '
  set -e
  curl -fsS http://127.0.0.1:8429/api/v1/targets | jq ".data.activeTargets | group_by(.health) | map({health: .[0].health, count: length})"
  curl -fsS "http://127.0.0.1:8428/api/v1/query?query=count(up)&time=$(date -d \"7 days ago\" +%s)" | jq ".data.result"
  journalctl -u vmalert-home --since "10 min ago" | grep -iE "openobserve|error" || echo "VMALERT CLEAN"
'
```

**Pass criteria:**
- Every `vmagent` target `health == "up"` (0 down).
- `vmalert` reports 5 groups / 24 rules all `ok`, zero OpenObserve DNS errors, and Telegram receives `PostMigrationTestAlert` with `failed_total == 0`.
- Perses harness reports 0 `EMPTY` / 0 `ERR` across all 8 dashboards (including new `04 · NixOS Services, Quadlets & Backups`).
- Uptime Kuma shows all 14 monitors intact on host `services.mysql`, `vm-bot` responds to `/monitors` in Telegram, and `cekping-agent` connects to `cekping.id:50051` cleanly with `NET_RAW`.

## Related

- [[k3s-to-nixos-native-migration-plan-2026-12-24]]
- [[home-nixos-disaster-recovery-runbook-2026-12-24]]
- [[perses-dashboards-audit-and-expansion-2026-11-05]]
- [[perses-proxmox-dashboard-host-selector-2026-12-09]]
- [[arm4-uptime-kuma-flapping-and-persistent-journal]]
- [[cekping-agent-podman-quadlet-deploy]]
- [[openobserve-removal-and-usage-comparison-2026-12-09]]

## References

- [NixOS Prometheus exporters (`node.nix`, `blackbox.nix`, `snmp.nix`, `pve.nix`)](https://github.com/NixOS/nixpkgs/tree/nixos-26.11/nixos/modules/services/monitoring/prometheus/exporters)
- [VictoriaMetrics `vmagent`, `vmalert`, `victoriametrics` NixOS modules](https://github.com/NixOS/nixpkgs/tree/nixos-26.11/nixos/modules/services/monitoring)
- [treydock/cgroup_exporter (per-systemd-unit cgroup v2 CPU/memory metrics)](https://github.com/treydock/cgroup_exporter)
- [Perses dashboard & variable API docs](https://perses.dev/docs/perses/latest/api/dashboard/)
- [Uptime Kuma external MariaDB configuration (`UPTIME_KUMA_DB_TYPE=mariadb`)](https://github.com/louislam/uptime-kuma/wiki/Environment-Variables)
