---
type: troubleshooting
tags: [hermes, hermes-agent, home, nixos, git, dev-null, devtmpfs, systemd, logrotate, update]
created: 2026-12-05
last_verified: 2026-12-05
status: current
---

# `hermes update` failed on `home`: `/dev/null` was a regular file, not a device

## Time estimate

About 13 minutes of actual work, spread across 08:04 to 09:01 WIB (the update was run later, after the diagnosis and the go-ahead). Measured: first SSH attempt at 08:04 WIB, device node restored at 08:09:18 WIB, verification (git probe, `hermes update --check`, logrotate, `systemctl --failed`) done by about 08:12 WIB, then `hermes update --gateway` from 08:58:54 to 09:01:36 WIB.

| Step | Time | Measured or estimate |
|---|---|---|
| SSH host key verification against the agenix recipient | ~2 min | estimate |
| Read `update.log`, receipts, and reproduce the git probe | ~5 min | estimate |
| Restore `/dev/null` and verify | <2 min | measured (08:09:18 for logrotate start, checks right after) |
| `hermes update --gateway`, 2545 commits plus TUI/web builds | 2 min 42 s | measured (receipt `started_at` to `finished_at`) |

## Symptom

`hermes update` on `home` aborted immediately, twice, without touching the checkout:

```
=== hermes update started 2026-12-05T08:04:31 ===
☤ Updating Hermes Agent...

→ Fleet: 1 running service(s) across profiles: default
→ Update channel: stable
✗ Could not resolve the stable source channel: No published stable release could be verified: Command '['git', 'ls-remote', '--tags', 'origin', 'refs/tags/v0.23.6', 'refs/tags/v0.23.6^{}']' returned non-zero exit status 128.. No update was applied.
```

The 07:04 run failed identically. `/root/.hermes/logs/update_receipts/latest.json` records `"outcome": "failed"`, `"stop_class": "channel_unresolved"`, `"exit_code": 1`, and a plan that never left the `plan` stage.

## What was ruled out first

- The checkout itself was clean: `git -C /opt/hermes-source status -sb` reported `## HEAD (no branch)` at `a428f5344f`, the same SHA the running gateway reported.
- `origin` points at `https://github.com/NousResearch/hermes-agent.git` and GitHub was reachable.
- The tag existed: a plain `git ls-remote --tags origin refs/tags/v0.23.6` returned `da946250c0b2...` with exit 0.
- No stale `.update-incomplete`, `.lazy-refresh-incomplete`, or `fleet_restart_pending` markers. The `.git/hermes-update.lock` was just the previous run's PID, not the blocker.

So the error was real but not about the network, the tag, or the repo.

## Direct repo check

Checked the checkout on the host directly, before and after the fix. The worktree is clean and detached at the installed build:

```
$ git -C /opt/hermes-source status -sb
## HEAD (no branch)
$ git -C /opt/hermes-source log -1 --format="%H %ci %s"
a428f5344f777ccafe389c79d5b09384abef1437 2026-11-27 17:48:48 -0800 fix(cli): decode raw arrows at the read, keep every other key as it was
```

Fetched the stable tag and upstream `main` with `git fetch` (refs only, no worktree change):

- `v0.23.6` is an annotated tag, object `da946250c0b2...`, pointing at commit `a6d60eda2aa6` dated 2026-12-01.
- Installed build to `v0.23.6`: 2545 commits, 4998 files changed, 165466 insertions, 103936 deletions. Biggest touched trees: `tests` (2443 files), `hermes_cli` (331), `apps` (303), `plugin-catalog` (214), `agent` (211), `gateway` (206), `tools` (194).
- `origin/main` is at `28829d1f33` (2026-12-04), 1929 commits *ahead* of the `v0.23.6` tag. That is expected: the `stable` channel resolves to the release tag, not to the tip of `main`.
- The second remote, `fork` (`https://github.com/txtsamu/hermes-agent.git`), `main` is `5b5932886c` from 2026-08-02, 0 commits ahead of upstream and 61719 behind. It is a stale mirror, not the update source; `origin` is what the updater uses.

Nothing in the repo needed changing. The 128 came from the environment, not from the checkout or from upstream.

## Root cause

`/dev/null` on the host had been replaced by a regular file:

```
$ ls -l /dev/null
-rw-r--r-- 1 root root 95 Dec  5 08:06 /dev/null

$ stat /dev/null
  File: /dev/null
  Size: 95
  Device: 0,6  Inode: 893
  Access: (0644/-rw-r--r--)  Uid: (0/root)  Gid: (0/root)
  Birth: 2026-12-05 02:46:35
```

Its contents were an iptables line, the first write of whatever redirected into it after the device node disappeared:

```
-A FLANNEL-POSTRTG -m mark --mark 0x4000/0x4000 -m comment --comment "flanneld masq" -j RETURN
```

hermes isolates every read-only git probe by pointing git's config files at `/dev/null`. In `hermes_cli/_subprocess_compat.py`, `noninteractive_git_env()` (line 468) sets `GIT_CONFIG_GLOBAL=/dev/null` and `GIT_CONFIG_SYSTEM=/dev/null`, and the comment at line 494 says so explicitly: *"the isolation below rewrites GIT_CONFIG_GLOBAL/SYSTEM to /dev/null"*.

With a junk regular file at that path, git parses it as a config file:

```
$ GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null git -C /opt/hermes-source ls-remote --tags origin refs/tags/v0.23.6
fatal: bad config line 1 in file /dev/null
$ echo $?
128
```

`resolve_source_release()` in `hermes_cli/source_releases.py` (lines 360 to 369) treats any non-zero `ls-remote` as "the release could not be verified" and aborts before the updater touches the working tree. Hence the misleading "stable source channel" error: the direct network path was fine all along, only the config-isolated probe was broken.

The same broken node was also failing the hourly `logrotate.service`:

```
Dec 05 03:00:08 home systemd[1]: /dev/null is not a device.
Dec 05 03:00:09 home (logrotate)[2631190]: logrotate.service: Failed to set up mount namespacing: /dev: Inappropriate ioctl for device
Dec 05 03:00:09 home systemd[1]: logrotate.service: Failed with result 'exit-code'.
```

## Fix

Restore the character device node on devtmpfs. Major 1, minor 3, mode 666:

```
ssh home 'sudo rm -f /dev/null && sudo mknod -m 666 /dev/null c 1 3 && sudo chown root:root /dev/null'
```

Result:

```
crw-rw-rw- 1 root root 1, 3 Dec  5 08:09 /dev/null
character special file 1:3 666
```

A reboot would also have restored it, since `/dev` is devtmpfs and the node is recreated at mount, but the box had 7 days of uptime and the breakage was live.

## Verification

Same git environment hermes uses:

```
$ GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null GIT_TERMINAL_PROMPT=0 git -C /opt/hermes-source ls-remote --tags origin refs/tags/v0.23.6
da946250c0b2007b2a0b04efe51815849fa63ed3	refs/tags/v0.23.6
rc=0
```

Read-only update check, which failed before and now resolves the channel:

```
$ sudo env -u PYTHONPATH HOME=/root /opt/hermes-venv/bin/hermes update --check
→ Update channel: stable
→ Selected release available: stable v0.23.6 (a6d60eda2aa6)
  Run `hermes update` to install it.
rc=0
```

Collateral services:

```
$ systemctl start logrotate.service
Process: ... (code=exited, status=0/SUCCESS)
$ systemctl --failed --no-pager --plain
0 loaded units listed.
$ systemctl is-active hermes-gateway hermes-mcp
active
active
```

## Applied the upgrade

Ran the real update after the device node was restored:

```
$ sudo env -u PYTHONPATH HOME=/root hermes update --gateway
...
✓ Code updated!
→ 2 plugin update(s) from the new catalog in this profile: mcp-serve, qqbot
→ Syncing bundled skills to all profiles...
→ Checking configuration for new options...
  ✓ Profile 'audio': config format updated (v54 → v56)
  ...
✓ Update complete! (v0.23.5 → v0.23.6) [detached @ a6d60eda2a]

→ Installing cua-driver (default tool; opt out with `hermes pm install --without cua-driver`)...
  ⚠ cua-driver was not installed: ... cua-driver: error while loading shared libraries: libX11.so.6: cannot open shared object file
Fleet version check:
  ✓ default (pid 2864241) @ a6d60eda — up to date
EXIT=0
```

Post-state:

```
$ git -C /opt/hermes-source log -1 --format="%H %s"
a6d60eda2aa6d0bf59189a79647ca8e35600a141 fix(sessions): re-statement display covers JSON parts, ...

$ systemctl is-active hermes-gateway hermes-mcp
active
active
$ systemctl --failed
0 loaded units listed.
$ ls -l /dev/null
crw-rw-rw- 1 root root 1, 3 Dec  5 08:09 /dev/null
```

The receipt flipped from `channel_unresolved` to `"outcome": "success"`, pre `0.23.5` / post `0.23.6`, exit code absent (clean), 2 min 42 s end to end.

Non-blocking follow-ups from this run:

- `launch_files` still warns about the read-only NixOS-managed `/etc/systemd/system/hermes-gateway.service`. Expected on this box, see [[hermes-update-broken-git-and-nixos-uv]].
- `cua-driver` still fails to install: `libX11.so.6: cannot open shared object file`. It is a default optional tool, not needed by the gateway.
- 12 profiles were migrated from config format v54 to v56, and the plugin catalog now offers `mcp-serve` and `qqbot` updates. Applying those is a separate `hermes plugins update`.

## Gotchas

- The updater hides git's stderr. `returned non-zero exit status 128` with no message is easy to misread as a network or auth problem. If a hermes git probe fails, rerun the exact command with `GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null` first.
- A root-owned 644 regular file at `/dev/null` is mostly harmless to running software, because root can still read and write it. Only code that treats the path as a config file (git here) or as a namespace mount target (systemd) notices. That is why the box looked healthy apart from the hourly logrotate failure and the update abort.
- Do not "fix" this by changing hermes's git env. The config isolation is correct; the device node is the broken part.
- `/dev/null` kept being written to during the investigation: it was 95 bytes at first, then 0 bytes minutes later. Something is still opening that path for writing, so the same writer could break it again.
- The first SSH from this workstation failed with `Host key verification failed` because there was no known_hosts entry for the host. Before trusting the scanned key, it was matched against the `home` recipient in `~/home-nixos/secrets/secrets.nix` (`ssh-ed25519 AAAAC3...lnXn`, SHA256:1v68I9llZE4RyhIPnjg6d9tZ4uZSv+tTtL+F5MTebG8). The earlier broken append was an ssh-keyscan banner line treated as a key; `ssh-keygen -F 192.168.50.200` returning nothing is what exposed it.

## What was not verified

- Which process replaced `/dev/null` with a regular file. Birth time was 02:46:35, the contents are an iptables-save style line from the k3s/flannel rule set, and no journal entry names a creator. A 6.6 MB command dump in `/root/hermes-workspace/.../cmds.json` from the same minute was unrelated agent work, and the scripts around it were probing a Samsung TV over SSH. A container or FHS sandbox with host `/dev` bind-mounted is a plausible writer, but I have no proof.
- Whether the unknown writer will recreate the file and break things again. Watch `journalctl -g '/dev/null'` and `systemctl --failed` after the next reboot or container restart.
- The gateway came up on the new build and the receipt is clean, but no functional smoke test of the new release (Telegram turn, plugin, cron job) was run beyond the fleet version check.
- The `cua-driver` dependency gap (`libX11.so.6`) was not fixed; `nix-ld` is enabled but does not provide X11 libraries by default, so closing it would need `programs.nix-ld.libraries` additions.

## Related

- [[hermes-update-broken-git-and-nixos-uv]]: the previous `hermes update` failure class on this host (missing `.git`, then NixOS `uv`), and the permanent `nix-ld` fix.
- [[hermes-gateway-post-reboot-mcp-children-2026-11-28]]: gateway supervision on `home`.
- [[home-vm-reboot-hangs-k3s-killall-self-stop-2026-11-28]]: k3s behavior on this host at shutdown.
