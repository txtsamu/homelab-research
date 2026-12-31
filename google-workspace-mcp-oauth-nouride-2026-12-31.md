---
type: how-to
tags: [nouride, google-workspace, google-drive, google-calendar, google-docs, google-sheets, google-slides, google-gmail, oauth, mcp, opencode-browse, browse, home]
created: 2026-12-31
last_verified: 2026-12-31
status: current
---

# Connect a Google account to Nouride with Google's Workspace MCP servers

> Update (2026-12-31): the remote HTTP logins described below expired after about one hour because Nouride 0.8.73's MCP login does not request Google offline access. The current setup uses a local refresh-token stdio bridge; see [[nouride-google-mcp-refresh-token-bridge-2026-12-31]] for the diagnosis, bridge commands, and current Nouride server entries. The OAuth client creation and initial remote setup below remain the record for how the Google Cloud client was made.

Request: create a Google OAuth client with OpenCode browser use (`browse`) and connect the user's personal Google account to Nouride on `home` so the `nourider` agent can manage Google Drive, Calendar, Docs, Sheets and Slides. On follow-up ("why gmail not connected?") Gmail was added through its own Workspace MCP server as well.

Nouride v0.8.73 has no native Google connector. Its supported path is remote MCP servers with OAuth, so this uses Google's generally available Workspace MCP servers (`drive`, `docs`, `sheets`, `slides`, `calendar`, plus `gmail` after the follow-up) with one Personal-mode Web application OAuth client and Nouride's shared library login.

## Time estimate

About 10 minutes of wall clock from opening the Google Cloud page to finishing the live tool checks (estimate; the browser work was not individually timed). Measured markers:

- Personal-mode project + OAuth client creation: the created dialog showed `December 31, 2026, 1:17:31 PM GMT+7`.
- Five MCP logins: roughly one minute each including browser sign-in and consent (from Nouride log timestamps `13:19` to `13:22 WIB` for all five; seed the long part as an estimate).
- Verification chats through Nouride: 27.3 s for Drive + Calendar, 26.4 s for Docs + Sheets + Slides.

No long builds or restarts were involved.

## What was created

- Google Cloud project: `personal-mode-app` (auto-created by Personal mode onboarding).
- OAuth client: `Nouride Workspace MCP`, application type **Web application**, with **Use this client for an AI-powered agent** enabled and the Google API Services User Data Policy accepted.
- Authorized redirect URI: the exact callback URL printed by `nouride mcp login` (it is `<NOURIDE_DASHBOARD_HOST>/dashboard/oauth/mcp/callback`; copy it from the generated auth URL instead of typing it by hand).
- Downloadable client JSON is stored in Nouride's encrypted secret store as `google_workspace_oauth_client_json`; the plaintext JSON and temporary login files were removed.
- Nouride MCP servers, all enabled for agent `nourider` and logged in under the shared library login:
  - `google-drive` — `https://drivemcp.googleapis.com/mcp/v1` (18 tools)
  - `google-docs` — `https://docsmcp.googleapis.com/mcp/v1` (2 tools)
  - `google-sheets` — `https://sheetsmcp.googleapis.com/mcp/v1` (9 tools)
  - `google-slides` — `https://slidesmcp.googleapis.com/mcp/v1` (4 tools)
  - `google-calendar` — `https://calendarmcp.googleapis.com/mcp/v1` (9 tools)
  - `google-gmail` — `https://gmailmcp.googleapis.com/mcp/v1` (30 tools; added after the follow-up question)

Nouride stores each server's OAuth client and access/refresh tokens in its secret store as `mcp-oauth-shared-google-<server>-client` and `mcp-oauth-shared-google-<server>-access`. Its metadata rows are in the `mcp_oauth` table of `/srv/nouride/.nouride/data/nouride.db`.

## Steps

### 1. Create the Web application OAuth client in Personal mode

Open the Personal mode onboarding page in the user's browser, signed in to the intended Google account:

```text
https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp&clientType=web&isAgent=true
```

With `browse`, the flow was:

1. `browse navigate` to the URL above with `--group google-mcp --keepOpen --waitUntil settle`.
2. If the console lands on the wrong Google account, use the account switcher or add `&authuser=1` (the index of the intended account) to the URL. The wrong account was redirected to `/enable-mfa`; the intended account loaded the Personal mode page.
3. `Select Project` -> `Create a new project` (`personal-mode-app` is created automatically).
4. `Application type`: leave **Web application**; keep **Use this client for an AI-powered agent** checked.
5. `Name`: `Nouride Workspace MCP`.
6. Under `Authorized redirect URIs`, click `Add URI` and paste the exact callback URL Nouride prints during `mcp login`.
7. Check `I agree to the Google API Services: User Data Policy` and click `Continue`.
8. Wait for the `OAuth client created` dialog; click `Download JSON`. In Brave the file appeared only as a Chromium temp download (`.org.chromium.Chromium.*` in `~/data/Downloads`), so it was moved to a `0600` file before use.
9. Import the JSON into Nouride's secret store without printing it:

```bash
cat /path/to/google-workspace-oauth-client.json | \
  ssh moo@home 'sudo -n /srv/nouride/nouride secret import - --stdin --as file --name google-workspace-oauth-client.json --yes'
```

This stored it as `google_workspace_oauth_client_json`.

### 2. Register the five remote MCP servers in Nouride

```bash
ssh moo@home 'for pair in \
  "google-drive https://drivemcp.googleapis.com/mcp/v1" \
  "google-docs https://docsmcp.googleapis.com/mcp/v1" \
  "google-sheets https://sheetsmcp.googleapis.com/mcp/v1" \
  "google-slides https://slidesmcp.googleapis.com/mcp/v1" \
  "google-calendar https://calendarmcp.googleapis.com/mcp/v1" \
  "google-gmail https://gmailmcp.googleapis.com/mcp/v1"; do
    set -- $pair
    sudo -n /srv/nouride/nouride mcp add --name "$1" --url "$2" --agent nourider
  done'
```

The command prints `saved <name> (streamable-http) to the library, on for nourider: applied`. The servers appear in `nouride mcp` and `nouride mcp tools <name> --agent nourider`.

### 3. Log each server in with the shared OAuth client

The CLI is interactive: it asks for the client secret, prints a Google authorization URL, then asks for the address the browser landed on. It reads from stdin, so a FIFO-driven wrapper was used to keep the login process alive across separate SSH calls:

```bash
# on home, as root, per server name
json=/root/google-workspace-oauth-client.json   # temporary 0600 copy of the downloaded JSON
server=google-drive
cid=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["web"]["client_id"])' "$json")
sec=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["web"]["client_secret"])' "$json")
mkfifo -m 600 "/tmp/gl/$server.in"
nohup sleep 7200 > "/tmp/gl/$server.in" 2>/dev/null &
nohup /srv/nouride/nouride mcp login --server "$server" --client-id "$cid" \
  < "/tmp/gl/$server.in" > "/tmp/gl/$server.out" 2>&1 &
printf '%s\n' "$sec" > "/tmp/gl/$server.in"
```

The secret is read from the JSON file directly and never placed on the command line. For each server:

1. Read the `https://accounts.google.com/...` URL from `/tmp/gl/<server>.out`.
2. Open it with `browse navigate` in a tab.
3. Pick the intended Google account in the account chooser.
4. On the consent screen, tick **Select all** (Google leaves every scope checkbox unchecked by default), then click **Continue**.
5. Read the callback URL from `browse eval 'location.href'`; it starts with the Nouride dashboard callback and contains `code=...`.
6. Write that URL into the login process's FIFO:

```bash
# on fedora, pipe the callback URL without echoing it
python3 -c 'import json; print(json.load(open("/tmp/cb.json")))' | \
  ssh moo@home 'sudo -n tee /tmp/gl/google-drive.in >/dev/null'
```

7. Confirm the output ends with `✓ <server> is logged in for the library` and repeat for `google-docs`, `google-sheets`, `google-slides`, `google-calendar`, `google-gmail`.

For a later login after the temporary `/root` JSON was deleted, reconstruct the client credentials from the Nouride secret store into a root-only temp file, read `client_id` and `client_secret` from `google_workspace_oauth_client_json` inside the script (never print them), and delete the temp file afterward:

```bash
ssh moo@home 'sudo -n /srv/nouride/nouride secret decrypt --out /tmp/gl/secrets.json'
```

The Gmail consent screen (follow-up) requested 21 scopes covering Gmail read, send, drafts, labels, filters, settings and permanent delete. All were ticked via `Select all`; the Google consent checkboxes again started unchecked. The Gmail MCP service was already enabled by the project's Personal mode setup.

Nouride reconnects the MCP servers automatically after login; no daemon restart was needed.

### 4. Verify live access

Check server state and tool lists:

```bash
ssh moo@home 'sudo -n /srv/nouride/nouride mcp | grep -A1 -i google'
ssh moo@home 'for s in google-drive google-docs google-sheets google-slides google-calendar; do
  echo "==== $s"; sudo -n /srv/nouride/nouride mcp tools "$s" --agent nourider | head -15; done'
```

Then run two read-only Nouride agent chats. The first asked the agent to use the Drive and Calendar tools; the second asked it to search Drive for one Doc, one Sheet and one Slides file and call `read_doc`, `get_spreadsheet` and `read_presentation` on them. Results are summarized below.

A tool response in `nouride chat` looks like:

```text
▸ google-drive__list_recent_files {"pageSize":3,"orderBy":"recency","excludeContentSnippets":true}
· google-drive__list_recent_files ok · 526ms
▸ google-calendar__list_events {"pageSize":2,"orderBy":"startTime"}
· google-calendar__list_events ok · 341ms
```

### 5. Clean up and store the client secret

- Close the browser tabs opened for this task (`browse tabs close --group google-mcp`).
- Delete the temporary `/tmp/gl` FIFOs/logs and the temporary plaintext JSON copy on `home` and `fedora`.
- Keep the downloaded JSON only in the Nouride secret store (`google_workspace_oauth_client_json`). To add another Google Workspace MCP server later, reuse the same client: register it with `nouride mcp add`, then run `nouride mcp login --server <name> --client-id <client_id>` with the secret from that stored JSON. The same Web application client works for Gmail, Tasks, Chat and People too, provided those MCP services were enabled on the project. Gmail was added this way on the follow-up.

## Verification summary

| Check | Result |
|---|---|
| Google OAuth client created in Personal mode | `OAuth client created` dialog; Web application; AI-powered agent setting checked |
| OAuth redirect URI | Matches the exact callback printed by `nouride mcp login` |
| `nouride mcp` after logins | All five Google servers show `logged in` and a `nourider` tool list |
| Live Drive + Calendar read | Succeeded: `list_recent_files` (3 files) and `list_events` (events returned) |
| Live Docs read | Succeeded: `read_doc` returned the document content |
| Live Sheets read | Succeeded: `get_spreadsheet` returned the spreadsheet and both sheets |
| Live Slides read | Succeeded: `read_presentation` returned title and three slides |
| Live Gmail read (follow-up) | `list_labels` returned 30 labels and `search_threads` (`in:inbox`, pageSize 1) returned one thread |
| Server logs | `mcp server connected` and `mcp server ready` for all five Google servers, no errors in the checked tail |
| Plaintext client JSON removed | Removed from `home` and `fedora`; encrypted copy remains in Nouride's secret store |

## Gotchas

- **Nouride's redirect URI is on the daemon's public dashboard URL, not localhost.** Run `nouride mcp login` once (or inspect the printed auth URL) to get the exact `redirect_uri` before creating the client; add that exact URI as the Authorized redirect URI. A Desktop app client will not work for Google's Workspace MCP servers.
- **Google requires `Use this client for an AI-powered agent`.** It is checked by default in Personal mode onboarding; keep it checked. The client also needs the Google API Services User Data Policy checkbox accepted.
- **Consent checkboxes start unchecked.** Every login showed `select all` unchecked; the script had to tick it before `Continue`. Skipping this leaves the app with no scopes.
- **Account chooser appears on every login.** The Brave profile has several Google accounts. The Cloud Console's first tab opened the wrong account and landed on `/enable-mfa`; adding `&authuser=1` selected the intended account. For OAuth consent, explicitly click the intended account in the account chooser.
- **The `mcp login` command reads from stdin and waits for the callback URL.** Over SSH, run it with a FIFO or another persistent stdin; it prints the auth URL and then blocks on `Paste the address the browser landed on:`. Do not pass the client secret as a CLI argument.
- **The browser download may be left under a Chromium temp name.** In Brave the JSON appeared as `~/data/Downloads/.org.chromium.Chromium.*`; check for the JSON content rather than only `client_secret*.json`.
- **The Nouride secret import flattens the name.** Importing `google-workspace-oauth-client.json` created the secret `google_workspace_oauth_client_json` (underscores).
- **The servers register without login during `mcp add`.** They can show tool counts before being logged in; only `nouride mcp` shows the `· logged in` marker, and tool calls fail until login completes for that specific server.
- **Old plaintext copies are unnecessary.** Nouride already stores per-server client and access secrets; the original JSON in its secret store is only for future re-login or adding more Google MCP servers.

## What was not verified

- Write operations (create/update/delete/share) on Drive, Docs, Sheets, Slides, Calendar and Gmail were not exercised; only read-only calls were run. The granted scopes include write and send/delete access.
- Tasks, Chat and People MCP servers were not registered or logged in.
- Gmail was not included in the first pass because the initial request named Drive, Calendar, Sheets, Docs and Slides and said "etc."; it is a separate MCP server and was added only after the follow-up question. Its full write/send scopes were granted but only label and inbox reads were verified.
- Token refresh after the one-hour access-token expiry was not waited out; the logged-in sessions were verified within the same session.
- Nouride dashboard's own OAuth callback page was not inspected; the CLI login flow only used the callback URL text.

## References

- [Configure the Google Workspace MCP servers](https://developers.google.com/workspace/guides/configure-mcp-servers)
- [Set up with an AI agent (Google Workspace MCP servers)](https://developers.google.com/workspace/guides/workspace-mcp-agent-setup.md.txt)
- [Configure the Google Drive MCP server](https://developers.google.com/workspace/drive/api/guides/configure-mcp-server)
- [Manage OAuth clients (Google Cloud console help)](https://support.google.com/cloud/answer/15549257?hl=en)
- Related notes: [[nouride-erp-reimburse-automation-2026-12-30]], [[hermes-nouride-opencode-vercel-ai-gateway-deepseek-flash-2026-12-28]]
