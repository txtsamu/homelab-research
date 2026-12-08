---
type: how-to
tags: [openobserve, dashboards, promql, proxmox, pve-exporter, homelab, observability, variables]
created: 2026-12-08
last_verified: 2026-12-08
status: current
---

# Add a host filter to the OpenObserve Proxmox dashboard

The `06 Proxmox` dashboard in OpenObserve mixed both Proxmox nodes into every panel: node CPU, memory, uptime, guests and storage all rendered px1 and px2 side by side. Only the `guest` filter existed. This adds a global `host` variable (px1 / px2) so the shared tabs can be narrowed to one node.

## Time estimate

About 30 minutes of hands-on work (estimated from the timestamps of the probe artifacts below; the API calls themselves take under a second).

| Step | Time | Basis |
|---|---|---|
| Inspect dashboard JSON and panel queries | ~5 min | estimate |
| Work out how OpenObserve resolves a multi-select variable | ~10 min | bundle inspection 18:20, live query test 18:21 |
| Rewrite 26 queries, dry run, save | ~5 min | script 18:22 |
| Browser verification (`<ALL>` and px2) | ~6 min | screenshots 18:23 to 18:27 |
| Write-up | ~5 min | estimate |

## Starting point

- Dashboard `06 Proxmox`, id `7535974899383271424`, five tabs: Overview, Guests, Storage, px1 host, px2 host.
- One variable: `guest` (multi-select over `pve_guest_info.name`), no `host`.
- 26 PromQL queries across the first three tabs read `pve_*` metrics from both nodes.
- The two `host` tabs are hardcoded node_exporter panels for px1 and px2 and are not part of this change.

Every `pve_*` metric carries a `host` label with values `px1` and `px2`, including `pve_version_info` and `pve_not_backed_up_total`:

```bash
curl -s -u "$E:$P" \
  "http://192.168.50.230:5080/api/default/prometheus/api/v1/series?match[]=pve_up"
```

## How the dashboard is stored and saved

The dashboard is a v8 schema object. Read it, keep the `hash`, and PUT it back with that hash:

```bash
E=$(kubectl -n homelab get secret openobserve -o jsonpath='{.data.ZO_ROOT_USER_EMAIL}' | base64 -d)
P=$(kubectl -n homelab get secret openobserve -o jsonpath='{.data.ZO_ROOT_USER_PASSWORD}' | base64 -d)

curl -s -u "$E:$P" \
  "http://192.168.50.230:5080/api/default/dashboards/7535974899383271424?folder=default" \
  -o /tmp/proxmox.json

# body is the v8 object, the response is the full v1..v8 envelope
curl -s -X PUT -u "$E:$P" -H "Content-Type: application/json" \
  --data-binary @v8.json \
  "http://192.168.50.230:5080/api/default/dashboards/7535974899383271424?folder=default&hash=$HASH"
```

The `hash` is mandatory and acts as optimistic concurrency. A successful save returns `200` with a new hash; the outer `version` stayed at `8` in this case. A no-op save is accepted, which is a cheap way to test the write path before changing anything.

## The variable

Add this to `v8.variables.list`. It mirrors the existing `guest` variable exactly, except for stream and field:

```json
{
  "type": "query_values",
  "name": "host",
  "label": "host",
  "query_data": {
    "stream_type": "metrics",
    "stream": "pve_up",
    "field": "host",
    "max_record_size": 100,
    "filter": []
  },
  "value": "",
  "options": [],
  "multiSelect": true,
  "hideOnDashboard": false,
  "selectAllValueForMultiSelect": "all",
  "scope": "global"
}
```

`value` stays empty. With `selectAllValueForMultiSelect: "all"`, OpenObserve fills in the sentinel string `_o2_all_` when nothing specific is selected. The frontend constant is visible in the v1.2.0 bundle:

```bash
curl -s http://192.168.50.230:5080/web/assets/index-XWhLNN6K.js | grep -o '_o2_all_'
```

The OpenObserve Prometheus endpoint resolves that sentinel inside a regex matcher to "match everything". Verified live:

```promql
count by (host) (node_cpu_seconds_total{host=~"_o2_all_"})
```

returned all eight node-exporter hosts, identical to `host=~".*"`. Without that behaviour a default `<ALL>` selection would produce empty panels, which is the trap to test for.

## Query rewrite

Rule: add `host=~"$host"` to every selector of a `pve_*` metric. In binary expressions every side needs the matcher, including the join side, otherwise the join can still pull in the other node's metadata.

Example:

```promql
# before
100 * pve_cpu_usage_ratio{id=~"qemu/.*|lxc/.*"} * on(host, id) group_left(name) pve_guest_info{name=~"$guest"}

# after
100 * pve_cpu_usage_ratio{id=~"qemu/.*|lxc/.*",host=~"$host"} * on(host, id) group_left(name) pve_guest_info{name=~"$guest",host=~"$host"}
```

A small Python pass did all 26 queries, rewriting every `pve_*` selector and leaving `node_*` selectors alone:

```python
SEL = re.compile(r"\bpve_[a-zA-Z0-9_]+(?:\{[^}]*\})?")

def add_host(m):
    tok = m.group(0)
    if 'host=~"$host"' in tok:
        return tok
    if tok.endswith("}"):
        return tok[:-1] + ',host=~"$host"}'
    return tok + '{host=~"$host"}'

for tab in v8["tabs"]:
    for panel in tab["panels"]:
        for q in panel.get("queries") or []:
            if q.get("query") and "pve_" in q["query"]:
                q["query"] = SEL.sub(add_host, q["query"])
```

The `px1 host` and `px2 host` tabs kept their fixed `host="px1"` / `host="px2"` node_exporter queries. Filtering them by the variable would be redundant and would blank the tab when the other node is selected.

## Verification

`<ALL>`: all 12 Overview queries were sent with `host=~"_o2_all_"`. The node cards showed both values, `px1 mem 64.0%` and `px2 mem 56.4%`, with no `No data` panels.

Selecting px2 (dashboard URL with `var-host=px2`, which is the same parameter the UI writes):

- `[data-test="variable-selector-host-inner-trigger"]` read `host px2`.
- All 12 Overview queries carried `host=~"px2"`, for example `100 * pve_cpu_usage_ratio{id=~"node/.*",host=~"px2"}`.
- Node cards showed px2's values only: CPU `1.2%`, memory `56.4%`, uptime `0.5d`.
- Guests tab queries all carried `host=~"px2"` and the up count dropped to px2's guests.
- No `No data` panels on either tab.

Screenshots from the probe:

- `/tmp/opencode/proxmox-all.png`
- `/tmp/opencode/proxmox-px2-url.png`
- `/tmp/opencode/proxmox-px2-guests.png`

## Gotchas

- **The dropdown is a checkbox list, not radio buttons.** It opens with `Select All`, px1 and px2 all checked. Clicking px2 while everything is checked unchecks px2 and leaves px1 selected (URL `var-host=px1`). To isolate px2, uncheck px1 instead; the same toggle produced the equivalent single-host URL in testing. Unchecking `Select All` first was not exercised.
- **Use `=~`, not `=`.** The value is a regex and `<ALL>` is the sentinel string, so equality matching would break the default view.
- **The `guest` filter is not chained to `host`.** Choosing a px1 guest while `host=px2` renders empty guest panels. Narrow the host first, then pick a guest.
- **The two host tabs are hardcoded.** `px1 host` / `px2 host` always show their own node regardless of the variable.
- **Saving only the v8 object is fine.** The API returns the full `v1`..`v8` envelope but accepts the v8 payload; all tabs and panels survived the round trip.
- **Deleting an option does not clean old panels.** Any future panel added to these tabs needs the `host=~"$host"` matcher manually; there is no automatic inheritance.

## What was not verified

- Picking two hosts at once (for example px1 and px2, which is the same result as `<ALL>`). The URL format implies values are joined, but only single-host and sentinel paths were exercised.
- Whether `value: "_o2_all_"` can be stored directly in the dashboard JSON. It was left empty and populated at load time.
- The `px1 host` / `px2 host` tabs under a mismatched host selection; they were not opened with a filter set.

## References

- [OpenObserve Dashboards API](https://openobserve.ai/docs/reference/api/dashboard/): panel-level operations, v8-only support and the mandatory `hash` concurrency token.
- OpenObserve v1.2.0 frontend bundle on the instance (`/web/assets/index-XWhLNN6K.js`, `/web/assets/useVariablesManager.CWU8HyvQ.js`): `_o2_all_` sentinel and multi-select default handling. These asset filenames are build-specific and will change on upgrade.
- Live OpenObserve Prometheus API test on the instance: `count by (host) (node_cpu_seconds_total{host=~"_o2_all_"})` returning every host. The sentinel behaviour is not documented, so this test is the primary evidence.
