---
type: how-to
tags: [timezone, timedatectl, technitium, dns, logging, podman, quadlet, arm1, arm2, arm3, arm4, home, vpz, vpx, cka]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Setting Technitium DNS logs to Asia/Jakarta local time

Request: "Set the timezone to Asia/Jakarta on all hosts", clarified as "I mean the dns server", then "Keep other host Asia Jakarta too". Final state: the five Technitium DNS nodes use `Asia/Jakarta` local time for logs, and every reachable homelab host is on `Asia/Jakarta`, including the six non-DNS hosts (`vpz`, `vpx`, `cka-base`, `cka-cp1`, `cka-w1`, `cka-w2`).

Base repo commit before this note: `022095e` on `~/code/homelab-research` `master`.

## Time estimate

- DNS timezone change, container TZ update, restarts, and verification: about 3 min wall-clock (12:50-12:53 local, UTC+7; measured from shell timestamps). No long-running steps.
- Setting the six non-DNS hosts (`vpz`, `vpx`, `cka-base`, `cka-cp1`, `cka-w1`, `cka-w2`) to `Asia/Jakarta`: under 1 min.

## What was changed

- **Technitium setting:** `useLocalTime=true` on all five nodes via `/api/settings/set`. Setting it only on `home` initially did not propagate to the secondaries, so it was set directly on each node with its own node token.
- **ARM containers (`arm1`-`arm4`):** added `Environment=TZ=Asia/Jakarta` to `/etc/containers/systemd/technitium.container` (backup: `/root/technitium.container.bak-2026-12-18`), then `systemctl daemon-reload` and `systemctl restart technitium.service` one node at a time. The container image already includes `/usr/share/zoneinfo/Asia/Jakarta`; only the `TZ` environment variable was missing.
- **`home`:** host timezone was already `Asia/Jakarta` (`time.timeZone` in `~/code/home-nixos/hosts/home/configuration.nix`), so only the Technitium `useLocalTime` setting was needed.
- **Other homelab hosts:** `vpz`, `vpx`, `cka-base`, `cka-cp1`, `cka-w1`, and `cka-w2` were set back to `Asia/Jakarta` with `timedatectl set-timezone Asia/Jakarta` to keep them on local time too. All other reachable hosts were already `Asia/Jakarta`.

| Node | Host timezone | Technitium `useLocalTime` | Container `TZ` |
|---|---|---|---|
| `home` | `Asia/Jakarta` | `true` | n/a (native service) |
| `arm1` | `Asia/Jakarta` | `true` | `Asia/Jakarta` |
| `arm2` | `Asia/Jakarta` | `true` | `Asia/Jakarta` |
| `arm3` | `Asia/Jakarta` | `true` | `Asia/Jakarta` |
| `arm4` | `Asia/Jakarta` | `true` | `Asia/Jakarta` |

## Commands run

Re-checked container clocks before the change (all showed UTC and no `TZ`):

```bash
for h in arm1-local arm2-local arm3-local arm4-local; do
  echo "=== $h container timezone ==="
  ssh "$h" 'sudo podman exec technitium-dns sh -c "date; echo TZ=\$TZ; readlink -f /etc/localtime 2>/dev/null; ls -l /usr/share/zoneinfo/Asia/Jakarta 2>/dev/null || echo no-zoneinfo" 2>&1'
done
```

Set `useLocalTime=true` on every node (each node's API token stored locally; not printed):

```bash
DIR=/tmp/opencode/techcluster
for pair in home:192.168.50.200 arm1:192.168.50.40 arm2:192.168.50.41 arm3:192.168.50.42 arm4:192.168.50.43; do
  name=${pair%%:*}; ip=${pair##*:}; tok=$(cat "$DIR/$name.token")
  curl -s -X POST -H "Authorization: Bearer $tok" "http://$ip:5380/api/settings/set" \
    --data-urlencode "useLocalTime=true"
done
```

Added `TZ=Asia/Jakarta` to each ARM Quadlet and restarted the service (run per host, sequentially):

```bash
ssh armN-local 'set -e
F=/etc/containers/systemd/technitium.container
sudo cp --update=none "$F" "/root/technitium.container.bak-2026-12-18"
if ! sudo grep -q "^Environment=TZ=Asia/Jakarta$" "$F"; then
  sudo sed -i "/^Environment=DNS_SERVER_DOMAIN=/i Environment=TZ=Asia/Jakarta" "$F"
fi
sudo systemctl daemon-reload
sudo systemctl restart technitium.service
sleep 6
systemctl is-active technitium.service
sudo podman exec technitium-dns date
sudo podman exec technitium-dns sh -c "echo TZ=\$TZ"
sudo grep "^Environment=TZ=" "$F"'
```

## Verification

All four ARM containers reported `active`, `TZ=Asia/Jakarta`, and local time:

```text
arm1: Fri Dec 18 12:51:38 WIB 2026
arm2: Fri Dec 18 12:51:53 WIB 2026
arm3: Fri Dec 18 12:52:03 WIB 2026
arm4: Fri Dec 18 12:52:14 WIB 2026
```

All five nodes returned `useLocalTime: true` and `status: ok`; cluster state showed every node `Self` with 4 `Connected` and Secondary `configLastSynced` `2026-12-18T05:52:17Z`.

Log lines on every node switched from UTC to local time:

- ARM containers: `[2026-12-18 12:52:29 Local] DNS Server config file was saved: /etc/dns/dns.config` (arm4 also logged a blocklist fetch at `12:52:31 Local`).
- `home` `/var/log/technitium/dns/2026-12-18.log`: `[2026-12-18 12:52:41 Local] ... QNAME: cloudflare.com ...`; host `date` was `2026-12-18 12:52:37 WIB+0700`.
- DNS resolution still worked on all five nodes: `dig +short @<node> jellyfin.lan` returned `192.168.50.200`.

## Other hosts set to Asia/Jakarta

The six non-DNS hosts were changed with `timedatectl set-timezone Asia/Jakarta` (root on `vpx`, passwordless `sudo -n` where non-root) and confirmed:

```text
vpz       tz=Asia/Jakarta date=2026-12-18 12:53:49 WIB+0700
vpx       tz=Asia/Jakarta date=2026-12-18 12:53:49 WIB+0700
cka-base  tz=Asia/Jakarta date=2026-12-18 12:53:49 WIB+0700
cka-cp1   tz=Asia/Jakarta date=2026-12-18 12:53:49 WIB+0700
cka-w1    tz=Asia/Jakarta date=2026-12-18 12:53:50 WIB+0700
cka-w2    tz=Asia/Jakarta date=2026-12-18 12:53:50 WIB+0700
```

A final sweep across `home`, `arm1`-`arm4`, `nas`, `px1`, `px2`, `vpz`, `vpx`, `cka-base`, `cka-cp1`, `cka-w1`, `cka-w2`, `lab5`, and `mikrotik` returned `Asia/Jakarta` and times at `12:53:5x WIB+0700`. Technitium still reports `useLocalTime: true` on all five DNS nodes.

## Gotchas

- Changing `useLocalTime` on the Primary alone left it `false` on all four Secondaries; set it on every node's own API.
- The Technitium image has the zoneinfo files but no `TZ`; `Environment=TZ=Asia/Jakarta` in the Quadlet is what changes container local time.
- Restarting each ARM container one at a time kept the cluster healthy; each node reconnected and `configLastSynced` updated.
- `home`'s timezone is declarative in NixOS (`time.timeZone = "Asia/Jakarta"`), while its Technitium `useLocalTime` is runtime config at `/var/lib/private/technitium-dns-server` (`StateDirectory=technitium-dns-server`).

## Related

- [[technitium-native-clustering-execution-2026-12-18]]
- [[technitium-dns-update-15-6-2-all-hosts-2026-12-18]]

## References

- [Technitium DnsServer issue #1011: Timezone for logs](https://github.com/TechnitiumSoftware/DnsServer/issues/1011)
- [Technitium DnsServer issue #761: Logging within container does not pick up local time zone](https://github.com/TechnitiumSoftware/DnsServer/issues/761)
- [timedatectl(1) man page](https://www.man7.org/linux/man-pages/man1/timedatectl.1.html)
