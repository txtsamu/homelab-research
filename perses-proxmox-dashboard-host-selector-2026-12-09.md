---
type: how-to
tags: [perses, proxmox, pve-exporter, node-exporter, victoriametrics, promql, dashboard, variables, k3s, homelab, px1, px2]
created: 2026-12-09
last_verified: 2026-12-09
status: current
---

# Perses Proxmox dashboard: add a px1/px2 host selector and rebuild the host panels around it

The `06 · Proxmox VE (px1, px2)` dashboard in Perses had exactly one variable, `guest`. Both Proxmox nodes were always mixed together: every overview stat rendered two tiles, and the two node_exporter sections were hand-duplicated as `px1` and `px2` panel sets with hardcoded `host="px1"` / `host="px2"` in 16 queries. Request: add a selector for px1 and px2, and adjust the dashboard and panels so they show the right metrics for the selected host.

Outcome: a `host` variable (default All) now scopes every panel, guest queries, storage and the node_exporter section; the eight duplicated `h2*` panels are gone (30 panels before and after, but no dead weight), and two wrong units were fixed.

## Time estimate

About 20 minutes wall clock, measured from the first shell command at 21:08 local to the final verified dashboard PUT at 21:18, plus this write-up.

| Step | Time | Basis |
|---|---|---|
| Inspect Perses deployment, config, dashboard JSON, panel queries | ~2 min | estimate, 21:08 start |
| Read Perses source to settle how `$__all` is interpolated | ~4 min | estimate (npm tarballs unpacked, read) |
| Probe VictoriaMetrics label sets, devices, per-host availability | ~3 min | estimate |
| Rewrite spec, generate JSON | ~2 min | measured: `/tmp/proxmox-dashboard.new.json` written 21:15 |
| Validate every query against VictoriaMetrics (All + px1) | ~1 min | measured by run |
| PUT, browser verification, unit fix, tile-height fix, re-PUT | ~4 min | measured: `/tmp` backup 21:15, dashboard `updatedAt` 21:18 |
| Write-up | ~10 min | estimate |

## Starting point

- Perses v0.55.0, chart `perses-0.24.0`, namespace `homelab` on k3s host `home` (same deployment described in [[perses-dashboards-audit-and-expansion-2026-11-05]]).
- Dashboard resource: project `default`, `metadata.name` = `proxmox`, title `06 · Proxmox VE (px1, px2)`, 30 panels, `version` 7.
- One variable: `guest` = `PrometheusLabelValuesVariable` over `pve_guest_info.name`, multi-select, All allowed, default `$__all`.
- Data source: the global default `victoriametrics` datasource, served by `vmsingle-victoria-metrics-single-server.homelab.svc.cluster.local:8428` through the Perses HTTP proxy.
- Sections: Overview, Node trends, Guests, Storage, Host (px1 node_exporter), Host (px2 node_exporter).

## Dashboards live only in MariaDB

First check whether there is a file or ConfigMap source of truth that would overwrite an API edit. There is not:

```bash
kubectl -n homelab get cm perses -o yaml          # provisioning.folders: [/etc/perses/provisioning]
kubectl -n homelab get deploy perses -o yaml      # volumeMounts: config, storage, plugins -- no provisioning volume
find ~ -maxdepth 3 -iname '*perses*'              # only a mariadb dump, no dashboard files
```

The provisioning directory is configured but not mounted, so the SQL database is the only copy. Read and write go through the API:

```bash
# from home
curl -sS http://perses.homelab.svc.cluster.local:8080/api/v1/projects/default/dashboards/proxmox \
  -o ~/perses-proxmox-dashboard.backup-before-host-var-20261209.json
```

Write it back with `PUT` and the same metadata (`name`, `project`, `version`). Perses accepts the old `version` and increments it; 7 → 8 → 10 over two edits here. Roll back by PUT-ing the backup file.

Dead end ruled out: the `perses` ConfigMap looked like it could hold the dashboard, but it only holds the server config; and `GET /api/v1/projects/default/dashboards` returns every dashboard with its full spec, which is the real source.

## How Perses actually resolves All in a query

This matters because a wrong assumption here silently produces empty panels. From `@perses-dev/dashboards@0.55.0` (`VariableProvider`, visible in the package's source map):

```js
if (v.value === ALL_VALUE) {
  if (definition?.kind === 'ListVariable' && definition.spec.customAllValue) {
    v.value = definition.spec.customAllValue;   // inserted verbatim
  } else {
    v.value = v.options?.map(o => o.value) ?? null;  // becomes an array
  }
}
```

and from `@perses-dev/components` (`variable-interpolation.js`), an array value is rendered with `interpolate(..., 'prometheus')`, i.e. `(px1|px2)`, while a string value is inserted raw.

So with `allowAllValue: true` and no `customAllValue`, `host=~"$host"` works for both cases:

- All → `host=~"(px1|px2)"`
- one host selected (multi-select still yields an array) → `host=~"(px1)"`

No sentinel handling is needed, and `customAllValue` would be the wrong tool here because it inserts literal text. For the same reason, the existing `name=~"$guest"` worked: All expands to the list of guest names.

`PrometheusLabelValuesVariable.matchers` is interpolated through `interpolateMatchers(matchers, ctx.variables)` (perses plugins, `prometheus/src/plugins/PrometheusLabelValuesVariable.tsx`), which is what allows the guest variable to depend on the host variable:

```json
{ "labelName": "name", "matchers": ["pve_guest_info{host=~\"$host\"}"] }
```

Variables are evaluated in dashboard order, so `host` must be declared before `guest`. Verified in the browser: selecting px1 shrinks the Guest dropdown to px1-only names (cka-base, cka-cp1, cka-w1, cka-w2, home, tiny11, ubuntu-2404-cka-template).

## What the metrics actually look like

All `pve_*` series carry a `host` label with `px1` / `px2`, including `pve_version_info`, `pve_not_backed_up_total`, `pve_storage_info`, `pve_storage_shared` and the `node/*`, `storage/*`, `qemu/*` ids. That is a prerequisite for the whole approach; check it before rewriting:

```bash
VM=http://10.42.0.136:8428   # vmsingle pod IP on home
curl -sS --get --data-urlencode 'match[]=pve_node_info' $VM/api/v1/label/host/values
curl -sS --get --data-urlencode 'match[]=pve_guest_info{host=~"(px1|px2)"}' $VM/api/v1/label/name/values
```

Real values at the time of writing:

- `pve_version_info`: px1 `9.2.21`, px2 `9.2.11`
- guests: px1 has 6 non-template (home, tiny11, cka-base/cp1/w1/w2), px2 has 2 (sandbox-001, utility-01); one template per node
- `pve_not_backed_up_total`: px1 5, px2 3
- node_exporter threads: px1 16, px2 8

Device names differ between the nodes, which matters for the host section:

```bash
curl -sS --get --data-urlencode 'query=count by (host,device)(node_disk_read_bytes_total)' $VM/api/v1/query
```

- px1: `nvme0n1` plus `sda`, lots of `dm-*` (LVM) devices
- px2: `sda`…`sdg`, `dm-0`, `dm-1`
- both: `eno1` uplink; px2 additionally has four unused `enp*` NICs

## The change

### 1. Two variables

```json
[
  { "kind": "ListVariable", "spec": {
      "display": { "name": "Host", "description": "Proxmox VE node (pve-exporter host label). All = px1 + px2." },
      "name": "host", "defaultValue": "$__all",
      "allowAllValue": true, "allowMultiple": true, "sort": "alphabetical-asc",
      "plugin": { "kind": "PrometheusLabelValuesVariable",
                  "spec": { "labelName": "host", "matchers": ["pve_node_info"] } } } },
  { "kind": "ListVariable", "spec": {
      "display": { "name": "Guest", "description": "Guest names available on the selected host(s). All = every guest." },
      "name": "guest", "defaultValue": "$__all",
      "allowAllValue": true, "allowMultiple": true, "sort": "alphabetical-ci-asc",
      "plugin": { "kind": "PrometheusLabelValuesVariable",
                  "spec": { "labelName": "name", "matchers": ["pve_guest_info{host=~\"$host\"}"] } } } }
]
```

`pve_node_info` is the right matcher for the host list: it exists once per Proxmox node, so the dropdown is px1/px2 and cannot drift into unrelated node_exporter hosts (`home`, `nas`, `fedora`, `arm*`), which also carry a `host` label.

### 2. Query rewrite rule

Every selector that can return both nodes gets `host=~"$host"`, including both sides of a join, because the join side alone would still pull in the other node's metadata:

```promql
# before
100 * pve_cpu_usage_ratio{id=~"qemu/.*|lxc/.*"}
    * on (host, id) group_left (name, type) pve_guest_info{name=~"$guest"}

# after
100 * pve_cpu_usage_ratio{id=~"qemu/.*|lxc/.*",host=~"$host"}
    * on (host, id) group_left (name, type) pve_guest_info{name=~"$guest",host=~"$host"}
```

Applied to: guest CPU / memory / memory % / net / disk / uptime / status, the whole guest inventory table (9 queries), node CPU / memory / uptime / status, running and stopped guest counts, not-backed-up, PVE version, all storage queries.

Two deliberate aggregate changes make the overview correct when All is selected:

```promql
# running / stopped / not backed up now break down per host instead of one global number
sum by (host) (pve_up{id=~"qemu/.*|lxc/.*",host=~"$host"}
  * on (host, id) group_left () pve_guest_info{template="0",host=~"$host"})

count by (host) (pve_up{id=~"qemu/.*|lxc/.*",host=~"$host"}
  * on (host, id) group_left () pve_guest_info{template="0",host=~"$host"} == 0)

sum by (host) (pve_not_backed_up_total{host=~"$host"})
```

Dropping the old `or vector(0)` from the stopped count avoids a third, host-less `0` series when one node has no stopped guests (today px2 has none).

### 3. Merge the duplicated host sections

The old dashboard had `hp1`/`h2*` pairs: `hcpu`/`h2cpu`, `hdisk`/`h2disk`, `hload`/`h2load`, `hmem`/`h2mem`, `hnet`/`h2net`, `hroot`/`h2root`, `htemp`/`h2temp`, `hutil`/`h2util`, with `host="px1"` or `host="px2"` hardcoded in each query. All eight `h2*` panels were deleted and the `h*` panels rewritten to one series (or one series set) per selected host:

| Panel | Query |
|---|---|
| Host CPU utilisation | `100 * (1 - avg by (host)(rate(node_cpu_seconds_total{host=~"$host",mode="idle"}[5m])))` |
| Load average | `node_load1/5/15{host=~"$host"}`, legend `{{host}} 1m` |
| Host memory & swap | used / page cache / swap used / total, legend `{{host}} …` |
| Disk throughput | `sum by (host)(rate(node_disk_read_bytes_total{host=~"$host",device=~"sd[a-z]+|nvme[0-9]+n[0-9]+"}[5m]))` and the written counterpart |
| Disk utilisation | `100 * max by (host)(rate(node_disk_io_time_seconds_total{…same device filter…}[5m]))` |
| Host network | `sum by (host)(rate(node_network_{receive,transmit}_bytes_total{host=~"$host",device="eno1"}[5m]))` |
| Root filesystem | used % on `mountpoint="/"` per host |
| Host temperatures | `max by (host)(node_hwmon_temp_celsius{host=~"$host"} * on (host, chip) group_left (chip_name) node_hwmon_chip_names{chip_name=~"k10temp\|coretemp",host=~"$host"})` |

Why the physical-device filter instead of the old hardcoded disks: px1 uses `nvme0n1`, px2 uses `sdf`/`sdg`, and `dm-*` sits on top of them, so summing every `sd*`/`nvme*` device gives one honest per-host throughput line without double counting LVM. `max by (host)` for utilisation avoids a meaningless >100% sum across disks. The temperature panel was plotting 14 hwmon series; `max by (host)` over CPU chips only (k10temp on px1, coretemp on px2) gives one CPU temperature per host. Load average no longer plots thread count as a fake series; the panel description states px1 = 16, px2 = 8 threads.

The dashboard keeps the same 30 panels and five sections; only the fifth is now `Host (node_exporter)` instead of two separate per-host sections. The guest-status stat panel grew from 6 to 8 grid units because ten tiles in 24 columns need three rows and the third row was clipped at 6.

### 4. Two unit bugs fixed while in there

- `nmem` (Node trends → Node memory) plots a percentage but inherited a `bytes` y-axis from its previous used-vs-total-bytes queries, so the axis read `0.0 - 70.0 bytes`. It is now `percent`, min 0, max 100.
- Overview stat panels now format series names as `{{host}}` instead of `{{name}}`/`{{host}} cpu`, so two tiles read `px1` / `px2`, not `px1 cpu` / `px2 cpu`.

## Verification

### Every query, with the variable substituted both ways

Perses renders client-side, so the API cannot evaluate a dashboard. The next best thing is to substitute exactly what Perses would substitute and run each query through VictoriaMetrics: `(px1|px2)` for All and `(px1)` for a single host, plus the guest-name alternation built from `label/name/values`.

```
==================== all
gcpu        q0 series=10
gdisk       q0 series=10   q1 series=10
...
storg       q0 series=6
storb       q0 series=7
stortab     q0 series=7 … q5 series=7
==================== px1
gcpu        q0 series=7
hcpu        q0 series=1
...
fails: 0
```

55 query/host combinations, zero errors. Series counts match the data: 10 guests for All vs 7 for px1; 2 nodes for All vs 1; 6 storage usage series for All vs 4 for px1 (the `nas-lvm-base` pool has `size = 0` and is excluded by the `> 0` guard, which is why `storb` shows 7 vs `storg` 6).

### Browser, real rendering

Loaded `https://perses.lan/projects/default/dashboards/proxmox?var-host=$__all&var-guest=$__all&start=6h&refresh=1m` in Brave:

- Host dropdown shows px1/px2 with All selected; Guest dropdown shows all 10 guests.
- Overview: Node status ONLINE for both; CPU 7.5% / 3.8%; memory 64.5% / 57.5%; uptime 2.4 months / 1.6d; guests running 5 / 2; stopped 1 (px1 only); not backed up 5 / 3; version 9.2.21 / 9.2.11.
- Guest inventory table lists both hosts with CPU/memory/uptime per row.
- Node trends plots two CPU lines and two memory lines on a 0-100% axis.
- Guests: 10 status tiles, guest CPU/memory/net/disk/uptime only for guests of the selected host(s).
- Storage: six gauges (px1 local 22%, local-lvm 57%, nas-lvm-thin 18%, nas-vm 42%; px2 local 22%, nas-vm 18%) and the storage pools table with px1 and px2 rows.
- Host section: one CPU line per host, six load lines, memory used/cache/swap/total per host, disk throughput and busiest-disk %, eno1 rx/tx, root fs gauge (px2 42.4%), CPU temperature per host.

Then `?var-host=px1`: all stat panels collapse to a single value, the guest table shows only px1 guests, and the Guest dropdown lists only px1 names. Then `?var-host=px2`: host panels render px2 alone (CPU ~3.5-4%, 23.3 GiB total memory, 42.4% root fs, ~40 °C CPU).

## Gotchas

- **Offscreen panels look broken in a full-page screenshot.** Perses mounts panels lazily; a `fullPage` screenshot immediately after load shows Guests/Storage/Host as empty frames. Scroll each section, wait a few seconds, then look. The data was there.
- **`$__all` is not special syntax you have to handle.** All expands to the option array, which the Prometheus format renders as `(a|b)`. `customAllValue` is the opposite mechanism (literal substitution). Mixing them up produces `host=~"$__all"` and empty panels.
- **The Host variable must come before Guest.** Reordering the `variables` array silently breaks the guest list scoping.
- **Delete removed panels from `spec.panels`, not just the layout.** A leftover panel is invisible but still stored; assert `panels == refs` after generating the JSON.
- **Stat panels hide the series name when only one series is returned.** With px1 selected, "Guests stopped = 1" shows no host label. That is normal, not a missing label.
- **Templates are still in the guest list and status tiles.** They show as STOPPED, and the counts exclude them via `pve_guest_info{template="0"}`. Left as before this change; narrowing the guest variable with `template="0"` would be the follow-up if it bothers anyone.
- **No git or provisioning source for this dashboard.** The change is only in MariaDB plus the JSON backup in `/home/moo/perses-proxmox-dashboard.backup-before-host-var-20261209.json` on `home`. Re-importing from any stale file would revert it.

## Not verified

- No check that a 1m auto-refresh keeps all 30 panels updating over hours; only the 6h static render was inspected.
- No mobile/narrow-viewport check.
- Other dashboards in the project were not touched or re-verified, and the two global datasource/variable endpoints were read-only here.
- `PUT` was done with auth disabled (`security.enable_auth: false`, `readonly: false`); the same edits behind auth would need a token/cookie.
- Perses version is 0.55.0, so `customAllValue` semantics are verified for that version only.

## References

- Perses variable API (ListVariable fields: `allowAllValue`, `customAllValue`, `sort`, plugin spec): <https://github.com/perses/perses/blob/v0.55.0/docs/api/variable.md>
- Perses Prometheus label-values variable, including `interpolateMatchers(matchers, ctx.variables)`: <https://github.com/perses/plugins/blob/main/prometheus/src/plugins/PrometheusLabelValuesVariable.tsx>
- `@perses-dev/dashboards@0.55.0`, `VariableProvider` All-value expansion (read from the package source map): <https://www.npmjs.com/package/@perses-dev/dashboards/v/0.55.0>
- `@perses-dev/components@0.55.0`, `variable-interpolation.js` (array vs string interpolation formats): <https://www.npmjs.com/package/@perses-dev/components/v/0.55.0>
- Related context: [[perses-dashboards-audit-and-expansion-2026-11-05]], [[perses-dashboard-victoriametrics-datasource]], [[px2-perses-monitoring-added]], [[openobserve-proxmox-dashboard-host-filter-2026-12-08]]
