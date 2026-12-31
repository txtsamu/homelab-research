---
type: troubleshooting
tags: [nouride, google-workspace, google-sheets, google-drive, google-calendar, google-docs, google-slides, google-gmail, oauth, refresh-token, mcp, bridge, home]
created: 2026-12-31
last_verified: 2026-12-31
status: current
---

# Nouride Google MCP logins expire hourly, fixed with a local refresh-token bridge

## Overview

At `14:22:27 WIB`, Nouride warned that the `google-sheets` shared login stopped working. The sheet `Jadwal & Evaluasi — Januari 2027` had `Olahraga` and `Makan` tabs created, but the tabs were empty because the token expired mid-write.

Root cause: Nouride `0.8.73` (the newest build for this edition) does not ask Google for offline access during `nouride mcp login`. Its authorization URL has no `access_type=offline` and no `offline_access` scope, and its secret store has only an access token and client secret, no refresh token. Google therefore issues a token that expires after about 3,599 seconds and Nouride cannot renew it. This affected all six Google servers, not only Sheets.

Fix: replaced the six official HTTP MCP entries in Nouride with stdio entries that run a local Python bridge. The bridge forwards MCP JSON-RPC to the same official Google MCP endpoints and refreshes its own Google access token from a per-service refresh token stored in a root-only file.

Source kept on `fedora` at `~/code/projects/google-mcp-proxy/` (`bridge.py`, `bootstrap.py`). Deployed on `home` at `/srv/google-mcp-proxy/` with `client.json`, `tokens/`, and `pending/`.

## Time estimate

About 15 minutes for the full follow-up including diagnosis, six refresh-token bootstraps, rewiring and verification (estimate; not precisely timed). Measured markers:

- Sheets token expired at `14:21:55 WIB`; failure logged at `14:22:27 WIB`.
- Re-login of Sheets before the durable fix succeeded around `14:46 WIB`.
- Refresh-token bootstrap tokens written between `14:50` and `14:52 WIB`.
- Nouride rewire logs: `14:53:03` to `14:53:37 WIB`.
- Live verification through Nouride: 34.0 s + 3.5 s for the agent checks.

## Diagnosis

Commands used:

```bash
ssh moo@home 'sudo -n /srv/nouride/nouride mcp 2>&1 | grep -B1 -A2 -i google'
ssh moo@home 'sudo -n /srv/nouride/nouride logs -n 400 2>&1 | grep -i -E "google-sheets|login stopped|notify alert" | tail -20'
ssh moo@home 'sudo -n /srv/nouride/nouride logs --level warn -n 60 2>&1 | tail -20'
ssh moo@home 'date; sudo -n /srv/nouride/nouride version; sudo -n /srv/nouride/nouride update --check'
```

Evidence from logs and database:

```text
07:21:49 info  llm.spill spilled a large tool result {"tool":"google-sheets__get_spreadsheet", ...}
07:22:27 warn  mcp.login an MCP server's login stopped working: it needs a person to log in again {"holder":"shared","server":"google-sheets"}
07:22:27 warn  notify alert {"key":"mcp_login:shared:google-sheets", ...}
```

`mcp_oauth` rows in `/srv/nouride/.nouride/data/nouride.db` showed expiry timestamps about one hour after each login:

```text
google-drive    expires_at 2026-12-31 14:20:10
google-docs     expires_at 2026-12-31 14:21:04
google-sheets   expires_at 2026-12-31 14:21:55
google-slides   expires_at 2026-12-31 14:22:23
google-calendar expires_at 2026-12-31 14:22:51
google-gmail    expires_at 2026-12-31 14:35:25
```

The decrypted Nouride secret store held only `mcp-oauth-shared-google-<server>-access` (a raw Google access token string) and `...-client` (the OAuth client secret). There was no refresh token for any Google server. The temporary decrypted copy was deleted after inspection.

Nouride's own MCP authorization URL was captured during a dummy login attempt. It contained `response_type`, `client_id`, `redirect_uri`, `code_challenge`, `state`, `scope`, and `resource`, but no `access_type=offline` and no `offline_access` scope. Searching the binary for `offline_access` and `access_type` found those parameters only in unrelated provider code, not in the MCP OAuth builder. `nouride update --check` reported `0.8.73 is the newest release built for this edition`.

The other five servers still said `logged in` only because they had not been called after their own expiry. By the time the fix was deployed, all six had flipped to `needs login` and 0 tools.

## Fix: local refresh-token bridge

The bridge keeps the official Google MCP endpoints and tool schemas unchanged. Nouride sees six stdio MCP servers with the same names (`google-drive`, `google-docs`, `google-sheets`, `google-slides`, `google-calendar`, `google-gmail`), so tool names stay `google-<service>__<tool>`.

Files on `home`:

```text
/srv/google-mcp-proxy/              mode 700, root
  bridge.py                         stdio MCP proxy
  bootstrap.py                      one-time offline OAuth token capture
  client.json                       OAuth web client JSON from the Nouride secret store, mode 600
  tokens/<service>.json             access token, refresh token, expiry, resource, scope; mode 600
  pending/<service>.json            short-lived PKCE state/verifier during bootstrap
```

### 1. Put the OAuth client JSON and scripts in place

The OAuth client JSON was already in Nouride's secret store as `google_workspace_oauth_client_json`. Extract it into a root-only temp file only while setting up, write `client.json` from it, then delete the temp file:

```bash
ssh moo@home 'sudo -n /srv/nouride/nouride secret decrypt --out /tmp/gl/secrets.json'
# on home, as root: read google_workspace_oauth_client_json from /tmp/gl/secrets.json
# and write /srv/google-mcp-proxy/client.json with only the "web" object; mode 600
ssh moo@home 'sudo -n rm -rf /tmp/gl'
```

Scripts were tarred to `home` and extracted to `/srv/google-mcp-proxy/` with `bridge.py` and `bootstrap.py` mode 755. The proxy directory and token directories are `0700` root-owned; token files are `0600`.

### 2. Capture a refresh token for each service

`bootstrap.py` reads the exact scope string from the `mcp_oauth` row of the service in Nouride's database and builds a Google authorization URL with:

- `access_type=offline`
- `prompt=consent`
- PKCE S256 code challenge
- `resource=<official MCP endpoint for that service>`

Start the bootstrap for one service:

```bash
ssh moo@home 'sudo -n python3 /srv/google-mcp-proxy/bootstrap.py start google-sheets'
```

Open the printed URL with `browse navigate`, choose the Google account in the account chooser, tick `Select all` if checkboxes appear (they sometimes do not when all scopes were already granted), click `Continue`, then copy the callback URL from `browse eval 'location.href'`. Finish the exchange with the callback URL on stdin; never echo the code:

```bash
# on fedora, pipe the captured callback URL without printing it
python3 -c 'import json; print(json.load(open("/tmp/cb.json")))' | \
  ssh moo@home 'sudo -n python3 /srv/google-mcp-proxy/bootstrap.py finish google-sheets'
```

Expected output:

```text
saved token for google-sheets with refresh token (5 scopes)
```

All six services were bootstrapped this way:

```text
saved token for google-sheets with refresh token (5 scopes)
saved token for google-drive with refresh token (3 scopes)
saved token for google-docs with refresh token (5 scopes)
saved token for google-slides with refresh token (5 scopes)
saved token for google-calendar with refresh token (12 scopes)
saved token for google-gmail with refresh token (20 scopes)
```

### 3. Point Nouride at the bridge

Back up the MCP configuration first:

```bash
ssh moo@home 'sudo -n tar -czf /root/mcp-google-backup-20261231.tgz -C /srv/nouride/.nouride agents/mcp.toml agents/nourider/mcp.toml'
```

Replace each HTTP server with a stdio server that runs the bridge as root under Nouride. The CLI was used so Nouride updates its agent file and reconnects:

```bash
ssh moo@home 'for s in google-drive google-docs google-sheets google-slides google-calendar google-gmail; do
  sudo -n /srv/nouride/nouride mcp rm "$s"
  sudo -n /srv/nouride/nouride mcp add --name "$s" \
    --command /srv/nouride/.nouride/opt/python/bin/python3 \
    --arg /srv/google-mcp-proxy/bridge.py --arg "$s" \
    --agent nourider
done'
```

Nouride reconnected every MCP server during the rewire. No daemon restart was needed. `nouride mcp` then showed all six as stdio servers, each green with its normal tool count:

```text
google-sheets   · stdio · /srv/nouride/.nouride/opt/python/bin/python3   ● nourider · 9 tool(s)
google-drive    · stdio · /srv/nouride/.nouride/opt/python/bin/python3   ● nourider · 18 tool(s)
google-docs     · stdio · /srv/nouride/.nouride/opt/python/bin/python3   ● nourider · 2 tool(s)
google-slides   · stdio · /srv/nouride/.nouride/opt/python/bin/python3   ● nourider · 4 tool(s)
google-calendar · stdio · /srv/nouride/.nouride/opt/python/bin/python3   ● nourider · 9 tool(s)
google-gmail    · stdio · /srv/nouride/.nouride/opt/python/bin/python3   ● nourider · 30 tool(s)
```

### 4. How the bridge handles tokens

- On each MCP request, `bridge.py` reads `/srv/google-mcp-proxy/tokens/<service>.json`.
- If `expires_at` is in the past, it calls `https://oauth2.googleapis.com/token` with `grant_type=refresh_token`, the stored refresh token and the client id/secret from `client.json`, then atomically rewrites the token file.
- If Google returns HTTP 401 from the MCP endpoint, the bridge refreshes once and retries the request.
- It forwards JSON-RPC over stdio to the service's official MCP endpoint with the bearer token and translates `application/json` or `text/event-stream` responses back to newline-delimited JSON-RPC on stdout. Logs go to stderr only.

Simulated expiry test on `google-drive`:

```bash
# on home, set expires_at to 0 in /srv/google-mcp-proxy/tokens/google-drive.json
# then run bridge.py google-drive with an initialize + tools/call list_recent_files
```

Bridge stderr showed:

```text
[google-mcp-bridge] refreshed token for google-drive (expires_in=3599)
```

The call returned a successful `list_recent_files` result, and the token file's `expires_at` was about 3,537 seconds ahead with `refresh_token` still present. No token values were printed.

### 5. Verify through Nouride

A read-only `nouride chat nourider` run asked the agent to call all six services and report only success/failure and counts. It returned:

```text
- google-drive: success, 2 recent files, 3 search results
- google-calendar: success, 2 events, 2 calendars
- google-gmail: success, 30 labels, 1 thread
- google-docs: success, 1 document
- google-sheets: success, 1 spreadsheet, 5 tabs
- google-slides: success, 1 presentation
```

The spreadsheet had five tabs (`Harian`, `Mingguan`, `Template`, `Olahraga`, `Makan`). The `Olahraga` and `Makan` tabs still existed with no content from the earlier interrupted write. No write calls were made during verification.

## Gotchas

- **Nouride 0.8.73's own `mcp login` will keep expiring hourly for Google.** Do not re-add the six Google servers as `--url https://...mcp.googleapis.com/mcp/v1` with `nouride mcp login`; use the stdio bridge entries. Keep the old `mcp-oauth-shared-google-*` secrets only if you need a fallback; they are no longer used by the bridge.
- **Stale `mcp_oauth` rows remain in `nouride.db`.** They are harmless now but still show the old scope strings; `bootstrap.py` reads the scope from them once. Do not delete them before bootstrapping new services.
- **`/srv/google-mcp-proxy` is root-only and outside Nouride's restic backup path.** Token files are plaintext mode 600; `client.json` holds the OAuth client secret. If the directory is lost, rerun `bootstrap.py start|finish` for each service (browser consent required). Never copy `tokens/` or `client.json` into git or a note.
- **`nouride secret decrypt` writes every Nouride secret to one plaintext file.** Use a root-only temporary path, extract only what is needed, and delete it immediately.
- **The OAuth consent screen may skip checkboxes when scopes were already granted.** If checkboxes appear, click `Select all` before `Continue`. The callback page on the Nouride dashboard is expected to say the login did not finish there; only the callback URL matters to `bootstrap.py finish`.
- **Bridge lifetime is tied to Nouride.** The bridge processes are Nouride stdio children; a Nouride restart or MCP reload respawns them and they reuse the token files. A host reboot also restarts Nouride and respawns them.
- **Tool names and schemas are unchanged.** Because the bridge forwards to the official Google MCP servers, existing agent knowledge of `google-drive__*`, `google-sheets__*`, etc. still applies.
- **Existing sheet content was not repaired.** The `Olahraga` and `Makan` tabs created before expiry were still empty when checked; the next agent run can write into them now that Sheets is working again.

## What was not verified

- No write operations were tested through the bridge (the earlier sheet write was the interrupted one; only read-only calls were verified). Scopes include write access.
- No real one-hour wait or host reboot was performed; refresh was verified by forcing `expires_at=0` and calling the bridge directly.
- Nouride was not restarted after the config change; only the live reconnect triggered by `nouride mcp rm/add` was verified.
- The bridge was tested sequentially on JSON-RPC requests; parallel tool calls are handled one after another over stdio, not concurrently.
- Older `mcp_oauth` rows and old `mcp-oauth-shared-google-*` secrets were left in place and not cleaned up.

## References

- [Using OAuth 2.0 to Access Google APIs](https://developers.google.com/identity/protocols/oauth2)
- [MCP OAuth never requests access_type=offline issue (oh-my-pi #12438)](https://github.com/can1357/oh-my-pi/issues/12438)
- [Open WebUI MCP OAuth offline access issue (#28319)](https://github.com/open-webui/open-webui/issues/28319)
- [Debugging Claude Code and Google MCP Quirks](https://dev.to/gde/debugging-claude-code-and-google-mcp-quirks-8bd)
- [Configure the Google Workspace MCP servers](https://developers.google.com/workspace/guides/configure-mcp-servers)
- Related notes: [[google-workspace-mcp-oauth-nouride-2026-12-31]], [[nouride-erp-reimburse-automation-2026-12-30]]
