---
type: investigation
tags: [nouride, google-workspace, google-drive, google-docs, google-sheets, google-slides, google-calendar, google-gmail, oauth, refresh-token, mcp, persistence, google-cloud, home]
created: 2027-01-01
last_verified: 2027-01-01
status: current
---

# Google Workspace MCP persistence audit: Personal mode OAuth plus refresh-token bridge

## Request

The user reported that all Google MCP servers appeared offline and asked how to make them persistent, suggesting a fresh Google Cloud console setup. The six Google servers were previously connected to Nouride on `home` through a local refresh-token bridge, described in [[nouride-google-mcp-refresh-token-bridge-2026-12-31]] and [[google-workspace-mcp-oauth-nouride-2026-12-31]].

## Time estimate

About 5 minutes of wall clock for the read-only audit, token-refresh probes, Google Cloud console check, and web research (estimate; not precisely timed).

## Diagnosis

### Nouride and bridge state

```sh
ssh moo@home ' sudo -n /srv/nouride/nouride mcp 2>&1 | grep -B1 -A2 -i google'
```

Result: all six servers showed green connected stdio entries with tool counts: `google-drive` 18, `google-docs` 2, `google-sheets` 9, `google-slides` 4, `google-calendar` 9, `google-gmail` 30.

The access-token expiry check showed all six tokens expired, but every token file had a refresh token:

```text
google-calendar.json has_refresh=True expired=True resource=https://calendarmcp.googleapis.com/mcp/v1
google-docs.json     has_refresh=True expired=True resource=https://docsmcp.googleapis.com/mcp/v1
google-drive.json    has_refresh=True expired=True resource=https://drivemcp.googleapis.com/mcp/v1
google-gmail.json    has_refresh=True expired=True resource=https://gmailmcp.googleapis.com/mcp/v1
google-sheets.json   has_refresh=True expired=True resource=https://sheetsmcp.googleapis.com/mcp/v1
google-slides.json   has_refresh=True expired=True resource=https://slidesmcp.googleapis.com/mcp/v1
```

Nouride logs after the bridge deployment showed repeated `mcp server connected` and `mcp server ready` entries for all six Google servers, with no bridge or `invalid_grant` errors in the checked recent tail.

### Live bridge probe

A direct initialize request was sent to each stdio bridge. The probe did not print token values:

```sh
ssh moo@home "sudo -n python3 /srv/google-mcp-proxy/bridge.py google-drive <<'EOF'
{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":{\"protocolVersion\":\"2025-06-18\",\"capabilities\":{},\"clientInfo\":{\"name\":\"probe\",\"version\":\"0.1\"}}}
EOF"
```

Drive was also tested with a read-only `list_recent_files` call. Results:

- All six upstream MCP endpoints returned a successful `initialize` response with `serverInfo`.
- Five services refreshed their access token during the probe (`google-docs`, `google-sheets`, `google-slides`, `google-calendar`, `google-gmail`); `google-drive` had refreshed on the preceding call.
- After the probe, all six token files had `expires_at` about 57 minutes in the future, refresh tokens still present, and `updated_at` around `2026-12-31T19:16Z` to `19:17Z`.
- The Drive call returned a recent spreadsheet file, confirming live API access.

### Systemd persistence

```sh
ssh moo@home 'systemctl show nouride -p ActiveState -p UnitFileState -p Restart -p RestartUSec'
```

Result:

```text
ActiveState=active
UnitFileState=enabled
Restart=always
RestartUSec=5s
```

The six `bridge.py` processes are stdio children of the systemd-managed Nouride service. Nouride restarts them after a service restart, and the bridge reuses the root-only token files in `/srv/google-mcp-proxy/tokens/`.

### Google Cloud console check

Opened the Google Auth Platform for the project created in the previous session (display name `personal-mode-app`), using `&authuser=1` on the browser tab because the first signed-in account was blocked by the MFA gate. The Audience page showed:

```text
User type
Personal
This app is created for personal use. A personal mode app is only available to the original creator and does not require verification.
```

The OAuth client JSON on `home` confirms the redirect URI is the Nouride dashboard callback. No client secrets or tokens were printed.

## Internet research findings

Google's official documentation clarifies the persistence layers:

1. **Google Workspace MCP servers are remote Google-hosted Streamable HTTP services.** Registering `https://<service>mcp.googleapis.com/mcp/v1` does not require running a persistent server locally. The local bridge only supplies OAuth access tokens and translates remote Streamable HTTP responses to stdio for Nouride.
2. **Access tokens expire hourly by design.** A Web application OAuth client needs offline access (`access_type=offline` or `offline_access`) and stored refresh token to avoid hourly sign-in. The bridge already requests offline access and refreshes automatically.
3. **Testing status External apps have a 7-day refresh-token limit.** Google explicitly says a project with External user type and publishing status `Testing` gets refresh tokens expiring after 7 days. That is the usual reason MCP automation goes offline weekly.
4. **Personal mode is exempt from that 7-day limit.** Google documentation says Personal mode apps do not require verification, are limited to the single creator account, are not subject to the OAuth user cap or 7-day test-user token expiration, and cannot be converted to External or Internal later. The existing `personal-mode-app` project is already configured this way.
5. **Creating another Google Cloud OAuth client is not the missing persistence step.** It would only require repeating consent and replacing the existing client. Publishing an External app or moving to production would expose a public app and add verification requirements without improving a single-user local setup. A service account is also not a substitute for personal Gmail/Drive user data because it would not have access without separate delegation or sharing.

## Recommendation

> Follow-up on 2027-01-01: the user chose the persistent remote MCP server option. The bridge logic now also runs behind a standalone systemd HTTP front end on `127.0.0.1:8765`, and Nouride connects over Streamable HTTP. See [[nouride-google-mcp-persistent-http-server-2027-01-01]]. The OAuth client, Personal mode setting, and refresh tokens remain the same.

Keep the existing Personal mode OAuth client and refresh-token bridge. The current design is already persistent across token expiry, Nouride restarts, host reboot, and normal access-token rotation. Do not create a duplicate OAuth client or switch the project to External Testing.

Optional hardening if a truly hands-off setup is wanted later:

- Add a small systemd timer that runs a read-only `initialize` probe against each bridge once a week, refreshing tokens proactively and surfacing failures before an agent needs them.
- Include `/srv/google-mcp-proxy` in an encrypted backup or a documented re-bootstrap runbook. The directory is root-only and outside the current restic backup path, so losing it means rerunning `bootstrap.py start|finish` for each service.
- If a refresh token is ever revoked or invalidated, rerun `bootstrap.py start <service>` and `bootstrap.py finish <service>` with the same `client.json`; no new Google Cloud project or OAuth client is needed.
- The bridge is tied to Nouride's lifecycle. That is fine for the current deployment because `nouride.service` is enabled and restarts on failure; a separate HTTP daemon would only be worth it if other MCP clients also need the same Google bridge.

If the Nouride dashboard still visually shows the Google servers as offline while `nouride mcp` stays green and direct probes succeed, treat that as a stale UI/status display first and refresh or restart the Nouride service before changing Google Cloud settings.

## What was not verified

- The exact source of the web UI "offline" indicator was not inspected; only CLI state, logs, token files, and direct bridge/API calls were checked.
- No seven-day wait or host reboot test was performed.
- No write operations were made to Google Drive, Docs, Sheets, Slides, Calendar, or Gmail during this audit.
- The optional weekly systemd timer and encrypted backup for the bridge directory were not implemented.

## References

- [Using OAuth 2.0 to Access Google APIs](https://developers.google.com/identity/protocols/oauth2)
- [Configure the Google Workspace MCP servers](https://developers.google.com/workspace/guides/configure-mcp-servers)
- [Manage App Audience (Google Cloud help)](https://support.google.com/cloud/answer/15549945?hl=en)
- [Get started with the Google Auth Platform](https://support.google.com/cloud/answer/15544987?hl=en)
- [OAuth app state overview](https://developers.google.com/identity/protocols/oauth2/production-readiness/overview)
- [Manage OAuth Clients](https://support.google.com/cloud/answer/15549257?hl=en)

## Related

- [[nouride-google-mcp-persistent-http-server-2027-01-01]]
- [[nouride-google-mcp-refresh-token-bridge-2026-12-31]]
- [[google-workspace-mcp-oauth-nouride-2026-12-31]]
- [[nouride-erp-reimburse-automation-2026-12-30]]
