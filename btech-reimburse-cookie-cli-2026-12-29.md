---
type: how-to
tags: [odoo, sharepoint, reimbursement, automation, cookies, github, opencode]
created: 2026-12-29
last_verified: 2026-12-29
status: current
---

# Cookie-authenticated BTECH reimbursement CLI with agent instructions

How to build and run `erp-reimburse`, a small Python CLI that downloads the SharePoint shift workbook with exported browser cookies, counts the monthly shifts, and previews or files the two ERP reimbursements for Tassamu Akhsan Nugroho (`Transportasi WFO` and `Meal Allowance`).

## Time estimate

About 15 minutes wall clock, approximate, based on command timestamps from the first live cookie test at `07:36 UTC` to the GitHub push around `07:46 UTC`.

- Prototype script, first live dry-run, and cookie redirect fix: about 7 minutes.
- Tests, fake-server harness, and live cross-month checks: about 3 minutes.
- README, agent `AGENTS.md`, skill file, repo push, and this note: about 5 minutes.

## Context

- Project repo: `https://github.com/txtsamu/erp-reimburse` (public), branch `master`, latest rename commit `6d6f55e` ("Add BTECH monthly reimbursement CLI and agent instructions").
- Local checkout: `~/code/projects/erp-reimburse`.
- Installed command: `~/.local/bin/erp-reimburse` symlinked to `erp_reimburse.py`.
- Global skill: `~/.agents/skills/erp-reimburse` symlinked to the repo's `skills/erp-reimburse`, and `~/.claude/skills/erp-reimburse` symlinked to `../../.agents/skills/erp-reimburse`.
- No credentials or cookie files are tracked. Test cookie exports live under `/tmp/opencode/` and are deleted after verification.

## Recipe

## Repo rename update

The repository was later renamed to `erp-reimburse` and made public. The CLI, script, tests, and skill were renamed from the old prefix, and the SharePoint and ERP hostnames were moved out of the tracked files into `~/.config/erp-reimburse/config.json` (`sp_url`, `odoo_url`, `employee_name`). The public repo has no hardcoded company/site hostnames and no credential files. Live dry-run after the refactor reached the ERP and correctly failed only because the exported session had expired.


### 1. Confirm the two authenticated endpoints

SharePoint sharing links return HTML unless `&download=1` is appended. With cookies exported while the workbook tab is logged in:

```bash
# Equivalent live check used requests with cookies loaded from a Netscape export
GET https://btech18.sharepoint.com/:x:/s/sc-staff2/IQBOBb1LyYPwQaGUhILDlnA2AfoiPwHAbzcw__37c0MXliI?e=vNKgQ2&download=1
```

Observed result: HTTP 200, `content-type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, 158065 bytes, starts with `PK\x03\x04`. The final URL lands on `/sites/sc-staff2/Shared%20Documents/General/Jadwal%20Ops/Jadwal%20Internal%20OCP%20BRI/Jadwal%20Ops%20OCP%20BRI%202026.xlsx`.

ERP is Odoo JSON-RPC at `POST https://erp.btech.id/web/dataset/call_kw/<model>/<method>` with `params: {model, method, args, kwargs}`. With the ERP tab's cookies included, `search_read` on `bt_personal_act.reimburse` works. Without the Pangolin/SSO cookie tied to `erp.btech.id`, Odoo returns JSON-RPC error code 100 `Odoo Session Expired`.

Important schema findings from live `fields_get` / `search_read`:

- Category model `bt_personal_act.category_reimburse` names the label field `category_name`, not `name`. Searching `name` fails with `Invalid field ...name`.
- `periodic` is a related stored field to `totalbill_id.periodic`, readonly in the form. Current records use English period labels (`January 2027`, `December 2026`); older 2024-2025 records have Indonesian labels (`Januari 2024`, `Oktober 2024`).
- Creating a reimbursement lets the server choose/create the total bill and period from the date. Existing December 2026 work has date `2026-12-29`, period `January 2027`.
- Fields required/needed for API creation:
  - WFO: `category_id`, `explanation`, `date`, `amount`, `total_wfo`, `is_reimburse_wfo=true`, `external=false`, `type="D"`, `employee_id`, `currency_id`.
  - Meal: `category_id`, `explanation`, `date`, `amount`, `total_wfo=0`, `is_reimburse_wfo=false`, `external=<SharePoint share URL>`, `type="D"`, `employee_id`, `currency_id`.
- Live temporary records `52933` (Meal) and `52934` (WFO) were created and immediately unlinked during field validation; they left no lasting records. Only `52929` and `52930` remain for January 2027.

### 2. Build the CLI

Files added in `~/code/projects/erp-reimburse`:

- `erp_reimburse.py`: cookie parser, URL-scoped cookie HTTP client, xlsx reader, schedule parser, ERP RPC client, preview/submit logic.
- `tests/test_erp_reimburse.py`: offline unit and fake-server tests.
- `README.md`: user guide and troubleshooting.
- `AGENTS.md`: agent-safe workflow rules.
- `skills/erp-reimburse/SKILL.md`: discoverable skill summary.
- `.gitignore`: blocks cookie exports, env files, and Python caches.

Install and test:

```bash
chmod +x ~/code/projects/erp-reimburse/erp_reimburse.py
ln -sf ~/code/projects/erp-reimburse/erp_reimburse.py ~/.local/bin/erp-reimburse
cd ~/code/projects/erp-reimburse
python3 -m unittest discover -s tests -v
```

Observed test output: 6 tests run, all OK (description matching against live records, shifted-column xlsx parsing, cookie domain matching, fake SharePoint redirect + fake ERP create flow, expired-session error).

### 3. Cookie export and dry-run workflow

The **Get cookies.txt LOCALLY** extension (`cclelndahbckbenkjhflpdbgdldlbecc`, version `0.7.2_0`) exports Netscape format. Its `Export All Cookies` button serializes all cookies without `#HttpOnly_` prefixes; its `Export` button uses the active tab URL. The tool accepts both prefixed and plain lines.

Recommended export locations:

```bash
# Export All Cookies from an ERP tab to /tmp/opencode/erp-cookies.txt
# Export All Cookies from the SharePoint schedule tab to /tmp/opencode/sp-cookies.txt
chmod 600 /tmp/opencode/erp-cookies.txt /tmp/opencode/sp-cookies.txt
```

Dry-run:

```bash
erp-reimburse \
  --sp-cookies /tmp/opencode/sp-cookies.txt \
  --odoo-cookies /tmp/opencode/erp-cookies.txt \
  --dry-run
```

Observed live output for December 2026 (today `2026-12-29`):

```text
Schedule: Desember (2026-12)
Employee: Tassamu Akhsan Nugroho (id 268, row 8)
Date: 2026-12-29 (server period expected: January 2027)

Shift counts:
  Shift 1: 3 day(s) (6, 19, 20)
  Shift 2: 2 day(s) (26, 27)
  Shift 3: 8 day(s) (1, 7, 14, 15, 21, 22, 28, 29)
  Other: Cuti=3, OFF=9, Sakit=1, Standby=5

Reimbursements:
  Transportasi WFO: 13 day(s) x Rp40,000 = Rp520,000
  Meal Allowance: 10 day(s) x Rp40,000 = Rp400,000

Existing ERP records for this month:
  #52929 Transportasi WFO date=2026-12-29 period=January 2027 amount=520000.0 status=belum_diverifikasi
  #52930 Meal Allowance date=2026-12-29 period=January 2027 amount=400000.0 status=belum_diverifikasi

Dry run only. No ERP changes made. Use --submit to create the records.
```

Cross-month checks with `--month 2026-11 --date 2026-11-29` and `--month 2026-09 --date 2026-09-30` correctly selected the `November` and `September` sheets, found the already-paid December 2026 records `#52270` / `#52272`, and parsed September's shifted day columns (day numbers start at column E instead of G).

Submit:

```bash
erp-reimburse \
  --sp-cookies /tmp/opencode/sp-cookies.txt \
  --odoo-cookies /tmp/opencode/erp-cookies.txt \
  --submit
```

The tool refuses to create anything if it finds a matching record in the expected next-month period or with a date in the schedule month. Against the live December 2026 schedule this returned exit code 2:

```text
ERROR: Existing ERP record(s) already found for this month: #52929 Transportasi WFO (January 2027), #52930 Meal Allowance (January 2027). Refusing to create duplicates. Open the ERP to check them.
```

### 4. Agent instructions and repository

- `AGENTS.md` tells agents to use the installed CLI, ask for cookie exports without reading them, dry-run first, only submit when explicitly asked, and never bypass the duplicate guard.
- `SKILL.md` is installed in the skill directories so OpenCode/Claude can discover it by the description "Preview or file the user's monthly BTECH ERP Transportasi WFO and Meal Allowance reimbursements...".
- The repo was created private under `txtsamu/erp-reimburse` and pushed from `master`. Before commit, `git status` contained only `.gitignore`, `AGENTS.md`, `README.md`, `erp_reimburse.py`, `skills/erp-reimburse/SKILL.md`, and `tests/test_erp_reimburse.py`.

## Gotchas

- **Requests drops a manually set `Cookie` header on redirect.** The first version passed `Cookie` into `Session.request` and followed redirects automatically. SharePoint's chain to `/sites/...` landed on the Microsoft login page even though the same cookies worked in a `MozillaCookieJar`. Fix: disable requests' automatic redirects and follow them in a small loop that rebuilds the `Cookie` header for every hop. Odoo POSTs do not redirect.
- **The workbook sheet names are `Desember`, `November`, etc., not `Worksheet Desember`.** The visible Excel web tab may say `Worksheet Desember`; the xlsx `workbook.xml` sheet name is `Desember`. The parser tries both plus year-qualified variants and lists available sheets on failure.
- **Day columns shift between months.** Older sheets place day 1 in column E or G; parse day columns from row 1 numeric headers rather than hardcoding `G..AK`. Day numbers live in row 1; the employee row was row 8 in all checked sheets, found by matching column B text.
- **`periodic` is not a simple date+1 month rule for all history.** Records around month boundaries vary, e.g. `2026-01-02` is period January 2026, while `2026-01-28` is February 2026. The duplicate guard therefore checks both the calculated next-month period label and any record dated inside the schedule month.
- **Cookie order and format.** A custom Netscape parser is used instead of relying on `MozillaCookieJar`'s strict `domain_specified` assertion. Cookies are filtered by request host, secure flag, path, and expiry before being sent. No cookie values are ever printed.
- **`--date` must be in `--month`.** This prevents accidentally filing an old schedule against the current month's bill. Pass both flags when processing an older month.

## What was not verified

- Submitting a brand-new schedule month end-to-end against the live ERP through `--submit` was not possible because the current schedule month (December 2026) already has both records filed and the guard intentionally refuses duplicates. The create payload path was verified through the fake-server test and earlier live create/unlink checks of both categories.
- The exact **Get cookies.txt LOCALLY** popup click flow was not driven; equivalent Netscape files were built from the logged-in Brave profile (including a version with `#HttpOnly_` stripped) and tested live.
- Future workbook years or new sheet naming variations beyond the tested `Worksheet <Month>` / `<Month>` candidates were not verified.

## References

No external web search was used in this session. Protocol and workbook details came from live SharePoint/Odoo responses and the earlier write-up [[browser-excel-canvas-odoo-reimbursement-2026-12-29]]. Related prior ERP automation notes: [[odoo-payslip-bulk-download-2026-11-18]].

Artifact repository (public): <https://github.com/txtsamu/erp-reimburse>
