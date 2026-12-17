---
type: how-to
tags: [technitium, dns, update, podman, quadlet, arm1, arm2, arm3, arm4, home, nixos, vpz]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Updating Technitium DNS to v15.6.2 on all hosts

Updated the four Podman/Quadlet Technitium nodes (`arm1`, `arm2`, `arm3`, `arm4`) from `15.4.0` to `15.6.2`. `home` (`192.168.50.200`) was already running `15.6.2` as a native NixOS service. `vpz` no longer runs Technitium (no Podman or Technitium installed after its Debian 13 reimage). Security fixes in 15.5, 15.6, 15.6.1 and 15.6.2 made this update worthwhile: TCP/UDP DoS, DNSSEC validation bypass/cache poisoning, DoH/3 OOM, stored XSS, session token oracle, and multiple cluster/zone fixes.

## Time estimate

- **Measured update phase:** about 3 min 27 s total for all four ARM nodes, sequential, from the first restarted container boot (`12/17/2026 21:42:28` local) to the last (`21:45:55`). Each node took roughly 50-60 s including image pull, restart and a 5 s wait.
- **Total session including discovery and verification:** about 15 min (estimate; no wall-clock timer was run around the whole session).

## What was found

| Host | Before | Service | After |
|---|---|---|---|
| `home` / `warp-vm` (`192.168.50.200`) | `15.6.2` (Nix store path `...-technitium-dns-server-15.6.2`) | native `technitium-dns-server.service`, active since 2026-12-08 | no change needed |
| `arm1` (`192.168.50.40`) | `docker.io/technitium/dns-server:15.4.0` | rootful Podman Quadlet `technitium.service` | `15.6.2` |
| `arm2` (`192.168.50.41`) | `15.4.0` | rootful Podman Quadlet | `15.6.2` |
| `arm3` (`192.168.50.42`) | `15.4.0` | rootful Podman Quadlet | `15.6.2` |
| `arm4` (`192.168.50.43`) | `15.4.0` | rootful Podman Quadlet | `15.6.2` |
| `vpz` (`103.250.10.200`) | none | Debian 13, only `cloudflared-vpz.service` running | nothing to update |

Notes from discovery:
- The older deployment doc said `arm2` and `arm4` had Technitium stopped/disabled, but both were actually active on `15.4.0` (since 2026-10-31 and 2026-10-29 respectively) and answering DNS, so they were updated too.
- `vpz` now has no `podman` binary, no `/etc/containers/systemd`, and only `systemd-resolved` on port 53. Treat the old `vpz` Technitium notes as historical.

## Update commands (per ARM node)

Run for each of `arm1-local`, `arm2-local`, `arm3-local`, `arm4-local`, one node at a time:

```bash
# 1. Back up the Quadlet unit (kept as .bak-15.4.0)
sudo cp -n /etc/containers/systemd/technitium.container \
  /etc/containers/systemd/technitium.container.bak-15.4.0

# 2. Bump only the pinned image tag
sudo sed -i 's|dns-server:15.4.0|dns-server:15.6.2|' \
  /etc/containers/systemd/technitium.container

# 3. Regenerate the unit, pull the new multi-arch image, restart
sudo systemctl daemon-reload
sudo podman pull docker.io/technitium/dns-server:15.6.2
sudo systemctl restart technitium.service
```

The upstream image publishes `amd64`, `arm64` (`sha256:49bcd36ae6146e51b0676278033784fdb427781c7dd954acf27c293f6415b486`) and `arm` (`sha256:a17be9a70305e3fa71945fcc6a1d5972f5453ba7ab5c862bf5d08921e8b0913a`) manifests; the ARM boards pulled the native arm64 image. All four resolved to config digest `sha256:178f417325931f184a49cc1d705dc9c96b3db2538a75328a04523c588e1a0234`.

## Verification

After each restart, confirm the running image tag and digest:

```bash
sudo podman inspect technitium-dns \
  --format '{{.ImageName}} {{.Image}}'
```

Result on all four ARM nodes:

```
docker.io/technitium/dns-server:15.6.2 178f417325931f184a49cc1d705dc9c96b3db2538a75328a04523c588e1a0234
```

Container boot log confirms the version and listener:

```
Technitium DNS Server v15.6.2 was started successfully.
```

Resolution and blocking checked from `home` against all five resolvers:

```bash
for ip in 192.168.50.200 192.168.50.40 192.168.50.41 192.168.50.42 192.168.50.43; do
  printf "%s jellyfin=%s doubleclick=%s github=%s\n" "$ip" \
    "$(dig +short +time=3 +tries=1 jellyfin.lan @$ip | head -1)" \
    "$(dig +noall +comments +answer +time=3 +tries=1 doubleclick.net @$ip \
       | grep -oE 'status: [A-Z]+|IN\s+A\s+[0-9.]+' | tr '\n' ' ')" \
    "$(dig +short +time=3 +tries=1 github.com @$ip | head -1)"
done
```

Observed:

```
192.168.50.200 jellyfin=192.168.50.200 doubleclick=status: NOERROR IN A 0.0.0.0 github=57.155.223.240
192.168.50.40  jellyfin=192.168.50.200 doubleclick=status: NOERROR IN A 0.0.0.0 github=20.205.243.166
192.168.50.41  jellyfin=192.168.50.200 doubleclick=status: NXDOMAIN            github=20.205.243.166
192.168.50.42  jellyfin=192.168.50.200 doubleclick=status: NOERROR IN A 0.0.0.0 github=20.205.243.166
192.168.50.43  jellyfin=192.168.50.200 doubleclick=status: NXDOMAIN            github=20.205.243.166
```

The `.lan` record, ad blocking and normal recursion all work on every node. `arm2`/`arm4` block as `NXDOMAIN`; `home`/`arm1`/`arm3` return `0.0.0.0` (pre-existing per-node config difference, not changed here). `arm1` and `arm3` have the **Advanced Blocking** app installed under `/etc/dns/apps/Advanced Blocking`; `arm2` and `arm4` do not.

## Gotchas

- **Pinned tags do not auto-update to a new version.** `AutoUpdate=registry` in the Quadlet only re-pulls a new digest under the same tag; moving `15.4.0` to `15.6.2` required editing `Image=` in `/etc/containers/systemd/technitium.container`, then `systemctl daemon-reload`, pull, and restart.
- **`systemctl restart` alone does not pull the new tag.** `podman pull` (or `podman auto-update`) must run first, otherwise the restart reuses the cached `15.4.0` image.
- **Blocklists load asynchronously after boot.** About 5 s after restarting `arm3`, `doubleclick.net` still resolved to a real IP; a minute later the same query returned `0.0.0.0`. Do not conclude blocking is broken immediately after a restart; re-check after the Advanced Blocking app and blocklists finish loading.
- **Old backups left in place:** `/etc/containers/systemd/technitium.container.bak-15.4.0` on each ARM node, and the `15.4.0` image is still cached locally. Rollback is restore the `.bak` unit, `systemctl daemon-reload`, `systemctl restart technitium.service`.

## Not verified / open items

- Did not open the web console or log in to check per-node settings/stats; verification was via container image, boot logs, `dig` and on-disk config inspection.
- Did not test secondary-zone AXFR after the update, nor restart `arm1`/`arm3` Advanced Blocking app settings.
- The deployment doc `technitium-dns-3node-cluster-deployment.md` is now stale in two places: it lists `arm2`/`arm4` as stopped and pins `15.4.0`; `vpz` no longer runs Technitium. Left that historical doc untouched.
- `home`'s NixOS flake already supplied `15.6.2`; no Nix rebuild was run.

## Related

- [[technitium-dns-3node-cluster-deployment]]
- [[technitium-lan-secondary-zone-real-replication]]
- [[technitium-cloudflare-doh-forwarder]]
- [[vpz-netbird-update-podman-autoupdate-rollout]]
- [[agenix-technitium-admin-password-fix]]

## References

- [Technitium DNS Server v15.6.2 release](https://github.com/TechnitiumSoftware/DnsServer/releases/tag/v15.6.2)
- [Technitium DNS Server CHANGELOG](https://github.com/TechnitiumSoftware/DnsServer/blob/master/CHANGELOG.md)
- [Docker Hub technitium/dns-server tag 15.6.2](https://hub.docker.com/r/technitium/dns-server/tags)
- [Technitium v14/v15 cluster docs reference in deployment note](https://blog.technitium.com/2026/04/technitium-dns-server-v15-released.html)
