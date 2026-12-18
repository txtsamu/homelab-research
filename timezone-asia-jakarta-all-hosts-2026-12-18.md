---
type: how-to
tags: [timezone, timedatectl, homelab, linux, host, vpz, vpx, cka, arm1, arm2, arm3, arm4, home, mikrotik]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Setting all hosts to Asia/Jakarta

Request: "Set the timezone to Asia/Jakarta on all hosts." Checked every reachable host in the SSH/homelab inventory, then changed the six UTC hosts (`vpz`, `vpx`, and the four CKA lab VMs) to `Asia/Jakarta`. All other reachable hosts were already on `Asia/Jakarta`.

Base repo commit before this note: `175ab3c` on `~/code/homelab-research` `master`.

## Time estimate

- Inventory check + timezone change + verification: about 2 min wall-clock (measured from shell timestamps around 12:47-12:49 local, UTC+7). No long-running steps.

## What was changed

| Host | OS | Before | After |
|---|---|---|---|
| `vpz` | Debian 13 | `Etc/UTC` | `Asia/Jakarta` |
| `vpx` | Debian 13 | `Etc/UTC` | `Asia/Jakarta` |
| `cka-base` | Ubuntu 24.04.5 | `Etc/UTC` | `Asia/Jakarta` |
| `cka-cp1` | Ubuntu 24.04.5 | `Etc/UTC` | `Asia/Jakarta` |
| `cka-w1` | Ubuntu 24.04.5 | `Etc/UTC` | `Asia/Jakarta` |
| `cka-w2` | Ubuntu 24.04.5 | `Etc/UTC` | `Asia/Jakarta` |

Already `Asia/Jakarta`, no change made: `home` (NixOS, declarative `time.timeZone = "Asia/Jakarta"` in `~/code/home-nixos/hosts/home/configuration.nix`), `arm1`, `arm2`, `arm3`, `arm4`, `nas` (`truenas`), `px1`, `px2`, `fedora`, `mikrotik` (RouterOS `time-zone-name: Asia/Jakarta`), `lab5`, and the remote `arm1`/`warp` aliases.

## Commands run

Applied on the six UTC hosts in one loop; root used `timedatectl` directly, non-root users used `sudo -n`:

```bash
for h in vpz vpx cka-base cka-cp1 cka-w1 cka-w2; do
  printf '=== %s ===\n' "$h"
  ssh -o BatchMode=yes -o ConnectTimeout=6 "$h" \
    'set -e; if [ "$(id -u)" -eq 0 ]; then timedatectl set-timezone Asia/Jakarta; else sudo -n timedatectl set-timezone Asia/Jakarta; fi; printf "hostname=%s tz=%s localtime=%s\n" "$(hostname)" "$(timedatectl show -p Timezone --value)" "$(readlink -f /etc/localtime)"'
done
```

Output confirmed all six:

```text
hostname=vpz tz=Asia/Jakarta localtime=/usr/share/zoneinfo/Asia/Jakarta
hostname=vpx tz=Asia/Jakarta localtime=/usr/share/zoneinfo/Asia/Jakarta
hostname=cka-base tz=Asia/Jakarta localtime=/usr/share/zoneinfo/Asia/Jakarta
hostname=cka-cp1 tz=Asia/Jakarta localtime=/usr/share/zoneinfo/Asia/Jakarta
hostname=cka-w1 tz=Asia/Jakarta localtime=/usr/share/zoneinfo/Asia/Jakarta
hostname=cka-w2 tz=Asia/Jakarta localtime=/usr/share/zoneinfo/Asia/Jakarta
```

Verification sweep across the reachable inventory:

```bash
for h in home arm1-local arm2-local arm3-local arm4-local nas px1 px2 vpz vpx cka-base cka-cp1 cka-w1 cka-w2 lab5 fedora; do
  printf '%-10s ' "$h"
  ssh -o BatchMode=yes -o ConnectTimeout=5 "$h" \
    'printf "host=%-10s tz=%s date=%s\n" "$(hostname)" "$(timedatectl show -p Timezone --value)" "$(date "+%Y-%m-%d %H:%M:%S %Z%z")"'
done
ssh mikrotik ':put ("tz=" . [/system clock get time-zone-name] . " date=" . [/system clock get date] . " time=" . [/system clock get time])'
```

Every reachable Linux host reported `tz=Asia/Jakarta` and `date=2026-12-18 12:49:xx WIB+0700`; MikroTik reported `tz=Asia/Jakarta date=2026-12-18 time=12:49:28`.

## Unreachable or unverified hosts

- `homelab` (`192.168.50.80`): no route to host (old VM, likely decommissioned).
- `disc` (`192.168.50.29:2222`): no route to host (portable player offline).
- Cloudflare-tunnel aliases `pc`, `vps`, `zenx`, `bri`, `vpd`: `ssh.ssamu.id` did not resolve via local resolver and tunnels failed; no timezone check or change possible.
- `lab-boer`: SSH reached banner but public key auth was denied.
- `vpsamu`: hostname did not resolve.
- `fedora`: stored host key no longer matched (`Host key verification failed`); read-only timezone check with temporary `UserKnownHostsFile=/dev/null` showed `Asia/Jakarta` already, no change made.

## Gotchas

- `timedatectl set-timezone` updates `/etc/localtime` to `/usr/share/zoneinfo/Asia/Jakarta`; on Debian/Ubuntu it persists across reboot. `home` is NixOS, so its timezone remains declarative in the flake repo rather than imperative `/etc` state.
- On CKA nodes `candidate` has passwordless sudo; on `vpz` user `samu` has passwordless sudo; `vpx` logs in as root. No passwords were needed.
- Some old SSH aliases in `~/.ssh/config` point to non-resolving or unreachable hosts; do not assume every alias is a live host.

## References

- [timedatectl(1) man page](https://www.man7.org/linux/man-pages/man1/timedatectl.1.html)
- [Linuxize: How to Set or Change the Time Zone in Linux](https://linuxize.com/post/how-to-set-or-change-time-zone-in-linux/)
