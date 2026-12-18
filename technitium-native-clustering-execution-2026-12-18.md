---
type: build-log
tags: [technitium, dns, clustering, dane, tlsa, axfr, catalog-zone, mikrotik, dhcp, doh, arm1, arm2, arm3, arm4, home, nixos, podman]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Executing Technitium native clustering on the 5-node homelab

Executed [[technitium-native-clustering-implementation-plan-2026-12-18]] on 2026-12-18. `home` (`192.168.50.200`) is the cluster Primary and `arm1`-`arm4` (`.40`-`.43`) are Secondary nodes under `techcluster.internal`. `.lan` stayed on AXFR under Option A. MikroTik Step 7 was applied too, including the DoH CA fallback.

Base repo commit before execution: `b6b6666` on `~/code/homelab-research` `master`.

## Time estimate

- **Execution wall-clock:** about 11 min, measured from the first API logins at 12:35 local to final verification around 12:46 local (UTC+7); excludes writing this note.
- **Per step (approximate, from log and shell timestamps):**
  - Preflight + API/tarball backups on all 5 nodes: about 2 min (12:35-12:37).
  - Cluster init + `arm2` canary join/restart/sync test: about 1 min (12:37-12:38).
  - Join `arm4` (including stale-token recovery) + `arm1` + `arm3`: about 4 min (12:38-12:42).
  - `.lan` ACL update, `arm2`/`arm4` Secondary conversion, live propagation test: about 1 min (12:42).
  - MikroTik Step 7 (DHCP/address-list, forwarder group, DoH cert verification + CA import): about 2 min (12:43-12:45).
  - Final end-to-end verification: about 2 min (12:45-12:46).

## Final state

| Node | LAN IP | Cluster domain | Role | Final check |
|---|---|---|---|---|
| `home` (`warp-vm`) | `192.168.50.200` | `dns-warp-vm.techcluster.internal` | Primary | self `Self`, 4x `Connected` |
| `arm1` | `192.168.50.40` | `dns-arm1.techcluster.internal` | Secondary | self `Self`, 4x `Connected`, synced `2026-12-18T05:44:48Z` |
| `arm2` | `192.168.50.41` | `dns-arm2.techcluster.internal` | Secondary | self `Self`, 4x `Connected`, synced `2026-12-18T05:44:48Z` |
| `arm3` | `192.168.50.42` | `dns-arm3.techcluster.internal` | Secondary | self `Self`, 4x `Connected`, synced `2026-12-18T05:44:48Z` |
| `arm4` | `192.168.50.43` | `dns-arm4.techcluster.internal` | Secondary | self `Self`, 4x `Connected`, synced `2026-12-18T05:44:48Z` |

## Commands run, in order

Credentials are not written here. Before joining, `home`/`arm1`/`arm3` used the agenix secret on `home` (`/run/agenix/technitium-admin-password`); its file content is a `DNS_SERVER_ADMIN_PASSWORD=<value>` line, so strip the prefix. `arm2`/`arm4` used the different passwords in their Quadlet `Environment=DNS_SERVER_ADMIN_PASSWORD=...` lines. After joining, all nodes accept `home`'s admin password. Tokens were written to `/tmp/opencode/techcluster/<node>.token` with mode `600` and never printed.

### 1. Tokens and pre-flight diff

```bash
mkdir -p /tmp/opencode/techcluster && chmod 700 /tmp/opencode/techcluster
umask 077

PASS_HOME=$(ssh home 'sudo cat /run/agenix/technitium-admin-password' \
  | sed -n 's/^DNS_SERVER_ADMIN_PASSWORD=//p')
PASS_ARM2=$(ssh arm2-local 'sudo sed -n "s/^Environment=DNS_SERVER_ADMIN_PASSWORD=//p" \
  /etc/containers/systemd/technitium.container | head -1')
PASS_ARM4=$(ssh arm4-local 'sudo sed -n "s/^Environment=DNS_SERVER_ADMIN_PASSWORD=//p" \
  /etc/containers/systemd/technitium.container | head -1')

# Login helper: POST /api/user/login, then save .token to /tmp/opencode/techcluster/<name>.token
# Used home+arm1+arm3 with PASS_HOME, arm2 with PASS_ARM2, arm4 with PASS_ARM4.

for name/ip in home .200, arm1 .40, arm2 .41, arm3 .42, arm4 .43; do
  curl -s -H "Authorization: Bearer $TOK" "http://$IP:5380/api/apps/list" | jq -c '[.response.apps[].name]'
  curl -s -H "Authorization: Bearer $TOK" "http://$IP:5380/api/settings/get" \
    | jq -c '.response | {dnsServerDomain, forwarderProtocol, forwarders, blockingType, blockListUrls, webServiceHttpToTlsRedirect}'
  curl -s -H "Authorization: Bearer $TOK" "http://$IP:5380/api/zones/list" \
    | jq -c '[.response.zones[] | {name, type, soaSerial, syncFailed}]'
  curl -s -H "Authorization: Bearer $TOK" "http://$IP:5380/api/admin/cluster/state?includeServerIpAddresses=true" \
    | jq -c '.response | {clusterInitialized, clusterDomain, configLastSynced}'
done
```

All 5 nodes were on `15.6.2` with `clusterInitialized: false`. `home`, `arm1`, `arm3` had `Advanced Blocking`; `arm2` and `arm4` had none. `arm3` still had `dns-arm3.dnscluster.internal`; `arm4` still had `dns-arm4.dnscluster.internal` plus stale `cluster-catalog.dnscluster.internal` (`SecondaryCatalog`, `syncFailed: true`). No ARM firewall rules blocked `53`/`53443`; `home` had `openFirewall = true` in Nix config. RouterOS was `7.25`, clock accurate in `Asia/Jakarta`, DHCP advertised `.200,.42,.40`, `lan-dns` held `.200,.40,.42`, `.lan` FWD pointed at `.200`, `/ip dns forwarders` was empty, and `/ip dns` had `verify-doh-cert=no`.

### 2. Backups

API zip backups on all 5 nodes in parallel, then `unzip -t` each (all valid, 2.8-7.0 MB):

```bash
curl -sS -H "Authorization: Bearer $TOK" \
  -o "/tmp/opencode/techcluster/backups/technitium-$NAME-2026-12-18.zip" \
  "http://$IP:5380/api/settings/backup?authConfig=true&clusterConfig=true&webServiceSettings=true&dnsSettings=true&logSettings=true&zones=true&allowedZones=true&blockedZones=true&blockLists=true&apps=true&scopes=true"
```

Stop-tar-start tarballs, remote `tar tzf` verified, service restarted via `trap` even on failure. `arm2` and `arm4` ran in parallel first (off DHCP), then `home` -> `arm1` -> `arm3` one at a time (DHCP resolvers):

```bash
# ARM nodes:
ssh armN-local "set -e; trap 'sudo systemctl start technitium.service' EXIT; \
  sudo systemctl stop technitium.service; \
  sudo tar czf /root/technitium-backup-$(date +%F).tgz \
    -C /var/lib/containers/storage/volumes/systemd-technitium-data _data; \
  sudo tar tzf /root/technitium-backup-$(date +%F).tgz >/dev/null"

# home:
ssh home "set -e; trap 'sudo systemctl start technitium-dns-server' EXIT; \
  sudo systemctl stop technitium-dns-server; \
  sudo tar czf /root/technitium-backup-$(date +%F).tgz -C /var/lib/private technitium-dns-server; \
  sudo tar tzf /root/technitium-backup-$(date +%F).tgz >/dev/null"
```

Measured tarball sizes: `home` 42,514,564 bytes, `arm1` 8,506,239, `arm2` 2,995,627, `arm3` 13,460,770, `arm4` 3,051,101. All services returned active.

### 3. Stale cleanup (including stale cluster-token sessions)

Plan Step 1:

```bash
# arm4: delete stale secondary catalog zone + reset domain
curl -s -H "Authorization: Bearer $TOK_ARM4" -G \
  "http://192.168.50.43:5380/api/zones/delete" \
  --data-urlencode "zone=cluster-catalog.dnscluster.internal"
curl -s -X POST -H "Authorization: Bearer $TOK_ARM4" \
  "http://192.168.50.43:5380/api/settings/set" \
  --data-urlencode "dnsServerDomain=dns-arm4"

# arm3: reset domain
curl -s -X POST -H "Authorization: Bearer $TOK_ARM3" \
  "http://192.168.50.42:5380/api/settings/set" \
  --data-urlencode "dnsServerDomain=dns-arm3"
```

Additional required cleanup discovered live: `arm3` and `arm4` carried stale `ClusterApiToken` sessions named `dnscluster.internal` from the v15.4 attempt. On uninitialized nodes, list and delete them before joining:

```bash
curl -s -H "Authorization: Bearer $TOK" "http://$IP:5380/api/admin/sessions/list" \
  | jq -c '[.response.sessions[] | select(.type=="ClusterApiToken") | {tokenName, partialToken}]'

partial=$(curl -s -H "Authorization: Bearer $TOK" "http://$IP:5380/api/admin/sessions/list" \
  | jq -r '.response.sessions[] | select(.type=="ClusterApiToken" and .tokenName=="dnscluster.internal") | .partialToken' | head -1)
curl -s -G -H "Authorization: Bearer $TOK" "http://$IP:5380/api/admin/sessions/delete" \
  --data-urlencode "partialToken=$partial"
```

`arm3` deletion succeeded before its join. `arm4` deletion failed with `Invalid operation: cannot delete the Cluster API token.` after joining, so `arm4` was force-left and re-joined; see Gotchas.

### 4. Initialize cluster on `home` and canary-join `arm2`

```bash
curl -s -X POST -H "Authorization: Bearer $TOK_HOME" \
  "http://192.168.50.200:5380/api/admin/cluster/init" \
  --data-urlencode "clusterDomain=techcluster.internal" \
  --data-urlencode "primaryNodeIpAddresses=192.168.50.200"
```

Init returned `clusterInitialized: true`, `dnsServerDomain: dns-warp-vm.techcluster.internal`, `clusterDomain: techcluster.internal`, and `home` `Self`. Pre-join gates passed:

- `dig @192.168.50.200 dns-warp-vm.techcluster.internal A` -> `192.168.50.200`
- `dig @192.168.50.200 _53443._tcp.dns-warp-vm.techcluster.internal TLSA` -> `3 1 1 18DB...F9C634`
- `https://dns.lan` -> `HTTP/2 200`; `webServiceEnableTls: true`, `webServiceTlsPort: 53443`, `webServiceHttpToTlsRedirect: false`
- `ssh arm2-local 'curl -skI https://192.168.50.200:53443/'` -> `HTTP/2 200`

Join `arm2` (POST body, not query string, so password stays out of URLs/logs):

```bash
curl -s -X POST -H "Authorization: Bearer $TOK_ARM2" \
  "http://192.168.50.41:5380/api/admin/cluster/initJoin" \
  --data-urlencode "secondaryNodeIpAddresses=192.168.50.41" \
  --data-urlencode "primaryNodeUrl=https://dns-warp-vm.techcluster.internal:53443/" \
  --data-urlencode "primaryNodeIpAddress=192.168.50.200" \
  --data-urlencode "ignoreCertificateErrors=true" \
  --data-urlencode "primaryNodeUsername=admin" \
  --data-urlencode "primaryNodePassword=$PASS_HOME"
```

Re-login `arm2` with `home`'s password, save new token, then verified:

- Direct state and `home` proxy (`?node=dns-arm2.techcluster.internal`) showed `arm2` `Self`, `home` `Connected`, `configLastSynced` `2026-12-18T05:37:32Z`.
- `arm2` received `Advanced Blocking`, `home` forwarders/blocklists/`AnyAddress`, and `techcluster.internal` + `cluster-catalog.techcluster.internal` Secondary zones (`syncFailed: false`).
- TLSA records for `home` and `arm2` matched across both nodes.
- Live allowed-domain test: added `cluster-sync-test.invalid` on `home`, `arm2` saw it within 10 s; deleted on `home`, `arm2` saw it gone within 10 s.
- Restart test: `ssh arm2-local 'sudo systemctl restart technitium.service'`; after 10 s active, `arm2` still `Self`, `home` `Connected`, `configLastSynced` `2026-12-18T05:38:27Z`, DNS answered.

### 5. Join remaining nodes sequentially

Same `initJoin` POST used for `arm4`, then `arm1`, then `arm3`, changing only `secondaryNodeIpAddresses` and target node/token. After each join, re-login to get that node's own token and verify state via `home` proxy, token list, and `dig @<node>`.

- `arm4`: first join succeeded, then heartbeats failed with `InvalidTokenHttpApiClientException`. Recovery:
  ```bash
  # arm4 force leave, then delete remaining local ClusterApiToken while uninitialized
  curl -s -X POST -H "Authorization: Bearer $TOK_ARM4" \
    "http://192.168.50.43:5380/api/admin/cluster/secondary/leave" \
    --data-urlencode "forceLeave=true"

  partial=$(curl -s -H "Authorization: Bearer $TOK_ARM4" "http://192.168.50.43:5380/api/admin/sessions/list" \
    | jq -r '.response.sessions[] | select(.type=="ClusterApiToken") | .partialToken' | head -1)
  curl -s -G -H "Authorization: Bearer $TOK_ARM4" "http://192.168.50.43:5380/api/admin/sessions/delete" \
    --data-urlencode "partialToken=$partial"

  # primary removes old arm4 node id 866824337, then arm4 re-joins with initJoin
  curl -s -G -H "Authorization: Bearer $TOK_HOME" \
    "http://192.168.50.200:5380/api/admin/cluster/primary/deleteSecondary" \
    --data-urlencode "secondaryNodeId=866824337"
  ```
  Re-join gave `arm4` new node id `1638417277`; afterwards only `techcluster.internal` remained in its `ClusterApiToken` sessions and state showed `arm4` `Self`, all others `Connected`.
- `arm1`: joined cleanly; `Self` + all others `Connected`, token list `["techcluster.internal"]`.
- `arm3`: joined cleanly after stale session cleanup; `Self` + all others `Connected`, token list `["techcluster.internal"]`.

### 6. `.lan` Option A (keep AXFR)

Update `home` `lan` notify/ACL, verify with `options/get` (confirmed stale `100.68.54.91` removed):

```bash
curl -s -X POST -H "Authorization: Bearer $TOK_HOME" \
  "http://192.168.50.200:5380/api/zones/options/set" \
  --data-urlencode "zone=lan" \
  --data-urlencode "notify=SpecifiedNameServers" \
  --data-urlencode "notifyNameServers=192.168.50.40,192.168.50.41,192.168.50.42,192.168.50.43" \
  --data-urlencode "zoneTransfer=UseSpecifiedNetworkACL" \
  --data-urlencode "zoneTransferNetworkACL=192.168.50.40,192.168.50.41,192.168.50.42,192.168.50.43"

curl -s -H "Authorization: Bearer $TOK_HOME" \
  "http://192.168.50.200:5380/api/zones/options/get?zone=lan" \
  | jq '.response | {notify, notifyNameServers, zoneTransfer, zoneTransferNetworkACL}'
```

Convert stale `arm2` and `arm4` `lan` Primaries to AXFR Secondaries (ran one at a time; plan allowed parallel):

```bash
for ip in 192.168.50.41 192.168.50.43; do
  # using each node's current cluster-era token
  curl -s -G -H "Authorization: Bearer $TOK" "http://$ip:5380/api/zones/delete" \
    --data-urlencode "zone=lan"
  curl -s -X POST -H "Authorization: Bearer $TOK" "http://$ip:5380/api/zones/create" \
    --data-urlencode "zone=lan" --data-urlencode "type=Secondary" \
    --data-urlencode "primaryNameServerAddresses=192.168.50.200" \
    --data-urlencode "zoneTransferProtocol=Tcp"
  curl -s -G -H "Authorization: Bearer $TOK" "http://$ip:5380/api/zones/resync" \
    --data-urlencode "zone=lan"
done
```

Live propagation test: add `repltest.lan` A `192.168.50.200` on `home`, poll all 5 nodes every 5 s until all return it, then delete it on `home` and poll every 5 s until all 5 return empty. Both directions passed in 2 polls (~10 s). `.lan` SOA serial parity after test: all 5 nodes at `56`; `lan` Secondary on all four ARM nodes `syncFailed: false`.

### 7. MikroTik Step 7

Saved router export first: `ssh mikrotik '/export hide-sensitive' > /tmp/opencode/techcluster/mikrotik-before-step7.rsc` (mode `600`).

```routeros
/ip dhcp-server network set [find address=192.168.50.0/24] \
  dns-server=192.168.50.200,192.168.50.42,192.168.50.40,192.168.50.41,192.168.50.43
/ip firewall address-list add list=lan-dns address=192.168.50.41 comment="technitium arm2"
/ip firewall address-list add list=lan-dns address=192.168.50.43 comment="technitium arm4"

/ip dns forwarders add name=lan-technitium \
  dns-servers=192.168.50.200,192.168.50.42,192.168.50.40,192.168.50.41,192.168.50.43
/ip dns static set [find type=FWD forward-to=192.168.50.200] forward-to=lan-technitium

/ip dns set verify-doh-cert=yes
```

DoH verification initially worked once, then failed with router log `DoH server connection error: SSL: ssl: no trusted CA certificate found (6)`. Applied the plan's fallback:

```routeros
/ip dns set verify-doh-cert=no
/tool fetch url=https://curl.se/ca/cacert.pem
/certificate import file-name=cacert.pem passphrase=""
/ip dns set verify-doh-cert=yes
```

Import reported `certificates-imported: 113`. `/file remove cacert.pem` returned `no such item`, and `/file print` showed no leftover `cacert.pem`. Trusted certificate count became `115`. `verify-doh-cert=yes` stayed enabled; `:resolve github.com`, `example.com`, `example.org`, `www.wikipedia.org`, `jellyfin.lan`, and `syncyomi.lan` all succeeded, and router DNS log showed no new errors after the import.

### 8. Final verification

Ran:

- Direct `/api/admin/cluster/state?includeServerIpAddresses=true` on all 5 nodes with each node's own token.
- DNS matrix via `dig` on all 5 nodes for `.lan` SOA, `jellyfin.lan`, `syncyomi.lan`, `doubleclick.net`, `github.com`, cluster zone SOA, and `_53443._tcp.<node>.techcluster.internal` TLSA.
- `/api/zones/list` on all 5 nodes for `lan`, `techcluster.internal`, and cluster catalog state.
- Live config sync after all joins: added `cluster-final-sync.invalid` allowed domain on `home`; all four secondaries saw it in 2 polls (~10 s); deleted on `home`; all four saw it gone (~10 s); all four secondaries then showed `configLastSynced: 2026-12-18T05:44:48Z`.
- Technitium log download per node (`/api/logs/download?fileName=2026-12-18`) parsed into timestamped blocks; zero error/TLS/DANE/unreachable/invalid-token blocks after the final join at `2026-12-18 05:41:50 UTC` on all 5 nodes.
- `curl -skI https://dns.lan` -> `HTTP/2 200`.
- `ss -lntup` confirmed TCP/UDP `53` and TCP `53443` listening on all 5 nodes.

Final summary output:

```text
home: self=dns-warp-vm.techcluster.internal connected=4
arm1: self=dns-arm1.techcluster.internal connected=4 synced=2026-12-18T05:44:48Z
arm2: self=dns-arm2.techcluster.internal connected=4 synced=2026-12-18T05:44:48Z
arm3: self=dns-arm3.techcluster.internal connected=4 synced=2026-12-18T05:44:48Z
arm4: self=dns-arm4.techcluster.internal connected=4 synced=2026-12-18T05:44:48Z

192.168.50.200 lan=56 tech=116 cat=[15] jelly=192.168.50.200 sync=192.168.50.200 block=0.0.0.0 ext=20.205.243.166
192.168.50.40  lan=56 tech=116 cat=[]   jelly=192.168.50.200 sync=192.168.50.200 block=0.0.0.0 ext=20.205.243.166
192.168.50.41  lan=56 tech=116 cat=[]   jelly=192.168.50.200 sync=192.168.50.200 block=0.0.0.0 ext=57.155.223.240
192.168.50.42  lan=56 tech=116 cat=[]   jelly=192.168.50.200 sync=192.168.50.200 block=0.0.0.0 ext=57.155.223.240
192.168.50.43  lan=56 tech=116 cat=[]   jelly=192.168.50.200 sync=192.168.50.200 block=0.0.0.0 ext=57.155.223.240
```

All nodes returned identical home/arm2 TLSA answers (`18DB...F9C634` and `05A5...2C9A`). API zone lists on all four ARM nodes showed `cluster-catalog.techcluster.internal` `SecondaryCatalog`, `soaSerial: 15`, `syncFailed: false`; `techcluster.internal` `Secondary`, `soaSerial: 116`, `syncFailed: false`. `dig` for the catalog apex SOA only answered on the Primary (`invalid. invalid. 15...`) and returned empty on the Secondaries even though their API zone state was synced.

## Gotchas

- **Agenix/Quadlet password parsing:** the `home` agenix file is not a raw password; it is a `DNS_SERVER_ADMIN_PASSWORD=...` line. The ARM Quadlet `Environment=DNS_SERVER_ADMIN_PASSWORD=...` also has two `=`, so do not use `cut -d= -f2-`; strip the known `Environment=DNS_SERVER_ADMIN_PASSWORD=` prefix instead.
- **Stale `ClusterApiToken` sessions break heartbeats after join:** `home` accepted only the new `techcluster.internal` token, while `arm4` still held an old v15.4 `dnscluster.internal` `ClusterApiToken`. `ClusterManager` selects the first `ClusterApiToken` it finds, and the old one was rejected by peers with `InvalidTokenHttpApiClientException: Invalid token or session expired.` The admin sessions delete API refuses `ClusterApiToken` while clustering is initialized (`Invalid operation: cannot delete the Cluster API token.`), and `DeleteAllClusterConfig` only deletes one ClusterApiToken. On uninitialized nodes (`arm3` before join, `arm4` after force-leave) the API allowed deleting the stale token. `arm4` required force-leave -> delete remaining token -> primary `deleteSecondary` -> re-join. Check for multiple `ClusterApiToken` sessions on any node that participated in the abandoned v15.4 cluster.
- **`configLastSynced` location:** live `/api/admin/cluster/state` responses returned `configLastSynced` on the self node inside `.response.clusterNodes[]` (and top-level `.response.configLastSynced` was `null`). Use `.response.clusterNodes[] | select(.state=="Self") | .configLastSynced` for Secondary freshness.
- **NOTIFY/refresh delay:** `.lan` changes propagate after the primary's ~5 s NOTIFY timer plus Secondary refresh; the first test polled only 3 s and deleted `repltest.lan` before NOTIFY fired. Also do not collapse all 5 nodes into `sort -u`: query each node and require the exact expected answer.
- **Cluster catalog SOA query:** direct `dig` for `cluster-catalog.techcluster.internal SOA` answers on `home` but is empty on Secondaries, even though the catalog transfer works and the Secondary API reports matching `soaSerial` and `syncFailed: false`. Verify catalog sync via `/api/zones/list` and logs, not apex `dig` on Secondaries.
- **MikroTik DoH verification needs the CA bundle:** despite RouterOS `7.25` built-in trust store (`crl-use: no`, default includes `dns`) and an accurate clock, `verify-doh-cert=yes` failed with `SSL: ssl: no trusted CA certificate found (6)`. Importing `https://curl.se/ca/cacert.pem` added 113 certificates and fixed DoH, including uncached domains. RouterOS `/tool fetch` did not leave a `cacert.pem` file on flash, so `/file remove cacert.pem` returned `no such item`.
- **Router forwarder group is not per-query failover:** `/ip dns forwarders` round-robins across the five Technitium addresses, so a query sent to a down node would still fail; all five nodes are currently healthy.

## What was not verified

- No node-failure/failover test was run after adding `.41`/`.43` to MikroTik DHCP and the `lan-technitium` forwarder group.
- Existing DHCP clients keep the old 3-resolver list until they renew their lease; renewal was not tested.
- Option B (catalog-managed `lan`) was not attempted; `.lan` remains Option A AXFR.
- Rollback waves R1-R4 were not exercised live; backups are in place on every node and locally.
- Interactive GUI login at `https://dns.lan` beyond HTTP 200 header check was not tested.

## Rollback assets

- API backup zips: `/tmp/opencode/techcluster/backups/technitium-<node>-2026-12-18.zip` (mode `600`, valid zips).
- Tarballs on each host: `/root/technitium-backup-2026-12-18.tgz`.
- Router pre-Step-7 export: `/tmp/opencode/techcluster/mikrotik-before-step7.rsc`.
- Procedure: [[technitium-native-clustering-implementation-plan-2026-12-18]] Rollback section (R1 MikroTik, R2 cluster leave/delete, R3 restore tarballs with `arm2`/`arm4` parallel then `home`/`arm1`/`arm3` sequential, R4 reverify).

## Related

- [[technitium-native-clustering-implementation-plan-2026-12-18]]
- [[technitium-cluster-and-mikrotik-dns-audit-2026-12-18]]
- [[technitium-dns-update-15-6-2-all-hosts-2026-12-18]]
- [[technitium-lan-secondary-zone-real-replication]]
- [[technitium-dns-3node-cluster-deployment]]

## References

- [Technitium API docs (cluster, sessions, zones, allowed)](https://github.com/TechnitiumSoftware/DnsServer/blob/master/APIDOCS.md)
- [Technitium cluster source: `ClusterManager.cs`](https://github.com/TechnitiumSoftware/DnsServer/blob/master/DnsServerCore/Cluster/ClusterManager.cs)
- [Technitium cluster source: `ClusterNode.cs`](https://github.com/TechnitiumSoftware/DnsServer/blob/master/DnsServerCore/Cluster/ClusterNode.cs)
- [Technitium blog: Understanding Clustering And How To Configure It](https://blog.technitium.com/2025/11/understanding-clustering-and-how-to.html)
- [Technitium v15.6.2 release](https://github.com/TechnitiumSoftware/DnsServer/releases/tag/v15.6.2)
- [MikroTik RouterOS Docs: DNS](https://manual.mikrotik.com/docs/spaces/ROS/pages/37748767/DNS)
- [MikroTik RouterOS Docs: Certificates](https://manual.mikrotik.com/docs/spaces/ROS/pages/2555969/Certificates)
