---
type: how-to
tags: [rtk, rust-token-killer, opencode, plugin, auto-update, systemd-timer, token-optimization, fedora]
created: 2026-12-13
last_verified: 2026-12-13
status: current
---

# Wire RTK into OpenCode and auto-update both

## Time estimate

Total wall clock: **under 10 minutes**, most of it reading the plugin docs and OpenCode's discovery rules. The install is about a second; the update script is sub-second when current and under a second when it actually reinstalls (both measured with `/usr/bin/time` on this connection).

| Step | Time |
|---|---|
| `rtk init -g --opencode --dry-run`, then the real run | ~1 s each |
| First plugin load / reload in OpenCode | 1 to 3 s (watcher) |
| Autoupdate script, already current | 0.08 s (measured) |
| Autoupdate script, forced reinstall + plugin refresh | 0.66 s (measured) |
| systemd unit enable and first timer check | ~2 s |

## Context

- OpenCode **v2.5.1**, rtk **1.3.0** (updated earlier the same day, see [[rtk-update-0-37-2-to-1-3-0-2026-12-13]]).
- rtk ships an OpenCode plugin at `hooks/opencode/rtk.ts` in its repo, and embeds that file into the binary. `rtk init -g --opencode` writes the embedded copy to `~/.config/opencode/plugins/rtk.ts`.
- The plugin is deliberately thin: every rewrite decision is made by `rtk hook opencode <command>`, which also judges the command against OpenCode's own permission rules and returns `{}` (no rewrite) whenever a rewrite would change a deny/ask verdict.
- OpenCode 2.x loads direct `.ts` files from `~/.config/opencode/plugins/` automatically, so **no `opencode.json` entry is needed**. Configured entries must be directories; a path to a single file is skipped.

## Steps

### 1. Confirm the binary carries the subcommand the plugin delegates to

```
$ rtk hook opencode "git status"
{"command":"rtk git status"}

$ rtk hook opencode --help
Answer for OpenCode's plugin: the rewrite as JSON, or `{}` when rewriting would change OpenCode's own permission rules decide
```

An rtk built without this subcommand cannot drive the plugin, which is why the plugin probes it at setup and disables itself instead of breaking tool calls.

### 2. Preview and install the plugin

```
$ rtk init -g --opencode --dry-run
[dry-run] would create OpenCode plugin: /home/moo/.config/opencode/plugins/rtk.ts
[dry-run] would update RTK.md: /home/moo/.claude/RTK.md
[dry-run] awareness level: default

$ rtk init -g --opencode
OpenCode plugin installed (global).
  OpenCode: /home/moo/.config/opencode/plugins/rtk.ts
```

The same command also refreshes the Claude Code side (`~/.claude/RTK.md`, the `rtk hook claude` entry in `settings.json` when missing). On this host the hook was already present and was left alone, but `~/.claude/RTK.md` was rewritten to the 1.3.0 template (from an older "Meta Commands" block to the current "Command output" awareness block). Treated as expected, not as a surprise.

### 3. Verify OpenCode actually loaded it

Config and plugin changes reload live in V2, no restart needed. After touching the file:

```
$ opencode plugin list
ID                 VERSION  SOURCE
camofox.websearch  local    /home/moo/.config/opencode/plugins/camofox
devtheops.otel     2.1.0    @devtheops/opencode-plugin-otel
rtk                local    /home/moo/.config/opencode/plugins/rtk.ts
```

The stronger test is a tool call. This session runs inside OpenCode, so the agent's own shell calls go through the same hook. A plain `ls` now returns rtk's compact format (directories with a trailing `/`), and the per-command off switch works:

```
$ ls ~/code/homelab-research | head -3
diskos-strip-comments/
docs/
evonic-hermes-benchmark/

$ RTK_DISABLED=1 ls ~/code/homelab-research | head -3
8bitdo-ultimate-2c-wireless-linux-web-firmware-update.md
agenix-technitium-admin-password-fix.md
agentmemory-shared-mcp-multi-host-setup.md
```

That is end-to-end proof: the plugin rewrote the command before OpenCode's bash tool ran it.

### 4. Autoupdate script

The plugin file is embedded in the binary, so updating the binary alone leaves a stale plugin behind. The updater therefore does both: install the new release, then re-run `rtk init -g --opencode --auto-patch` so the plugin matches the revision the new binary ships. `rtk` writes the file only if content changed, so an unchanged plugin does not trigger a pointless OpenCode reload.

`~/toolchains/tools/bin/rtk-autoupdate.sh`:

```
$ ~/toolchains/tools/bin/rtk-autoupdate.sh
2026-12-13T17:21:22+0700 === rtk autoupdate start (force=0) ===
2026-12-13T17:21:22+0700 installed version: 1.3.0
2026-12-13T17:21:22+0700 looking up latest release tag
2026-12-13T17:21:22+0700 latest release: v1.3.0
2026-12-13T17:21:22+0700 already current, nothing to do
2026-12-13T17:21:22+0700 result=up-to-date plugin=not-checked
```

What it does, in order:

1. Reads `rtk --version` and the latest tag from the `/releases/latest` redirect (GitHub API only as fallback).
2. If newer: backs up the binary to `~/data/archive/rtk-backup/rtk-<old-version>`, keeps the last 5, then runs the upstream installer pinned with `RTK_VERSION` so a race with a fresh release cannot install something unexpected.
3. Verifies the installed binary reports the expected version.
4. Refreshes the integration (OpenCode plugin, Claude hook, RTK.md) and records whether the plugin file was created, updated or unchanged.
5. Checks `rtk hook opencode --help` still exists, and warns if `opencode` is not on PATH.
6. Writes one CSV row per run and exits non-zero on any failure.

`RTK_FORCE=1` re-runs the install path even when already current, which is how the full path was tested without downgrading. If the binary is already current but the plugin file is missing, it repairs the integration instead of doing nothing.

Outputs:

- `~/data/logs/rtk-autoupdate.log` (plain text, rotated at 1 MiB, ANSI stripped)
- `~/data/logs/rtk-autoupdate.csv`, columns `timestamp,from,to,status,plugin,note`

```
2026-12-13T17:20:27+0700,1.3.0,v1.3.0,updated,unchanged,backup=/home/moo/data/archive/rtk-backup/rtk-1.3.0
2026-12-13T17:20:39+0700,1.3.0,v1.3.0,up-to-date,not-checked,
2026-12-13T17:21:27+0700,1.3.0,v1.3.0,repaired,created,
```

### 5. Daily systemd user timer

`~/.config/systemd/user/rtk-autoupdate.service`:

```ini
[Unit]
Description=Update RTK (Rust Token Killer) and refresh its OpenCode plugin
Documentation=https://github.com/rtk-ai/rtk
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
Environment=PATH=%h/.opencode/bin:%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=%h/toolchains/tools/bin/rtk-autoupdate.sh
TimeoutStartSec=15min
```

`~/.config/systemd/user/rtk-autoupdate.timer`:

```ini
[Unit]
Description=Daily RTK update check

[Timer]
OnCalendar=daily
RandomizedDelaySec=45min
Persistent=true
Unit=rtk-autoupdate.service

[Install]
WantedBy=timers.target
```

The explicit `PATH` matters: a user unit does not inherit the shell profile, and `rtk init` runs `opencode --version` for its minimum-version check. Without `%h/.opencode/bin` on that path, the check silently degrades to "unknown version" (still installs the plugin, just without the floor check).

```
$ systemctl --user daemon-reload
$ systemctl --user enable --now rtk-autoupdate.timer
Created symlink '/home/moo/.config/systemd/user/timers.target.wants/rtk-autoupdate.timer' → ...

$ systemctl --user start rtk-autoupdate.service
$ systemctl --user status rtk-autoupdate.service --no-pager
   Active: inactive (dead) since Sun 2026-12-13 17:20:39 WIB
    Process: 27837 ExecStart=/home/moo/toolchains/tools/bin/rtk-autoupdate.sh (code=exited, status=0/SUCCESS)

$ systemctl --user list-timers rtk-autoupdate.timer --no-pager
NEXT                        LEFT     LAST PASSED UNIT                 ACTIVATES
Mon 2026-12-14 00:03:53 WIB   6h     -    -      rtk-autoupdate.timer rtk-autoupdate.service
```

Linger is already enabled for this user (`loginctl show-user moo` → `Linger=yes`), so the timer runs whether or not a session is logged in.

### 6. Test the repair path

```
$ mv ~/.config/opencode/plugins/rtk.ts /tmp/opencode/rtk.ts.bak
$ ~/toolchains/tools/bin/rtk-autoupdate.sh
... rtk is current but the OpenCode integration is missing; repairing
... plugin created: /home/moo/.config/opencode/plugins/rtk.ts
... result=repaired plugin=created

$ sha256sum /tmp/opencode/rtk.ts.bak ~/.config/opencode/plugins/rtk.ts
f1b1a99842616e824c30612cc37c67e4b75d38f2346accbe79c240cf4bc31368  /tmp/opencode/rtk.ts.bak
f1b1a99842616e824c30612cc37c67e4b75d38f2346accbe79c240cf4bc31368  /home/moo/.config/opencode/plugins/rtk.ts
```

OpenCode picked the restored file up on its own; `opencode plugin list` still shows `rtk local .../rtk.ts` and plain `ls` is rewritten again.

## Gotchas

- **No config entry, and that is not an oversight.** `~/.config/opencode/plugins/` is a discovered directory in V2: direct `.ts`/`.js` files and immediate package directories load automatically. Adding `"/home/moo/.config/opencode/plugins/rtk.ts"` to `plugins` would be *skipped*, because configured entries must be directories. Only add a config entry if the plugin ever moves out of that directory.
- **Binary update alone is not enough.** The plugin file is `include_str!`d into the rtk binary, so a new rtk can ship a new plugin. Auto-updating the binary without re-running `rtk init -g --opencode` leaves the old plugin talking to a new `rtk hook opencode`. The script always refreshes both.
- **Unattended init needs `--auto-patch`.** Without it, `rtk init` can prompt about patching `settings.json`, which would hang a systemd unit. `--auto-patch` applies supported changes without asking.
- **`~/.claude/RTK.md` changes too.** `--opencode` means "OpenCode in addition to Claude", not "OpenCode only". Expect the Claude helper file to be rewritten to the installed rtk's template whenever the version changes.
- **Two off switches, both `RTK_DISABLED`.** `RTK_DISABLED=1 git status` disables rewriting for one command (handled inside the Rust rewrite engine, the string passes through untouched). `RTK_DISABLED=1` in OpenCode's own environment disables it for the whole session (checked in the plugin).
- **The rewrite is a bare `rtk …`.** The plugin appends rtk's directory to the spawned shell's `PATH` rather than using absolute paths, so OpenCode resolves the same binary that judged the command. If rtk lives somewhere odd, `RTK_BIN` is the override, but a copy already on PATH wins by design.
- **The permission interaction is the point.** If a project or agent rule denies or asks about the original command, `rtk hook opencode` answers `{}` and OpenCode runs the command as typed. Do not expect a rewrite to appear in a session where a rule says no.

## Not verified

- OpenCode Desktop / Electron and Windows. Only the CLI path was exercised.
- A live deny/ask permission rule interacting with a rewrite. The logic is documented in the plugin README but was not reproduced here.
- The daily timer firing on its own. The unit was started manually and the schedule is registered; the first unattended run is 2026-12-14 00:03 local.
- Behaviour when GitHub is unreachable for a full day. The script exits 1 and systemd marks the unit failed; `Persistent=true` means a missed run fires at the next boot or login.

## References

- [OpenCode: Plugins](https://opencode.ai/docs/plugins): configured entries must be directories, global plugin discovery under `~/.config/opencode/plugins/`, reload behaviour.
- [OpenCode: Building plugins](https://opencode.ai/docs/build/plugins): plugin parts, `id` + `setup`, local plugin layout.
- [rtk `hooks/opencode/README.md`](https://github.com/rtk-ai/rtk/blob/master/hooks/opencode/README.md): plugin behaviour, permission handling, PATH resolution, `RTK_DISABLED`.
- [rtk `hooks/opencode/rtk.ts`](https://github.com/rtk-ai/rtk/blob/master/hooks/opencode/rtk.ts): the plugin source that gets embedded in the binary.
- [rtk installation docs](https://www.rtk-ai.app/docs/getting-started/installation/): editions, install directories, hook setup.
