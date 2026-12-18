---
type: how-to
tags: [hermes, gateway, systemd, home, restart]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Restart the Hermes gateway on `home` over SSH

Request: "ssh to moo@home then restart hermes gateway".

## Time estimate

About 10 seconds of wall clock for the restart, plus roughly 20-30 seconds until the gateway finishes booting and spawns its MCP child processes. Measured from the session: `sudo systemctl restart hermes-gateway.service` returned immediately with `restart_rc=0`; the new main PID (`2876374`) was active at 14:09:41 WIB; startup banner and MCP warnings appeared at 14:09:51-14:10:05 WIB.

## Steps

1. Connect and confirm the unit and current state:

```bash
ssh moo@home 'systemctl status hermes-gateway.service --no-pager -l; systemctl cat hermes-gateway.service | head -60; sudo -n true && echo SUDO_OK'
```

`moo` has passwordless sudo on `home`. The unit runs as `root` with `WorkingDirectory=/root/.hermes`, `Type=simple`, `Restart=always`, `TimeoutStopSec=90`, `KillMode=mixed`, `SIGTERM` on stop. `ExecReload` sends `SIGUSR1`, so `reload` is not a restart.

2. Restart and verify it came back:

```bash
ssh moo@home 'sudo systemctl restart hermes-gateway.service; echo "restart_rc=$?"; sleep 8; systemctl is-active hermes-gateway.service; systemctl show hermes-gateway.service -p MainPID -p ActiveEnterTimestamp --value; systemctl status hermes-gateway.service --no-pager -n 15'
```

Result: `restart_rc=0`, `active`, new main PID `2876374`, `ActiveEnterTimestamp=Fri 2026-12-18 14:09:41 WIB`.

3. Re-check after startup settles (the gateway spawns its MCP servers as children; the first status a few seconds in only showed 3 tasks):

```bash
ssh moo@home 'sleep 15; systemctl is-active hermes-gateway.service; systemctl show hermes-gateway.service -p MainPID -p ActiveEnterTimestamp -p NRestarts; journalctl -u hermes-gateway.service --since "2 min ago" --no-pager -n 20'
```

Result: `active`, `MainPID=2876374`, `NRestarts=0`. Journal showed the startup banner, then 18 child processes (python MCP servers and node servers) under the cgroup, matching the pre-restart layout.

## Gotchas

- Expected warning noise in the journal after startup: `tools.mcp.client: MCP server '<name>': 'connect_timeout' is deprecated and will be removed...` for `cloudflare`, `proxmox`, `gowa`, `browse`. These are deprecation warnings, not connection failures; the gateway stayed active with its children up.
- The old process logs `status=exited, code=exited, status=1/FAILURE` at stop time because Hermes shuts down on `SIGTERM` with exit code 1. That is the normal stop path and not a failed restart; restart code was 0 and the new process stayed up.
- The ~/homelab-research path in older instructions no longer exists; the repo lives at `~/code/homelab-research` (2026-12-09 home layout change).

## Related

- [[hermes-to-evonic-migration]]
- [[evonic-vs-hermes-agent-benchmark]]
