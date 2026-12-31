---
type: how-to
tags: [nouride, google-workspace, google-drive, google-docs, google-sheets, google-slides, google-calendar, google-gmail, oauth, refresh-token, mcp, persistence, home, nixos, systemd]
created: 2027-01-01
last_verified: 2027-01-01
status: current
---

# Nouride Google Workspace MCP: persistent HTTP front end on home

## Request

The user asked how people connect persistently to Google MCP and rejected the earlier framing of a manual refresh-token workaround. After the options were explained, the user chose the persistent remote MCP server option: run a long-lived MCP front end on `home`, point Nouride at it over Streamable HTTP, and remove the per-request `bridge.py` stdio children from Nouride.

This does not eliminate Google OAuth refresh tokens. Personal Google user data still requires delegated OAuth, and Google access tokens still expire after about one hour. What changed is where token handling lives: the standalone systemd service now keeps access tokens fresh and forwards requests to Google's official Workspace MCP endpoints. Nouride only talks to a stable local HTTP endpoint.

## Time estimate

Measured from service timestamps: the first `google-mcp-proxy.service` start was at 02:38:06 WIB and the final forced-refresh verification finished at 02:43:48 WIB, about 6 minutes. Including the first file edits just before that, the deployment took roughly 8 minutes total (estimate; the first edit time is not precisely logged). The second NixOS rebuild reported 6.613s of activation time. No step took more than a minute.

## Architecture

- `google-mcp-proxy.service` is a NixOS-managed systemd service running as root.
- It listens only on `http://127.0.0.1:8765`.
- Each Google service has a path: `/google-drive`, `/google-docs`, `/google-sheets`, `/google-slides`, `/google-calendar`, `/google-gmail`.
- `http_server.py` reuses the existing root-only token files and `bridge.py` helpers in `/srv/google-mcp-proxy/`.
- It refreshes access tokens before expiry, retries once on HTTP 401, and forwards JSON-RPC to Google's Streamable HTTP MCP URLs.
- Nouride's six entries in `/srv/nouride/.nouride/agents/mcp.toml` now use `transport = "streamable-http"` with the localhost URLs. Nouride no longer spawns `bridge.py` stdio children.
- The local token files remain the only long-lived Google credentials. `/srv/google-mcp-proxy` is root-only and still outside the restic backup path.

## Steps

### 1. Write and deploy the HTTP front end

Source lives in `/home/moo/code/projects/google-mcp-proxy/http_server.py`; the deployed copy is `/srv/google-mcp-proxy/http_server.py`.

```python
# Key behavior in http_server.py:
# - load_service tokens from /srv/google-mcp-proxy/tokens/<service>.json
# - call bridge.refresh_token(service) when expires_at is in the past
# - retry an upstream request once on HTTP 401
# - return JSON-RPC responses to Nouride as JSON
```

Syntax check and copy to `home`:

```sh
python3 -m py_compile /home/moo/code/projects/google-mcp-proxy/http_server.py
cat /home/moo/code/projects/google-mcp-proxy/http_server.py | \
  ssh moo@home 'sudo -n tee /srv/google-mcp-proxy/http_server.py >/dev/null && sudo -n chmod 755 /srv/google-mcp-proxy/http_server.py'
```

### 2. Add the NixOS service module

Created `/root/home-nixos/hosts/home/google-mcp-proxy.nix` and imported it in `/root/home-nixos/hosts/home/configuration.nix`. The module also makes `nouride.service` want and start after `google-mcp-proxy.service`.

```nix
{ pkgs, ... }:
{
  systemd.services.google-mcp-proxy = {
    description = "Persistent HTTP MCP proxy for Google Workspace";
    wantedBy = [ "multi-user.target" ];
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    serviceConfig = {
      Type = "simple";
      User = "root";
      WorkingDirectory = "/srv/google-mcp-proxy";
      ExecStart = "${pkgs.python3}/bin/python3 /srv/google-mcp-proxy/http_server.py";
      Restart = "always";
      RestartSec = 3;
      UMask = "0077";
      StandardOutput = "journal";
      StandardError = "journal";
      SyslogIdentifier = "google-mcp-proxy";
    };
  };

  systemd.services.nouride = {
    wants = [ "google-mcp-proxy.service" ];
    after = [ "google-mcp-proxy.service" ];
  };
}
```

Nix flakes only see files tracked by Git. The first rebuild failed with:

```text
error: Path 'hosts/home/google-mcp-proxy.nix' in the repository "/root/home-nixos" is not tracked by Git.
```

Fix with intent-to-add before rebuilding:

```sh
ssh moo@home 'sudo -n git -C /root/home-nixos add -N hosts/home/google-mcp-proxy.nix hosts/home/configuration.nix'
ssh moo@home 'sudo -n nixos-rebuild switch --flake /root/home-nixos#home'
```

The rebuild restarted `nouride.service` because its unit dependencies changed. That doubled as a full Nouride restart test.

### 3. Migrate the six Nouride MCP entries

Back up the prior entries, then replace the stdio entries with HTTP URLs:

```sh
ssh moo@home 'sudo -n tar -czf /root/mcp-google-http-backup-20270101.tgz -C /srv/nouride/.nouride agents/mcp.toml agents/nourider/mcp.toml'

ssh moo@home 'for s in google-drive google-docs google-sheets google-slides google-calendar google-gmail; do
  sudo -n /srv/nouride/nouride mcp rm "$s" >/dev/null 2>&1 || true
  sudo -n /srv/nouride/nouride mcp add --name "$s" --url "http://127.0.0.1:8765/$s" --agent nourider
done'
```

Resulting config shape in `/srv/nouride/.nouride/agents/mcp.toml`:

```toml
[[servers]]
name = "google-drive"
transport = "streamable-http"
url = "http://127.0.0.1:8765/google-drive"
```

### 4. Apply the notification broken-pipe fix and boot ordering

During the first Nouride connection cycle, JSON-RPC notifications with no response body closed before the proxy's HTTP 202 reply, producing `BrokenPipeError` tracebacks. `send_json` and `send_empty` now catch `BrokenPipeError` and `ConnectionResetError`. The service was restarted after deploying that change:

```sh
ssh moo@home 'sudo -n systemctl restart google-mcp-proxy'
```

The NixOS module was rebuilt again with the Nouride ordering dependency. The change was committed in `/root/home-nixos` as `4ba8fbb nouride: add persistent HTTP Google Workspace MCP proxy`. The root shell had no GitHub HTTPS credentials, so the patch was applied to a fresh authenticated clone on the workstation and pushed to `txtsamu/home-nixos` `main` as `6cc125c`.

## Verification

### Systemd and health

```sh
ssh moo@home 'systemctl is-enabled google-mcp-proxy nouride; systemctl is-active google-mcp-proxy nouride'
ssh moo@home 'curl -sS http://127.0.0.1:8765/healthz'
```

Output:

```text
enabled
enabled
active
active
{"ok":true,"services":["google-calendar","google-docs","google-drive","google-gmail","google-sheets","google-slides"]}
```

### Nouride sees all six servers and tools

```sh
ssh moo@home 'sudo -n /srv/nouride/nouride mcp 2>&1 | grep -A2 -B1 "google-"'
```

Output after restart:

```text
  ● nourider · 3 tool(s) · 3 behind `use_tool`
google-drive · streamable-http · http://127.0.0.1:8765/google-drive
  ● nourider · 18 tool(s) · 18 behind `use_tool`
google-docs · streamable-http · http://127.0.0.1:8765/google-docs
  ● nourider · 2 tool(s) · 2 behind `use_tool`
google-sheets · streamable-http · http://127.0.0.1:8765/google-sheets
  ● nourider · 9 tool(s) · 9 behind `use_tool`
google-slides · streamable-http · http://127.0.0.1:8765/google-slides
  ● nourider · 4 tool(s) · 4 behind `use_tool`
google-calendar · streamable-http · http://127.0.0.1:8765/google-calendar
  ● nourider · 9 tool(s) · 9 behind `use_tool`
google-gmail · streamable-http · http://127.0.0.1:8765/google-gmail
  ● nourider · 30 tool(s) · 30 behind `use_tool`
```

No `bridge.py` processes were left under Nouride; only `http_server.py` remained:

```sh
ps -eo pid,ppid,etime,cmd | grep -E "bridge.py|http_server.py" | grep -v grep
```

### Live read-only Google API probes over HTTP

Each service was initialized and called through `http://127.0.0.1:8765` with read-only tools. Minimal results:

```text
google-drive ok 1
google-calendar ok 2
google-gmail ok 30
google-docs ok True
google-sheets ok True
google-slides ok True
```

Details:

- Drive `list_recent_files` returned a file.
- Docs `read_doc` returned content using a document ID found via Drive `search_files`.
- Sheets `get_spreadsheet` returned metadata using a spreadsheet ID found via Drive `search_files`.
- Slides `read_presentation` returned metadata using a presentation ID found via Drive `search_files`.
- Calendar `list_calendars` returned 2 calendars when called with `pageSize: 5`.
- Gmail `list_labels` returned 30 labels.

Calendar quirk: `list_calendars` with `pageSize: 1` returned only `nextPageToken`, while `pageSize: 5` returned the two calendars. That appears to be an upstream Google Calendar MCP response quirk, not a proxy failure.

### Forced access-token refresh test

To prove the HTTP service refreshes automatically, all six token files were backed up under `/root`, their `expires_at` fields were set to `0`, and each service was called through the proxy. The backup was restored only on failure and removed after success.

Output:

```text
google-drive tools=18 refreshed=True refresh_preserved=True
google-docs tools=2 refreshed=True refresh_preserved=True
google-sheets tools=9 refreshed=True refresh_preserved=True
google-slides tools=4 refreshed=True refresh_preserved=True
google-calendar tools=9 refreshed=True refresh_preserved=True
google-gmail tools=30 refreshed=True refresh_preserved=True
```

Proxy journal showed the six refreshes:

```text
[google-mcp-bridge] refreshed token for google-drive (expires_in=3599)
[google-mcp-bridge] refreshed token for google-docs (expires_in=3599)
[google-mcp-bridge] refreshed token for google-sheets (expires_in=3599)
[google-mcp-bridge] refreshed token for google-slides (expires_in=3599)
[google-mcp-bridge] refreshed token for google-calendar (expires_in=3599)
[google-mcp-bridge] refreshed token for google-gmail (expires_in=3599)
```

### Restart behavior observed

- A NixOS rebuild restarted `nouride.service` at 02:41:12 WIB; all six servers reconnected with the expected tool counts.
- Restarting `google-mcp-proxy.service` at 02:42 did not remove the servers from Nouride's list, and the HTTP server handled subsequent calls normally.
- After the broken-pipe fix, the new proxy start produced no traceback in the checked journal tail.

## Gotchas

- Google Cloud Personal mode OAuth does not create permanent access tokens. This design still refreshes hourly access tokens using the stored refresh tokens; it removes Nouride's stdio-per-service process layer, not the refresh-token credential.
- The local HTTP proxy has no client auth because it binds only to `127.0.0.1`. Do not expose port 8765 beyond loopback without adding authentication.
- Nix flakes ignore untracked files; use `git add -N <file>` before `nixos-rebuild switch` when adding a new module.
- NixOS rebuilds can restart Nouride when unit definitions change; verify `nouride mcp` afterward.
- The token directory `/srv/google-mcp-proxy` is root-only and not backed up by the current restic configuration. Losing it requires re-running `bootstrap.py start|finish <service>` with the same OAuth client.

## What was not verified

- No actual host reboot was performed. Boot persistence rests on both services being enabled and on the Nouride `wants`/`after` ordering, plus the Nouride restart test.
- No write operations were made to Drive, Docs, Sheets, Slides, Calendar, or Gmail during this deployment verification.
- No refresh-token revocation or `invalid_grant` recovery was tested.
- The Nouride web dashboard was not rechecked; verification used the `nouride` CLI, service logs, systemd state, and direct HTTP MCP calls.
- The `/root/home-nixos` checkout is based on a different local history than the current GitHub `main`; the equivalent patch was pushed in commit `6cc125c` from a fresh clone, not by pushing the `/root/home-nixos` branch directly.

## References

- [Configure the Google Workspace MCP servers](https://developers.google.com/workspace/guides/configure-mcp-servers)
- [Using OAuth 2.0 to Access Google APIs](https://developers.google.com/identity/protocols/oauth2)
- [Manage App Audience (Google Cloud help)](https://support.google.com/cloud/answer/15549945?hl=en)
- [Google Workspace MCP Server](https://github.com/taylorwilsdon/google_workspace_mcp)
- [Remote multi-user google-workspace-mcp](https://github.com/wirenboard/google-workspace-mcp/tree/main/)
- [Understanding Authorization in MCP](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/authorization)

## Related

- [[google-workspace-mcp-persistence-audit-2027-01-01]]
- [[nouride-google-mcp-refresh-token-bridge-2026-12-31]]
- [[google-workspace-mcp-oauth-nouride-2026-12-31]]
- [[nouride-erp-reimburse-automation-2026-12-30]]
