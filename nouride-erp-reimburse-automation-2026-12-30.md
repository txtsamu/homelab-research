---
type: how-to
tags: [nouride, erp-reimburse, reimbursement, automation, odoo, sharepoint, cron, browse, cookies, fedora, home]
created: 2026-12-30
last_verified: 2026-12-30
status: current
---

# Nouride automation for monthly ERP reimbursements

## Overview

The `erp-reimburse` CLI already parsed the SharePoint schedule and filed the two ERP records. This work added scheduled Nouride automation around it:

- **Weekly schedule check**: job `erp-reimburse-schedule-weekly` (`cron_89df2bb617be41fa98b0`), Monday `04:15 Asia/Jakarta`, fetches the latest workbook, refreshes browser sessions, writes per-month JSON snapshots, and reports to the Nouride Telegram chat only when a snapshot changes or the run fails.
- **Monthly submission**: job `erp-reimburse-monthly-submit` (`cron_c1998ab7d5ab40c2b91a`), `04:00 Asia/Jakarta` on days `28-31`, runs the runner in `submit` mode. The runner is a no-op on every day except the last calendar day of the month, and only in the configured `schedule_year` (2027).
- The schedule config on both `fedora` and `home` now points to the new 2027 workbook link. The share link itself is intentionally not copied here; it lives in the 0600 config files.

Decision for "end of month at 04:00": **last calendar day of the month at 04:00 WIB**. The first live run will be `2027-01-31 04:00 WIB`, processing the January 2027 schedule into the February 2027 ERP period. The December 2026 period was already filed manually as records `#52929` / `#52930`, so `schedule_year: 2027` makes the December 2026 run a safe no-op.

## Time estimate

Total session work: about 40 minutes (estimate; not precisely timed). Measured command times:

- Weekly runner check through Nouride: 2 s with cached browser cookies, 9-10 s including browser/session refresh.
- Monthly submit runner no-op through Nouride: 0 s.
- Unit test suite: 1.5 s.
- No single deployment or verification command took over a minute.

## What changed

Public repo `https://github.com/txtsamu/erp-reimburse`, commit `83fe1e9`:

- `erp_reimburse.py`: parse keeps `day_values`; new `--require-complete` fails if any day of the schedule month is blank.
- `automation/erp_reimburse_runner.py`: Nouride-friendly `check` and `submit` modes.
- `tools/export_brave_cookies.py`: exports matching hosts from Brave's Cookies SQLite DB via `secret-tool` and PyCryptodome AES to stdout as Netscape format.
- `tools/refresh_browser_sessions.py`: drives the `browse` CLI to refresh the ERP/SharePoint sessions, starting Brave minimized if the paired browser is not connected.
- Tests, README, AGENTS.md, and skill updated; repo still has no company name (`git grep -in btech` clean) and no credentials.

## Steps

### 1. Update local URL configs

On `fedora`, update `~/.config/erp-reimburse/config.json` (`sp_url`, `odoo_url`, `employee_name`) and keep mode 600. On `home`, create the Nouride config `/srv/nouride/.nouride/workspace/shared/erp-reimburse/config.json` with the extra fields:

```json
{
  "sp_url": "<2027 workbook share link>",
  "odoo_url": "<ERP base URL>",
  "employee_name": "Tassamu Akhsan Nugroho",
  "schedule_year": 2027,
  "remote_host": "moo@fedora",
  "remote_cookie_helper": "/home/moo/code/projects/erp-reimburse/tools/export_brave_cookies.py",
  "remote_refresh_helper": "/home/moo/code/projects/erp-reimburse/tools/refresh_browser_sessions.py"
}
```

```bash
ssh moo@home 'sudo -n chmod 600 /srv/nouride/.nouride/workspace/shared/erp-reimburse/config.json'
```

### 2. Add helper scripts and runner

`export_brave_cookies.py` reads the keyring secret (`secret-tool lookup application brave`), decrypts Brave's `encrypted_value` blobs with `PBKDF2(secret, b"saltysalt", 16, count=1)` and AES-CBC with a 16-space IV, handles the optional 32-byte SHA-256 host prefix, and writes Netscape cookie lines to stdout. Never log its output.

`refresh_browser_sessions.py` checks `browse status --json`; if disconnected, it launches `brave-browser --no-first-run --start-minimized` with `DISPLAY=:1`, `WAYLAND_DISPLAY=wayland-1`, `XDG_RUNTIME_DIR=/run/user/1000`, and waits for the extension to reconnect. For ERP it opens the ERP URL, clicks "Login with Microsoft" when on the login page, verifies the redirect ends on the ERP host, then closes the tab. For SharePoint it opens the workbook URL and fails if redirected to Microsoft sign-in. It closes every tab it opens.

`erp_reimburse_runner.py`:

- `check`: refresh sessions, export cookies to a `0600` temp file, download workbook, parse each monthly sheet for the employee, write `<snapshot-dir>/<YYYY-MM>.json` with a digest, unlink the temp file in `finally`, print only changed summaries.
- `submit`: return 0 silently unless today is the last day of the month and `schedule_year` matches; refresh sessions, export cookies, run the CLI with `--submit --require-complete --json --month YYYY-MM --date YYYY-MM-DD`, unlink the cookie file, and print created IDs or return the tool's error.

### 3. Deploy to home and Nouride Python env

```bash
cd ~/code/projects/erp-reimburse
python3 -m py_compile erp_reimburse.py automation/erp_reimburse_runner.py tools/export_brave_cookies.py tools/refresh_browser_sessions.py
tar -cf /tmp/erp-tools-deploy.tar erp_reimburse.py automation/erp_reimburse_runner.py
cat /tmp/erp-tools-deploy.tar | ssh moo@home 'cat > /tmp/erp-tools-deploy.tar'
ssh moo@home 'rm -rf /tmp/erp-tools-deploy && mkdir /tmp/erp-tools-deploy && tar -xf /tmp/erp-tools-deploy.tar -C /tmp/erp-tools-deploy && sudo -n install -m 755 /tmp/erp-tools-deploy/erp_reimburse.py /srv/nouride/.nouride/workspace/shared/scripts/erp-reimburse/erp_reimburse.py && sudo -n install -m 755 /tmp/erp-tools-deploy/automation/erp_reimburse_runner.py /srv/nouride/.nouride/workspace/shared/scripts/erp-reimburse/erp_reimburse_runner.py && rm -rf /tmp/erp-tools-deploy /tmp/erp-tools-deploy.tar'
ssh moo@home 'sudo -n /srv/nouride/.nouride/opt/python/bin/pip install -q requests && sudo -n /srv/nouride/.nouride/opt/python/bin/python3 -c "import requests; print(requests.__version__)"'
```

Result: `requests 2.34.2` installed in Nouride's Python. Nouride's service runs as root with `HOME=/srv/nouride/.nouride/home`; that root account can SSH to `moo@fedora` with `BatchMode=yes`.

### 4. Verify weekly check manually and through Nouride

Manual run from `home`:

```bash
ssh moo@home 'sudo -n env HOME=/srv/nouride/.nouride/home PATH=/srv/nouride/.nouride/opt/python/bin:/srv/nouride/.nouride/bin:/usr/bin:/bin python3 /srv/nouride/.nouride/workspace/shared/scripts/erp-reimburse/erp_reimburse_runner.py check --config /srv/nouride/.nouride/workspace/shared/erp-reimburse/config.json'
```

Observed output:

```text
Schedule updated for 2027-01 (sheet Januari): Transportasi WFO 8 day(s), Meal Allowance 4 day(s), last filled day 14, 17 blank day(s).
```

The snapshot written to `/srv/nouride/.nouride/workspace/shared/erp-reimburse/snapshots/2027-01.json` contains `wfo_days: 8`, `meal_days: 4`, `last_filled_day: 14`, and `blank_days: [15..31]`.

### 5. Register Nouride cron jobs

```bash
ssh moo@home 'sudo -n /srv/nouride/nouride cron add --name "erp-reimburse-schedule-weekly" --cron "15 4 * * 1" --tz Asia/Jakarta --gateway telegram:nourider --chat <chat-id> --agent nourider --command "python3 /srv/nouride/.nouride/workspace/shared/scripts/erp-reimburse/erp_reimburse_runner.py check --config /srv/nouride/.nouride/workspace/shared/erp-reimburse/config.json"'
ssh moo@home 'sudo -n /srv/nouride/nouride cron add --name "erp-reimburse-monthly-submit" --cron "0 4 28-31 * *" --tz Asia/Jakarta --gateway telegram:nourider --chat <chat-id> --agent nourider --command "python3 /srv/nouride/.nouride/workspace/shared/scripts/erp-reimburse/erp_reimburse_runner.py submit --config /srv/nouride/.nouride/workspace/shared/erp-reimburse/config.json"'
```

`nouride cron` listed:

```text
● erp-reimburse-monthly-submit cron_c1998ab7d5ab40c2b91a
    cron `0 4 28-31 * *` (Asia/Jakarta) · next 2026-12-31 04:00:00
● erp-reimburse-schedule-weekly cron_89df2bb617be41fa98b0
    cron `15 4 * * 1` (Asia/Jakarta) · next 2027-01-04 04:15:00
```

### 6. Verify through Nouride, including Brave auto-start

```bash
ssh moo@home 'sudo -n /srv/nouride/nouride cron run cron_89df2bb617be41fa98b0'
ssh moo@home 'sudo -n /srv/nouride/nouride cron run cron_c1998ab7d5ab40c2b91a'
ssh moo@home 'sudo -n /srv/nouride/nouride cron runs cron_89df2bb617be41fa98b0'
```

Observed:

- After deleting the snapshot to force output, `cron run` printed `Schedule updated for 2027-01 (sheet Januari): Transportasi WFO 8 day(s), Meal Allowance 4 day(s), last filled day 14, 17 blank day(s).` in 9-10 s with `✓ success`.
- Re-running with the snapshot already current printed nothing (`it printed nothing, so nothing was sent`) in 9 s.
- The monthly job on 2026-12-30 finished in 0 s with `✓ success` and no output (last-day/year guard).
- Killed Brave completely, then ran the weekly cron job: the helper launched `brave --no-first-run --start-minimized`, `browse status` showed `Extension: connected / Browser: Brave on fedora (brave-fedora), default`, and the job still succeeded in 10 s with the same `Schedule updated...` line.
- Exported cookies were tested against the live ERP after the browser SSO refresh: the `bt_personal_act.reimburse` search returned `[52929, 52930]`, confirming the refreshed session works.

### 7. Tests and repo push

```bash
cd ~/code/projects/erp-reimburse
python3 -m unittest discover -s tests -v
git grep -in btech -- . ':!*.pyc'
git add AGENTS.md README.md erp_reimburse.py skills/erp-reimburse/SKILL.md tests/test_erp_reimburse.py automation/erp_reimburse_runner.py tools/export_brave_cookies.py tools/refresh_browser_sessions.py
git commit -m "Add Nouride automation runner and browser session helpers"
git push origin master
```

Result: 11 tests passed (`OK`), `git grep -in btech` printed nothing, pushed commit `83fe1e9` to `master`.

## Verification summary

| Check | Result |
|---|---|
| Live weekly check via Nouride | Success, parsed 2027-01 Januari schedule; WFO 8 days, Meal 4 days, days 15-31 blank |
| Snapshot change detection | First run after removing snapshot printed update; second run printed nothing |
| Monthly job outside last day / year guard | Success, silent no-op |
| Brave auto-start from Nouride SSH context | Success, extension connected, refresh completed |
| ERP cookie refresh | Session worked; existing records `[52929, 52930]` readable |
| Unit tests | 11 passed |
| Public repo content | No `btech` string, no credentials, commit `83fe1e9` pushed |

## Gotchas

- **Nouride Python is separate from system Python.** `/srv/nouride/.nouride/opt/python` lacked `requests`; install it there before invoking the runner from Nouride cron.
- **Cron `0 4 28-31 * *` fires on up to four days.** The runner checks `today.day == last_day` using `Asia/Jakarta`, so only the real last day acts. Use the same guard if changing the schedule.
- **`--date` cannot be later than today.** Trying to force a future 2027-01-31 live dry-run failed with `ERROR: --date cannot be later than today.` The last-day submit path was therefore covered by mocked unit tests; the live January 2027 schedule is currently partial so a real submit would fail completeness anyway.
- **Schedule completeness is required.** January 2027 days 15-31 are still blank. On the last day, if still blank, the runner exits non-zero with the blank day list; Nouride delivers failures to the job chat. Update the schedule and rerun `nouride cron run cron_c1998ab7d5ab40c2b91a`.
- **Browser refresh runs over SSH from the Nouride root account.** `browse` must be on PATH (it is via `/home/moo/.local/bin` from the fedora profile) and Brave can be launched with `DISPLAY=:1`, `WAYLAND_DISPLAY=wayland-1`, `XDG_RUNTIME_DIR=/run/user/1000`. If the desktop session is not logged in, auto-start will fail and Nouride will report it.
- **Weekly check is quiet when unchanged.** Only changes or errors produce chat output; check `cron runs` if you need a health confirmation.
- **Share link vs workbook changes.** The weekly job detects workbook content changes behind the configured `sp_url`. If the share URL itself changes, update `sp_url` in both configs and rerun the weekly job.
- **Refresh helper closes its own tabs.** It opens the ERP/SharePoint URLs in a tab group and closes them in `finally`; it leaves other browser tabs alone.

## What was not verified

- A real end-to-end `--submit` creating new records from the 2027 workbook on the last day was not run: the Januari sheet is partial (days 15-31 blank), and the next live opportunity is 2027-01-31 04:00 WIB. Creation payloads and the duplicate guard were previously verified live and cover the same CLI path; the runner's submit branch is covered by unit tests with mocked time/subprocess.
- Future months' sheets and the behaviour when the SharePoint share link itself is replaced every two weeks were not exercised; only the 2027 workbook with the single `Januari` sheet was fetched.
- Failure delivery to Telegram from a real expired session or failed browser refresh was not triggered; Nouride docs say a non-zero exit is reported as a failed run, but no failure alert was sent during this session.
- Browser auto-start after a host reboot with no logged-in graphical session was not tested.

## References

- [Nouride schedule manual](https://nouride.com/en/docs/manual/schedule.md)
- [Nouride docs index](https://nouride.com/llms.txt)
- [erp-reimburse public repo](https://github.com/txtsamu/erp-reimburse) (commit `83fe1e9`)
- Related notes: [[btech-reimburse-cookie-cli-2026-12-29]], [[browser-excel-canvas-odoo-reimbursement-2026-12-29]], [[hermes-nouride-opencode-vercel-ai-gateway-deepseek-flash-2026-12-28]]
