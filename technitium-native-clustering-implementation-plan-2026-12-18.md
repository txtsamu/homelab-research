---
type: how-to
tags: [technitium, dns, clustering, dane, catalog-zone, axfr, mikrotik, arm1, arm2, arm3, arm4, home, planning]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Implementing Technitium native clustering on the 5-node homelab

Research/plan after the 2026-12-18 audit found `clusterInitialized: false` everywhere and `.lan` AXFR working only on `home` -> `arm1`/`arm3`. Nothing in this plan has been executed yet.

## Time estimate

- Planning/research only: about 10 min (estimate).
- If executed: roughly 30-60 min including backups, cluster init, joining 4 secondaries one at a time, and verification; joining each secondary can take 30 s to a few minutes depending on config/app size.

## What upstream documentation says

- Technitium Clustering has existed since v14. One Primary node and N Secondary nodes. It syncs Settings/Allowed/Blocked/Apps/Users/Groups/Permissions and API tokens. Cache, Logs, and Stats stay per-node.
- Zones are **not** synced automatically just by joining. Add a zone to the special cluster catalog zone (`cluster-catalog.<cluster-domain>`) on the primary to provision it on all nodes as Secondary zones. Existing zones stay independent otherwise.
- Cluster uses DANE-EE over HTTPS port **53443**, with DNSSEC-signed cluster primary zone and TLSA records for each node. Self-signed certs work; tick "Ignore Certificate Validation Errors" during join. Do not put a TLS-terminating reverse proxy in front of the web service.
- Cluster domain cannot be changed later without deleting/recreating the cluster. A private domain is fine.
- Joining overwrites the Secondary's Allowed, Blocked, Apps, Settings, and Administration config permanently. Existing zones are not deleted. Back up first.
- Requires HTTPS 53443 and DNS TCP/UDP 53 reachable in both directions between nodes.
- DHCP server is not part of clustering (not relevant here, MikroTik does DHCP).
- v15.6.2 changelog: "Fixed multiple issues with config sync in a Cluster deployment." Older v15.4.0 was the version where our earlier cluster attempt failed.

## Recommended approach for this homelab

Use `home` (`192.168.50.200`) as Primary, `arm1`-`arm4` as secondaries. Do a **canary join on `arm2`** first because it is not DHCP-advertised; keep existing AXFR `.lan` replication as rollback until cluster state is fully healthy.

### Step 0: back up all nodes

On `home`:
```bash
ssh home 'sudo tar czf /root/technitium-backup-$(date +%F).tgz -C /var/lib/private technitium-dns-server'
```

On each ARM node:
```bash
ssh armN-local 'sudo tar czf /root/technitium-backup-$(date +%F).tgz \
  -C /var/lib/containers/storage/volumes/systemd-technitium-data _data'
```

Also keep the existing `/etc/containers/systemd/technitium.container.bak-15.4.0` units. Note `arm2`/`arm4` currently have a different admin password than `home`/`arm1`/`arm3`; joining will overwrite their Administration config with the primary's.

### Step 1: clean stale cluster/zone state

- On `arm4`: delete stale zone `cluster-catalog.dnscluster.internal` (type SecondaryCatalog, `syncFailed: true`).
- On `arm3` and `arm4`: update DNS Server Domain in Settings > General from `dns-arm3.dnscluster.internal` / `dns-arm4.dnscluster.internal` to plain `dns-arm3` / `dns-arm4` (or let join set `dns-armN.<new-cluster-domain>`).
- On `arm2` and `arm4`: the `lan` zones are stale independent Primaries (serial 15 vs 50 on `.200`). Either delete them before joining (if `.lan` will be driven by the cluster catalog) or convert them to real AXFR secondaries of `.200` (if keeping the existing AXFR model).

### Step 2: initialize cluster on `home`

GUI: log into `http://192.168.50.200:5380` as admin -> **Administration > Cluster > Initialize > New Cluster**:

- Cluster Domain: pick a fresh private domain, e.g. `dnscluster.internal` (cannot be changed later; avoid reusing stale state, or use e.g. `techcluster.internal`)
- Primary Node IP Address: `192.168.50.200`

API equivalent (admin token required):
```bash
curl -s -H "Authorization: Bearer $TOK" -G \
  "http://192.168.50.200:5380/api/admin/cluster/init" \
  --data-urlencode "clusterDomain=dnscluster.internal" \
  --data-urlencode "primaryNodeIpAddresses=192.168.50.200"
```

Initializing creates the cluster primary zone and `cluster-catalog.<cluster-domain>`. Home's domain becomes `dns-warp-vm.<cluster-domain>` and HTTPS/53443 is enabled automatically.

### Step 3: join `arm2` as canary

On `http://192.168.50.41:5380` as admin -> **Administration > Cluster > Initialize > Join Cluster**:

- Secondary Node IP Addresses: `192.168.50.41`
- Primary Node URL: copy from `home` Cluster tab, e.g. `https://dns-warp-vm.dnscluster.internal:53443/`
- Primary Node IP Address: `192.168.50.200`
- Ignore Certificate Validation Errors: ✔ (self-signed cert)
- Primary admin username/password: home's real admin credentials

API equivalent: POST `/api/admin/cluster/initJoin` (see APIDOCS.md) with `secondaryNodeIpAddresses`, `primaryNodeUrl`, `primaryNodeIpAddress`, `ignoreCertificateErrors=true`, `primaryNodeUsername`, `primaryNodePassword`.

### Step 4: verify cluster health before joining others

On primary (repeat on secondary):
```bash
curl -s -H "Authorization: Bearer $TOK" \
  "http://192.168.50.200:5380/api/admin/cluster/state?includeServerIpAddresses=true" | jq
```

Healthy looks like:
- `clusterInitialized: true`
- all nodes show `state: "Connected"`, not `Unreachable`
- `configLastSynced` updates

Check cluster zones on primary + secondary:
- `cluster-catalog.<cluster-domain>` is a Secondary Catalog on the secondary, `syncFailed: false`, SOA serial matches primary.
- Cluster primary zone is DNSSEC-signed; TLSA `_443._tcp.<node>.<cluster-domain>` records exist and match.
- No `RemoteCertificateNameMismatch` or `Unreachable` in logs.

Troubleshooting from upstream issues:
- DANE/TLSA errors usually mean the cluster secondary zone failed to sync. Check SOA serial and TLSA records on secondary vs primary.
- Restart the Technitium service on all nodes after fixing zone signing/sync; pooled HTTP connections can cache old validation state.
- Ensure port 53443 and 53 are reachable both ways between nodes.
- Avoid reverse proxy between nodes.

### Step 5: decide `.lan` zone strategy

**Option A (lower risk, recommended for first pass): keep existing AXFR**
- Do not add `lan` to cluster catalog.
- Cluster syncs settings/apps/blocklists/users across nodes.
- `.lan` keeps working via current `home` Primary -> `arm1`/`arm3` Secondary AXFR.
- Fix `arm2`/`arm4` separately as AXFR Secondaries of `192.168.50.200`:
  - On `home`, add `192.168.50.41,192.168.50.43` to zone `lan` options `notifyNameServers` and `zoneTransferNetworkACL`.
  - On each of `.41`/`.43`, delete local `lan` zone, create as Secondary with `primaryNameServerAddresses=192.168.50.200`, then resync.
  - Verify serial matches 50 and `syncFailed: false`.

**Option B (full catalog-managed zones)**
- Remove `lan` from secondaries first (backup), then on primary add `lan` to `cluster-catalog.<cluster-domain>` via Zones / Zone Options catalog membership.
- Cluster provisions `lan` as Secondary on all members and manages NS/SOA. Verify every node gets serial 50 and newer records (`syncyomi.lan`, `perses.lan`).
- More invasive; only do after Option A/cluster heartbeats are proven healthy.

### Step 6: join remaining nodes

Join `arm4` (also not DHCP-advertised), then `arm1`, then `arm3`, one at a time, verifying cluster state and DNS resolution after each. Keep `/etc/containers/systemd/technitium.container` image pinned to `15.6.2`; joins need HTTPS enabled on each node (automatic).

### Step 7: MikroTik cleanup (optional)

Current MikroTik config is already correct for clients. After `arm2`/`arm4` are synced and healthy:
- Optionally add `.41`/`.43` to DHCP `dns-server` and `lan-dns` address-list.
- Optional hardening: `verify-doh-cert=yes` on `/ip dns`.
- Note router's static `.lan` FWD only points to `.200`; router-side `.lan` resolution has no failover, unlike LAN clients.

## Rollback

- On a secondary: **Leave Cluster** (`/api/admin/cluster/secondary/leave`).
- On primary: **Delete Cluster** (`/api/admin/cluster/primary/delete`) once no secondaries remain; use `forceDelete=true` only if intentionally orphaning secondaries.
- Restore each node's `/root/technitium-backup-*.tgz` data directory and restart Technitium.
- Existing AXFR `.lan` replication is untouched under Option A.

## Related

- [[technitium-cluster-and-mikrotik-dns-audit-2026-12-18]]
- [[technitium-dns-3node-cluster-deployment]]
- [[technitium-lan-secondary-zone-real-replication]]
- [[technitium-dns-update-15-6-2-all-hosts-2026-12-18]]

## References

- [Technitium blog: Understanding Clustering And How To Configure It](https://blog.technitium.com/2025/11/understanding-clustering-and-how-to.html)
- [Technitium API docs (cluster endpoints)](https://github.com/TechnitiumSoftware/DnsServer/blob/master/APIDOCS.md)
- [Technitium v15.6.2 release / CHANGELOG](https://github.com/TechnitiumSoftware/DnsServer/releases/tag/v15.6.2)
- [Issue #2057: cluster DANE-EE cert validation / restart-after-sync fix](https://github.com/TechnitiumSoftware/DnsServer/issues/2057)
- [Issue #1623: cluster port 53443 / 53 requirements](https://github.com/TechnitiumSoftware/DnsServer/issues/1623)
- [Issue #1687: zones must be members of cluster catalog to sync](https://github.com/TechnitiumSoftware/DnsServer/issues/1687)
