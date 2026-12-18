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

### Step 0: pre-flight checks and backups

Before changing anything, verify what `home` will push to secondaries (joining overwrites Apps, Settings, Allowed, Blocked, and Administration on every secondary):

- **Diff apps, settings, and zones across all 5 nodes:**
  - Compare `/api/apps/list` on `home` vs `arm1`/`arm3` (`arm1`/`arm3` have **Advanced Blocking** installed; confirm whether `home` has it too so joining does not wipe it from `arm1`/`arm3`).
  - Compare `/api/settings/get` (DoH forwarders, `blockingType`, blocklist URLs) so `home` has the exact desired cluster-wide config.
  - Check `/api/zones/list` on all 5 nodes for any non-`.lan` zones (e.g. `test.<PERSONAL_DOMAIN>` from the earlier deployment) so nothing drifts unexpectedly.
- **Check firewall reachability for port `53443` and `53`:**
  - `home` has `services.technitium-dns-server.openFirewall = true` in `hosts/home/dns.nix`, which opens TCP `53, 5380, 53443` and UDP `53`.
  - Confirm `arm1`–`arm4` do not have a local firewall (`ufw`/`firewalld`/`nftables`) blocking TCP `53443` or TCP/UDP `53` in either direction.

**Back up every node.** Stopping the service briefly one node at a time avoids torn writes on SQLite/config files (safe because clients have 3 resolvers, and `arm2`/`arm4` are not in DHCP). Alternatively, also download a clean native backup zip from `/api/settings/backup` on each node.

On `home`:
```bash
ssh home 'sudo systemctl stop technitium-dns-server && \
  sudo tar czf /root/technitium-backup-$(date +%F).tgz -C /var/lib/private technitium-dns-server && \
  sudo systemctl start technitium-dns-server'
```

On each ARM node (one at a time):
```bash
ssh armN-local 'sudo systemctl stop technitium.service && \
  sudo tar czf /root/technitium-backup-$(date +%F).tgz \
    -C /var/lib/containers/storage/volumes/systemd-technitium-data _data && \
  sudo systemctl start technitium.service'
```

Also keep the existing `/etc/containers/systemd/technitium.container.bak-15.4.0` units.
- Note `arm2`/`arm4` currently have a different admin password than `home`/`arm1`/`arm3`; joining will overwrite their Administration config with `home`'s.
- Note the ARM Quadlets set `Environment=DNS_SERVER_DOMAIN=dns-armN`, which Technitium only reads on first boot when `dns.config` does not exist; restarts will not clobber the cluster domain.

### Step 1: clean stale cluster/zone state

- On `arm4`: delete stale zone `cluster-catalog.dnscluster.internal` (type SecondaryCatalog, `syncFailed: true`).
- On `arm3` and `arm4`: update DNS Server Domain in Settings > General from `dns-arm3.dnscluster.internal` / `dns-arm4.dnscluster.internal` to plain `dns-arm3` / `dns-arm4` (or let join set `dns-armN.techcluster.internal`).

### Step 2: initialize cluster on `home`

Pick a fresh private cluster domain — use **`techcluster.internal`** consistently (cannot be changed later without recreating the cluster; avoids colliding with leftover `*.dnscluster.internal` remnants from the v15.4.0 attempt).

GUI: log into `http://192.168.50.200:5380` as admin -> **Administration > Cluster > Initialize > New Cluster**:

- Cluster Domain: `techcluster.internal`
- Primary Node IP Address: `192.168.50.200`

API equivalent (admin token required):
```bash
curl -s -X POST -H "Authorization: Bearer $TOK" \
  "http://192.168.50.200:5380/api/admin/cluster/init" \
  --data-urlencode "clusterDomain=techcluster.internal" \
  --data-urlencode "primaryNodeIpAddresses=192.168.50.200"
```

Initializing creates the cluster primary zone (`techcluster.internal`) and `cluster-catalog.techcluster.internal`. `home`'s domain becomes `dns-warp-vm.techcluster.internal` and HTTPS/53443 is enabled automatically.

**Go/no-go gate before touching `arm2`:**
1. Verify the v15.4.0 self-resolution bug is actually fixed in v15.6.2 (in v15.4.0, the DNSSEC-signed cluster zone returned `NXDOMAIN` for its own `A` record):
   ```bash
   dig @192.168.50.200 dns-warp-vm.techcluster.internal A
   dig @192.168.50.200 _53443._tcp.dns-warp-vm.techcluster.internal TLSA
   ```
   Both must return valid answers (`192.168.50.200` and a DANE-EE `3 1 1` / `3 0 1` TLSA record). If `A` returns `NXDOMAIN`, stop here and roll back before joining any secondary.
2. Verify `home`'s Caddy proxy (`https://dns.lan` -> `127.0.0.1:5380`) still loads and `webServiceHttpToTlsRedirect` remained `false`.
3. Verify `arm2` can reach `https://192.168.50.200:53443/` (e.g. `curl -skI https://192.168.50.200:53443/`).

### Step 3: join `arm2` as canary

On `http://192.168.50.41:5380` as admin -> **Administration > Cluster > Initialize > Join Cluster**:

- Secondary Node IP Addresses: `192.168.50.41`
- Primary Node URL: copy from `home` Cluster tab, e.g. `https://dns-warp-vm.techcluster.internal:53443/`
- Primary Node IP Address: `192.168.50.200`
- Ignore Certificate Validation Errors: ✔ (self-signed cert)
- Primary admin username/password: `home`'s real admin credentials

API equivalent: `POST /api/admin/cluster/initJoin` (send parameters in the `POST` body with `--data-urlencode`, **not** `-G` query string, so `primaryNodePassword` stays out of URLs/logs): `secondaryNodeIpAddresses`, `primaryNodeUrl`, `primaryNodeIpAddress`, `ignoreCertificateErrors=true`, `primaryNodeUsername`, `primaryNodePassword`.

### Step 4: verify canary cluster health before joining others

On primary (repeat on `arm2`):
```bash
curl -s -H "Authorization: Bearer $TOK" \
  "http://192.168.50.200:5380/api/admin/cluster/state?includeServerIpAddresses=true" | jq
```

Healthy looks like:
- `clusterInitialized: true`
- all nodes show `state: "Connected"`, not `Unreachable`
- `configLastSynced` updates

Check cluster zones and live sync on primary + `arm2`:
- `cluster-catalog.techcluster.internal` is a Secondary Catalog on `arm2`, `syncFailed: false`, SOA serial matches primary.
- Cluster primary zone (`techcluster.internal`) is DNSSEC-signed; TLSA `_53443._tcp.<node>.techcluster.internal` records exist and match on both nodes.
- No `RemoteCertificateNameMismatch` or `Unreachable` in logs.
- **Live config-sync test:** add a harmless test entry in Allowed Domains on `home`, confirm it appears on `arm2` within seconds, then remove it and confirm removal syncs.
- **Restart persistence test:** restart Technitium on `arm2` (and optionally `home`) and confirm both return to `state: "Connected"` with no DANE/TLS errors.

Troubleshooting from upstream issues:
- DANE/TLSA errors usually mean the cluster secondary zone failed to sync. Check SOA serial and `_53443._tcp.*` TLSA records on secondary vs primary.
- Restart the Technitium service on all nodes after fixing zone signing/sync; pooled HTTP connections can cache old validation state.
- Ensure port 53443 and 53 are reachable both ways between nodes.
- Avoid reverse proxy between nodes.

### Step 5: join remaining nodes (keeping existing AXFR untouched)

Join `arm4` (also not DHCP-advertised), then `arm1`, then `arm3`, one at a time, verifying cluster state (`Connected`), `configLastSynced`, and DNS resolution after each. Keep `/etc/containers/systemd/technitium.container` image pinned to `15.6.2`; joins enable HTTPS/53443 on each node automatically.

### Step 6: `.lan` zone strategy

**Option A (lower risk, recommended for first pass): keep existing AXFR**
- Do not add `lan` to `cluster-catalog.techcluster.internal`.
- Cluster syncs settings/apps/blocklists/users across all 5 nodes.
- `.lan` keeps working via current `home` Primary -> `arm1`/`arm3` Secondary AXFR.
- Fix `arm2`/`arm4` (currently stale independent Primaries at serial 15 vs 50 on `.200`) as AXFR Secondaries of `192.168.50.200`:
  - On `home`, update `lan` zone options `notifyNameServers` and `zoneTransferNetworkACL` to `192.168.50.40,192.168.50.41,192.168.50.42,192.168.50.43` (also removing the stale `100.68.54.91` old `vpz` NetBird IP).
  - **Re-fetch `/api/zones/options/get` after `options/set`** to confirm `zoneTransfer=UseSpecifiedNetworkACL` and the updated ACL/notify lists actually took (Technitium's API silently returns `{"status":"ok"}` on invalid/ignored enum values).
  - On each of `.41`/`.43`, delete local `lan` zone, create as Secondary with `primaryNameServerAddresses=192.168.50.200` (`zoneTransferProtocol=Tcp`), then resync.
  - Verify serial matches `home` and `syncFailed: false`, and run a live test record add/delete on `home` to confirm propagation across all 5 nodes.

**Option B (full catalog-managed zones — optional later pass)**
- Only do after the 5-node cluster and heartbeats have been proven healthy under Option A.
- Remove `lan` from secondaries first (backup), then on primary add `lan` to `cluster-catalog.techcluster.internal` via Zones / Zone Options catalog membership.
- Cluster provisions `lan` as Secondary on all members and manages NS/SOA. Verify every node gets the current serial and newer records (`syncyomi.lan`, `perses.lan`).

### Step 7: MikroTik cleanup (optional)

Current MikroTik config is already correct for clients. After `arm2`/`arm4` are synced and healthy:
- Optionally add `.41`/`.43` to DHCP `dns-server` and `lan-dns` address-list.
- Optional hardening: `verify-doh-cert=yes` on `/ip dns`.
- Note router's static `.lan` FWD only points to `.200`; router-side `.lan` resolution has no failover, unlike LAN clients.

## Rollback

- On each secondary: **Leave Cluster** (`/api/admin/cluster/secondary/leave`).
- On primary: **Delete Cluster** (`/api/admin/cluster/primary/delete`) once no secondaries remain; use `forceDelete=true` only if intentionally orphaning secondaries.
- To restore from tarball backups: **stop Technitium first** on the node, restore `/root/technitium-backup-*.tgz` (on `home`, verify ownership/permissions since `technitium-dns-server.service` uses systemd `DynamicUser=yes`), then start the service. (Or restore the native `/api/settings/backup` zip if taken.)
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
