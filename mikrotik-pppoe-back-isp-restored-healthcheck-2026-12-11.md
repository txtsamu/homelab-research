---
type: troubleshooting
tags: [mikrotik, routeros, pppoe, wan, isp, failover, ssh, ssh-key, rest-api, dns, latency, throughput, cgnat]
created: 2026-12-11
last_verified: 2026-12-11
status: current
---

# ISP came back: PPPoE restored, WAN health check, and why SSH password login stopped working

Follow-up to [[altos-ap-slow-internet-fiber-pppoe-down-lte-tether-2026-12-10]] and [[mikrotik-pc-usb-tether-loop-guard-and-tls-stall-2026-12-10]]. After roughly a day on the Android USB tether, the fiber ISP came back. The router reconnected on its own, switched the default route back to `pppoe-out1`, and the link is clean. Two side findings: SSH now refuses password auth for `admin`, and the tether loop guard is installed but not enabled.

## Time estimate

- Router access attempts (SSH x3, REST fallback): **about 15 s** (measured; each SSH failure returns in under a second)
- Adding the `moo@fedora` key and logging in with it: **under 1 minute** (measured; one `PUT` plus one `ssh`)
- REST state sweep (`/interface`, `/ip/route`, `/ip/address`, `/ppp/active`, `/log`): **under 2 s total** (measured)
- Latency and loss probes: **2.7 s + 4.0 s** (measured, 10 and 5 packets)
- 25 MB download test: **0.31 s** (measured, `date +%s.%N` around the curl)
- Whole check including reading the prior notes: **about 10 minutes** (estimate)

## Starting state

From the two notes above, at the height of the outage:

```
pppoe-out1        running=false, 239 consecutive failures, log full of "initializing/connecting/disconnected"
main default      via 192.168.50.20 distance 10 (PC USB tether), pppoe distance 1 but down
PC                tether default metric 101, router default metric 20425, blackhole metric 1000
```

No intervention was needed: `pppoe-out1` carries `distance 1`, so RouterOS flips back by itself when the session authenticates.

## Step 1: getting in (SSH refused, REST worked)

All snippets below read the router password from `MIKROTIK_PASS` in the environment (`sshpass -e`, `-u admin:"$MIKROTIK_PASS"`). Set it once per shell; the value is not stored in this repo.

The direct SSH attempt failed before any password was offered:

```bash
sshpass -e ssh -o StrictHostKeyChecking=no -o PubkeyAuthentication=no \
  -o PreferredAuthentications=password,keyboard-interactive -p 22 admin@192.168.50.1 'echo OK'
# admin@192.168.50.1: Permission denied (publickey).
```

Forcing password auth, and forcing key auth with the local `id_rsa`, both fail the same way. `nmap` confirms the box is the MikroTik (reverse DNS `mikrotik`) with 22 and 80 open, nothing else:

```bash
nmap -p 22,23,80,443,2424,8443 192.168.50.1
# 22/tcp open ssh   80/tcp open http   23,443,2424,8443 closed
```

The reason is in the router's own SSH settings:

```bash
curl -s -u admin:"$MIKROTIK_PASS" http://192.168.50.1/rest/ip/ssh | jq -c .
# {"ciphers":"auto","forwarding-enabled":"no","password-authentication":"yes-if-no-key",
#  "publickey-authentication-options":"none","strong-crypto":"true", ...}

curl -s -u admin:"$MIKROTIK_PASS" http://192.168.50.1/rest/user/ssh-keys | jq -c '.[]'
# {"bits":"256","fingerprint":"SHA256:ci9Agc4Q43PXG2zfEvJNseH8P9i919vM7EdIjh73udU",
#  "info":"dsh-harness@k3s-home","key-type":"ed25519","user":"admin", ...}
```

`password-authentication` defaults to `yes-if-no-key`: once an SSH key is imported for the user, password login is refused entirely, even with the correct password. The one key on `admin` is commented `dsh-harness@k3s-home`, so SSH is key-only now. `sshpass` cannot help; it needs to be either the matching private key, or `password-authentication=yes` on the router, or the key removed.

That key's owner was confirmed, not guessed: the `deepseek-harness` pod in the `homelab` k3s namespace on `home` has an ed25519 key at `/root/.ssh/id_ed25519` (file dated Nov 29 05:53, pod age 12 days) with exactly the same fingerprint:

```bash
ssh home 'kubectl -n homelab exec pod/deepseek-harness-6b8db846d6-fglv7 -- \
  sh -c "ssh-keygen -yf /root/.ssh/id_ed25519 | ssh-keygen -lf -"'
# 256 SHA256:ci9Agc4Q43PXG2zfEvJNseH8P9i919vM7EdIjh73udU dsh-harness@k3s-home (ED25519)
```

So the harness imported its own key into RouterOS `admin` on 2026-11-29, which silently disabled password login by policy. The password itself was never changed, and neither was the router address. Evidence:

- `curl -u admin:"$MIKROTIK_PASS" http://192.168.50.1/rest/system/identity` returns HTTP 200 and the identity JSON. A wrong password gets 401, so the credential is still valid.
- `/ip/address` still has `192.168.50.1/24` on `bridgeLocal`, the same address every note since [[mikrotik-hardening-dpi-bypass-2026-08-27]] uses.
- Reverse DNS for the address is still `mikrotik`, and `nmap` shows RouterOS's 22/80 signature.
- No note in this repo mentions rotating the MikroTik admin password. The hardening notes explicitly left it alone ("Left untouched, it's the owner's active credential" in [[mikrotik-hardening-round2-2026-09-24]]).

The REST API on port 80 still takes the password, so every check below went through `/rest`. Same credentials, same visibility:

```bash
B=http://192.168.50.1/rest
curl -s -u admin:"$MIKROTIK_PASS" $B/system/identity
# {"name":"Redmi Note 13 Pro"}
```

(The identity name is left over from the tether period. Cosmetic.)

### Adding a second key (moo@fedora)

Keep the harness key and add the workstation's own, so interactive SSH works again:

```bash
KEY=$(cut -d' ' -f1,2 ~/.ssh/id_rsa.pub)          # "ssh-rsa AAAA..." without the comment
jq -n --arg u admin --arg k "$KEY" --arg i "moo@fedora" \
  '{user:$u,key:$k,info:$i}' > /tmp/opencode/key.json

curl -s -u admin:"$MIKROTIK_PASS" -X PUT -H 'content-type: application/json' \
  --data-binary @/tmp/opencode/key.json http://192.168.50.1/rest/user/ssh-keys
# 201, {".id":"*2","bits":"3072","key-type":"rsa","info":"moo@fedora",
#       "fingerprint":"SHA256:wk067UfCHjmWnVtofws7yLW9HXkulvW5sJNYCBTtWAY", ...}

ssh mikrotik '/system identity print'
#   name: Redmi Note 13 Pro
```

`POST /rest/user/ssh-keys` answers `{"detail":"no such command","error":400}`, same quirk as routes: key creation is a `PUT` on the collection. The `key` field takes type plus base64 with no comment; the comment goes in `info`. The old key was left untouched, so both are valid now:

```
ed25519  256   dsh-harness@k3s-home   SHA256:ci9Agc4Q43PXG2zfEvJNseH8P9i919vM7EdIjh73udU
rsa      3072  moo@fedora             SHA256:wk067UfCHjmWnVtofws7yLW9HXkulvW5sJNYCBTtWAY
```

No `~/.ssh/config` change was needed: the `mikrotik` host has no `IdentityFile`, so OpenSSH offers `~/.ssh/id_rsa` by default.

## Step 2: PPPoE is up

```bash
curl -s -u admin:"$MIKROTIK_PASS" $B/interface | jq -r \
  '.[] | select(."name"|test("pppoe|ether1|bridge")) | [."name",."type",."running",."actual-mtu",(."last-link-up-time"//"-")] | @tsv'
# ether1        ether     true  1500  2026-12-09 22:11:15
# bridgeLocal   bridge    true  1500  2026-11-02 04:36:13
# pppoe-out1    pppoe-out true  1480  2026-12-11 17:04:29
```

And the log shows the exact moment it authenticated, after two failed 10 s attempts:

```
2026-12-11 17:03:44  pppoe-out1: initializing...
2026-12-11 17:04:04  pppoe-out1: initializing...
2026-12-11 17:04:24  pppoe-out1: connecting...
2026-12-11 17:04:29  pppoe-out1: authenticated
2026-12-11 17:04:29  pppoe-out1: connected
```

MTU is 1480, which is the normal PPPoE value, not a leftover clamp.

The assigned address is inside carrier space, and egress is NATed upstream:

```bash
curl -s -u admin:"$MIKROTIK_PASS" $B/ip/address | jq -r '.[] | select(."interface"=="pppoe-out1") | [."address",."network"] | @tsv'
# 100.93.7.254/32	100.69.104.1

curl -s https://ipinfo.io/45.251.7.13/json
# {"ip":"45.251.7.13","city":"Cikarang","org":"AS38511 PT Remala Abadi", ...}
```

So the PPP peer hands us a 100.64/10 address and the ISP NATs it to a Remala public address. No inbound IPv4, no global IPv6 (`/ipv6/address` has only link-local and loopback). This matches the double-NAT finding in [[mikrotik-double-nat-dmz-isp-filtering-investigation]].

## Step 3: default route is back on the fiber

```bash
curl -s -u admin:"$MIKROTIK_PASS" $B/ip/route | jq -r \
  '.[] | select(."dst-address"=="0.0.0.0/0") | [."routing-table",."gateway",."distance",."active",(."check-gateway"//"-")] | @tsv'
# to-vpn  192.168.50.200  1           -
#         149.112.112.112 1           ping        <- inactive, check-gateway failing
#         192.168.50.57   1           ping        <- inactive, check-gateway failing
# main    192.168.50.20   10          -           <- PC tether backup, inactive
# main    pppoe-out1      1    true   -
```

Only `pppoe-out1` is active in `main`. The two distance-1 recursive routes (`149.112.112.112` and `192.168.50.57`) show blank `active`, so their `check-gateway=ping` probes are not passing and they are not participating in forwarding. The PC tether route at distance 10 stays as a dormant backup and activates only if the PPP session drops again. The USB tether device itself is gone from the PC (`enp21s0f4u2` no longer exists).

## Step 4: end-to-end from a LAN client

From `fedora` (192.168.50.20), whose only default is `via 192.168.50.1 dev br0` again:

```bash
ping -c 10 -i 0.3 -W 2 1.1.1.1
# 10 packets transmitted, 10 received, 0% packet loss
# rtt min/avg/max/mdev = 2.350/3.507/6.317/1.364 ms

ping -c 5 -W 2 8.8.8.8
# 5 packets transmitted, 5 received, 0% packet loss
# rtt min/avg/max/mdev = 14.840/15.490/17.189/0.863 ms

curl -s -o /dev/null -m 30 -w "bytes=%{size_download} speed=%{speed_download}\n" \
  "https://speed.cloudflare.com/__down?bytes=25000000"
# bytes=25000000 speed=81908668      -> 25 MB in 0.31 s, ~81.9 MB/s ~ 655 Mbit/s
```

Compared with the tether numbers in the earlier notes (2.5 to 3.1 MB/s single flow), this is roughly a 25x jump, and RTT to Quad9 dropped from ~20 ms to 3.5 ms. DNS still resolves through the LAN resolver (`resolvectl` shows upstream 192.168.50.200, i.e. Technitium on the NixOS box), not the router: `dig @192.168.50.1` answers `connection refused`, which is expected because the router's DNS service is off.

## Step 5: leftovers found, not touched

- **Loop guard inactive.** `tether-loopguard.service` exists (`/etc/systemd/system/tether-loopguard.service`, 424 bytes) but is `disabled` and `inactive`, so there is no `blackhole 0.0.0.0/0 metric 1000` in the table right now. With the tether unplugged and PPP up this is harmless. If PPP drops again while the tether is absent, the PC falls back to `via 192.168.50.1` and the router's distance-10 backup points back at the PC, which is exactly the ping-pong the guard was written for. Re-enable with `sudo systemctl enable --now tether-loopguard.service` before the next outage, or leave it off and rely on the router route being inactive.
- **Stale `ether1` addresses.** `192.168.1.2/24` (static) and `192.168.1.34/24` (dynamic) still exist on the ONU-facing port. They are leftover from the ONU probing in the outage note and are not used by the active route.
- **Identity name** reads `Redmi Note 13 Pro`, left from the tether period.

## Gotchas

1. **"Permission denied (publickey)" with a correct password is not a wrong password on RouterOS.** Check `/ip/ssh` first: `password-authentication=yes-if-no-key` plus any imported key means password auth is off for that user. The REST API and WinBox still accept the password, so the account is fine.
2. **An SSH key comment is provenance worth reading.** `/user/ssh-keys` exposes `info` (`dsh-harness@k3s-home` here), which is enough to trace an otherwise mysterious key-only policy to the pod that imported it.
2. **REST can create routes but not with POST.** `POST /rest/ip/route` answers `no such command`; use `PUT`. This bit us in the outage note and still holds.
3. **`/rest/log` is capped at 1000 rows.** A down PPP session can fill the whole buffer in under two hours (the outage note saw 957 of 1000 rows as pppoe), so always look at the newest rows, not a count of them.
4. **A `100.64/10` PPP address does not mean no internet.** Egress was a normal public Remala address; the carrier just NATs.

## Not verified

- **Whether the `deepseek-harness` pod should keep its key on `admin`.** It is a real, working key that a live pod uses, so it was left in place. The side effect is that password SSH stays off for `admin` as long as `yes-if-no-key` is the policy. Key login from `moo@fedora` now works alongside it.
- **Long-run stability of this PPP session (only ~10 minutes uptime at check time).**
- Whether the two inactive distance-1 recursive routes come back on their own or need a nudge; they were already flaky before the outage.
- Peak-hour throughput. The 655 Mbit/s figure is a single Cloudflare stream at 17:15 WIB, not a multi-stream saturation test.
- Anything on the ISP side (OLT/ONU port state). The ONU was not probed this time.

## References

- [RouterOS SSH settings: `password-authentication` defaults to `yes-if-no-key`](https://www.bgocloud.com/knowledgebase/34/mikrotik-chr-basic-system-protection-video.html) (BGOcloud knowledgebase, confirms the default and the field name)
- [MikroTik forum: with an imported key, password auth is refused for that user](https://forum.mikrotik.com/t/still-fighting-with-ecobee-and-losing/181769) (community thread quoting the same behavior)
- [MikroTik "Securing your router" manual](https://manual.mikrotik.com/docs/getting-started/securing-your-router/) (general hardening context; the specific `yes-if-no-key` semantics were confirmed from the router's own `/ip/ssh` output)
