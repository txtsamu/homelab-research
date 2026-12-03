---
type: how-to
tags: [ssh, networking, networkmanager, proxmox, fedora, ssh-config, static-route, lab]
created: 2026-12-03
last_verified: 2026-12-04
status: current
---

# Reaching a NAT'd Proxmox lab subnet from the workstation

A small Kubernetes practice lab runs on `px1` on its own bridge, `vmbr2`,
`10.10.10.0/24`, with NAT out through `vmbr0`. The VMs were only reachable by
SSHing to `px1` first and hopping from there. This is the recipe that made
`ssh <node>` work directly from the Fedora workstation, including `scp` and
direct access to NodePorts.

## Time estimate

About 7 minutes of wall clock, mostly verification. Not precisely timed, so
treat the total as an estimate; individual actions were sub-second.

| Step | Time | Basis |
|---|---|---|
| Copy key, chmod, checksum | under 1 s | measured |
| Add route, confirm with `ip route get` | under 1 s | measured |
| Four-host SSH sweep | ~4 s | measured |
| Persist route via NetworkManager + reapply | ~2 s | measured |
| Cluster, NodePort, scp, RDP checks | ~20 s | measured |

## Why it did not work

Two independent causes, and fixing only one still leaves you stuck.

1. The lab SSH key existed only on `px1`, at `/root/cka-lab/cka_lab_key`. A
   workstation had nothing to authenticate with.
2. The workstation had no route to `10.10.10.0/24`. Traffic went to the default
   gateway `192.168.50.1`, the ISP router, which drops a private range.

The symptom looks like a firewall problem and is not one:

```bash
timeout 5 bash -c 'cat < /dev/null > /dev/tcp/10.10.10.11/22'   # hangs, then fails
ip -4 route get 10.10.10.11
# 10.10.10.11 via 192.168.50.1 dev br0 src 192.168.50.20 uid 1000   <- wrong hop
```

## Check what `px1` already does before changing it

```bash
ssh px1 '
  ip -4 route
  sysctl net.ipv4.ip_forward
  ip -4 -br addr show vmbr2
  iptables -S FORWARD
  iptables -t nat -S | grep -i 10.10.10
'
```

The result here needed **no change on the Proxmox host**:

```
10.10.10.0/24 dev vmbr2 proto kernel scope link src 10.10.10.1
net.ipv4.ip_forward = 1
vmbr2  UP  10.10.10.1/24
-P FORWARD ACCEPT
-A POSTROUTING -s 10.10.10.0/24 -o vmbr0 -j MASQUERADE
```

Three things make it work as a router already: the bridge has an address on the
subnet, forwarding is on, and the FORWARD policy is ACCEPT with **zero** DROP or
REJECT rules (check that with `iptables -S FORWARD | grep -c 'DROP\|REJECT'`,
which returned 0 with a non-zero exit status, so do not put it under `set -e`).

The MASQUERADE rule is outbound only (`-o vmbr0`). Return traffic still works
because the VMs' default gateway is `10.10.10.1`, which is `px1` itself:

```bash
ssh <node> 'ip -4 route | head -3'
# default via 10.10.10.1 dev eth0 proto static
```

So no SNAT, no extra FORWARD rule and no gateway change were required. The only
missing piece was on the workstation.

## Step 1: the key

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
ssh px1 'cat /root/cka-lab/cka_lab_key' > ~/.ssh/cka_lab_key
chmod 600 ~/.ssh/cka_lab_key
ssh-keygen -l -f ~/.ssh/cka_lab_key
diff <(ssh px1 'cat /root/cka-lab/cka_lab_key') ~/.ssh/cka_lab_key   # silent = identical
```

```
256 SHA256:i/zRWTqvBJ9PuypBoLkLhSBgrS1ofZtMTpzee5XfYN0 cka-lab (ED25519)
```

Copying through `cat` over an existing SSH session avoids `scp` on the wrong
side and needs no extra port.

## Step 2: the route, persisted in NetworkManager

Fedora workstation, bridge `br0`, static address, connection name also `br0`:

```bash
nmcli -g ipv4.routes connection show br0   # empty here
nmcli -g ipv4.method connection show br0   # manual

sudo nmcli connection modify br0 +ipv4.routes "10.10.10.0/24 192.168.50.30"
sudo nmcli device reapply br0
```

`192.168.50.30` is `px1`. Use `+ipv4.routes` (append) rather than
`ipv4.routes` (replace), so any existing static routes survive.

`reapply` was deliberate. `nmcli connection down/up` would have bounced the
bridge, and this is the machine you are typing on. `reapply` pushes the new
config to the live device without a link flap.

Verify the route now comes from config, not from a hand-added entry:

```bash
ip -4 route | grep 10.10.10
# 10.10.10.0/24 via 192.168.50.30 dev br0 proto static metric 425
```

If you added a route manually first with `ip route add`, delete it before
reapplying, or you end up with two competing entries.

## Step 3: SSH aliases

Appended to `~/.ssh/config`:

```sshconfig
Host cka-base cka-cp1 cka-w1 cka-w2
    User candidate
    IdentityFile ~/.ssh/cka_lab_key
    IdentitiesOnly yes
    StrictHostKeyChecking accept-new
    ServerAliveInterval 60

Host cka-base
    HostName 10.10.10.10
Host cka-cp1
    HostName 10.10.10.11
Host cka-w1
    HostName 10.10.10.12
Host cka-w2
    HostName 10.10.10.13
```

One shared block for `User`/`IdentityFile`, then a block per host for the
address. `IdentitiesOnly yes` stops the agent from offering every key in turn
before the right one.

Confirm what SSH will actually do, rather than assuming:

```bash
ssh -G cka-cp1 | grep -E '^(hostname|user|identityfile) '
# user candidate
# hostname 10.10.10.11
# identityfile ~/.ssh/cka_lab_key
```

## Verification

Four hosts in one loop:

```bash
for h in 10.10.10.10 10.10.10.11 10.10.10.12 10.10.10.13; do
  printf '%s -> ' $h
  ssh -i ~/.ssh/cka_lab_key -o BatchMode=yes candidate@$h 'hostname'
done
```

```
10.10.10.10 -> cka-base
10.10.10.11 -> cka-cp1
10.10.10.12 -> cka-w1
10.10.10.13 -> cka-w2
```

A route is only worth having if services answer through it, so check more than
port 22:

- `kubectl get nodes` on the control plane: three `Ready`
- `scp <file> cka-w1:/tmp/` round trip
- `curl http://10.10.10.11:30923/` returned **404** from ingress-nginx, which is
  the correct "no ingress matches" response and proves the NodePort is reachable
- RDP to `10.10.10.10:3389` directly, no `ssh -L` tunnel needed any more

The 404 is the interesting one. A connection refused would mean routing is
broken; a 404 means the packet arrived and an HTTP server answered.

## Step 4: running a remote-only driver from the workstation

The lab driver has to run on `px1` because one command needs `qm`, which does not
exist elsewhere. Instead of syncing the tree, forward the subcommand:

```bash
cat > ~/.local/bin/lab <<'WRAP'
#!/usr/bin/env bash
set -euo pipefail
REMOTE_DIR=/root/cka-lab
[ "$#" -eq 0 ] && set -- help
cmd="cd ${REMOTE_DIR} && ./lab.sh"
for arg in "$@"; do cmd+=" $(printf '%q' "$arg")"; done
exec ssh -o ConnectTimeout=10 px1 "$cmd"
WRAP
chmod +x ~/.local/bin/lab
```

`printf '%q'` matters: it quotes each argument for the remote shell, so a
subcommand with spaces or globs survives. Passing `"$@"` into `ssh` naively
mangles it, and `ssh host 'cmd "$@"' _ args` does not work either, because the
remote string is one shell command rather than a script with positional
parameters.

## Gotchas

- **Missing host key looks like an auth failure.** `Host key verification
  failed` after a `known_hosts` cleanup is not a key or permission problem.
  Check with `ssh-keygen -F <host>` and let SSH add it, or connect with
  `-o StrictHostKeyChecking=accept-new` once.
- **The MASQUERADE rule is not what makes this work.** It only rewrites outbound
  lab traffic to `vmbr0`. Inbound routing works because the bridge has an
  address and the VMs point their default route at it.
- **`iptables -S FORWARD | grep -c DROP` exits 1 when the count is 0.** Under
  `set -e` that aborts a script for the good outcome.
- **A static route is useless off-LAN.** On a different network the alias points
  at an unroutable private address and SSH just hangs until timeout. The key is
  still valid, so jump instead: `ssh -J px1 <host>`.
- **Two copies of the same tree drift.** The runnable copy on `px1` and the git
  clone on the workstation were one README commit apart within a day. Edit one,
  copy the file, do not hand-edit both.

## What was not verified

- That the route survives a **reboot**. It is persisted in the NetworkManager
  connection profile, which is the same code path `reapply` just used, but no
  reboot was performed.
- IPv6 equivalents. Everything here is IPv4 only.
- Behaviour on a second workstation or a different NetworkManager connection
  name. The commands assume a single active `br0` profile with `ipv4.method
  manual`.

Related: [[homelab-stale-dns-hosts-ssh-config-sweep]],
[[github-repo-rename-and-history-purge-2026-12-01]].
