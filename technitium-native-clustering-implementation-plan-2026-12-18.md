---
type: how-to
tags: [technitium, dns, clustering, dane, catalog-zone, axfr, mikrotik, arm1, arm2, arm3, arm4, home, planning]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Implementing Technitium native clustering on the 5-node homelab

Research/plan after the 2026-12-18 audit found `clusterInitialized: false` everywhere and `.lan` AXFR working only on `home` -> `arm1`/`arm3`. Executed on 2026-12-18; see [[technitium-native-clustering-execution-2026-12-18]] for the run log, deviations, and verification results.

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

## Parallel execution breakdown (subagents)

When executing this plan with a coordinator + subagents, parallelize independent **read-only**, **off-DHCP**, and **per-node** work, while keeping **live DHCP resolver restarts**, **canary gates**, and **cluster joins** strictly sequential.

### Execution waves

| Wave | Plan step | Mode | Subagent breakdown | Gate before next wave |
|---|---|---|---|---|
| **1** | Step 0 (pre-flight diff + firewall + MikroTik inspect) | **Parallel (up to 6)** | 1 read-only subagent per Technitium node (`home`, `arm1`, `arm2`, `arm3`, `arm4`) to pull `/api/apps/list`, `/api/settings/get`, `/api/zones/list`, and ARM firewall state; + 1 read-only subagent on MikroTik (`192.168.50.1`) to check RouterOS version, clock, DHCP network, and static FWD rule. | Coordinator diffs `home` vs `arm1`–`arm4` (`Advanced Blocking`, DoH forwarders, non-`.lan` zones) and confirms no `53443` firewall blocks. |
| **2a** | Step 0 (API zip backups + off-DHCP tarballs) | **Parallel (5, then 2)** | First pull `/api/settings/backup` zip on all 5 nodes in parallel (online, no downtime). Once those finish, run stop-tar-start tarball backup on `arm2` and `arm4` in parallel (not in DHCP); do not overlap a node's zip download with its own stop-tar-start. | Tarballs pass `tar -tzf`; API backups are valid zips (`unzip -t`), not JSON error bodies. |
| **2b** | Step 0 (live DHCP resolver tarballs) | **Sequential (1 at a time)** | Coordinator (or 1 subagent) runs stop-tar-start on `home` → `arm1` → `arm3` one at a time. | At least 2 of 3 DHCP resolvers stay online at all times; all 3 back up and answering DNS. |
| **3** | Step 1 (stale cleanup) | **Parallel (2)** | Subagent A on `arm4` (delete `cluster-catalog.dnscluster.internal` + set `dnsServerDomain=dns-arm4`); Subagent B on `arm3` (set `dnsServerDomain=dns-arm3`). | Both return `"status": "ok"`. |
| **4** | Steps 2–4 (cluster init + `arm2` canary) | **Sequential (1)** | Single agent runs Step 2 (`home` cluster init + `A`/`_53443._tcp` TLSA + `dns.lan` + `53443` reachability gate), then Step 3 (`arm2` `initJoin`), then Step 4 (`state`, `allowed/add` live sync test, `arm2` restart test). | **Hard go/no-go gate:** `arm2` is `Connected`, TLSA/SOA match, live sync works, and `arm2` survives restart cleanly. |
| **5** | Step 5 (join remaining nodes) | **Sequential (1 at a time)** | Join `arm4` → `arm1` → `arm3` one at a time, verifying `Connected` and DNS resolution after each. *(Optional: fan out 5 read-only verification subagents afterward to check logs/TLSA/state across all nodes in parallel.)* | Queried node `Self`, all other nodes `Connected`, and `configLastSynced` fresh on every secondary. |
| **6a** | Step 6 Option A (primary ACL update) | **Sequential (1)** | Update `lan` `notifyNameServers` + `zoneTransferNetworkACL` on `home` (drop stale `100.68.54.91`) and verify with `/api/zones/options/get`. | `options/get` confirms `UseSpecifiedNetworkACL` + all 4 ARM IPs. |
| **6b** | Step 6 Option A (`arm2`/`arm4` `.lan` AXFR) | **Parallel (2)** | Subagent A converts `arm2` (`.41`) `lan` Primary→Secondary + resync; Subagent B converts `arm4` (`.43`) `lan` Primary→Secondary + resync. | Both reach `home`'s SOA serial with `syncFailed: false`; coordinator runs live `repltest.lan` add/delete propagation test across all 5 nodes. |
| **7** | Step 7 (MikroTik cleanup, optional) | **Sequential (1)** | Single agent on `192.168.50.1`: update DHCP/`lan-dns` → optional `/ip/dns/forwarders` → optional `cacert.pem` + `verify-doh-cert=yes`, verifying `:resolve` after each change. | `:resolve jellyfin.lan` and `:resolve github.com` both succeed on router and LAN clients. |
| **8** | Step 8 (final end-to-end verification) | **Parallel (up to 6)** | 1 read-only subagent per Technitium node (`home`, `arm1`–`arm4`) to check `cluster/state`, `_53443._tcp` TLSA, `.lan` SOA serial, ad-blocking, DoH, and error logs; + 1 read-only subagent for MikroTik (`:resolve`, DHCP, FWD) and Caddy (`https://dns.lan`). | On every node, itself `Self` + other 4 `Connected`, fresh `configLastSynced` on all 4 secondaries, identical `.lan` serial, zero DANE/TLS errors, blocking + DoH + `.lan` pass everywhere. |
| **R1–R4** | Rollback (if any gate fails) | **Mixed (see Rollback)** | **R1 (Seq, 1):** Revert MikroTik first if Step 7 ran. **R2 (Seq, 1):** `secondary/leave` on joined secondaries → `primary/delete` on `home`. **R3 (2 parallel + 3 seq):** Restore tarballs on `arm2`+`arm4` in parallel, then `home` → `arm1` → `arm3` one at a time. **R4 (Parallel, 6):** Re-verify standalone `.lan` AXFR, blocking, DoH, and MikroTik `:resolve`. | All live DHCP resolvers (`.200`, `.40`, `.42`) healthy in standalone mode with `.lan` AXFR intact. |

### Parallelization guardrails

- **Never run `initJoin` in parallel:** Each join modifies and re-signs the primary's DNSSEC `techcluster.internal` zone (`A` + `TLSA` records) and triggers config sync; concurrent joins risk SOA/DNSSEC races on `home`.
- **Never stop more than one DHCP resolver at once:** `home` (`.200`), `arm1` (`.40`), and `arm3` (`.42`) serve live LAN clients; serialize any restart/backup on those three.
- **Keep `arm2` as a hard canary gate:** Do not dispatch Wave 5 (`arm4`/`arm1`/`arm3`) until Wave 4 passes both live config-sync and service-restart checks.
- **Credential hygiene across subagents:** Have subagents read passwords from existing host sources (e.g. `home` agenix) or pass short-lived session tokens rather than writing plaintext passwords into shared files or commit logs.

### Step 0: pre-flight checks and backups

Before changing anything, verify what `home` will push to secondaries (joining overwrites Apps, Settings, Allowed, Blocked, and Administration on every secondary):

1. **Get an admin token per node** (use each node's current admin password — `arm2`/`arm4` differ from `home`/`arm1`/`arm3` before joining):
   ```bash
   TOK=$(curl -s -X POST "http://<NODE_IP>:5380/api/user/login" \
     --data-urlencode "user=admin" \
     --data-urlencode "pass=<NODE_ADMIN_PASSWORD>" \
     --data-urlencode "includeInfo=false" | jq -r .token)
   ```
2. **Diff apps, settings, and zones across all 5 nodes:**
   ```bash
   # Repeat per node (192.168.50.200, .40, .41, .42, .43) with that node's $TOK:
   curl -s -H "Authorization: Bearer $TOK" "http://<NODE_IP>:5380/api/apps/list" | jq '.response.apps[].name'
   curl -s -H "Authorization: Bearer $TOK" "http://<NODE_IP>:5380/api/settings/get" \
     | jq '.response | {dnsServerDomain, forwarderProtocol, forwarders, blockingType, blockListUrls, webServiceHttpToTlsRedirect}'
   curl -s -H "Authorization: Bearer $TOK" "http://<NODE_IP>:5380/api/zones/list" \
     | jq '.response.zones[] | {name, type, soaSerial, syncFailed}'
   ```
   - Verified app state: `home`, `arm1`, and `arm3` have **Advanced Blocking** installed; `arm2` and `arm4` have none. Joining overwrites apps with `home`'s set, so `arm1`/`arm3` keep Advanced Blocking and `arm2`/`arm4` will receive it.
   - Confirm `home` has the desired DoH forwarders, `blockingType`, and blocklist URLs.
   - Note any non-`.lan` zones (e.g. `test.<PERSONAL_DOMAIN>` from the earlier deployment) so nothing drifts unexpectedly.
3. **Check firewall reachability for port `53443` and `53`:**
   - `home` has `services.technitium-dns-server.openFirewall = true` in `hosts/home/dns.nix`, which opens TCP `53, 5380, 53443` and UDP `53`.
   - Confirm `arm1`–`arm4` do not have a local firewall blocking TCP `53443` or TCP/UDP `53`:
     ```bash
     for h in arm1-local arm2-local arm3-local arm4-local; do
       echo "=== $h ==="
       ssh "$h" 'sudo nft list ruleset 2>/dev/null | head -n 30; sudo ufw status 2>/dev/null || true'
     done
     ```
4. **Back up every node.** Stopping the service briefly one node at a time avoids torn writes on SQLite/config files (safe because clients have 3 resolvers, and `arm2`/`arm4` are not in DHCP):
   ```bash
   # On home:
   ssh home 'sudo systemctl stop technitium-dns-server && \
     sudo tar czf /root/technitium-backup-$(date +%F).tgz -C /var/lib/private technitium-dns-server && \
     sudo systemctl start technitium-dns-server'

   # On each ARM node (one at a time: arm1-local .. arm4-local):
   ssh armN-local 'sudo systemctl stop technitium.service && \
     sudo tar czf /root/technitium-backup-$(date +%F).tgz \
       -C /var/lib/containers/storage/volumes/systemd-technitium-data _data && \
     sudo systemctl start technitium.service'
   ```
   Optional additional clean API backup zip per node (all flags verified against `APIDOCS.md` `/api/settings/backup`):
   ```bash
   curl -s -H "Authorization: Bearer $TOK" -o "/tmp/technitium-<node>-$(date +%F).zip" \
     "http://<NODE_IP>:5380/api/settings/backup?authConfig=true&clusterConfig=true&webServiceSettings=true&dnsSettings=true&logSettings=true&zones=true&allowedZones=true&blockedZones=true&blockLists=true&apps=true&scopes=true"
   ```

Also keep the existing `/etc/containers/systemd/technitium.container.bak-15.4.0` units.
- Note `arm2`/`arm4` currently have a different admin password than `home`/`arm1`/`arm3`; joining will overwrite their Administration config with `home`'s.
- Note the ARM Quadlets set `Environment=DNS_SERVER_DOMAIN=dns-armN`, which Technitium only reads on first boot when `dns.config` does not exist; restarts will not clobber the cluster domain.

### Step 1: clean stale cluster/zone state

- On `arm4` (`192.168.50.43`): delete stale zone `cluster-catalog.dnscluster.internal` (type SecondaryCatalog, `syncFailed: true`) and reset DNS Server Domain:
  ```bash
  curl -s -H "Authorization: Bearer $TOK_ARM4" -G \
    "http://192.168.50.43:5380/api/zones/delete" \
    --data-urlencode "zone=cluster-catalog.dnscluster.internal" | jq

  curl -s -X POST -H "Authorization: Bearer $TOK_ARM4" \
    "http://192.168.50.43:5380/api/settings/set" \
    --data-urlencode "dnsServerDomain=dns-arm4" | jq '.status, .response.dnsServerDomain'
  ```
- On `arm3` (`192.168.50.42`): reset DNS Server Domain from `dns-arm3.dnscluster.internal` to `dns-arm3`:
  ```bash
  curl -s -X POST -H "Authorization: Bearer $TOK_ARM3" \
    "http://192.168.50.42:5380/api/settings/set" \
    --data-urlencode "dnsServerDomain=dns-arm3" | jq '.status, .response.dnsServerDomain'
  ```
- On `arm3` and `arm4` (and any node from the abandoned v15.4 attempt): list `/api/admin/sessions/list` and delete stale `ClusterApiToken` sessions named `dnscluster.internal` while `clusterInitialized` is still false. Otherwise the join can leave two `ClusterApiToken` sessions, and heartbeats use the stale one and fail with `Invalid token or session expired`. `arm4` needed force-leave/rejoin during execution to clear it.

### Step 2: initialize cluster on `home`

Pick a fresh private cluster domain — use **`techcluster.internal`** consistently (cannot be changed later without recreating the cluster; avoids colliding with leftover `*.dnscluster.internal` remnants from the v15.4.0 attempt).

GUI: log into `http://192.168.50.200:5380` as admin -> **Administration > Cluster > Initialize > New Cluster**:

- Cluster Domain: `techcluster.internal`
- Primary Node IP Address: `192.168.50.200`

API equivalent (`POST /api/admin/cluster/init`, `application/x-www-form-urlencoded`):
```bash
curl -s -X POST -H "Authorization: Bearer $TOK_HOME" \
  "http://192.168.50.200:5380/api/admin/cluster/init" \
  --data-urlencode "clusterDomain=techcluster.internal" \
  --data-urlencode "primaryNodeIpAddresses=192.168.50.200" | jq
```

Initializing creates the cluster primary zone (`techcluster.internal`) and `cluster-catalog.techcluster.internal`. `home`'s domain becomes `dns-warp-vm.techcluster.internal` and HTTPS/53443 is enabled automatically.

**Go/no-go gate before touching `arm2`:**
1. Verify the v15.4.0 self-resolution bug is actually fixed in v15.6.2 (in v15.4.0, the DNSSEC-signed cluster zone returned `NXDOMAIN` for its own `A` record):
   ```bash
   dig @192.168.50.200 dns-warp-vm.techcluster.internal A
   dig @192.168.50.200 _53443._tcp.dns-warp-vm.techcluster.internal TLSA
   ```
   Both must return valid answers (`192.168.50.200` and a DANE-EE `3 1 1` / `3 0 1` TLSA record). If `A` returns `NXDOMAIN`, stop here and roll back before joining any secondary.
2. Verify `home`'s Caddy proxy (`https://dns.lan` -> `127.0.0.1:5380`) still loads and `webServiceHttpToTlsRedirect` remained `false`:
   ```bash
   curl -skI https://dns.lan | head -n 5
   curl -s -H "Authorization: Bearer $TOK_HOME" "http://192.168.50.200:5380/api/settings/get" \
     | jq '.response | {webServiceEnableTls, webServiceTlsPort, webServiceHttpToTlsRedirect}'
   ```
3. Verify `arm2` can reach `home` on `53443`:
   ```bash
   ssh arm2-local 'curl -skI https://192.168.50.200:53443/ | head -n 5'
   ```

### Step 3: join `arm2` as canary

GUI: log into `http://192.168.50.41:5380` as admin -> **Administration > Cluster > Initialize > Join Cluster**:

- Secondary Node IP Addresses: `192.168.50.41`
- Primary Node URL: copy from `home` Cluster tab, e.g. `https://dns-warp-vm.techcluster.internal:53443/`
- Primary Node IP Address: `192.168.50.200`
- Ignore Certificate Validation Errors: ✔ (self-signed cert)
- Primary admin username/password: `home`'s real admin credentials

API equivalent (`POST /api/admin/cluster/initJoin`, `POST` body without `-G` so `primaryNodePassword` stays out of URLs/logs):
```bash
curl -s -X POST -H "Authorization: Bearer $TOK_ARM2" \
  "http://192.168.50.41:5380/api/admin/cluster/initJoin" \
  --data-urlencode "secondaryNodeIpAddresses=192.168.50.41" \
  --data-urlencode "primaryNodeUrl=https://dns-warp-vm.techcluster.internal:53443/" \
  --data-urlencode "primaryNodeIpAddress=192.168.50.200" \
  --data-urlencode "ignoreCertificateErrors=true" \
  --data-urlencode "primaryNodeUsername=admin" \
  --data-urlencode "primaryNodePassword=<HOME_ADMIN_PASSWORD>" | jq
```
*(After joining, `arm2`'s admin password is now `home`'s password — re-login to get a fresh token on `arm2` if querying it directly.)*

### Step 4: verify canary cluster health before joining others

1. **Cluster state on primary and `arm2`:**
   ```bash
   # On home (primary shows Self, arm2 shows Connected):
   curl -s -H "Authorization: Bearer $TOK_HOME" \
     "http://192.168.50.200:5380/api/admin/cluster/state?includeServerIpAddresses=true" \
     | jq '.response | {clusterInitialized, configLastSynced, nodes: [.clusterNodes[] | {name, type, state, lastSeen}]}'

   # On arm2 (directly with $TOK_ARM2_NEW, or proxied via home with &node=dns-arm2.techcluster.internal):
   curl -s -H "Authorization: Bearer $TOK_HOME" \
     "http://192.168.50.200:5380/api/admin/cluster/state?includeServerIpAddresses=true&node=dns-arm2.techcluster.internal" \
     | jq '.response | {clusterInitialized, configLastSynced, nodes: [.clusterNodes[] | {name, type, state, lastSeen}]}'
   ```
   Healthy looks like: `clusterInitialized: true`, the **queried node** shows `state: "Self"`, all remote nodes show `state: "Connected"` (not `Unreachable`), and `configLastSynced` on the **`arm2` self node** updates to a real UTC timestamp. (Live v15.6.2 responses placed `configLastSynced` on the self/Secondary node inside `.response.clusterNodes[]`; top-level `.response.configLastSynced` was null.)
2. **Cluster zones and DANE TLSA records on both nodes:**
   ```bash
   for ip in 192.168.50.200 192.168.50.41; do
     echo "=== $ip ==="
     dig +short @$ip techcluster.internal SOA
     dig +short @$ip cluster-catalog.techcluster.internal SOA
     dig +short @$ip _53443._tcp.dns-warp-vm.techcluster.internal TLSA
     dig +short @$ip _53443._tcp.dns-arm2.techcluster.internal TLSA
   done
   ```
   - `cluster-catalog.techcluster.internal` is a Secondary Catalog on `arm2`, `syncFailed: false`, SOA serial matches primary.
   - No `RemoteCertificateNameMismatch` or `Unreachable` in logs.
3. **Live config-sync test (add + remove a dummy Allowed Domain on `home`, verify on `arm2`):**
   ```bash
   # Add on home:
   curl -s -H "Authorization: Bearer $TOK_HOME" -G \
     "http://192.168.50.200:5380/api/allowed/add" \
     --data-urlencode "domain=cluster-sync-test.invalid" | jq '.status'
   # Poll until it appears on arm2 (new $TOK_ARM2_NEW logged in with home's password).
   # Primary notifies secondaries after ~5 s; config also refreshes every 900 s by default.
   for i in $(seq 1 10); do
     sleep 5
     seen=$(curl -s -H "Authorization: Bearer $TOK_ARM2_NEW" \
       "http://192.168.50.41:5380/api/allowed/list?domain=cluster-sync-test.invalid" \
       | jq -r '(.response.records | length) > 0')
     [ "$seen" = "true" ] && break
   done
   echo "arm2 saw allowed zone: $seen"
   # Clean up on home:
   curl -s -H "Authorization: Bearer $TOK_HOME" -G \
     "http://192.168.50.200:5380/api/allowed/delete" \
     --data-urlencode "domain=cluster-sync-test.invalid" | jq '.status'
   ```
4. **Restart persistence test:**
   ```bash
   ssh arm2-local 'sudo systemctl restart technitium.service'
   sleep 10
   # Check both primary's view and arm2's synced timestamp:
   curl -s -H "Authorization: Bearer $TOK_HOME" \
     "http://192.168.50.200:5380/api/admin/cluster/state?includeServerIpAddresses=true" \
     | jq '.response | {nodes: [.clusterNodes[] | {name, type, state, lastSeen}]}'
   curl -s -H "Authorization: Bearer $TOK_HOME" \
     "http://192.168.50.200:5380/api/admin/cluster/state?includeServerIpAddresses=true&node=dns-arm2.techcluster.internal" \
     | jq '.response | {configLastSynced, nodes: [.clusterNodes[] | {name, type, state, lastSeen}]}'
   ```

Troubleshooting from upstream issues:
- DANE/TLSA errors usually mean the cluster secondary zone failed to sync. Check SOA serial and `_53443._tcp.*` TLSA records on secondary vs primary.
- Restart the Technitium service on all nodes after fixing zone signing/sync; pooled HTTP connections can cache old validation state.
- Ensure port 53443 and 53 are reachable both ways between nodes.
- Avoid reverse proxy between nodes.

### Step 5: join remaining nodes (keeping existing AXFR untouched)

Join `arm4` (`192.168.50.43`, also not DHCP-advertised), then `arm1` (`192.168.50.40`), then `arm3` (`192.168.50.42`), one at a time using the same Step 3 command (substituting `<NODE_IP>` and that node's current `$TOK`):
```bash
curl -s -X POST -H "Authorization: Bearer $TOK_NODE" \
  "http://<NODE_IP>:5380/api/admin/cluster/initJoin" \
  --data-urlencode "secondaryNodeIpAddresses=<NODE_IP>" \
  --data-urlencode "primaryNodeUrl=https://dns-warp-vm.techcluster.internal:53443/" \
  --data-urlencode "primaryNodeIpAddress=192.168.50.200" \
  --data-urlencode "ignoreCertificateErrors=true" \
  --data-urlencode "primaryNodeUsername=admin" \
  --data-urlencode "primaryNodePassword=<HOME_ADMIN_PASSWORD>" | jq
```
After each join, verify cluster state (`Connected`), `configLastSynced`, and live DNS resolution (`dig +short @<NODE_IP> jellyfin.lan`, `dig +short @<NODE_IP> github.com`). Keep `/etc/containers/systemd/technitium.container` image pinned to `15.6.2`; joins enable HTTPS/53443 on each node automatically.

### Step 6: `.lan` zone strategy

**Option A (lower risk, recommended for first pass): keep existing AXFR**
- Do not add `lan` to `cluster-catalog.techcluster.internal`.
- Cluster syncs settings/apps/blocklists/users across all 5 nodes.
- `.lan` keeps working via current `home` Primary -> `arm1`/`arm3` Secondary AXFR.
- Fix `arm2` (`.41`) and `arm4` (`.43`) (currently stale independent Primaries at serial 15 vs 50 on `.200`) as AXFR Secondaries of `192.168.50.200`:
  1. On `home`, update `lan` zone options to include all 4 ARM nodes (and remove the stale `100.68.54.91` old `vpz` NetBird IP), then **re-fetch `/api/zones/options/get`** to confirm the values actually took (Technitium's API silently returns `{"status":"ok"}` on invalid/ignored enum values):
     ```bash
     curl -s -X POST -H "Authorization: Bearer $TOK_HOME" \
       "http://192.168.50.200:5380/api/zones/options/set" \
       --data-urlencode "zone=lan" \
       --data-urlencode "notify=SpecifiedNameServers" \
       --data-urlencode "notifyNameServers=192.168.50.40,192.168.50.41,192.168.50.42,192.168.50.43" \
       --data-urlencode "zoneTransfer=UseSpecifiedNetworkACL" \
       --data-urlencode "zoneTransferNetworkACL=192.168.50.40,192.168.50.41,192.168.50.42,192.168.50.43" | jq '.status'

     # MUST verify with options/get:
     curl -s -H "Authorization: Bearer $TOK_HOME" \
       "http://192.168.50.200:5380/api/zones/options/get?zone=lan" \
       | jq '.response | {notify, notifyNameServers, zoneTransfer, zoneTransferNetworkACL}'
     ```
  2. On each of `arm2` (`192.168.50.41`) and `arm4` (`192.168.50.43`) one at a time (using a token logged in with `home`'s admin password), delete the stale local `lan` Primary, recreate as Secondary, and resync:
     ```bash
     for ip in 192.168.50.41 192.168.50.43; do
       TOK=$(curl -s -X POST "http://$ip:5380/api/user/login" \
         --data-urlencode "user=admin" --data-urlencode "pass=<HOME_ADMIN_PASSWORD>" \
         --data-urlencode "includeInfo=false" | jq -r .token)
       curl -s -H "Authorization: Bearer $TOK" -G "http://$ip:5380/api/zones/delete" \
         --data-urlencode "zone=lan" | jq '.status'
       curl -s -X POST -H "Authorization: Bearer $TOK" "http://$ip:5380/api/zones/create" \
         --data-urlencode "zone=lan" --data-urlencode "type=Secondary" \
         --data-urlencode "primaryNameServerAddresses=192.168.50.200" \
         --data-urlencode "zoneTransferProtocol=Tcp" | jq '.status'
       curl -s -H "Authorization: Bearer $TOK" -G "http://$ip:5380/api/zones/resync" \
         --data-urlencode "zone=lan" | jq '.status'
     done
     ```
  3. Verify SOA serial matches `home` and newer records resolve on all 5 nodes, plus test a live add/delete propagation:
     ```bash
     for ip in 192.168.50.200 192.168.50.40 192.168.50.41 192.168.50.42 192.168.50.43; do
       echo "$ip serial=$(dig +short @$ip lan SOA | awk '{print $3}') syncyomi=$(dig +short @$ip syncyomi.lan)"
     done

     # Live propagation test (add -> check -> delete):
     curl -s -X POST -H "Authorization: Bearer $TOK_HOME" "http://192.168.50.200:5380/api/zones/records/add" \
       --data-urlencode "domain=repltest.lan" --data-urlencode "zone=lan" \
       --data-urlencode "type=A" --data-urlencode "ipAddress=192.168.50.200" --data-urlencode "ttl=60" | jq '.status'
     sleep 5
     for ip in 192.168.50.200 192.168.50.40 192.168.50.41 192.168.50.42 192.168.50.43; do
       echo "$ip repltest=$(dig +short @$ip repltest.lan)"
     done
     curl -s -X POST -H "Authorization: Bearer $TOK_HOME" "http://192.168.50.200:5380/api/zones/records/delete" \
       --data-urlencode "domain=repltest.lan" --data-urlencode "zone=lan" \
       --data-urlencode "type=A" --data-urlencode "ipAddress=192.168.50.200" | jq '.status'
     ```

**Option B (full catalog-managed zones — optional later pass)**
- Only do after the 5-node cluster and heartbeats have been proven healthy under Option A.
- Delete `lan` on all 4 secondaries first (after backing up), then on `home` attach `lan` to `cluster-catalog.techcluster.internal`:
  ```bash
  curl -s -X POST -H "Authorization: Bearer $TOK_HOME" \
    "http://192.168.50.200:5380/api/zones/options/set" \
    --data-urlencode "zone=lan" \
    --data-urlencode "catalog=cluster-catalog.techcluster.internal" | jq '.status'
  ```
- Cluster provisions `lan` as Secondary on all members and manages NS/SOA. Verify every node gets the current serial and newer records (`syncyomi.lan`, `perses.lan`).

### Step 7: MikroTik cleanup (optional)

Current MikroTik config is already correct for LAN clients (DHCP advertises `.200`, `.42`, `.40` with no public fallback). Only run these after `arm2` (`.41`) and `arm4` (`.43`) are synced and verified healthy.

SSH into the router (`admin@192.168.50.1`):

1. **Optionally add `.41` and `.43` to DHCP `dns-server` and `lan-dns` address-list:**
   ```routeros
   # Inspect current entries first:
   /ip dhcp-server network print detail
   /ip firewall address-list print where list=lan-dns

   # Add .41 and .43 to the 192.168.50.0/24 DHCP network (no public DNS fallback):
   /ip dhcp-server network set [find address=192.168.50.0/24] \
     dns-server=192.168.50.200,192.168.50.42,192.168.50.40,192.168.50.41,192.168.50.43

   # Add .41 and .43 to the lan-dns firewall address-list:
   /ip firewall address-list add list=lan-dns address=192.168.50.41 comment="technitium arm2"
   /ip firewall address-list add list=lan-dns address=192.168.50.43 comment="technitium arm4"
   ```
2. **Optional: spread router-side `.lan` queries across Technitium nodes (RouterOS v7 `/ip/dns/forwarders`):**
   - This is not true per-query failover: a query sent to a dead node fails rather than trying the next server.
   - Check RouterOS version first (`/system resource print`; `/ip/dns/forwarders` is available in modern RouterOS v7).
   - Note from MikroTik docs: `/ip/dns/forwarders` round-robins across `dns-servers` and does not auto-skip a timed-out server within a single query (so only include reliable, healthy nodes):
   ```routeros
   # Define a named forwarder group for .lan:
   /ip dns forwarders add name=lan-technitium \
     dns-servers=192.168.50.200,192.168.50.42,192.168.50.40,192.168.50.41,192.168.50.43

   # Point the existing .lan static FWD rule to the forwarder group:
   /ip dns static print detail where type=FWD
   /ip dns static set [find type=FWD forward-to=192.168.50.200] forward-to=lan-technitium

   # Verify router-side resolution still works:
   :put [:resolve jellyfin.lan]
   ```
3. **Optional hardening: enable `verify-doh-cert=yes` on `/ip dns`:**
   - RouterOS 7.21+ (this router is on 7.25) has a built-in trust store (`/certificate/settings` with `builtin-trust-store=default`, which includes `dns` by default), and this router already has accurate clock/timezone plus a trusted CA (`ca.crt_0`). Verify clock + trust store settings and try `verify-doh-cert=yes` first:
   ```routeros
   # 1. Confirm clock is accurate and built-in trust store includes dns (with crl-use=no to avoid CRL/DoH loops):
   /system clock print
   /certificate settings print

   # 2. Enable DoH certificate verification:
   /ip dns set verify-doh-cert=yes

   # 3. Verify external DoH + local .lan resolution:
   :put [:resolve github.com]
   :put [:resolve jellyfin.lan]
   ```
   - **Fallback only if DoH fails with *"no trusted CA certificate found"*** (rollback immediately with `/ip dns set verify-doh-cert=no` while fetching if needed):
   ```routeros
   /ip dns set verify-doh-cert=no
   /tool fetch url=https://curl.se/ca/cacert.pem
   /certificate import file-name=cacert.pem passphrase=""
   /file remove cacert.pem
   /ip dns set verify-doh-cert=yes
   :put [:resolve github.com]
   ```
   - During execution on ROS 7.25 this fallback was required (113 certificates imported; `/file remove` reported no such item because `/tool fetch` left no file).
   *(Rollback if DoH still fails: `/ip dns set verify-doh-cert=no`.)*

### Step 8: final end-to-end verification

Run after Step 6 (and again after Step 7 if MikroTik was updated). All read-only checks below can be fanned out across 5 per-node subagents + 1 MikroTik/Caddy subagent in parallel:

1. **Cluster state and sync health (run against each node directly, or via `home` with `&node=<node>.techcluster.internal`):**
   ```bash
   # Direct per-node check (independent of cluster proxying; use each node's own login token):
   curl -s -H "Authorization: Bearer $TOK_NODE" \
     "http://<NODE_IP>:5380/api/admin/cluster/state?includeServerIpAddresses=true" \
     | jq '{clusterInitialized: .response.clusterInitialized, configLastSynced: .response.configLastSynced, nodes: [.response.clusterNodes[] | {name, type, state, lastSeen}]}'

   # Or proxy through home using $TOK_HOME (also verifies inter-node DANE-EE proxying):
   for n in dns-warp-vm dns-arm1 dns-arm2 dns-arm3 dns-arm4; do
     echo "=== $n ==="
     curl -s -H "Authorization: Bearer $TOK_HOME" \
       "http://192.168.50.200:5380/api/admin/cluster/state?includeServerIpAddresses=true&node=$n.techcluster.internal" \
       | jq '{clusterInitialized: .response.clusterInitialized, configLastSynced: .response.configLastSynced, nodes: [.response.clusterNodes[] | {name, type, state, lastSeen}]}'
   done
   ```
   Confirm `clusterInitialized: true`, the **queried node itself** reports `state: "Self"`, the **other 4 nodes** report `state: "Connected"`, and `configLastSynced` on the self node is fresh on every **Secondary** (`arm1`-`arm4`). (Live responses put `configLastSynced` inside each `.response.clusterNodes[]` node object, not at top level. Interactive login session tokens are per-node; each node accepts `home`'s admin password after joining, while created API tokens sync cluster-wide and `home` can proxy `?node=` calls using `$TOK_HOME`.)

2. **DNS resolution, `.lan` serial parity, ad-blocking, external DoH, and DANE TLSA across all 5 nodes:**
   ```bash
   for ip in 192.168.50.200 192.168.50.40 192.168.50.41 192.168.50.42 192.168.50.43; do
     printf "%s serial=%s jellyfin=%s syncyomi=%s block=%s ext=%s\n" "$ip" \
       "$(dig +short +time=3 +tries=1 @$ip lan SOA | awk '{print $3}')" \
       "$(dig +short +time=3 +tries=1 @$ip jellyfin.lan | head -1)" \
       "$(dig +short +time=3 +tries=1 @$ip syncyomi.lan | head -1)" \
       "$(dig +short +time=3 +tries=1 @$ip doubleclick.net | head -1)" \
       "$(dig +short +time=3 +tries=1 @$ip github.com | head -1)"
   done

   # Confirm cluster primary + catalog SOA and DANE TLSA records match on all 5 nodes:
   for ip in 192.168.50.200 192.168.50.40 192.168.50.41 192.168.50.42 192.168.50.43; do
     echo "=== $ip ==="
     dig +short @$ip techcluster.internal SOA
     dig +short @$ip cluster-catalog.techcluster.internal SOA
     dig +short @$ip _53443._tcp.dns-warp-vm.techcluster.internal TLSA
   done
   ```

3. **Logs, Caddy UI, and MikroTik checks:**
   ```bash
   # Check today's Technitium log on all 5 nodes for TLS/DANE/Unreachable errors
   # (via home's ?node= proxy using $TOK_HOME, or directly per node with that node's token):
   TODAY=$(date +%F)
   for n in dns-warp-vm dns-arm1 dns-arm2 dns-arm3 dns-arm4; do
     echo "=== $n ==="
     curl -s -H "Authorization: Bearer $TOK_HOME" \
       "http://192.168.50.200:5380/api/logs/download?fileName=$TODAY&node=$n.techcluster.internal" \
       | grep -iE 'RemoteCertificate|Unreachable|DANE|TLSA|syncFailed' | tail -n 20
   done

   # Confirm Caddy reverse proxy for Technitium UI still works:
   curl -skI https://dns.lan | head -n 5
   ```
   On MikroTik (`admin@192.168.50.1`):
   ```routeros
   /ip dhcp-server network print detail
   /ip firewall address-list print where list=lan-dns
   /ip dns print detail
   /ip dns static print detail where type=FWD
   :put [:resolve jellyfin.lan]
   :put [:resolve github.com]
   ```

## Rollback

Execute rollback in reverse order (**R1 → R2 → R3 → R4**):

1. **Wave R1 — Revert MikroTik (only if Step 7 was applied):**
   ```routeros
   # Restore original 3-resolver DHCP list and remove .41/.43 from lan-dns:
   /ip dhcp-server network set [find address=192.168.50.0/24] \
     dns-server=192.168.50.200,192.168.50.42,192.168.50.40
   /ip firewall address-list remove [find list=lan-dns address=192.168.50.41]
   /ip firewall address-list remove [find list=lan-dns address=192.168.50.43]

   # If /ip/dns/forwarders was changed, point .lan FWD back to .200 and remove group:
   /ip dns static set [find type=FWD forward-to=lan-technitium] forward-to=192.168.50.200
   /ip dns forwarders remove [find name=lan-technitium]

   # If verify-doh-cert=yes broke DoH:
   /ip dns set verify-doh-cert=no
   ```
2. **Wave R2 — Tear down Technitium cluster (sequentially):**
   - On each joined secondary, leave the cluster (`POST /api/admin/cluster/secondary/leave`; add `--data-urlencode "forceLeave=true"` only if primary is unreachable):
     ```bash
     curl -s -X POST -H "Authorization: Bearer $TOK_SEC" \
       "http://<SEC_IP>:5380/api/admin/cluster/secondary/leave" | jq
     ```
   - On primary, delete the cluster once no secondaries remain (`POST /api/admin/cluster/primary/delete`; add `--data-urlencode "forceDelete=true"` only if intentionally orphaning secondaries):
     ```bash
     curl -s -X POST -H "Authorization: Bearer $TOK_HOME" \
       "http://192.168.50.200:5380/api/admin/cluster/primary/delete" | jq
     ```
3. **Wave R3 — Restore tarball backups (if needed to undo config/app/password overwrites):**
   - **Stop Technitium first** on the node, restore `/root/technitium-backup-<YYYY-MM-DD>.tgz`, then start the service.
   - Safe to run `arm2` and `arm4` in **parallel**; restore live DHCP resolvers (`home` → `arm1` → `arm3`) **one at a time** so ≥2 resolvers stay up:
     ```bash
     # On home (verify ownership/permissions since technitium-dns-server uses DynamicUser=yes):
     ssh home 'sudo systemctl stop technitium-dns-server && \
       sudo tar xzf /root/technitium-backup-<YYYY-MM-DD>.tgz -C /var/lib/private && \
       sudo systemctl start technitium-dns-server'

     # On an ARM node:
     ssh armN-local 'sudo systemctl stop technitium.service && \
       sudo tar xzf /root/technitium-backup-<YYYY-MM-DD>.tgz \
         -C /var/lib/containers/storage/volumes/systemd-technitium-data && \
       sudo systemctl start technitium.service'
     ```
     *(Or restore the native `/api/settings/backup` zip via the Web UI / `/api/settings/restore`.)*
   - Existing AXFR `.lan` replication on `.200` → `.40`/`.42` is untouched under Option A.
4. **Wave R4 — Post-rollback verification (parallel across nodes + MikroTik):**
   - Confirm `clusterInitialized: false` on every node via `/api/admin/cluster/state`.
   - Confirm `.200`, `.40`, `.42` answer `jellyfin.lan`, `syncyomi.lan`, `doubleclick.net` (`0.0.0.0`), and `github.com`, with matching `.lan` SOA serial and `syncFailed: false` on `.40`/`.42`.
   - Confirm MikroTik `:resolve jellyfin.lan` and `:resolve github.com` succeed and `https://dns.lan` loads.

## Related

- [[technitium-cluster-and-mikrotik-dns-audit-2026-12-18]]
- [[technitium-dns-3node-cluster-deployment]]
- [[technitium-lan-secondary-zone-real-replication]]
- [[technitium-dns-update-15-6-2-all-hosts-2026-12-18]]

## References

- [Technitium blog: Understanding Clustering And How To Configure It](https://blog.technitium.com/2025/11/understanding-clustering-and-how-to.html)
- [Technitium API docs (cluster, zones, allowed, apps, backup endpoints)](https://github.com/TechnitiumSoftware/DnsServer/blob/master/APIDOCS.md)
- [Technitium v15.6.2 release / CHANGELOG](https://github.com/TechnitiumSoftware/DnsServer/releases/tag/v15.6.2)
- [Issue #2057: cluster DANE-EE cert validation / restart-after-sync fix](https://github.com/TechnitiumSoftware/DnsServer/issues/2057)
- [Issue #1623: cluster port 53443 / 53 requirements](https://github.com/TechnitiumSoftware/DnsServer/issues/1623)
- [Issue #1687: zones must be members of cluster catalog to sync](https://github.com/TechnitiumSoftware/DnsServer/issues/1687)
- [MikroTik RouterOS Docs: DNS (DoH, `verify-doh-cert`, `/ip/dns/forwarders`, static FWD)](https://help.mikrotik.com/docs/spaces/ROS/pages/37748767/DNS)
- [MikroTik RouterOS Docs: Certificates (`builtin-trust-store`, `crl-use`)](https://help.mikrotik.com/docs/spaces/ROS/pages/2555969/Certificates)
- [MikroTik RouterOS Docs: DHCP Server (`network dns-server`)](https://help.mikrotik.com/docs/spaces/ROS/pages/24805500/DHCP)
