---
type: investigation
tags: [technitium, dns, blocking, blocklist, allowlist, apple, iphone, ios, whatsapp, apns, push-notifications, media-cdn, cluster, home, arm1, arm2, arm3, arm4]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# iPhone WhatsApp and Apple DNS blocking check

Request: "How about apple dns? my brother WhatsApp not coming through because he use iphone and the dns is blocked".

Follow-up to [[technitium-dns-cloudflare-quad9-doh-2026-12-18]] and [[technitium-dns-performance-tuning-2026-12-18]]. Read-only investigation of the 5-node Technitium cluster, its blocklists, allowlist, and query logs. No configuration changes were made.

## Short answer

Apple Push Notification service (APNs) DNS was not blocked. The iPhone's APNs lookups (`init.push.apple.com`, `N-courier2.push.apple.com`, `N-courier.push.apple.com`) all returned real Apple addresses on Dec 15-17, and current lookups resolve with real Apple IPs on all five Technitium nodes. WhatsApp core messaging domains (`g.whatsapp.net`, `api.whatsapp.net`, `mmg.whatsapp.net`, `whatsapp.net`, `graph.whatsapp.com`, `media.fcgk49-1.fna.whatsapp.net`) also resolve normally.

The one WhatsApp domain that **was** blocked was `dit.whatsapp.net`: it returned `0.0.0.0` to the iPhone on Dec 15-17 (5 hits Dec 15, 14 Dec 16, 6 Dec 17). It CNAMEs to `scontent.whatsapp.net` and then `mmx-ds.cdn.whatsapp.net` (WhatsApp content/media CDN), so that block fits WhatsApp media failing to load, not missed push notifications. It currently resolves to real WhatsApp IPs on all five nodes, including a live production query from `192.168.50.3` at 13:35:39 WIB.

If "not coming through" means message push notifications rather than media, the DNS evidence does not explain it. Check APNs connectivity on the iPhone (TCP 5223, fallback 443) and iPhone notification settings next. The MikroTik firewall accepts all LAN to WAN traffic, so it is not dropping those ports.

## What the iPhone did in the logs

The iPhone appears as `192.168.50.17` (private Wi-Fi MAC, not included here). It was active Dec 15-17 and last logged on the `home` node at `2026-12-17 23:37 UTC` (`2026-12-18 06:37 WIB`). It was offline during this investigation: no DHCP lease and failed ARP entry on the router.

APNs and iCloud lookups from the iPhone on Dec 15-17 were `NoError` with real Apple IPs, including:

- `init.push.apple.com` -> `17.188.x.x`
- `1-courier2.push.apple.com`, `8-courier2.push.apple.com`, `30-courier2.push.apple.com` -> `apac-asia-courier-vs.push-apple.com.akadns.net` and Apple IPs
- `41-courier.push.apple.com` -> `apac-asia-courier-4.push-apple.com.akadns.net` and Apple IPs
- `push.apple.com TXT` -> `"count=50"`
- `gateway.icloud.com`, `mask.icloud.com`, `mask-api.icloud.com`, `p43-caldav.icloud.com`, `setup.icloud.com`

Blocked domains seen for the iPhone that are harmless for WhatsApp delivery:

- `crashlogs.whatsapp.net` (WhatsApp crash reporting)
- `iadsdk.apple.com`, `cf.iadsdk.apple.com`, `ca.iadsdk.apple.com` (Apple ads)
- `metrics.icloud.com`, `metrics-config.icloud.com` (Apple metrics)
- `graph.instagram.com` (Instagram Graph API, not WhatsApp)
- `*-netseer-ipaddr-assoc.*.fbcdn.net` (Meta network telemetry)
- `app-analytics-services.com`, `firebaselogging-pa.googleapis.com`, `app-measurement.com` (analytics; a few `ServerFailure` replies were also seen for `app-analytics-services.com`)

Other WhatsApp events on Dec 17: `mmx-ds.cdn.whatsapp.net` returned `ServerFailure` 4 times to the iPhone before the DoH forwarder switch, but resolved normally most of the day and resolves on all nodes now.

## Current configuration

All five nodes (`home` `.200`, `arm1` `.40`, `arm2` `.41`, `arm3` `.42`, `arm4` `.43`) share the same blocking configuration:

- Global blocklist URLs: Blocklistproject ads and redirect, ABPindo, StevenBlack hosts, HaGeZi gambling.
- Global blocklists still contain `push.apple.com`, `courier-push-apple.com.akadns.net`, `crashlogs.whatsapp.net`, and `graph.instagram.com` in the Ads Blocklist.
- Allowed zones on all five nodes: `courier-push-apple.com.akadns.net`, `dit.whatsapp.net`, `push.apple.com`. These were already present before this session: the 12:35 WIB cluster backup contains the same 73-byte `allowed.config` dated 2026-11-02.
- Advanced Blocking app config (unchanged since 2026-11-02) has only three groups: `samsung-tv`, `iqoo-phone`, and `redmi-phone`. The iPhone is not mapped to any group. Its `blocklists/` directory still has two older StevenBlack files from 2026-10-18, including a social-extension list that mentions `dit.whatsapp.net`, `g.whatsapp.net`, `mmg.whatsapp.net`, and `whatsapp.net`, but the active config only references the HaGeZi Samsung/Vivo/Xiaomi native lists.

Current checks on all five nodes:

- `dit.whatsapp.net` -> CNAME chain and real `57.144.x.x` address
- `g.whatsapp.net`, `mmg.whatsapp.net`, `mmx-ds.cdn.whatsapp.net` -> real `57.144.x.x` addresses
- `courier.push.apple.com`, `init.push.apple.com` -> real Apple addresses
- `push.apple.com` -> `NOERROR` with no A record (same at `1.1.1.1`; it is not an address record used for push connections)
- `graph.instagram.com`, `crashlogs.whatsapp.net`, `iadsdk.apple.com`, `metrics.icloud.com` -> still `0.0.0.0` (intentional ad/analytics/Instagram blocking)

The exact source of the historical `dit.whatsapp.net` `0.0.0.0` answers is not recorded in the query log and is no longer reproduced by the current config. It was not caused by the APNs blocklist entries.

## Commands run

Check leases, ARP, and firewall on the router (use SSH key auth; do not paste passwords):

```bash
ssh admin@192.168.50.1 '/ip dhcp-server lease print terse where status=bound'
ssh admin@192.168.50.1 '/ip arp print terse where address=192.168.50.17'
ssh admin@192.168.50.1 '/ip firewall filter print terse'
```

Parse today's and recent Technitium logs for the iPhone's queries:

```bash
ssh home 'sudo python3 - <<"PY"
import re, collections, glob
pat = re.compile(r"\[([0-9-]+ [0-9:]+) ([A-Za-z]+)\] \[([0-9.]+):\d+\] \[([A-Z]+)\] QNAME: ([^;]+); QTYPE: ([^;]+); QCLASS: [^;]+; RCODE: ([^;]+); ANSWER: \[(.*)\]")
for f in sorted(glob.glob("/var/log/technitium/dns/2026-12-1[5-8].log")):
    blocked = collections.Counter()
    for line in open(f, errors="replace"):
        m = pat.search(line)
        if not m:
            continue
        ts, tz, ip, proto, qn, qt, rc, ans = m.groups()
        if ip != "192.168.50.17":
            continue
        if ans.strip() in ("0.0.0.0", "::") or re.search(r"(^|, )0\.0\.0\.0", ans):
            blocked[(qn, qt)] += 1
    print("==", f, blocked.most_common(20))
PY'
```

Verify the allowlist and live DNS answers across all five nodes:

```bash
DIR=/tmp/opencode/techcluster
for pair in home:192.168.50.200 arm1:192.168.50.40 arm2:192.168.50.41 arm3:192.168.50.42 arm4:192.168.50.43; do
  name=${pair%%:*}; ip=${pair##*:}; tok=$(cat "$DIR/$name.token")
  printf '%s allowed=' "$name"
  curl -s -H "Authorization: Bearer $tok" "http://$ip:5380/api/allowed/export?format=text" | tr '\n' ','
  echo
done

for ip in 192.168.50.200 192.168.50.40 192.168.50.41 192.168.50.42 192.168.50.43; do
  printf '%-16s ' "$ip"
  for d in dit.whatsapp.net g.whatsapp.net mmg.whatsapp.net courier.push.apple.com init.push.apple.com; do
    r=$(dig @$ip "$d" A +time=3 +tries=1 +noall +answer | awk '$4=="A"{print $5}' | head -1)
    printf '%s=%s ' "$d" "${r:-EMPTY}"
  done
  echo
done
```

Search blocklist cache files for the relevant domains and inspect the allowlist backup:

```bash
ssh home 'sudo grep -H -E "(^|[[:space:]])(dit\.whatsapp\.net|push\.apple\.com|courier-push-apple\.com\.akadns\.net|graph\.instagram\.com)([[:space:]]|$)" /var/lib/private/technitium-dns-server/blocklists/* 2>/dev/null'
unzip -p /tmp/opencode/techcluster/backups/technitium-home-2026-12-18.zip allowed.config | od -An -tc
```

## Caveats and not verified

- The iPhone was not online during the check, so live WhatsApp media and push delivery on the device could not be re-tested. Reconnect it, confirm the new lease IP, and watch the Technitium log for fresh blocked or failed answers.
- The historical block of `dit.whatsapp.net` no longer reproduces, but the exact old list that produced the `0.0.0.0` answer was not identified.
- No TCP capture of APNs port 5223 or 443 from the iPhone was done. DNS resolves correctly and the router firewall permits LAN to WAN traffic.
- If notifications still fail after reconnecting, check iPhone Settings > Notifications > WhatsApp and APNs reachability first; DNS is not currently blocking APNs.

## References

- [Apple Support: If your Apple devices aren't getting Apple push notifications](https://support.apple.com/en-us/102266)
- [Apple Support: Use Apple products on enterprise networks](https://support.apple.com/en-asia/101555)
- [WhatsApp Help Center: Problems with notifications](https://faq.whatsapp.com/5771809286206332)
- [Apple Developer: Troubleshooting Push Notifications (TN2265)](https://developer.apple.com/library/archive/technotes/tn2265/_index.html)
- [Technitium DNS Server help](https://technitium.com/dns/help.html)

## Related

- [[technitium-dns-cloudflare-quad9-doh-2026-12-18]]
- [[technitium-dns-performance-tuning-2026-12-18]]
- [[technitium-dns-performance-check-2026-12-18]]
- [[technitium-native-clustering-execution-2026-12-18]]
- [[technitium-dns-update-15-6-2-all-hosts-2026-12-18]]
