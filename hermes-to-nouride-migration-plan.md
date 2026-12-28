---
type: migration-plan
tags: [hermes, nouride, migration, memory, sessions, skills, cron, telegram, home, plan, reviewed]
created: 2026-12-28
reviewed: 2026-12-28
target_nouride_version: "v0.8.73"
docs_baseline: "/tmp/nouride-docs/*.md (downloaded 2026-12-28; max documented version 0.8.73)"
status: reviewed plan, nothing executed yet; D1 decided (one combined profile), D2-D4 open
---

# Migrate Hermes Agent Data to Nouride (Reviewed Plan)

This plan revises `/tmp/hermes-plan.md` against the official Nouride documentation in `/tmp/nouride-docs/*.md` (downloaded 2026-12-28) for the local **`v0.8.73`** installation on `home`.

- **Version parity note:** Every documented feature in `/tmp/nouride-docs/*.md` targets `<= v0.8.73` (no `0.8.74+` or `0.9.x` features appear in the snapshot). However, features introduced right on the `0.8.73` boundary (e.g., `nouride config get|set|reset`, Dashboard Telegram Profile sync) and details not formally specified in the docs (e.g., exact episode YAML frontmatter schema, `gateway add --token-secret`/`--disabled` combinations, `knowledge add --to` auto-creation) are explicitly marked **`confirm on this install first`**.
- **Nothing has been modified** on `home`, in Nouride, or in Hermes.

---

## 1. Doc Cross-Check Findings (Changes Made vs. Draft Plan)

| # | Draft Plan Claim / Command | Official Doc Reality (`/tmp/nouride-docs/`) | Severity & Fix Applied |
|---|---|---|---|
| 1 | `nouride knowledge list` (verification checklist) | **Invalid subcommand.** `manual_knowledge.md` defines bare `nouride knowledge` (no `list` verb). Since `0.7.11` (`cli_reference.md`), unrecognized words exit `2`. | **Error.** Replaced with `nouride knowledge` and `nouride knowledge search`. |
| 2 | `nouride cron add --name ... --cron "<expr>" --tz Asia/Jakarta` + `--command`/`--message` | **Missing required CLI flags.** `cli_cron.md` & `manual_schedule.md`: from a terminal, `--gateway <id>`, `--chat <id>`, and `--agent <id>` are **required**. Also `nouride cron update` does **not** document `--gateway`/`--chat`. | **Error / Ordering bug.** Moved Telegram gateway migration (Phase 4) **before** Cron (Phase 5) and added required `--gateway`, `--chat`, `--agent` flags (plus optional `--script <file> --about <words>` from `0.8.44`). |
| 3 | Phase 4 claims "12 jobs, 8 `no_agent` scripts and 4 agent jobs" | The draft's own bullet list names **9** script jobs and **3** agent jobs (9 + 3 = 12). | **Inconsistency.** Added read-only audit (`T5.1`) to derive exact counts and types directly from `cron/jobs.json`. |
| 4 | Phase 5 connects Telegram & tests DM while `hermes-gateway` is still running until Phase 6 | **Critical concurrency bug.** `gateways_telegram.md` uses long polling; `cli_reference.md` & `manual_maintenance.md` warn: *"Two daemons must not run against the same bot token: two Telegram bots polling one token get half the messages each."* | **Critical.** Enforced Single-Poller Rule in Phase 4 with two safe paths: **Path A** (staging BotFather token during Phases 4–6, swap secret at Phase 7 cutover) or **Path B** (stage `--disabled`, stop `hermes-gateway` before enabling). |
| 5 | `nouride gateway add --platform telegram --name telegram-nourider --agent nourider --stdin` + `secret set --stdin` | 1) `[gateways.<platform>.<name>]` builds ID `<platform>:<name>`, so `--name telegram-nourider` creates **`telegram:telegram-nourider`**. 2) `gateway add` does **not** connect until daemon restart (`start_connect-chat.md`, `gateways_overview.md`). 3) Passing `--stdin` on `gateway add` AND separately running `secret set` duplicates token handling (`--token-secret` references an existing secret; confirm exact flags with `--help`). | **Error.** Renamed gateway to `--name nourider` (ID `telegram:nourider`), store token once via `secret set telegram-nourider --stdin`, bind with `--token-secret` (or `config.toml`), and explicitly restart + check `/health`. |
| 6 | No `[alerts]` config mentioned | `gateways_overview.md`, `gateways_telegram.md`, `manual_maintenance.md`, `reference_config.md`: boot and `nouride doctor` warn when `[alerts]` is empty; dead gateways/alerts are silent without it. | **Omission.** Added `[alerts] gateway = "telegram:nourider"` and `chat_id` in Phase 4. |
| 7 | Phase 1 uses `person` ("write via `person`", "Verify: `person` output") and `memory_write` as if CLI commands | `person` and `memory_write` are **agent tools**, not CLI commands (`architecture_memory.md`, `architecture_agents.md`). `person` in chat can only edit the speaking user's own entry one line at a time. CLI uses `nouride people` / `nouride people set` and direct pack file edits + `nouride agent reload`. | **Error.** Replaced with real CLI commands (`nouride people`, `nouride people set`, `nouride agent reload`) and safe staged file edits. |
| 8 | Phase 1 adds 3 Telegram IDs to People including `8291635011 (primary bot undeliverable)` | 1) `people/<key>.toml` `ids` MUST be `platform:account` (e.g. `telegram:599604156`); bare numbers and `telegram:<conn>:<id>` are refused (`manual_access.md`, `reference_config.md`). 2) `8291635011` is described as a **bot** ID, never add a bot ID to a human's `people/admin.toml` or `access allow`. | **Security/Format bug.** Added `T4.1` audit of `gateway_routing` to verify human user IDs only, using `telegram:<uid>` in `people/admin.toml` and `telegram:nourider:<uid>` in `nouride access allow`. |
| 9 | Phase 2 writes episode frontmatter (`id`, `type`, `status`, `kind`, `chat`, `started`, `ended`, `day`, `agents`, `people`, `tags`, `importance`, `summary`) & `HH:MM · role` body | Exact YAML keys and transcript line format are **not specified** in `/tmp/nouride-docs/*.md`. Also: 1) default `[memory] transcript_days = 180` will **compact** May–June 2026 Hermes episodes on the first nightly pass (`architecture_memory.md`); 2) DM recall filters by `people`, episodes without `admin` in `people` are invisible in moo's DMs; 3) tags are capped at 4 and weekly auto-tidied (`tidy_tags = true`). | **Unverifiable + Data-loss/Visibility risk.** Added `T2.1`–`T2.3` canary episode verification (**confirm on this install first**), `transcript_days = 0` check, `people: [admin]` mapping, and `hermes-history` knowledge fallback. |
| 10 | Phase 2 verifies with "`memory` search" | `memory` is an **agent tool**. CLI search is `nouride memory episodes "<words>"` (`cli_reference.md`). | **Error.** Replaced with `nouride memory episodes "<phrase>"` and `nouride memory show <id>`. |
| 11 | Phase 3 suggests `nouride skills install` for local Hermes skills & `author:` frontmatter & enabling all 302 skills | 1) `nouride skills install <source>` only accepts remote hubs/URLs (`owner/repo`, `skills.sh:`, `clawhub:`, `well-known:`), not local paths (`manual_skills.md`). 2) Setting `author:` causes weekly review to treat skills as agent-written and propose tightening/archiving after 45 days unread! 3) Pool skills are **default-on** and **every enabled skill costs a line in every prompt** (`manual_skills.md`); 302 enabled skills will bloat every turn. 4) Pool skills with the same name **shadow built-ins**. | **Major design bugs.** Install directly to `agents/skills/` after staging; **omit `author:`**; check collisions against built-ins; keep non-core skills disabled in `agents/nourider/skills.toml`. |
| 12 | Phase 0 snapshots Hermes `state.db` via `cp -a`, omits `profiles/*/state.db`, `sessions/`, `scripts/`, and omits Nouride encryption key note | 1) Copying live WAL-mode SQLite via `cp -a` risks silent inconsistency (`manual_maintenance.md`). Use SQLite `.backup` API. 2) Draft Phase 0 omitted `profiles/*/state.db`, `profiles/*/profile.yaml`, `profiles/*/skills/`, `sessions/`, `scripts/`. 3) Nouride's `secrets.enc` key lives outside `.nouride/` at `/etc/nouride/nouride.env` (`architecture_storage.md`). | **Safety gap.** Use SQLite `.backup` for all 12 Hermes DBs, include all needed Hermes trees, add `nouride export --no-secrets`, and verify `/etc/nouride/nouride.env` + `nouride secret seal`. |
| 13 | Draft assumes Nouride runs as `root` everywhere and skips ownership checks | Standard Linux installs run Nouride as a dedicated service user (`nouride`) and `nouride` CLI drops privileges to it (`manual_knowledge.md`, `manual_access.md`, `deployment_move-to-another-machine.md`), so CLI cannot read `/root` or `0700` staging files (use stdin `< file`). | **Operational hazard.** Added `T0.2` to verify actual service user/group and preserve ownership on all writes; used stdin redirection where applicable. |
| 14 | Phase 5 `nouride mcp add` omits `--agent nourider` & secret pre-existence check | `architecture_agents.md` & `cli_reference.md`: `mcp add` adds to the library only unless `--agent nourider` (or `nouride mcp enable`) is run; `--env-secret VAR=<secret_name>` fails if `<secret_name>` is not already stored. | **Omission.** Pre-store secrets via `secret set --stdin`, pass `--agent nourider`, validate via `nouride config check` and `nouride mcp`. |
| 15 | Draft restarts / checks rely on `systemctl` without `/health` | `manual_maintenance.md`: *"Check `http://127.0.0.1:18254/health`, not just the service state... a daemon that refuses its config exits after systemd reports success."* | **Safety gap.** Added `nouride config check` before restarts, and `nouride restart --wait` + `/health` + `nouride doctor` after. |

---

## 2. Decisions (D1 Decided; D2–D4 Open)

- **D1, Profiles: DECIDED (2026-12-28): One combined profile.**
  All 11 Hermes specialist profiles (`audio`, `critic`, `dev`, `device`, `diskos`, `finance`, `net`, `ops`, `orvix`, `research`, `uiux`) fold into Nouride's single `nourider` agent and `default` memory set. All profile `state.db` sessions/messages (41 sessions, 519 messages) merge into the same episode set as root `state.db` (3,354 sessions, 143,416 messages; combined 3,395 sessions, 143,935 messages), preserving the originating profile name as a tag. No per-profile Nouride agents are created.
- **D2, History depth: OPEN.**
  - *Options:* (a) Import all 3,395 combined sessions (including empty/zero-message shells); (b) Import only sessions with `>= 1` message (1,358 root + non-empty profile sessions), keeping `cron` as low-importance (`importance: 1`) and skipping/excluding `subagent` noise; (c) Import only interactive human sessions (skip both `cron` and `subagent`).
  - **Recommended default:** **(b)** Import all sessions with `>= 1` message (root + 11 profiles), mark `cron` sessions `importance: 1` (tagged `cron`), and exclude `subagent` fragments unless parent-linked.
- **D3, Credentials in memories, skills, and transcripts: OPEN.**
  - *Options:* (a) Scrub all credential-looking strings/tokens from staged memories, knowledge docs, skills, and episode transcripts before writing to Nouride, moving real credentials solely to `nouride secret set --stdin`; (b) Leave transcripts untouched and scrub only skills/knowledge.
  - **Recommended default:** **(a)** Scrub **everything** before it enters Nouride (Nouride's built-in redactor only runs on live daemon turns, not hand-imported files).
- **D4, Legacy `sessions/*.jsonl` (1,458 files) vs `state.db`: OPEN.**
  - *Options:* (a) Use `state.db` (root + 11 profiles) as primary source and ingest `sessions/*.jsonl` **only** for session IDs absent from all SQLite DBs (skipping record 0 tool-schema dumps); (b) Ignore `sessions/*.jsonl` completely.
  - **Recommended default:** **(a)** `state.db` primary, JSONL strictly for missing session IDs after deduplication.
- **D4b, Telegram Token Cutover Strategy (Operational choice for Phase 4):**
  - **Path A (Recommended, zero Hermes downtime during testing):** Test Phase 4–5 using a temporary BotFather staging bot token; at Phase 7 cutover, stop `hermes-gateway`, replace `telegram-nourider` secret value with the production Hermes bot token via `--stdin`, and restart Nouride.
  - **Path B (Single-bot direct cutover):** Configure `telegram:nourider` as `--disabled` in Phase 4, then stop `hermes-gateway` before enabling and testing (Hermes Telegram is offline from that moment until Phase 7 completes).

---

## 3. Global Safety Invariants & Concurrency Policy

1. **Read-only first:** Every phase opens with read-only inspection and exports/transforms into `/srv/migrate/stage/<phase>/` (`0700`) before touching `/srv/nouride/.nouride/`.
2. **Backup before write:** Every phase that modifies Nouride takes a scoped backup of affected directories/DB immediately before writing, and defines a concrete **Rollback** procedure.
3. **No secrets on command lines, in git, or in logs:** Always run `umask 077`, use `read -rs` + `printf '%s' "$VAL" | nouride secret set <name> --stdin` + `unset VAL` (never `--value`, `--token`, `--key`), never copy `/root/.hermes/.env` or `auth.json` into staging repos or git.
4. **No destructive commands without explicit confirmation:** Stopping/disabling `hermes-gateway`, deleting old Hermes data (held ≥30 days), or deleting Nouride files requires explicit operator confirmation at the gate marked `[CONFIRM REQUIRED]`.
5. **Concurrency limit = 3 processes max:** Tasks in the same **Parallel Group** (e.g., `P0-A`) have no mutual dependencies and may run concurrently up to **3 processes at once** (`xargs -P 3` or max 3 parallel shells). Tasks marked **Sequential** must wait for their listed prerequisites.
6. **File ownership hygiene:** Capture Nouride's runtime user/group (`NOURIDE_USER:NOURIDE_GROUP`) in `T0.2` and restore ownership (`chown -R`) on every file copied into `/srv/nouride/.nouride/`.

---

## 4. Updated Data Mapping Table

| Hermes Source (`/root/.hermes/`) | Nouride Target (`/srv/nouride/.nouride/`) | Method & Doc-Verified Notes |
|---|---|---|
| `memories/USER.md` | `people/admin.toml` (`notes`) + `memory/people/admin.md` (facts) | Split on `§`. Stable identity/rules -> `people/admin.toml` via `nouride people set admin --name "moo" --note ...`. Mutable prefs -> `memory/people/admin.md` (English, `{admin}`). Never put `USER.md` in agent pack (ignored since `0.7.0`). |
| `memories/MEMORY.md` | `agents/nourider/MEMORY.md` + `knowledge/hermes-memory/` | Split on `§`. Durable working conventions -> `agents/nourider/MEMORY.md` (English, `<32,000` chars). Host/infra facts (k3s, TrueNAS, MikroTik, Immich) -> knowledge collection `hermes-memory`. |
| `profiles/*/memories/*.md` | `knowledge/hermes-memory/` (deduplicated) | D1 combined profile: diff against root `MEMORY.md`/`USER.md`, keep only unique profile-specific knowledge in `hermes-memory`. |
| `profiles/*/SOUL.md`, `profile.yaml` | `agents/nourider/SOUL.md` (+ `IDENTITY.md` headline ≤150 chars) | D1 combined profile: synthesize concise specialist rules into `SOUL.md`; keep `IDENTITY.md` headline ≤150 chars. |
| `state.db` + `profiles/*/state.db` | `memory/episodes/YYYY/MM/<id>.md` (fallback: `knowledge/hermes-history/`) | D1 merged into `default`; profile name as tag (≤4 tags total); `people: [admin]` so DM recall sees them; scrub secrets (D3); set `transcript_days = 0` before nightly pass; `nouride memory reindex`. |
| `sessions/*.jsonl` | `memory/episodes/YYYY/MM/<id>.md` | D4: only session IDs absent from all 12 SQLite DBs; skip first record (tool-schema dump). |
| `skills/**/SKILL.md` + `profiles/*/skills/` | `agents/skills/<name>/SKILL.md` + `agents/nourider/skills.toml` | Hash-dedupe, skip `.archive`, skip/rename built-in collisions, scrub secrets (D3), **omit `author:`**, disable non-core skills in `skills.toml` to avoid 302-line prompt bloat. |
| Telegram bot + `gateway_routing` | `[gateways.telegram.nourider]`, `people/admin.toml`, `[security.access]`, `[alerts]` | Token via `nouride secret set telegram-nourider --stdin`; human IDs in `people/admin.toml` as `telegram:<uid>`; allowlist via `nouride access allow telegram:nourider:<uid>`; enforce Single-Poller Rule. |
| `cron/jobs.json` + `scripts/` | `nouride cron add` + `workspace/shared/scripts/` (or `--script`) | Requires `--gateway`, `--chat`, `--agent`, `--tz Asia/Jakarta`. Create disabled first; test manually; enable at cutover. |
| `config.yaml` (`mcp_servers`) | `agents/mcp.toml` + `agents/nourider/mcp.toml` | `nouride mcp add --agent nourider` with `--env-secret VAR=<secret_name>` (secrets pre-stored via `--stdin`). |
| `.env`, `auth.json` | `data/secrets.enc` | Selective `nouride secret set <name> --stdin --field ...`. Never copy `auth.json` or `.env` into git/staging. |
| `plugins/`, `hooks/`, `checkpoints/`, `cache/`, `node/`, `lsp/`, `tools/`, `installs/`, `claude-staging/`, `logs/`, `backups/`, `runtime/`, `environments/` | Not migrated | Out of scope; retained untouched in `/root/.hermes` for ≥30 days post-cutover. |

---

## Phase 0: Safety Net, Environment Verification & Read-Only Inventory

**Phase Execution Plan (max 3 concurrent):**
`T0.1` -> `[P0-A: T0.2, T0.3, T0.4]` -> `[P0-B: T0.5, T0.6, T0.7]` -> `T0.8` -> `[P0-C: T0.9, T0.10]`

### T0.1, Create isolated migration workspace and staging directories
- **Mode:** Sequential (first step)
- **Safety:** Creates root-only `0700` directories outside git and outside `/srv/nouride/.nouride`.
- **Command:**
  ```bash
  umask 077
  export MIG_ROOT="/srv/migrate/hermes-20261228"
  mkdir -p "$MIG_ROOT"/{nouride-backup,hermes-snapshot/{profiles,cron,memories,skills,scripts,sessions},stage/{p1,p2,p3,p4,p5,p6},logs}
  chmod 0700 "$MIG_ROOT"
  ls -ld "$MIG_ROOT"
  ```
- **Verify:** `ls -ld /srv/migrate/hermes-20261228` shows `drwx------` (`0700`) and all subdirectories exist.

### T0.2, Verify Nouride version, health, service user, and directory ownership
- **Mode:** Parallel Group `P0-A` (with `T0.3`, `T0.4`; max 3 concurrent) | **Depends on:** `T0.1`
- **Safety:** Read-only. Resolves whether Nouride runs as `root` or a dedicated service user (`nouride`) and checks encryption key location.
- **Command:**
  ```bash
  {
    echo "=== version ==="; nouride version
    echo "=== health ==="; curl -fsS http://127.0.0.1:18254/health; echo
    echo "=== status ==="; nouride status
    echo "=== service ==="; nouride service status
    echo "=== systemd user ==="; systemctl show -p User,Group,ExecStart nouride 2>/dev/null || true
    echo "=== dir owners ==="; ls -ld /srv/nouride /srv/nouride/.nouride /srv/nouride/.nouride/{data,memory,agents,people,knowledge} 2>/dev/null || true
    echo "=== key file ==="; ls -l /etc/nouride/nouride.env /srv/nouride/.env 2>/dev/null || true
    echo "=== doctor ==="; nouride doctor || true
    echo "=== config check ==="; nouride config check
  } | tee /srv/migrate/hermes-20261228/logs/t0.2-nouride-env.txt
  ```
- **Verify:** Version reports `0.8.73`, `/health` returns `"status":"ok"`, `nouride config check` exits `0`, and `NOURIDE_USER:NOURIDE_GROUP` is recorded for all subsequent phases.

### T0.3, Confirm v0.8.73 CLI flags and subcommands on this install
- **Mode:** Parallel Group `P0-A` (with `T0.2`, `T0.4`; max 3 concurrent) | **Depends on:** `T0.1`
- **Safety:** Read-only (`--help` only). **`confirm on this install first`** for all commands on the `0.8.73` boundary or with implicit subcommand flags.
- **Command:**
  ```bash
  {
    for cmd in "gateway add" "secret set" "secret import" "people" "access" "memory" "memory set" "knowledge" "skills" "cron add" "cron update" "mcp add" "config get" "export"; do
      echo "=== nouride $cmd --help ==="
      nouride $cmd --help 2>&1 || true
    done
  } > /srv/migrate/hermes-20261228/logs/t0.3-cli-help.txt
  grep -E '^(===|  --)' /srv/migrate/hermes-20261228/logs/t0.3-cli-help.txt | head -n 120
  ```
- **Verify:** `t0.3-cli-help.txt` confirms availability of `--token-secret` / `--disabled` on `gateway add`, `knowledge` subcommands, `config get|set|reset`, `cron add --script --about`, and `memory set` keys. Flag any mismatch before proceeding.

### T0.4, Capture current Nouride state inventory (read-only)
- **Mode:** Parallel Group `P0-A` (with `T0.2`, `T0.3`; max 3 concurrent) | **Depends on:** `T0.1`
- **Safety:** Read-only. Never prints secret values (`nouride secret` prints names/fields only).
- **Command:**
  ```bash
  {
    echo "=== agents ==="; nouride agents
    echo "=== gateways ==="; nouride gateway
    echo "=== people ==="; nouride people
    echo "=== access ==="; nouride access
    echo "=== memory ==="; nouride memory
    echo "=== memory episodes ==="; nouride memory episodes --limit 10
    echo "=== knowledge ==="; nouride knowledge
    echo "=== skills ==="; nouride skills --all
    echo "=== cron ==="; nouride cron --all
    echo "=== mcp ==="; nouride mcp
    echo "=== providers ==="; nouride provider
    echo "=== secrets (names only) ==="; nouride secret
  } > /srv/migrate/hermes-20261228/logs/t0.4-nouride-baseline.txt
  wc -l /srv/migrate/hermes-20261228/logs/t0.4-nouride-baseline.txt
  ```
- **Verify:** Command exits `0` and `t0.4-nouride-baseline.txt` captures pre-migration counts for every subsystem.

### T0.5, Take Nouride SQLite online backup and verify integrity
- **Mode:** Parallel Group `P0-B` (with `T0.6`, `T0.7`; max 3 concurrent) | **Depends on:** `T0.2`
- **Safety:** Uses `nouride db backup` (`VACUUM INTO`, safe while daemon is running).
- **Command:**
  ```bash
  nouride db backup
  LATEST_DB=$(nouride db list --json | python3 -c 'import sys,json; d=json.load(sys.stdin)["data"]; print(d[0]["path"] if isinstance(d,list) and d and isinstance(d[0],dict) and "path" in d[0] else "")' 2>/dev/null || true)
  nouride db list | tee /srv/migrate/hermes-20261228/logs/t0.5-db-list.txt
  nouride db verify
  ```
- **Verify:** `nouride db list` shows today's new snapshot and `nouride db verify` exits `0`.

### T0.6, Archive Nouride vault, packs, people, knowledge, config, and portable export
- **Mode:** Parallel Group `P0-B` (with `T0.5`, `T0.7`; max 3 concurrent) | **Depends on:** `T0.2`
- **Safety:** Read-only archive of `.nouride/` text/state directories plus `nouride export --no-secrets` (safe while running). Does **not** expose secrets. Remember `/etc/nouride/nouride.env` holds `NOURIDE_ENCRYPTION_KEY` separately; optionally run `nouride secret seal --stdin` (interactive passphrase kept off-box) if not yet sealed.
- **Command:**
  ```bash
  umask 077
  tar -czf /srv/migrate/hermes-20261228/nouride-backup/nouride-files-pre.tar.gz \
    -C /srv/nouride/.nouride config.toml people agents memory knowledge
  # Note: on non-root service accounts, export writes to a path writable by the service user (e.g. /var/tmp)
  nouride export --out /var/tmp/nouride-pre-migration-20261228.tar.gz --no-secrets
  mv /var/tmp/nouride-pre-migration-20261228.tar.gz /srv/migrate/hermes-20261228/nouride-backup/
  chmod 0600 /srv/migrate/hermes-20261228/nouride-backup/*.tar.gz
  tar -tzf /srv/migrate/hermes-20261228/nouride-backup/nouride-files-pre.tar.gz | wc -l
  ```
- **Verify:** Both tarballs exist (`0600`), non-empty, and `tar -tzf` lists files without error.

### T0.7, Snapshot Hermes SQLite databases using online SQLite backup API (read-only)
- **Mode:** Parallel Group `P0-B` (with `T0.5`, `T0.6`; max 3 concurrent) | **Depends on:** `T0.1`
- **Safety:** Uses Python `sqlite3.Connection.backup()` against read-only URIs (`mode=ro`) instead of `cp -a` so live WAL transactions from `hermes-gateway` cannot corrupt the snapshot. Batched max 3 concurrent workers.
- **Command:**
  ```bash
  python3 - <<'PY'
  import glob, os, sqlite3
  from concurrent.futures import ThreadPoolExecutor

  snap = "/srv/migrate/hermes-20261228/hermes-snapshot"
  jobs = [("/root/.hermes/state.db", f"{snap}/state.db")]
  for p in sorted(glob.glob("/root/.hermes/profiles/*/state.db")):
      prof = os.path.basename(os.path.dirname(p))
      os.makedirs(f"{snap}/profiles/{prof}", exist_ok=True)
      jobs.append((p, f"{snap}/profiles/{prof}/state.db"))

  def backup_one(pair):
      src, dst = pair
      s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
      d = sqlite3.connect(dst)
      with d:
          s.backup(d)
      chk = d.execute("PRAGMA integrity_check;").fetchone()[0]
      s.close(); d.close()
      return src, dst, chk

  with ThreadPoolExecutor(max_workers=3) as ex:
      for src, dst, chk in ex.map(backup_one, jobs):
          print(f"{chk}\t{src} -> {dst}")
          assert chk == "ok", f"Integrity check failed for {dst}: {chk}"
  PY
  ```
- **Verify:** All 12 SQLite snapshots (root `state.db` + 11 profile DBs) print `ok` on `PRAGMA integrity_check`.

### T0.8, Snapshot Hermes non-secret files (memories, skills, profiles, cron, scripts, sessions, config.yaml)
- **Mode:** Sequential | **Depends on:** `T0.7` (runs after `P0-B` completes, before `P0-C`)
- **Safety:** Read-only copy into `0700` snapshot dir. Explicitly **excludes** `.env` and `auth.json`.
- **Command:**
  ```bash
  umask 077
  SNAP="/srv/migrate/hermes-20261228/hermes-snapshot"
  cp -a /root/.hermes/memories/. "$SNAP/memories/"
  cp -a /root/.hermes/skills/. "$SNAP/skills/"
  cp -a /root/.hermes/cron/jobs.json "$SNAP/cron/jobs.json"
  cp -a /root/.hermes/scripts/. "$SNAP/scripts/" 2>/dev/null || true
  cp -a /root/.hermes/sessions/. "$SNAP/sessions/" 2>/dev/null || true
  cp -a /root/.hermes/config.yaml "$SNAP/config.yaml"
  for d in /root/.hermes/profiles/*/; do
    prof=$(basename "$d")
    mkdir -p "$SNAP/profiles/$prof"
    for item in config.yaml profile.yaml SOUL.md memories skills; do
      [ -e "$d/$item" ] && cp -a "$d/$item" "$SNAP/profiles/$prof/"
    done
  done
  test ! -e "$SNAP/.env" && test ! -e "$SNAP/auth.json" && echo "OK: no .env or auth.json in snapshot"
  ```
- **Verify:** Prints `OK: no .env or auth.json in snapshot`; `du -sh "$SNAP"` completes with exit `0`.

### T0.9, Record Hermes baseline counts across root DB, 11 profile DBs, JSONL, skills, and cron
- **Mode:** Parallel Group `P0-C` (with `T0.10`; max 3 concurrent) | **Depends on:** `T0.7`, `T0.8`
- **Safety:** Read-only against snapshot files.
- **Command:**
  ```bash
  python3 - <<'PY' > /srv/migrate/hermes-20261228/logs/t0.9-hermes-baseline.json
  import glob, json, os, sqlite3

  snap = "/srv/migrate/hermes-20261228/hermes-snapshot"
  out = {"root": {}, "profiles": {}, "jsonl": {}, "skills": {}, "cron": {}}

  def db_stats(path):
      c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
      cols = [r[1] for r in c.execute("PRAGMA table_info(sessions)")]
      tot_s = c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
      tot_m = c.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
      with_m = c.execute("SELECT COUNT(DISTINCT session_id) FROM messages").fetchone()[0]
      ids = {r[0] for r in c.execute("SELECT id FROM sessions")}
      c.close()
      return {"sessions": tot_s, "sessions_with_messages": with_m, "messages": tot_m, "session_cols": cols}, ids

  out["root"], all_ids = db_stats(f"{snap}/state.db")
  for p in sorted(glob.glob(f"{snap}/profiles/*/state.db")):
      prof = os.path.basename(os.path.dirname(p))
      st, pids = db_stats(p)
      out["profiles"][prof] = st
      all_ids |= pids

  jsonl_files = glob.glob(f"{snap}/sessions/*.jsonl")
  jsonl_missing = [os.path.basename(f) for f in jsonl_files if os.path.splitext(os.path.basename(f))[0] not in all_ids]
  out["jsonl"] = {"total_files": len(jsonl_files), "missing_from_all_dbs": len(jsonl_missing)}

  out["skills"] = {
      "root_skill_md": len(glob.glob(f"{snap}/skills/**/SKILL.md", recursive=True)),
      "profile_skill_md": len(glob.glob(f"{snap}/profiles/*/skills/**/SKILL.md", recursive=True)),
  }
  with open(f"{snap}/cron/jobs.json") as f:
      cj = json.load(f)
  jobs = cj if isinstance(cj, list) else cj.get("jobs", [])
  out["cron"] = {"total_jobs": len(jobs)}
  print(json.dumps(out, indent=2))
  PY
  cat /srv/migrate/hermes-20261228/logs/t0.9-hermes-baseline.json
  ```
- **Verify:** Valid JSON printed with root sessions (~3,354), messages (~143,416), 11 profiles, JSONL delta count, skill counts, and exact cron job count (12).

### T0.10, Run read-only secret/credential scan on Hermes snapshot (for D3)
- **Mode:** Parallel Group `P0-C` (with `T0.9`; max 3 concurrent) | **Depends on:** `T0.8`
- **Safety:** Read-only. Prints **file path + line number + pattern type only** (never prints matched secret values!).
- **Command:**
  ```bash
  python3 - <<'PY' > /srv/migrate/hermes-20261228/logs/t0.10-secret-scan.txt
  import os, re

  snap = "/srv/migrate/hermes-20261228/hermes-snapshot"
  patterns = [
      ("telegram_bot_token", re.compile(r"\b\d{8,11}:[A-Za-z0-9_-]{35}\b")),
      ("openai_like_key",    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
      ("github_token",       re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}\b")),
      ("aws_access_key",     re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
      ("private_key_block",  re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
      ("bearer_token",       re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}")),
      ("generic_assignment", re.compile(r"(?i)\b(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[A-Za-z0-9._:/-]{16,}")),
  ]
  hits = 0
  for sub in ("memories", "skills", "profiles", "scripts"):
      base = os.path.join(snap, sub)
      if not os.path.isdir(base):
          continue
      for root, _, files in os.walk(base):
          for fn in files:
              if fn.endswith(".db"):
                  continue
              fp = os.path.join(root, fn)
              try:
                  with open(fp, "r", errors="ignore") as f:
                      for i, line in enumerate(f, 1):
                          for pname, rx in patterns:
                              if rx.search(line):
                                  print(f"{pname}\t{fp}:{i}")
                                  hits += 1
                                  break
              except OSError:
                  pass
  print(f"TOTAL_HIT_LINES={hits}")
  PY
  tail -n 20 /srv/migrate/hermes-20261228/logs/t0.10-secret-scan.txt
  ```
- **Verify:** Report generated with zero secret values printed; `TOTAL_HIT_LINES` recorded to feed D3 scrubbing rules.

### Phase 0 Rollback
Nothing in Nouride or Hermes was altered. To clean up staging only (after confirmation): `rm -rf /srv/migrate/hermes-20261228` (after verifying no needed backups reside there).

### Phase 0 Verification Checklist
- [ ] `T0.2`: Nouride `v0.8.73`, `/health` is `ok`, `nouride config check` passes, runtime `User:Group` documented.
- [ ] `T0.3`: All `confirm on this install first` CLI `--help` outputs inspected and saved.
- [ ] `T0.5`–`T0.6`: Nouride DB snapshot verified + `.nouride/` file backup + portable `--no-secrets` export exist (`0600`).
- [ ] `T0.7`–`T0.8`: All 12 Hermes SQLite snapshots pass `PRAGMA integrity_check`; `.env` and `auth.json` are absent from snapshot.
- [ ] `T0.9`–`T0.10`: Baseline counts JSON and redacted D3 secret scan saved; Decisions D2–D4 confirmed before Phase 1 writes.

---

## Phase 1: Memories, Agent Persona & People

**Phase Execution Plan (max 3 concurrent):**
`[P1-A: T1.1, T1.2, T1.3]` -> `T1.4` -> `T1.5` -> `[P1-B: T1.6, T1.7, T1.8]` -> `T1.9` -> `T1.10`

### T1.1, Stage-parse Hermes `memories/USER.md` on `§` (read-only)
- **Mode:** Parallel Group `P1-A` (with `T1.2`, `T1.3`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only; writes only to staging. Scrubs secret-shaped strings per D3.
- **Command:**
  ```bash
  python3 - <<'PY'
  import json, re
  src = "/srv/migrate/hermes-20261228/hermes-snapshot/memories/USER.md"
  text = open(src, encoding="utf-8").read()
  items = [s.strip() for s in re.split(r"§+|\n+", text) if s.strip()]
  out = "/srv/migrate/hermes-20261228/stage/p1/user_items.json"
  with open(out, "w") as f:
      json.dump([{"idx": i+1, "bucket": "REVIEW_note_or_fact", "text": it} for i, it in enumerate(items)], f, indent=2, ensure_ascii=False)
  print(f"Parsed {len(items)} USER.md items -> {out}")
  PY
  ```
- **Verify:** `stage/p1/user_items.json` exists with non-zero items; operator classifies each line as `note` (permanent preferences/rules for `people/admin.toml`) or `fact` (mutable profile facts for `memory/people/admin.md`) and ensures English wording.

### T1.2, Stage-parse Hermes `memories/MEMORY.md` and unique profile memory diffs (read-only)
- **Mode:** Parallel Group `P1-A` (with `T1.1`, `T1.3`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only; writes to staging. Deduplicates identical lines across the 11 profile `MEMORY.md`/`USER.md` copies (D1).
- **Command:**
  ```bash
  python3 - <<'PY'
  import glob, json, os, re
  snap = "/srv/migrate/hermes-20261228/hermes-snapshot"
  def split_items(path):
      if not os.path.exists(path): return []
      return [s.strip() for s in re.split(r"§+|\n+", open(path, encoding="utf-8").read()) if s.strip()]

  root_mem = split_items(f"{snap}/memories/MEMORY.md")
  seen = set(root_mem)
  prof_extra = {}
  for p in sorted(glob.glob(f"{snap}/profiles/*/memories/*.md")):
      prof = os.path.basename(os.path.dirname(os.path.dirname(p)))
      fn = os.path.basename(p)
      extras = [x for x in split_items(p) if x not in seen]
      if extras:
          prof_extra[f"{prof}/{fn}"] = extras
          seen.update(extras)

  out = "/srv/migrate/hermes-20261228/stage/p1/memory_items.json"
  with open(out, "w") as f:
      json.dump({"root_memory": root_mem, "profile_extras": prof_extra}, f, indent=2, ensure_ascii=False)
  print(f"Root items: {len(root_mem)}, profile files with unique extras: {len(prof_extra)}")
  PY
  ```
- **Verify:** `stage/p1/memory_items.json` lists root memory lines and only truly unique profile memory entries.

### T1.3, Stage-collect 11 profile `SOUL.md` and `profile.yaml` files for D1 synthesis (read-only)
- **Mode:** Parallel Group `P1-A` (with `T1.1`, `T1.2`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only; writes combined review draft to staging.
- **Command:**
  ```bash
  python3 - <<'PY'
  import glob, os
  snap = "/srv/migrate/hermes-20261228/hermes-snapshot"
  out = "/srv/migrate/hermes-20261228/stage/p1/profile_souls_review.md"
  with open(out, "w", encoding="utf-8") as w:
      w.write("# Hermes Profile SOUL.md & profile.yaml Synthesis Source (D1)\n\n")
      for p in sorted(glob.glob(f"{snap}/profiles/*")):
          prof = os.path.basename(p)
          w.write(f"## Profile: {prof}\n\n")
          for fn in ("profile.yaml", "SOUL.md"):
              fp = os.path.join(p, fn)
              if os.path.isfile(fp) and os.path.getsize(fp) > 0:
                  w.write(f"### {fn}\n```markdown\n{open(fp, encoding='utf-8').read().strip()}\n```\n\n")
  print(f"Wrote {out} ({os.path.getsize(out)} bytes)")
  PY
  ```
- **Verify:** `stage/p1/profile_souls_review.md` contains all non-empty profile `SOUL.md`/`profile.yaml` files.

### T1.4, Build staged Nouride files (`IDENTITY.md`, `SOUL.md`, `MEMORY.md`, `hermes-memory` docs, `admin.md` facts) & scrub D3 secrets
- **Mode:** Sequential | **Depends on:** `T1.1`, `T1.2`, `T1.3`
- **Safety:** Writes to staging only. Enforces Nouride constraints: `IDENTITY.md` headline ≤150 chars (`architecture_agents.md`), `MEMORY.md` English-only & `<32,000` chars (`architecture_agents.md`), `memory/people/admin.md` English-only with `{admin}` audience (`architecture_memory.md`), zero secret hits (D3).
- **Command:**
  ```bash
  STAGE="/srv/migrate/hermes-20261228/stage/p1/out"
  mkdir -p "$STAGE"/{pack,knowledge,people}
  # Copy current nourider pack files as base before manual/curated merge
  cp -a /srv/nouride/.nouride/agents/nourider/{IDENTITY.md,SOUL.md,MEMORY.md} "$STAGE/pack/" 2>/dev/null || true
  cp -a /srv/nouride/.nouride/memory/people/admin.md "$STAGE/people/admin.md" 2>/dev/null || true

  # Operator curates:
  # 1. $STAGE/pack/IDENTITY.md   -> keep Headline <= 150 chars
  # 2. $STAGE/pack/SOUL.md       -> append concise synthesized specialist role notes from profile_souls_review.md
  # 3. $STAGE/pack/MEMORY.md     -> durable working conventions only (English, <32000 chars)
  # 4. $STAGE/knowledge/hermes-infra-facts.md -> machine/homelab facts from root MEMORY.md + unique profile extras
  # 5. $STAGE/people/admin_notes.txt          -> stable USER.md rules (for people/admin.toml notes)
  # 6. $STAGE/people/admin.md                 -> mutable USER.md facts in English with {admin} audience

  # Validate staged character limits & zero leaked secrets
  python3 - <<'PY'
  import glob, os, re
  stage = "/srv/migrate/hermes-20261228/stage/p1/out"
  mem = f"{stage}/pack/MEMORY.md"
  if os.path.exists(mem):
      n = len(open(mem, encoding="utf-8").read())
      assert n < 32000, f"MEMORY.md too large ({n} >= 32000)"
      print(f"MEMORY.md chars: {n}/32000 OK")
  ident = f"{stage}/pack/IDENTITY.md"
  if os.path.exists(ident):
      for line in open(ident, encoding="utf-8"):
          if "Headline:" in line:
              hl = line.split("Headline:", 1)[1].strip().strip("*")
              assert len(hl) <= 150, f"Headline too long ({len(hl)} > 150)"
              print(f"Headline len: {len(hl)}/150 OK")
  rx = re.compile(r"(\b\d{8,11}:[A-Za-z0-9_-]{35}\b|\bsk-[A-Za-z0-9_-]{20,}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
  for fp in glob.glob(f"{stage}/**/*", recursive=True):
      if os.path.isfile(fp):
          txt = open(fp, encoding="utf-8", errors="ignore").read()
          assert not rx.search(txt), f"Secret pattern found in {fp}!"
  print("Secret scrub check: PASS")
  PY
  ```
- **Verify:** Script prints `OK` for `MEMORY.md` size, `Headline` length, and `Secret scrub check: PASS`.

### T1.5, Backup target Nouride files before Phase 1 writes
- **Mode:** Sequential | **Depends on:** `T1.4`
- **Safety:** Scoped pre-Phase-1 backup for instant rollback.
- **Command:**
  ```bash
  umask 077
  tar -czf /srv/migrate/hermes-20261228/nouride-backup/pre-phase1.tar.gz \
    -C /srv/nouride/.nouride agents/nourider people memory/people knowledge
  chmod 0600 /srv/migrate/hermes-20261228/nouride-backup/pre-phase1.tar.gz
  ls -lh /srv/migrate/hermes-20261228/nouride-backup/pre-phase1.tar.gz
  ```
- **Verify:** `pre-phase1.tar.gz` created and non-empty.

### T1.6, Deploy `nourider` persona pack files (`IDENTITY.md`, `SOUL.md`, `MEMORY.md`) and reload agent
- **Mode:** Parallel Group `P1-B` (with `T1.7`, `T1.8`; max 3 concurrent) | **Depends on:** `T1.5`
- **Safety:** Preserves ownership (`--reference`), reloads single agent without daemon restart.
- **Command:**
  ```bash
  STAGE="/srv/migrate/hermes-20261228/stage/p1/out/pack"
  DEST="/srv/nouride/.nouride/agents/nourider"
  REF_OWNER=$(stat -c '%u:%g' "$DEST")
  install -m 0644 -o "${REF_OWNER%:*}" -g "${REF_OWNER#*:}" "$STAGE/IDENTITY.md" "$DEST/IDENTITY.md"
  install -m 0644 -o "${REF_OWNER%:*}" -g "${REF_OWNER#*:}" "$STAGE/SOUL.md" "$DEST/SOUL.md"
  install -m 0644 -o "${REF_OWNER%:*}" -g "${REF_OWNER#*:}" "$STAGE/MEMORY.md" "$DEST/MEMORY.md"
  nouride agent reload nourider
  nouride config check
  ```
- **Verify:** `nouride agent reload nourider` and `nouride config check` both exit `0`.

### T1.7, Create and populate knowledge collection `hermes-memory`
- **Mode:** Parallel Group `P1-B` (with `T1.6`, `T1.8`; max 3 concurrent) | **Depends on:** `T1.5`
- **Safety:** Uses stdin redirection (`< file`) per `manual_knowledge.md` so it works even if `nouride` drops privileges to a service user. **`confirm on this install first`**: check whether `nouride knowledge add - --to hermes-memory` auto-creates the collection or requires pre-creating `/srv/nouride/.nouride/knowledge/hermes-memory/` first. (A folder created by hand defaults to **admins only**, matching moo's admin account.)
- **Command:**
  ```bash
  KNOW_DIR="/srv/nouride/.nouride/knowledge/hermes-memory"
  REF_OWNER=$(stat -c '%u:%g' /srv/nouride/.nouride/knowledge)
  mkdir -p "$KNOW_DIR"
  chown "$REF_OWNER" "$KNOW_DIR"
  for doc in /srv/migrate/hermes-20261228/stage/p1/out/knowledge/*.md; do
    bn=$(basename "$doc")
    nouride knowledge add - --name "$bn" --to hermes-memory < "$doc"
  done
  nouride knowledge reindex hermes-memory
  nouride knowledge
  ```
- **Verify:** `nouride knowledge` lists `hermes-memory` with the added document(s), readable by admins.

### T1.8, Update `moo`'s permanent notes in People (`people/admin.toml`)
- **Mode:** Parallel Group `P1-B` (with `T1.6`, `T1.7`; max 3 concurrent) | **Depends on:** `T1.5`
- **Safety:** Uses `nouride people set` (which automatically keeps `<key>.toml.bak.N` backups per `reference_config.md`). Does **not** add Telegram IDs yet (done in Phase 4 after `gateway_routing` verification).
- **Command:**
  ```bash
  NOTES=$(cat /srv/migrate/hermes-20261228/stage/p1/out/people/admin_notes.txt)
  nouride people set admin --name "moo" --note "$NOTES"
  nouride people
  ```
- **Verify:** `nouride people` shows `admin` (`moo`) with the migrated notes; `/srv/nouride/.nouride/people/admin.toml` is valid TOML.

### T1.9, Write `moo`'s curated facts to `memory/people/admin.md` and verify reindex
- **Mode:** Sequential | **Depends on:** `T1.6`, `T1.7`, `T1.8`
- **Safety:** **`confirm on this install first`** how `nouride memory reindex` indexes manually authored facts in `memory/people/admin.md` (specifically whether `{admin}` without a `([[episode-id]])` link is accepted, or if a synthetic source episode is needed). Test with 1–2 lines first if unsure.
- **Command:**
  ```bash
  DEST="/srv/nouride/.nouride/memory/people/admin.md"
  REF_OWNER=$(stat -c '%u:%g' /srv/nouride/.nouride/memory/people)
  install -m 0644 -o "${REF_OWNER%:*}" -g "${REF_OWNER#*:}" \
    /srv/migrate/hermes-20261228/stage/p1/out/people/admin.md "$DEST"
  nouride memory reindex
  nouride memory changes --person admin || true
  ```
- **Verify:** `nouride memory reindex` exits `0` with no parse warnings for `people/admin.md` (check `nouride logs -n 30 --level warn`).

### T1.10, Verify Phase 1 searchability in knowledge and memory
- **Mode:** Sequential | **Depends on:** `T1.9`
- **Safety:** Read-only.
- **Command:**
  ```bash
  nouride knowledge search "TrueNAS" --in hermes-memory
  nouride people
  nouride doctor
  ```
- **Verify:** `nouride knowledge search` returns the migrated doc, `nouride people` displays `moo`'s notes, and `nouride doctor` reports no new errors.

### Phase 1 Rollback
```bash
# [CONFIRM REQUIRED] Restore Phase 1 targets to pre-Phase-1 backup
tar -xzf /srv/migrate/hermes-20261228/nouride-backup/pre-phase1.tar.gz -C /srv/nouride/.nouride
nouride agent reload nourider
nouride memory reindex
nouride knowledge reindex
```

### Phase 1 Verification Checklist
- [ ] `T1.6`: `nourider` `IDENTITY.md` (headline ≤150 chars), `SOUL.md`, `MEMORY.md` (<32,000 chars, English) reloaded cleanly.
- [ ] `T1.7`: `nouride knowledge` lists `hermes-memory`; `nouride knowledge search` finds a known Hermes infra fact.
- [ ] `T1.8`: `nouride people` shows `admin` (`moo`) with `USER.md` permanent notes.
- [ ] `T1.9`: `nouride memory reindex` succeeds with zero warnings on `memory/people/admin.md`.
- [ ] `T1.4`: Zero secret patterns present in any written pack, knowledge, or people file.

---

## Phase 2: Conversation History (Combined `default` Profile, D1)

**Phase Execution Plan (max 3 concurrent):**
`[P2-A: T2.1, T2.2]` -> `T2.3` -> `T2.4` -> `T2.5` -> `T2.6` -> `T2.7` -> `T2.8` -> `T2.9` -> `T2.10`

### T2.1, Inspect existing Nouride episode files and `memory` settings (read-only)
- **Mode:** Parallel Group `P2-A` (with `T2.2`; max 3 concurrent) | **Depends on:** Phase 1
- **Safety:** Read-only. Establishes ground-truth episode YAML frontmatter and transcript format on **`v0.8.73`** (**`confirm on this install first`**).
- **Command:**
  ```bash
  nouride memory | tee /srv/migrate/hermes-20261228/logs/t2.1-memory-settings.txt
  SAMPLE_EP=$(find /srv/nouride/.nouride/memory/episodes -type f -name '*.md' 2>/dev/null | sort | tail -n 1)
  if [ -n "$SAMPLE_EP" ]; then
    echo "=== Sample existing episode: $SAMPLE_EP ==="
    head -n 60 "$SAMPLE_EP" | tee /srv/migrate/hermes-20261228/logs/t2.1-sample-episode.md
  else
    echo "No existing episodes yet; create one short chat turn + /new in 'nouride chat' or web dashboard to capture exact schema."
  fi
  ```
- **Verify:** `t2.1-sample-episode.md` captures the exact frontmatter keys, wikilink syntax, and transcript formatting produced by Nouride `v0.8.73`.

### T2.2, Inspect Hermes `state.db` and `sessions/*.jsonl` schemas (read-only)
- **Mode:** Parallel Group `P2-A` (with `T2.1`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only against snapshot.
- **Command:**
  ```bash
  python3 - <<'PY' > /srv/migrate/hermes-20261228/logs/t2.2-hermes-schemas.txt
  import glob, json, sqlite3
  snap = "/srv/migrate/hermes-20261228/hermes-snapshot"
  c = sqlite3.connect(f"file:{snap}/state.db?mode=ro", uri=True)
  for tbl in ("sessions", "messages", "gateway_routing"):
      print(f"=== {tbl} ===")
      print(c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone()[0])
      for row in c.execute(f"SELECT * FROM {tbl} LIMIT 2"):
          print("  SAMPLE:", str(row)[:300])
  c.close()
  jfiles = sorted(glob.glob(f"{snap}/sessions/*.jsonl"))
  if jfiles:
      print(f"=== Sample JSONL: {jfiles[0]} ===")
      with open(jfiles[0], encoding="utf-8", errors="ignore") as f:
          for i in range(3):
              line = f.readline()
              if not line: break
              obj = json.loads(line)
              print(f"  line {i} keys:", list(obj.keys()))
  PY
  cat /srv/migrate/hermes-20261228/logs/t2.2-hermes-schemas.txt
  ```
- **Verify:** Exact column names for `sessions` and `messages` (timestamps, roles, content, source, profile, title, user/chat IDs) and JSONL record structure are documented.

### T2.3, Run 1-episode canary test to confirm direct-file indexing & DM recall visibility
- **Mode:** Sequential | **Depends on:** `T2.1`
- **Safety:** Writes a single removable canary file (`2026-05-07-0000-hermes-canary.md`), runs `nouride memory reindex`, tests search + show, then cleans it up. **`confirm on this install first`**, if rejected or invisible to `admin`, switch Phase 2 target to the documented fallback: knowledge collection `hermes-history` via `nouride knowledge add`.
- **Command:**
  ```bash
  CANARY_DIR="/srv/nouride/.nouride/memory/episodes/2026/05"
  CANARY="$CANARY_DIR/2026-05-07-0000-hermes-canary.md"
  REF_OWNER=$(stat -c '%u:%g' /srv/nouride/.nouride/memory)
  mkdir -p "$CANARY_DIR" && chown -R "$REF_OWNER" /srv/nouride/.nouride/memory/episodes/2026
  # Adjust frontmatter keys below to match t2.1-sample-episode.md verbatim!
  cat > "$CANARY" <<'EOF'
  ---
  id: 2026-05-07-0000-hermes-canary
  type: episode
  status: summarized
  kind: dm
  chat: "telegram:599604156"
  started: "2026-05-07T00:00:00Z"
  ended: "2026-05-07T00:05:00Z"
  day: "[[2026-05-07]]"
  agents:
    - "[[nourider]]"
  people:
    - "[[admin]]"
  tags:
    - hermes-import
    - default
  importance: 2
  summary: "Canary test episode verifying Hermes migration frontmatter indexing."
  ---

  ## Summary
  Canary test episode verifying Hermes migration frontmatter indexing. Unique marker: HERMES_CANARY_98231.

  ## Transcript
  00:00 · moo: Testing HERMES_CANARY_98231 migration visibility.
  00:01 · nourider: Confirmed canary indexed.
  EOF
  chown "$REF_OWNER" "$CANARY"
  nouride memory reindex
  nouride memory episodes "HERMES_CANARY_98231" --person admin --limit 5
  nouride memory show 2026-05-07-0000-hermes-canary
  # Clean up canary after confirming pass
  rm -f "$CANARY"
  nouride memory reindex
  ```
- **Verify:** `nouride memory episodes "HERMES_CANARY_98231" --person admin` returns `2026-05-07-0000-hermes-canary` and `nouride memory show` displays both summary and transcript. (If not, fix frontmatter to match `t2.1-sample-episode.md` and re-test; if direct episode files are unsupported, pivot Phase 2 to `knowledge/hermes-history`.)

### T2.4, Preserve historical transcripts by checking/setting `[memory] transcript_days = 0`
- **Mode:** Sequential | **Depends on:** `T2.1`
- **Safety:** Hermes history starts `2026-05-07` (~235 days old). Nouride's default `transcript_days = 180` will compact and strip May–June 2026 transcripts on the very first nightly pass! Setting `0` keeps transcripts forever (`reference_config.md`). **`confirm on this install first`** (`nouride config set` introduced in `0.8.73`).
- **Command:**
  ```bash
  nouride config get memory.transcript_days
  nouride config set memory.transcript_days 0
  nouride config get memory.transcript_days
  nouride config check
  ```
- **Verify:** `nouride config get memory.transcript_days` reports `0` and `nouride config check` exits `0`.

### T2.5, Write converter script `hermes_to_nouride_episodes.py` into staging
- **Mode:** Sequential | **Depends on:** `T2.2`, `T2.3`
- **Safety:** Read-only on Hermes snapshots (`mode=ro`), writes strictly to `/srv/migrate/hermes-20261228/stage/p2/episodes/`. Implements D1 (merges root + 11 profile DBs into `default`, tagging profile name), D2 (default: skip 0-message sessions, `importance: 1` for `cron`, skip `subagent`), D3 (regex redaction of tokens/keys), D4 (JSONL gap-fill for missing session IDs, skipping record 0 tool-schema dump), ≤4 tags per episode, and `people: ["[[admin]]"]` so DM recall sees them.
- **Command:**
  ```bash
  cat > /srv/migrate/hermes-20261228/stage/p2/hermes_to_nouride_episodes.py <<'PY'
  #!/usr/bin/env python3
  """Convert Hermes root + 11 profile state.db (+ missing JSONL) into Nouride episodes (staging)."""
  import argparse, datetime as dt, glob, json, os, re, sqlite3
  from concurrent.futures import ThreadPoolExecutor

  SECRET_PATTERNS = [
      (re.compile(r"\b\d{8,11}:[A-Za-z0-9_-]{35}\b"), "[REDACTED_TELEGRAM_TOKEN]"),
      (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "[REDACTED_API_KEY]"),
      (re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}\b"), "[REDACTED_GH_TOKEN]"),
      (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
      (re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"), "Bearer [REDACTED]"),
      (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
  ]

  def redact(text: str) -> str:
      if not text:
          return ""
      for rx, repl in SECRET_PATTERNS:
          text = rx.sub(repl, text)
      return text

  def yaml_quote(s: str) -> str:
      return json.dumps(s, ensure_ascii=False)

  def norm_ts(val):
      if val is None:
          return dt.datetime(2026, 5, 7, tzinfo=dt.timezone.utc)
      if isinstance(val, (int, float)):
          if val > 1e12:
              val /= 1000.0
          return dt.datetime.fromtimestamp(val, tz=dt.timezone.utc)
      s = str(val).strip().replace("Z", "+00:00")
      try:
          d = dt.datetime.fromisoformat(s)
          return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
      except ValueError:
          return dt.datetime(2026, 5, 7, tzinfo=dt.timezone.utc)

  def slug(s: str, maxlen: int = 32) -> str:
      return re.sub(r"[^a-z0-9-]+", "-", (s or "x").lower()).strip("-")[:maxlen] or "x"

  def convert_db(db_path: str, profile_tag: str, out_dir: str, include_empty: bool, skip_subagent: bool, skip_cron: bool):
      # NOTE: Verify exact column names against logs/t2.2-hermes-schemas.txt before bulk run!
      c = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
      c.row_factory = sqlite3.Row
      scols = {r[1] for r in c.execute("PRAGMA table_info(sessions)")}
      mcols = {r[1] for r in c.execute("PRAGMA table_info(messages)")}
      ts_col = "created_at" if "created_at" in mcols else ("timestamp" if "timestamp" in mcols else None)
      s_start_col = "started_at" if "started_at" in scols else ("created_at" if "created_at" in scols else None)
      s_end_col = "ended_at" if "ended_at" in scols else ("updated_at" if "updated_at" in scols else s_start_col)

      seen_ids, stats = set(), {"written": 0, "skipped_empty": 0, "skipped_filter": 0, "messages": 0}
      for sess in c.execute("SELECT * FROM sessions"):
          sid = str(sess["id"])
          seen_ids.add(sid)
          source = (sess["source"] if "source" in scols and sess["source"] else "unknown").lower()
          if skip_subagent and source == "subagent":
              stats["skipped_filter"] += 1
              continue
          if skip_cron and source == "cron":
              stats["skipped_filter"] += 1
              continue

          order = f"ORDER BY {ts_col}, rowid" if ts_col else "ORDER BY rowid"
          msgs = c.execute(f"SELECT * FROM messages WHERE session_id=? {order}", (sid,)).fetchall()
          if not msgs and not include_empty:
              stats["skipped_empty"] += 1
              continue

          start_dt = norm_ts(sess[s_start_col] if s_start_col else (msgs[0][ts_col] if msgs and ts_col else None))
          end_dt = norm_ts(sess[s_end_col] if s_end_col else (msgs[-1][ts_col] if msgs and ts_col else start_dt))
          day = start_dt.strftime("%Y-%m-%d")
          ep_id = f"{day}-{start_dt.strftime('%H%M')}-hermes-{slug(profile_tag,12)}-{slug(sid,16)}"

          title = redact((sess["title"] if "title" in scols and sess["title"] else "")).strip()
          if not title and msgs:
              first_user = next((m["content"] for m in msgs if str(m["role"]).lower() == "user" and m["content"]), msgs[0]["content"])
              title = redact(str(first_user or "")).replace("\n", " ").strip()[:160]
          summary = title or f"Imported Hermes {source} session ({profile_tag})"

          kind = "cron" if source == "cron" else ("group" if "group" in source else "dm")
          importance = 1 if source == "cron" else 3
          # Cap at 4 tags per Nouride memory rules
          tags = list(dict.fromkeys(["hermes-import", slug(profile_tag, 20), slug(source, 20)]))[:4]

          lines = []
          for m in msgs:
              mts = norm_ts(m[ts_col]) if ts_col else start_dt
              role = str(m["role"] if "role" in mcols else "user").lower()
              body = redact(str(m["content"] if "content" in mcols and m["content"] is not None else "")).strip()
              if body:
                  lines.append(f"{mts.strftime('%H:%M')} · {role}: {body}")

          rel_dir = os.path.join(out_dir, start_dt.strftime("%Y"), start_dt.strftime("%m"))
          os.makedirs(rel_dir, exist_ok=True)
          out_path = os.path.join(rel_dir, f"{ep_id}.md")
          with open(out_path, "w", encoding="utf-8") as w:
              w.write("---\n")
              w.write(f"id: {ep_id}\n")
              w.write("type: episode\n")
              w.write("status: summarized\n")
              w.write(f"kind: {kind}\n")
              w.write(f"chat: {yaml_quote(f'hermes:{source}:{sid}')}\n")
              w.write(f"started: {yaml_quote(start_dt.isoformat())}\n")
              w.write(f"ended: {yaml_quote(end_dt.isoformat())}\n")
              w.write(f"day: {yaml_quote(f'[[{day}]]')}\n")
              w.write("agents:\n  - \"[[nourider]]\"\n")
              w.write("people:\n  - \"[[admin]]\"\n")
              w.write("tags:\n")
              for t in tags:
                  w.write(f"  - {t}\n")
              w.write(f"importance: {importance}\n")
              w.write(f"summary: {yaml_quote(summary)}\n")
              w.write("---\n\n")
              w.write(f"## Summary\n{summary}\n\n")
              w.write("## Transcript\n" + ("\n".join(lines) if lines else "(no text messages)") + "\n")
          stats["written"] += 1
          stats["messages"] += len(msgs)
      c.close()
      return profile_tag, seen_ids, stats

  def main():
      ap = argparse.ArgumentParser()
      ap.add_argument("--snap", default="/srv/migrate/hermes-20261228/hermes-snapshot")
      ap.add_argument("--out", default="/srv/migrate/hermes-20261228/stage/p2/episodes")
      ap.add_argument("--include-empty", action="store_true")
      ap.add_argument("--include-subagent", action="store_true")
      ap.add_argument("--skip-cron", action="store_true")
      ap.add_argument("--include-jsonl", action="store_true", default=True)
      args = ap.parse_args()

      jobs = [(f"{args.snap}/state.db", "default")]
      for p in sorted(glob.glob(f"{args.snap}/profiles/*/state.db")):
          jobs.append((p, os.path.basename(os.path.dirname(p))))

      all_seen, report = set(), {}
      # Batched concurrency <= 3
      with ThreadPoolExecutor(max_workers=3) as ex:
          futs = [ex.submit(convert_db, db, prof, args.out, args.include_empty, not args.include_subagent, args.skip_cron) for db, prof in jobs]
          for f in futs:
              prof, sids, st = f.result()
              all_seen |= sids
              report[prof] = st

      # D4: JSONL gap-fill (sessions absent from all 12 DBs; skip record 0 tool-schema dump)
      jsonl_written = 0
      if args.include_jsonl:
          for jf in sorted(glob.glob(f"{args.snap}/sessions/*.jsonl")):
              sid = os.path.splitext(os.path.basename(jf))[0]
              if sid in all_seen:
                  continue
              recs = []
              with open(jf, encoding="utf-8", errors="ignore") as f:
                  for idx, line in enumerate(f):
                      if idx == 0:  # Hermes JSONL record 0 is tool-schema dump
                          continue
                      try:
                          recs.append(json.loads(line))
                      except json.JSONDecodeError:
                          continue
              msgs = [r for r in recs if r.get("role") and r.get("content")]
              if not msgs and not args.include_empty:
                  continue
              start_dt = norm_ts(msgs[0].get("timestamp") if msgs else os.path.getmtime(jf))
              day = start_dt.strftime("%Y-%m-%d")
              ep_id = f"{day}-{start_dt.strftime('%H%M')}-hermes-jsonl-{slug(sid,16)}"
              summary = redact(str(msgs[0].get("content", "") if msgs else sid)).replace("\n", " ")[:160]
              rel_dir = os.path.join(args.out, start_dt.strftime("%Y"), start_dt.strftime("%m"))
              os.makedirs(rel_dir, exist_ok=True)
              with open(os.path.join(rel_dir, f"{ep_id}.md"), "w", encoding="utf-8") as w:
                  w.write(f"---\nid: {ep_id}\ntype: episode\nstatus: summarized\nkind: dm\n")
                  w.write(f"chat: {yaml_quote(f'hermes:jsonl:{sid}')}\nstarted: {yaml_quote(start_dt.isoformat())}\n")
                  w.write(f"ended: {yaml_quote(start_dt.isoformat())}\nday: {yaml_quote(f'[[{day}]]')}\n")
                  w.write("agents:\n  - \"[[nourider]]\"\npeople:\n  - \"[[admin]]\"\n")
                  w.write("tags:\n  - hermes-import\n  - default\n  - jsonl\nimportance: 2\n")
                  w.write(f"summary: {yaml_quote(summary)}\n---\n\n## Summary\n{summary}\n\n## Transcript\n")
                  for m in msgs:
                      w.write(f"{start_dt.strftime('%H:%M')} · {str(m['role']).lower()}: {redact(str(m['content']))}\n")
              jsonl_written += 1
      report["jsonl_gap_fill"] = {"written": jsonl_written}
      print(json.dumps(report, indent=2))

  if __name__ == "__main__":
      main()
  PY
  chmod 0700 /srv/migrate/hermes-20261228/stage/p2/hermes_to_nouride_episodes.py
  python3 -m py_compile /srv/migrate/hermes-20261228/stage/p2/hermes_to_nouride_episodes.py
  ```
- **Verify:** `py_compile` exits `0` with no syntax errors. (Adjust frontmatter keys inside script if `T2.3` revealed any schema difference.)

### T2.6, Run episode converter into staging directory (max 3 workers)
- **Mode:** Sequential | **Depends on:** `T2.5`
- **Safety:** Writes strictly to `/srv/migrate/hermes-20261228/stage/p2/episodes/`; touches nothing in Nouride.
- **Command:**
  ```bash
  rm -rf /srv/migrate/hermes-20261228/stage/p2/episodes
  python3 /srv/migrate/hermes-20261228/stage/p2/hermes_to_nouride_episodes.py \
    | tee /srv/migrate/hermes-20261228/logs/t2.6-convert-report.json
  ```
- **Verify:** Exits `0`; total written episodes matches D2/D4 expectations (~1,358 root non-empty + non-empty profile sessions + JSONL gaps).

### T2.7, Validate staged episodes (counts, YAML integrity, D3 secret scan, spot-check 5 types)
- **Mode:** Sequential | **Depends on:** `T2.6`
- **Safety:** Read-only check before any copy into Nouride.
- **Command:**
  ```bash
  python3 - <<'PY'
  import glob, os, re
  base = "/srv/migrate/hermes-20261228/stage/p2/episodes"
  files = sorted(glob.glob(f"{base}/**/*.md", recursive=True))
  assert files, "No staged episode files!"
  rx = re.compile(r"(\b\d{8,11}:[A-Za-z0-9_-]{35}\b|\bsk-[A-Za-z0-9_-]{20,}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
  bad_yaml, bad_sec = 0, 0
  for fp in files:
      txt = open(fp, encoding="utf-8").read()
      if not txt.startswith("---\n") or "\n---\n" not in txt[4:]:
          bad_yaml += 1
      if rx.search(txt):
          bad_sec += 1
  print(f"Staged episodes: {len(files)}, bad_frontmatter: {bad_yaml}, secret_hits: {bad_sec}")
  assert bad_yaml == 0 and bad_sec == 0
  PY
  # Spot-check 5 diverse staged episodes (DM, cron, claude_code, group, profile)
  for tag in telegram cron claude-code group orvix; do
    f=$(grep -rl "^  - $tag$" /srv/migrate/hermes-20261228/stage/p2/episodes | head -n 1 || true)
    echo "=== Spot check [$tag]: ${f:-NONE} ==="
    [ -n "$f" ] && head -n 30 "$f"
  done
  ```
- **Verify:** `bad_frontmatter: 0`, `secret_hits: 0`, and spot-checked episodes look clean and well-formed.

### T2.8, Backup Nouride memory vault before bulk import
- **Mode:** Sequential | **Depends on:** `T2.7`
- **Safety:** Pre-Phase-2 snapshot of `memory/` and SQLite DB.
- **Command:**
  ```bash
  umask 077
  nouride db backup
  tar -czf /srv/migrate/hermes-20261228/nouride-backup/pre-phase2-memory.tar.gz \
    -C /srv/nouride/.nouride memory
  chmod 0600 /srv/migrate/hermes-20261228/nouride-backup/pre-phase2-memory.tar.gz
  ls -lh /srv/migrate/hermes-20261228/nouride-backup/pre-phase2-memory.tar.gz
  ```
- **Verify:** `pre-phase2-memory.tar.gz` created (`0600`) and new DB backup listed.

### T2.9, Copy staged episodes into Nouride vault and run `nouride memory reindex`
- **Mode:** Sequential | **Depends on:** `T2.4`, `T2.8`
- **Safety:** Preserves ownership (`chown`), never overwrites existing non-Hermes episodes (`cp -n` / `rsync --ignore-existing`).
- **Command:**
  ```bash
  REF_OWNER=$(stat -c '%u:%g' /srv/nouride/.nouride/memory/episodes)
  rsync -a --ignore-existing \
    /srv/migrate/hermes-20261228/stage/p2/episodes/ \
    /srv/nouride/.nouride/memory/episodes/
  chown -R "$REF_OWNER" /srv/nouride/.nouride/memory/episodes
  nouride memory reindex
  # Run embed ONLY if semantic search is enabled
  if nouride memory | grep -qi 'semantic.*on\|semantic.*true'; then
    nouride memory embed
  fi
  ```
- **Verify:** `nouride memory reindex` exits `0` with no errors in `nouride logs -n 50 --level warn`.

### T2.10, Verify imported episodes, profile tags, and phrase search
- **Mode:** Sequential | **Depends on:** `T2.9`
- **Safety:** Read-only.
- **Command:**
  ```bash
  nouride memory episodes --tag hermes-import --limit 10
  nouride memory episodes --person admin --limit 10
  nouride memory tags | head -n 40
  # Replace <KNOWN_HERMES_PHRASE> with a distinctive phrase from a real Hermes session
  nouride memory episodes "<KNOWN_HERMES_PHRASE>" --person admin --limit 5
  ```
- **Verify:** Imported episodes appear with `hermes-import` and profile tags; phrase search returns the expected Hermes episode; total count matches `t2.6-convert-report.json` + pre-existing episodes.

### Phase 2 Rollback
```bash
# [CONFIRM REQUIRED] Remove imported Hermes episodes and rebuild SQLite memory index
find /srv/nouride/.nouride/memory/episodes -type f -name '*-hermes-*.md' -delete
nouride memory reindex
# Or full vault restore:
# rm -rf /srv/nouride/.nouride/memory && tar -xzf /srv/migrate/hermes-20261228/nouride-backup/pre-phase2-memory.tar.gz -C /srv/nouride/.nouride && nouride memory reindex
```

### Phase 2 Verification Checklist
- [ ] `T2.3`: Canary episode indexed cleanly and visible to `--person admin` (or fallback `hermes-history` selected).
- [ ] `T2.4`: `[memory] transcript_days = 0` confirmed so May–June 2026 transcripts will not be compacted away.
- [ ] `T2.7`: Zero YAML errors and zero secret hits across all staged episodes.
- [ ] `T2.9`–`T2.10`: `nouride memory reindex` passed; `nouride memory episodes` finds both root and profile sessions under `default` / `admin`.

---

## Phase 3: Skills Migration

**Phase Execution Plan (max 3 concurrent):**
`[P3-A: T3.1, T3.2]` -> `T3.3` -> `T3.4` -> `T3.5` -> `T3.6` -> `T3.7` -> `T3.8` -> `T3.9`

### T3.1, Capture Nouride built-in skill names to prevent accidental shadowing (read-only)
- **Mode:** Parallel Group `P3-A` (with `T3.2`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only. Per `manual_skills.md`, a pool skill with the same name as a built-in **silently outranks** the built-in!
- **Command:**
  ```bash
  nouride skills --all --json > /srv/migrate/hermes-20261228/logs/t3.1-nouride-builtins.json
  nouride skills --all | tee /srv/migrate/hermes-20261228/logs/t3.1-nouride-builtins.txt
  ```
- **Verify:** Built-in skill list saved (expect ~21 built-ins).

### T3.2, Inventory and SHA-256 deduplicate Hermes root (302) and profile (1,520) skills (read-only)
- **Mode:** Parallel Group `P3-A` (with `T3.1`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only. Skips `.archive`, detects duplicate names across categories and profiles, compares hashes.
- **Command:**
  ```bash
  python3 - <<'PY' > /srv/migrate/hermes-20261228/logs/t3.2-skills-inventory.json
  import glob, hashlib, json, os, re

  snap = "/srv/migrate/hermes-20261228/hermes-snapshot"
  def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()
  def parse_name(p):
      txt = open(p, encoding="utf-8", errors="ignore").read()
      m = re.search(r"^name:\s*['\"]?([^'\"\n]+)", txt, re.M)
      return (m.group(1).strip() if m else os.path.basename(os.path.dirname(p))).lower()

  roots = [p for p in sorted(glob.glob(f"{snap}/skills/**/SKILL.md", recursive=True)) if "/.archive/" not in p]
  profs = [p for p in sorted(glob.glob(f"{snap}/profiles/*/skills/**/SKILL.md", recursive=True)) if "/.archive/" not in p]

  by_name = {}
  for origin, paths in (("root", roots), ("profile", profs)):
      for p in paths:
          nm = parse_name(p)
          by_name.setdefault(nm, []).append({"origin": origin, "path": p, "sha256": sha(p)})

  conflicts = {k: v for k, v in by_name.items() if len({x["sha256"] for x in v}) > 1}
  print(json.dumps({
      "root_non_archive": len(roots),
      "profile_non_archive": len(profs),
      "unique_names": len(by_name),
      "hash_conflicts_count": len(conflicts),
      "hash_conflicts": conflicts,
  }, indent=2))
  PY
  python3 -c 'import json; d=json.load(open("/srv/migrate/hermes-20261228/logs/t3.2-skills-inventory.json")); print({k:v for k,v in d.items() if k!="hash_conflicts"})'
  ```
- **Verify:** Inventory JSON shows exact unique skill count and lists any same-name hash conflicts for manual resolution.

### T3.3, Stage-convert Hermes skills to Nouride format (omit `author:`, scrub secrets, avoid built-in collisions)
- **Mode:** Sequential | **Depends on:** `T3.1`, `T3.2`
- **Safety:** Writes strictly to `/srv/migrate/hermes-20261228/stage/p3/skills/`.
  - **CRITICAL (`manual_skills.md`)**: **Omit `author:`** in frontmatter so Nouride's weekly review treats them as human-written and does not auto-tighten or archive them after 45 days unread!
  - **Collision guard**: Any Hermes skill matching a Nouride built-in name is prefixed `hermes-<name>` instead of shadowing the built-in.
  - **D3 scrub**: Redacts any token/key patterns before writing.
- **Command:**
  ```bash
  python3 - <<'PY'
  import glob, hashlib, json, os, re, shutil

  snap = "/srv/migrate/hermes-20261228/hermes-snapshot"
  out_root = "/srv/migrate/hermes-20261228/stage/p3/skills"
  shutil.rmtree(out_root, ignore_errors=True)
  os.makedirs(out_root, exist_ok=True)

  # Load Nouride built-in names from T3.1
  builtins_txt = open("/srv/migrate/hermes-20261228/logs/t3.1-nouride-builtins.txt").read()
  builtins = set(re.findall(r"^\s*([a-z0-9][a-z0-9_-]*)\b", builtins_txt, re.M))

  SECRET_RX = [
      (re.compile(r"\b\d{8,11}:[A-Za-z0-9_-]{35}\b"), "<TELEGRAM_BOT_TOKEN>"),
      (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "<API_KEY>"),
      (re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}\b"), "<GITHUB_TOKEN>"),
      (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "<PRIVATE_KEY>"),
  ]
  def scrub(s):
      for rx, r in SECRET_RX: s = rx.sub(r, s)
      return s

  # Prefer root copy over profile copy when name matches
  candidates = [p for p in sorted(glob.glob(f"{snap}/skills/**/SKILL.md", recursive=True)) if "/.archive/" not in p]
  candidates += [p for p in sorted(glob.glob(f"{snap}/profiles/*/skills/**/SKILL.md", recursive=True)) if "/.archive/" not in p]

  installed, renamed_collisions = {}, []
  for p in candidates:
      txt = open(p, encoding="utf-8", errors="ignore").read()
      m = re.match(r"^---\n(.*?)\n---\n(.*)$", txt, re.S)
      fm_raw, body = (m.group(1), m.group(2)) if m else ("", txt)
      nm_m = re.search(r"^name:\s*['\"]?([^'\"\n]+)", fm_raw, re.M)
      desc_m = re.search(r"^description:\s*['\"]?([^\n]+)", fm_raw, re.M)
      raw_name = (nm_m.group(1).strip() if nm_m else os.path.basename(os.path.dirname(p))).lower()
      slug = re.sub(r"[^a-z0-9-]+", "-", raw_name).strip("-")
      if not slug or slug in installed:
          continue
      final_name = f"hermes-{slug}" if slug in builtins else slug
      if final_name != slug:
          renamed_collisions.append((slug, final_name))

      desc = scrub((desc_m.group(1).strip().strip("'\"") if desc_m else f"Migrated Hermes skill: {slug}."))
      # Ensure description is concise (1-2 sentences, first sentence standalone)
      desc = desc[:240]
      body_clean = scrub(body).strip()

      dest_dir = os.path.join(out_root, final_name)
      os.makedirs(dest_dir, exist_ok=True)
      # Copy companion scripts/files in same skill folder (excluding .git/.archive)
      src_dir = os.path.dirname(p)
      for entry in os.listdir(src_dir):
          if entry in ("SKILL.md", ".git", ".archive"): continue
          sp = os.path.join(src_dir, entry)
          dp = os.path.join(dest_dir, entry)
          if os.path.isfile(sp): shutil.copy2(sp, dp)
          elif os.path.isdir(sp): shutil.copytree(sp, dp, dirs_exist_ok=True)

      # Intentionally omit `author:` so weekly review never auto-archives human skills
      with open(os.path.join(dest_dir, "SKILL.md"), "w", encoding="utf-8") as w:
          w.write("---\n")
          w.write(f"name: {final_name}\n")
          w.write(f"description: {json.dumps(desc, ensure_ascii=False)}\n")
          w.write("---\n\n")
          w.write(body_clean + "\n")
      installed[final_name] = p

  print(json.dumps({"staged_skills": len(installed), "renamed_builtin_collisions": renamed_collisions}, indent=2))
  PY
  ```
- **Verify:** Staged skill count matches unique non-archived skills; any built-in collisions were safely renamed `hermes-*`.

### T3.4, Validate staged skills (zero secrets, valid frontmatter, prompt-bloat triage list)
- **Mode:** Sequential | **Depends on:** `T3.3`
- **Safety:** Read-only. Per `manual_skills.md`, **every enabled skill adds a line to every system prompt**. Generates `stage/p3/active-skills.txt` (curated core skills to leave ON) so the remaining skills can be switched OFF by default in `agents/nourider/skills.toml` (still present in the pool, toggleable anytime via `nouride skills on <skill> nourider`).
- **Command:**
  ```bash
  python3 - <<'PY'
  import glob, os, re
  base = "/srv/migrate/hermes-20261228/stage/p3/skills"
  rx = re.compile(r"(\b\d{8,11}:[A-Za-z0-9_-]{35}\b|\bsk-[A-Za-z0-9_-]{20,}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
  all_names = []
  for fp in sorted(glob.glob(f"{base}/*/SKILL.md")):
      txt = open(fp, encoding="utf-8").read()
      assert txt.startswith("---\nname: "), f"Bad frontmatter: {fp}"
      assert "\nauthor:" not in txt.split("---", 2)[1], f"Unexpected author: in {fp}"
      assert not rx.search(txt), f"Secret hit in {fp}"
      all_names.append(os.path.basename(os.path.dirname(fp)))
  with open("/srv/migrate/hermes-20261228/stage/p3/all-staged-skills.txt", "w") as f:
      f.write("\n".join(all_names) + "\n")
  print(f"Validated {len(all_names)} staged skills; zero secret hits, zero author: lines.")
  PY
  # Operator creates /srv/migrate/hermes-20261228/stage/p3/active-skills.txt (recommended <= 30 core skills)
  touch /srv/migrate/hermes-20261228/stage/p3/active-skills.txt
  ```
- **Verify:** Validation passes with zero secret hits and zero `author:` lines; operator populates `stage/p3/active-skills.txt` with core always-on skills.

### T3.5, Backup Nouride skill pool and `nourider/skills.toml`
- **Mode:** Sequential | **Depends on:** `T3.4`
- **Safety:** Pre-Phase-3 backup.
- **Command:**
  ```bash
  umask 077
  tar -czf /srv/migrate/hermes-20261228/nouride-backup/pre-phase3-skills.tar.gz \
    -C /srv/nouride/.nouride agents/skills agents/nourider/skills.toml 2>/dev/null || \
  tar -czf /srv/migrate/hermes-20261228/nouride-backup/pre-phase3-skills.tar.gz \
    -C /srv/nouride/.nouride agents/skills
  chmod 0600 /srv/migrate/hermes-20261228/nouride-backup/pre-phase3-skills.tar.gz
  ls -lh /srv/migrate/hermes-20261228/nouride-backup/pre-phase3-skills.tar.gz
  ```
- **Verify:** `pre-phase3-skills.tar.gz` exists (`0600`).

### T3.6, Copy staged skills into Nouride skill pool
- **Mode:** Sequential | **Depends on:** `T3.5`
- **Safety:** Preserves ownership; never overwrites pre-existing pool skills (`--ignore-existing`).
- **Command:**
  ```bash
  REF_OWNER=$(stat -c '%u:%g' /srv/nouride/.nouride/agents/skills)
  rsync -a --ignore-existing \
    /srv/migrate/hermes-20261228/stage/p3/skills/ \
    /srv/nouride/.nouride/agents/skills/
  chown -R "$REF_OWNER" /srv/nouride/.nouride/agents/skills
  ls /srv/nouride/.nouride/agents/skills | wc -l
  ```
- **Verify:** Directory count matches staged skill count (+ any pre-existing pool skills).

### T3.7, Generate `agents/nourider/skills.toml` to disable non-core migrated skills by default
- **Mode:** Sequential | **Depends on:** `T3.6`
- **Safety:** Prevents 300+ migrated skills from bloating every LLM prompt (`manual_skills.md`). Preserves any existing `skills.toml` entries.
- **Command:**
  ```bash
  python3 - <<'PY'
  import os
  all_s = [l.strip() for l in open("/srv/migrate/hermes-20261228/stage/p3/all-staged-skills.txt") if l.strip()]
  active = {l.strip() for l in open("/srv/migrate/hermes-20261228/stage/p3/active-skills.txt") if l.strip()}
  off_list = [s for s in all_s if s not in active]
  out = "/srv/migrate/hermes-20261228/stage/p3/skills.toml"
  with open(out, "w") as w:
      w.write("[skills]\n")
      for s in off_list:
          w.write(f'"{s}" = false\n')
  print(f"Prepared skills.toml: {len(active)} active, {len(off_list)} disabled by default")
  PY
  REF_OWNER=$(stat -c '%u:%g' /srv/nouride/.nouride/agents/nourider)
  install -m 0644 -o "${REF_OWNER%:*}" -g "${REF_OWNER#*:}" \
    /srv/migrate/hermes-20261228/stage/p3/skills.toml \
    /srv/nouride/.nouride/agents/nourider/skills.toml
  nouride agent reload nourider
  ```
- **Verify:** `nouride agent reload nourider` exits `0`.

### T3.8, Audit loaded skills, missing software (`needs_tools`/`requires`), and `nouride doctor`
- **Mode:** Sequential | **Depends on:** `T3.7`
- **Safety:** Read-only.
- **Command:**
  ```bash
  nouride skills --all | tee /srv/migrate/hermes-20261228/logs/t3.8-skills-all.txt | head -n 60
  nouride skills nourider -v | tee /srv/migrate/hermes-20261228/logs/t3.8-skills-nourider.txt | head -n 60
  nouride doctor | tee /srv/migrate/hermes-20261228/logs/t3.8-doctor.txt || true
  ```
- **Verify:** Active skills appear under `nouride skills nourider -v`; built-ins are intact (not shadowed); any missing host binaries reported by `doctor` are noted.

### T3.9, Spot-check 5 active skills load cleanly
- **Mode:** Sequential | **Depends on:** `T3.8`
- **Safety:** Read-only.
- **Command:**
  ```bash
  head -n 5 /srv/migrate/hermes-20261228/stage/p3/active-skills.txt | while read -r s; do
    [ -z "$s" ] && continue
    echo "=== Skill: $s ==="
    grep -F "$s" /srv/migrate/hermes-20261228/logs/t3.8-skills-nourider.txt || echo "NOT ACTIVE: $s"
  done
  ```
- **Verify:** All 5 spot-checked skills appear as active in `t3.8-skills-nourider.txt`.

### Phase 3 Rollback
```bash
# [CONFIRM REQUIRED] Restore skill pool and nourider/skills.toml
rm -rf /srv/nouride/.nouride/agents/skills
tar -xzf /srv/migrate/hermes-20261228/nouride-backup/pre-phase3-skills.tar.gz -C /srv/nouride/.nouride
nouride agent reload nourider
```

### Phase 3 Verification Checklist
- [ ] `T3.1`–`T3.3`: No Nouride built-in skill shadowed by a migrated Hermes skill.
- [ ] `T3.4`: Zero secret patterns and zero `author:` lines in migrated `SKILL.md` files.
- [ ] `T3.7`–`T3.8`: `nouride skills --all` shows full pool; `nouride skills nourider -v` shows only curated active skills (prompt bloat avoided).
- [ ] `T3.8`: `nouride doctor` reports no broken skill packs.

---

## Phase 4: Telegram Bot Migration (Nouride Native Gateway)

> Dedicated section cross-checked against `gateways_telegram.md`, `gateways_overview.md`, `manual_access.md`, and `start_connect-chat.md`.

### Key Architecture Rules from Official Docs
1. **Long polling only (`gateways_telegram.md`):** Webhook mode is not implemented (`mode = "webhook"` is refused). **Never run `hermes-gateway` and Nouride polling the same Telegram bot token simultaneously** (`cli_reference.md`, `manual_maintenance.md`).
2. **Gateway naming (`gateways_overview.md`):** `[gateways.telegram.nourider]` yields gateway ID **`telegram:nourider`** (do **not** use `--name telegram-nourider`, which would create `telegram:telegram-nourider`). One Telegram connection per agent.
3. **Restart required (`start_connect-chat.md`, `gateways_overview.md`):** Adapters are built at boot. A saved gateway shows "not started" until `nouride restart --wait`.
4. **People IDs vs Access IDs (`manual_access.md`, `reference_config.md`):**
   - `people/<key>.toml` `ids` MUST be **`platform:account`** (`telegram:599604156`). Bare numbers and `telegram:nourider:599604156` are **refused**.
   - `nouride access allow` MUST be **`<gateway:sender>`** (`telegram:nourider:599604156`), or `--from <file> --gateway telegram:nourider`.
5. **Group Privacy (`gateways_telegram.md`):** By default Telegram delivers only commands and replies (not `@username` mentions) in groups. Fix via `@BotFather` → `/setprivacy` → **Disable** (then remove & re-add bot in each group), OR make the bot a group admin.
6. **Alerts (`gateways_overview.md`, `manual_maintenance.md`):** Configure `[alerts] gateway = "telegram:nourider"` and `chat_id = "<moo's DM id>"` so dead gateways/disk alerts reach Telegram.

**Phase Execution Plan (max 3 concurrent):**
`[P4-A: T4.1, T4.2]` -> `T4.3` -> `T4.4` -> `T4.5` -> `[P4-B: T4.6, T4.7, T4.8]` -> `T4.9` -> `T4.10` -> `T4.11` -> `T4.12` -> `T4.13`

### T4.1, Audit Hermes Telegram config and `gateway_routing` for real human IDs and group IDs (read-only)
- **Mode:** Parallel Group `P4-A` (with `T4.2`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only. Specifically audits `599604156`, `5030760003`, and **`8291635011`** (draft called it "primary bot undeliverable", **never** add a bot ID to human `people/admin.toml` or `access allow`!).
- **Command:**
  ```bash
  python3 - <<'PY' > /srv/migrate/hermes-20261228/logs/t4.1-telegram-audit.txt
  import sqlite3, yaml
  snap = "/srv/migrate/hermes-20261228/hermes-snapshot"
  cfg = yaml.safe_load(open(f"{snap}/config.yaml", encoding="utf-8"))
  tg = cfg.get("telegram") or cfg.get("gateways", {}).get("telegram") or {}
  # Redact any inline token field if present
  safe_tg = {k: ("<REDACTED>" if "token" in k.lower() else v) for k, v in (tg.items() if isinstance(tg, dict) else [])}
  print("=== Hermes config.yaml telegram block (redacted) ===")
  print(yaml.safe_dump(safe_tg, sort_keys=False))

  c = sqlite3.connect(f"file:{snap}/state.db?mode=ro", uri=True)
  print("=== gateway_routing sample & distinct IDs ===")
  cols = [r[1] for r in c.execute("PRAGMA table_info(gateway_routing)")]
  print("Columns:", cols)
  for row in c.execute("SELECT * FROM gateway_routing LIMIT 40"):
      print(" ", row)
  c.close()
  PY
  cat /srv/migrate/hermes-20261228/logs/t4.1-telegram-audit.txt
  ```
- **Verify:** Confirms exact verified human Telegram user IDs (e.g., `599604156`, `5030760003`), confirms `8291635011` is excluded if it is a bot ID, and lists any Telegram group chat IDs (`-100...`) that need bindings or privacy adjustments.

### T4.2, Confirm single-poller cutover path (Path A staging bot vs Path B direct) and backup config/people
- **Mode:** Parallel Group `P4-A` (with `T4.1`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Backups `config.toml` and `people/` before any Phase 4 change; checks `hermes-gateway` active state.
- **Command:**
  ```bash
  umask 077
  systemctl is-active hermes-gateway || true
  tar -czf /srv/migrate/hermes-20261228/nouride-backup/pre-phase4-gateway.tar.gz \
    -C /srv/nouride/.nouride config.toml people agents/nourider/config.toml
  chmod 0600 /srv/migrate/hermes-20261228/nouride-backup/pre-phase4-gateway.tar.gz
  ls -lh /srv/migrate/hermes-20261228/nouride-backup/pre-phase4-gateway.tar.gz
  ```
- **Verify:** Backup created (`0600`). Operator confirms **Path A** (staging BotFather token while `hermes-gateway` remains up) OR **Path B** (`[CONFIRM REQUIRED]` stop `hermes-gateway` before `T4.9` restart).

### T4.3, Store Telegram bot token in Nouride secret store via `--stdin`
- **Mode:** Sequential | **Depends on:** `T4.2`
- **Safety:** Token never enters shell history, command arguments, audit logs, or git (`architecture_storage.md`). Uses `--field` metadata (`0.8.19`) with non-secret labels only.
- **Command:**
  ```bash
  # Interactive secure read (no echo, cleared immediately after pipe)
  # Path A: paste STAGING BotFather token now (swap to Hermes prod token in Phase 7)
  # Path B: paste Hermes prod bot token now (ONLY enable gateway after stopping hermes-gateway!)
  read -rs -p "Paste Telegram bot token: " TG_TOKEN; echo
  printf '%s' "$TG_TOKEN" | nouride secret set telegram-nourider --stdin \
    --field site=telegram.org \
    --field used_by=telegram:nourider
  unset TG_TOKEN
  nouride secret | grep -F "telegram-nourider"
  ```
- **Verify:** `nouride secret` lists `telegram-nourider` with its `site`/`used_by` fields (no value printed).

### T4.4, Register native Telegram gateway `telegram:nourider` bound to agent `nourider`
- **Mode:** Sequential | **Depends on:** `T4.3`
- **Safety:** **`confirm on this install first`** whether `nouride gateway add` accepts `--token-secret telegram-nourider` without `--stdin` (check `logs/t0.3-cli-help.txt`). If Path B and `hermes-gateway` is still running, pass `--disabled` until ready to stop Hermes!
- **Command:**
  ```bash
  # Check exact flags from T0.3 first:
  # Option 1 (CLI with existing secret, confirm on this install first):
  nouride gateway add --platform telegram --name nourider --agent nourider \
    --token-secret telegram-nourider
  # (If Path B while hermes-gateway is still running, append: --disabled)

  # Option 2 (if --token-secret is unavailable, add to /srv/nouride/.nouride/config.toml directly):
  # [gateways.telegram.nourider]
  # enabled = true            # set false under Path B until hermes-gateway stops
  # token = "telegram-nourider"
  # agent = "nourider"
  # mode = "polling"

  nouride config check
  ```
- **Verify:** `nouride config check` exits `0`; `[gateways.telegram.nourider]` exists in `config.toml` with `token = "telegram-nourider"` (secret name, never raw token!) and `agent = "nourider"`.

### T4.5, Configure daemon `[alerts]` to report gateway/health issues to moo's Telegram DM
- **Mode:** Sequential | **Depends on:** `T4.4`
- **Safety:** Prevents silent dead-gateway failures and clears `nouride doctor` empty-alerts warning (`manual_maintenance.md`). **`confirm on this install first`** (`nouride config set` added in `0.8.73`).
- **Command:**
  ```bash
  # Replace 599604156 if T4.1 identified a different primary DM chat ID for moo
  nouride config set alerts.gateway "telegram:nourider"
  nouride config set alerts.chat_id "599604156"
  nouride config get alerts
  nouride config check
  ```
- **Verify:** `nouride config get alerts` shows `gateway = "telegram:nourider"` and `chat_id = "599604156"`; `nouride config check` exits `0`.

### T4.6, Bind moo's verified human Telegram IDs in `people/admin.toml` (`platform:account` format)
- **Mode:** Parallel Group `P4-B` (with `T4.7`, `T4.8`; max 3 concurrent) | **Depends on:** `T4.1`, `T4.4`
- **Safety:** Per `manual_access.md` & `reference_config.md`, `people/admin.toml` `ids` MUST be `telegram:<uid>` (never bare numbers, never `telegram:nourider:<uid>`, and **never** bot ID `8291635011`). Edit preserves existing `web:` ID and `notes`; read at next restart.
- **Command:**
  ```bash
  python3 - <<'PY'
  import pathlib, re, shutil
  p = pathlib.Path("/srv/nouride/.nouride/people/admin.toml")
  shutil.copy2(p, "/srv/migrate/hermes-20261228/stage/p4/admin.toml.bak")
  txt = p.read_text(encoding="utf-8")
  # Verify IDs from T4.1 before running! Excludes bot ID 8291635011.
  new_ids = ["telegram:599604156", "telegram:5030760003"]
  m = re.search(r"^ids\s*=\s*\[(.*?)\]", txt, re.M | re.S)
  if m:
      existing = re.findall(r'"([^"]+)"', m.group(1))
      merged = list(dict.fromkeys(existing + new_ids))
      repl = "ids = [" + ", ".join(f'"{x}"' for x in merged) + "]"
      txt = txt[:m.start()] + repl + txt[m.end():]
  else:
      txt = txt.rstrip() + "\nids = [" + ", ".join(f'"{x}"' for x in new_ids) + "]\n"
  p.write_text(txt, encoding="utf-8")
  print(txt)
  PY
  nouride config check
  ```
- **Verify:** `people/admin.toml` shows `ids` containing existing web ID plus `"telegram:599604156"` and `"telegram:5030760003"` (all `platform:account` format), and `nouride config check` exits `0`.

### T4.7, Pre-approve moo's Telegram IDs on `telegram:nourider` via dry-run list + allow
- **Mode:** Parallel Group `P4-B` (with `T4.6`, `T4.8`; max 3 concurrent) | **Depends on:** `T4.1`, `T4.4`
- **Safety:** Staging allowlist file -> `--dry-run` first -> apply via stdin (`--from -`) so it works regardless of service user permissions (`manual_access.md`). Keeps `[security.access] mode = "pair"` during initial test, then hardens to `allowlist` in `T4.13`.
- **Command:**
  ```bash
  cat > /srv/migrate/hermes-20261228/stage/p4/telegram-allowlist.txt <<'EOF'
  # Verified human Telegram user IDs for telegram:nourider (from T4.1)
  599604156, moo (samu)
  5030760003, moo (linearxt)
  EOF
  # Dry-run first (writes nothing)
  nouride access allow --from - --gateway telegram:nourider --dry-run < /srv/migrate/hermes-20261228/stage/p4/telegram-allowlist.txt
  # Apply after verifying dry-run reports 2 new, 0 unread
  nouride access allow --from - --gateway telegram:nourider < /srv/migrate/hermes-20261228/stage/p4/telegram-allowlist.txt
  nouride access approved
  ```
- **Verify:** Dry-run reports 0 unreadable lines; `nouride access approved` lists `telegram:nourider:599604156` and `telegram:nourider:5030760003`.

### T4.8, Configure optional Telegram group bindings & mention rules (if groups exist in `T4.1`)
- **Mode:** Parallel Group `P4-B` (with `T4.6`, `T4.7`; max 3 concurrent) | **Depends on:** `T4.1`, `T4.4`
- **Safety:** Read-only check first; only adds `[channels]` or `groups_require_mention` if `T4.1` found active Telegram groups.
- **Command:**
  ```bash
  nouride config get agents.groups_require_mention
  nouride config get agents.group_context_messages
  # If you want the bot to answer only when tagged/replied in groups (recommended for shared groups):
  # nouride config set agents.groups_require_mention true
  # For explicit per-group binding on nourider, add to /srv/nouride/.nouride/agents/nourider/config.toml:
  # [channels]
  # "telegram:nourider" = ["-100XXXXXXXXXX"]
  nouride config check
  ```
- **Verify:** Group policy matches intent and `nouride config check` exits `0`.

### T4.9, Enforce Single-Poller Gate & restart Nouride daemon cleanly
- **Mode:** Sequential | **Depends on:** `T4.5`, `T4.6`, `T4.7`, `T4.8`
- **Safety:**
  - Under **Path A** (staging token): `hermes-gateway` uses a DIFFERENT token -> safe to restart Nouride immediately.
  - Under **Path B** (production Hermes token): **`[CONFIRM REQUIRED]`** stop `hermes-gateway` FIRST (`systemctl stop hermes-gateway`), then set `[gateways.telegram.nourider] enabled = true`, then restart Nouride!
- **Command:**
  ```bash
  # Path B ONLY [CONFIRM REQUIRED]:
  # systemctl stop hermes-gateway && systemctl is-active hermes-gateway || true
  # (enable [gateways.telegram.nourider] enabled = true in config.toml if --disabled was used)

  nouride config check
  nouride restart --wait
  curl -fsS http://127.0.0.1:18254/health; echo
  nouride gateway
  ```
- **Verify:** `nouride restart --wait` exits `0`, `/health` returns `"status":"ok"` with `"telegram:nourider":"connected"`, and `nouride gateway` shows `telegram:nourider` connected.

### T4.10, Check Telegram group privacy mode warning in daemon logs & apply BotFather setting
- **Mode:** Sequential | **Depends on:** `T4.9`
- **Safety:** Read-only log inspection (`gateways_telegram.md`: *"The daemon logs a warning at connect when privacy mode is on"*).
- **Command:**
  ```bash
  nouride logs -n 100 --level warn | grep -iE 'telegram|privacy|gateway' || echo "No telegram/privacy warnings in last 100 warns"
  ```
- **Manual step (if groups are used and privacy warning appeared):**
  1. In Telegram, message `@BotFather` → `/setprivacy` → pick bot → **Disable**.
  2. Remove the bot from each existing group and add it back (Telegram caches privacy mode per group membership), **OR** promote the bot to group admin.
  3. Optionally sync bot name/bio/picture in Dashboard → **Agents → nourider → Connections → Profile** (`0.8.73`, **`confirm on this install first`**).
- **Verify:** Either no groups are used, or privacy mode is disabled/admin-granted and re-tested.

### T4.11, Live DM verification: identity recognition, memory recall, slash menu & approval keyboard
- **Mode:** Sequential | **Depends on:** `T4.9`
- **Safety:** Interactive live test from moo's pre-approved Telegram account (`599604156`).
- **Steps & Command:**
  1. From Telegram account `599604156`, DM the bot: `"Who am I, what is my preferred timezone, and recall a fact from my Hermes history about TrueNAS?"`
  2. In Telegram, type `/` and verify Nouride pushed its native slash command menu (if stale, send `/commands`).
  3. Verify from terminal that no pairing request was generated and turn succeeded:
     ```bash
     nouride access pending
     nouride turns --agent nourider --limit 3
     nouride people
     ```
- **Verify:** Bot answers as `nourider`, addresses `moo` by name (confirming `people/admin.toml` match), recalls `USER.md`/knowledge/episode data, slash command menu is populated, and `nouride access pending` is empty.

### T4.12, Live Group verification (skip if bot is DM-only)
- **Mode:** Sequential | **Depends on:** `T4.10`, `T4.11`
- **Safety:** Test in a private test group containing moo + bot.
- **Steps:**
  1. Tag `@<bot_username> ping` in the test group -> bot replies (confirms group privacy disabled or admin).
  2. Confirm per `architecture_memory.md` (`private_in_groups`): check `[memory] private_in_groups` setting (`nouride config get memory.private_in_groups`) and disable (`nouride config set memory.private_in_groups false`) if you do not want private DM facts surfaced on moo's messages in shared groups.
- **Verify:** Group mention works; `private_in_groups` matches your privacy preference.

### T4.13, Lock down access posture to `allowlist` mode
- **Mode:** Sequential | **Depends on:** `T4.11`
- **Safety:** Live switch, no restart needed (`manual_access.md`). Already-approved IDs keep talking; unknown senders are silently dropped instead of receiving pairing codes.
- **Command:**
  ```bash
  nouride access mode allowlist
  nouride access
  nouride doctor
  ```
- **Verify:** `nouride access` reports mode `allowlist` with moo's approved Telegram ID(s), and `nouride doctor` exits `0` (no missing `[alerts]` or gateway warnings).

### Phase 4 Rollback
```bash
# [CONFIRM REQUIRED] Remove Telegram gateway & restore pre-Phase-4 config/people
nouride gateway rm telegram:nourider || true
tar -xzf /srv/migrate/hermes-20261228/nouride-backup/pre-phase4-gateway.tar.gz -C /srv/nouride/.nouride
nouride config check
nouride restart --wait
# If Path B stopped hermes-gateway, restart it:
# systemctl start hermes-gateway
```

### Phase 4 Verification Checklist
- [ ] `T4.1`: Human Telegram IDs verified; bot ID (`8291635011`) excluded from People and Access.
- [ ] `T4.3`: Bot token stored via `nouride secret set telegram-nourider --stdin` (zero secrets in `config.toml` or shell history).
- [ ] `T4.4`–`T4.5`: `telegram:nourider` bound to `nourider`; `[alerts]` points to `telegram:nourider` + moo's chat ID.
- [ ] `T4.6`–`T4.7`: `people/admin.toml` uses `telegram:<uid>`; `nouride access approved` lists `telegram:nourider:<uid>`.
- [ ] `T4.9`: Single-Poller Rule respected; `/health` shows `"telegram:nourider":"connected"`.
- [ ] `T4.10`–`T4.13`: Group privacy checked, DM + recall + `/commands` verified, access mode hardened to `allowlist`.

---

## Phase 5: Cron Jobs & Scripts Migration

> Runs **after** Phase 4 because `nouride cron add` from a terminal **requires** `--gateway <id>`, `--chat <id>`, and `--agent <id>` (`cli_cron.md`).

**Phase Execution Plan (max 3 concurrent):**
`[P5-A: T5.1, T5.2]` -> `T5.3` -> `T5.4` -> `T5.5` -> `T5.6` -> `T5.7` -> `T5.8` -> `T5.9`

### T5.1, Read-only audit of Hermes `cron/jobs.json` (resolve 8+4 vs 9+3 count discrepancy)
- **Mode:** Parallel Group `P5-A` (with `T5.2`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only.
- **Command:**
  ```bash
  python3 - <<'PY' > /srv/migrate/hermes-20261228/logs/t5.1-cron-audit.json
  import json
  raw = json.load(open("/srv/migrate/hermes-20261228/hermes-snapshot/cron/jobs.json"))
  jobs = raw if isinstance(raw, list) else raw.get("jobs", [])
  summary = {"total": len(jobs), "no_agent": 0, "agent": 0, "jobs": []}
  for j in jobs:
      is_no_agent = bool(j.get("no_agent") or j.get("command") or j.get("script"))
      summary["no_agent" if is_no_agent else "agent"] += 1
      summary["jobs"].append({
          "name": j.get("name") or j.get("id"),
          "schedule": j.get("cron") or j.get("schedule"),
          "enabled": j.get("enabled", True),
          "no_agent": is_no_agent,
          "command_or_prompt": (j.get("command") or j.get("prompt") or j.get("message") or ""),
      })
  print(json.dumps(summary, indent=2))
  PY
  cat /srv/migrate/hermes-20261228/logs/t5.1-cron-audit.json
  ```
- **Verify:** Exact total (12), exact `no_agent` vs `agent` split, schedules, and referenced script paths documented.

### T5.2, Audit `/root/.hermes/scripts/` for hardcoded `/root/.hermes` paths, binaries, and secrets (read-only)
- **Mode:** Parallel Group `P5-A` (with `T5.1`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only. Ensures migrated scripts do not break when run in Nouride's workspace or under Nouride's service user.
- **Command:**
  ```bash
  {
    ls -la /srv/migrate/hermes-20261228/hermes-snapshot/scripts/ 2>/dev/null || true
    echo "=== Hardcoded /root/.hermes refs ==="
    grep -rn '/root/\.hermes' /srv/migrate/hermes-20261228/hermes-snapshot/scripts/ 2>/dev/null || echo "None"
    echo "=== Shebangs ==="
    head -n 1 /srv/migrate/hermes-20261228/hermes-snapshot/scripts/* 2>/dev/null || true
  } | tee /srv/migrate/hermes-20261228/logs/t5.2-scripts-audit.txt
  ```
- **Verify:** All script dependencies, paths, and any env/secret requirements are listed.

### T5.3, Verify Nouride `[daemon] timezone` and `[cron]` guardrails
- **Mode:** Sequential | **Depends on:** `T5.1`
- **Safety:** Read-only check, then sets `[daemon] timezone = "Asia/Jakarta"` if not already set (**`confirm on this install first`**).
- **Command:**
  ```bash
  nouride config get daemon.timezone
  nouride config get cron
  # If timezone is UTC and you want WIB default:
  nouride config set daemon.timezone "Asia/Jakarta"
  nouride config check
  ```
- **Verify:** `daemon.timezone` is `Asia/Jakarta`; `cron.enabled` is `true`; `cron.command_timeout_ms` (`600000` = 10 min) is sufficient for all script jobs.

### T5.4, Stage scripts into `/srv/migrate/hermes-20261228/stage/p5/scripts/` and update internal paths
- **Mode:** Sequential | **Depends on:** `T5.2`
- **Safety:** Staging only; rewrites `/root/.hermes/scripts` references to `/srv/nouride/.nouride/workspace/shared/scripts` and confirms zero embedded secrets (D3).
- **Command:**
  ```bash
  mkdir -p /srv/migrate/hermes-20261228/stage/p5/scripts
  cp -a /srv/migrate/hermes-20261228/hermes-snapshot/scripts/. /srv/migrate/hermes-20261228/stage/p5/scripts/ 2>/dev/null || true
  # Inspect & patch any /root/.hermes/scripts references in staged copies only:
  sed -i 's|/root/\.hermes/scripts|/srv/nouride/.nouride/workspace/shared/scripts|g' \
    /srv/migrate/hermes-20261228/stage/p5/scripts/* 2>/dev/null || true
  grep -rn '/root/\.hermes' /srv/migrate/hermes-20261228/stage/p5/scripts/ || echo "OK: no remaining /root/.hermes paths"
  ```
- **Verify:** Staged scripts contain zero broken `/root/.hermes` paths and zero hardcoded secrets.

### T5.5, Backup Nouride DB and copy staged scripts into Nouride shared workspace
- **Mode:** Sequential | **Depends on:** `T5.4`
- **Safety:** DB backup before creating cron rows; places scripts in `workspace/shared/scripts/` so `nourider` (even as its own Linux user `nr-nourider`) can execute them without needing `folder add`.
- **Command:**
  ```bash
  nouride db backup
  DEST="/srv/nouride/.nouride/workspace/shared/scripts"
  REF_OWNER=$(stat -c '%u:%g' /srv/nouride/.nouride/workspace/shared)
  mkdir -p "$DEST"
  cp -a /srv/migrate/hermes-20261228/stage/p5/scripts/. "$DEST/"
  chown -R "$REF_OWNER" "$DEST"
  chmod 0755 "$DEST"/*.sh "$DEST"/*.py 2>/dev/null || true
  ls -la "$DEST"
  ```
- **Verify:** All scripts exist in `/srv/nouride/.nouride/workspace/shared/scripts/` with executable mode and proper ownership.

### T5.6, Generate and review `nouride cron add` script for all 12 jobs (initially disabled)
- **Mode:** Sequential | **Depends on:** `T5.1`, `T5.3`, `T5.5`, Phase 4 (`telegram:nourider` exists)
- **Safety:** Staging script first! Every job includes required `--gateway telegram:nourider --chat 599604156 --agent nourider --tz Asia/Jakarta`. Immediately disables each newly created job (`nouride cron disable <id>`) so **Hermes and Nouride never double-fire** before Phase 7 cutover.
  - Note: For small self-contained scripts, you may alternatively use `--script <file> --about "<summary>" [--run sh|python3|bun] [--secrets <name,name>]` (`0.8.44`, `cli_cron.md`, **`confirm on this install first`**).
- **Command:**
  ```bash
  python3 - <<'PY' > /srv/migrate/hermes-20261228/stage/p5/create-cron-jobs.sh
  import json, shlex
  audit = json.load(open("/srv/migrate/hermes-20261228/logs/t5.1-cron-audit.json"))
  print("#!/usr/bin/env bash")
  print("set -euo pipefail")
  print('GW="telegram:nourider"')
  print('CHAT="599604156"')
  print('AGENT="nourider"')
  print('TZ="Asia/Jakarta"')
  for j in audit["jobs"]:
      name = shlex.quote(j["name"])
      expr = shlex.quote(j["schedule"])
      payload = j["command_or_prompt"].replace("/root/.hermes/scripts", "/srv/nouride/.nouride/workspace/shared/scripts")
      flag = "--command" if j["no_agent"] else "--message"
      print(f'echo "Creating: {j["name"]}"')
      print(f'ID=$(nouride cron add --name {name} --cron {expr} --tz "$TZ" --gateway "$GW" --chat "$CHAT" --agent "$AGENT" {flag} {shlex.quote(payload)} --json | python3 -c "import sys,json; d=json.load(sys.stdin)[\'data\']; print(d.get(\'id\', d.get(\'job\',{}).get(\'id\',\'\')))")')
      print('echo "  -> created id=$ID (disabling until cutover)"')
      print('[ -n "$ID" ] && nouride cron disable "$ID"')
  PY
  chmod 0700 /srv/migrate/hermes-20261228/stage/p5/create-cron-jobs.sh
  cat /srv/migrate/hermes-20261228/stage/p5/create-cron-jobs.sh
  ```
- **Verify:** Operator reviews every generated `nouride cron add` line (schedules, flags, commands/prompts, no unintended secret strings).

### T5.7, Execute staged cron job creation (all 12 jobs created disabled)
- **Mode:** Sequential | **Depends on:** `T5.6`
- **Safety:** All jobs are disabled right after creation so Hermes remains sole live scheduler until Phase 7.
- **Command:**
  ```bash
  bash /srv/migrate/hermes-20261228/stage/p5/create-cron-jobs.sh \
    | tee /srv/migrate/hermes-20261228/logs/t5.7-cron-created.txt
  nouride cron --all | tee /srv/migrate/hermes-20261228/logs/t5.7-cron-list.txt
  ```
- **Verify:** `nouride cron --all` lists all 12 migrated jobs (all `disabled`), and `nouride cron` (enabled only) shows 0 newly active duplicates.

### T5.8, Manually test 1 safe read-only script job (`nouride cron run <id>`)
- **Mode:** Sequential | **Depends on:** `T5.7`
- **Safety:** Choose an idempotent read-only job (e.g., `proxmox-backup-status`) so running once causes no side effects.
- **Command:**
  ```bash
  # Replace <JOB_ID> with proxmox-backup-status ID from t5.7-cron-list.txt
  nouride cron run "<JOB_ID>"
  nouride cron runs "<JOB_ID>"
  ```
- **Verify:** Run completes with success status, output arrives in Telegram DM (`599604156`), and `nouride cron runs` records `ok`.

### T5.9, Manually test 1 safe agent job (`nouride cron run <id>`)
- **Mode:** Sequential | **Depends on:** `T5.8`
- **Safety:** Choose a read-only reporting agent job (e.g., `Daily Claude session report`).
- **Command:**
  ```bash
  # Replace <AGENT_JOB_ID> with the agent job ID from t5.7-cron-list.txt
  nouride cron run "<AGENT_JOB_ID>"
  nouride cron runs "<AGENT_JOB_ID>"
  ```
- **Verify:** Agent turn executes cleanly, delivers report to Telegram DM, and `nouride cron runs` shows success.

### Phase 5 Rollback
```bash
# [CONFIRM REQUIRED] Remove all migrated cron jobs by ID (from logs/t5.7-cron-created.txt)
grep -oE 'id=[^ )]+' /srv/migrate/hermes-20261228/logs/t5.7-cron-created.txt | cut -d= -f2 | while read -r id; do
  [ -n "$id" ] && nouride cron rm "$id"
done
rm -rf /srv/nouride/.nouride/workspace/shared/scripts
```

### Phase 5 Verification Checklist
- [ ] `T5.1`: Exact job count (12) and `no_agent` vs `agent` breakdown confirmed from `cron/jobs.json`.
- [ ] `T5.5`: Scripts copied to `workspace/shared/scripts/` with correct ownership and no `/root/.hermes` paths.
- [ ] `T5.7`: `nouride cron --all` lists all 12 jobs (kept disabled until Phase 7 cutover).
- [ ] `T5.8`–`T5.9`: One script job and one agent job tested manually and delivered cleanly to Telegram.

---

## Phase 6: Providers, MCP Servers & Secrets

**Phase Execution Plan (max 3 concurrent):**
`[P6-A: T6.1, T6.2, T6.3]` -> `T6.4` -> `T6.5` -> `T6.6` -> `T6.7` -> `T6.8` -> `T6.9`

### T6.1, Compare Hermes providers against Nouride providers (read-only)
- **Mode:** Parallel Group `P6-A` (with `T6.2`, `T6.3`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only; redacts any inline key fields.
- **Command:**
  ```bash
  nouride provider | tee /srv/migrate/hermes-20261228/logs/t6.1-nouride-providers.txt
  python3 - <<'PY' | tee /srv/migrate/hermes-20261228/logs/t6.1-hermes-providers.txt
  import yaml
  cfg = yaml.safe_load(open("/srv/migrate/hermes-20261228/hermes-snapshot/config.yaml", encoding="utf-8"))
  for k in ("model", "provider", "providers", "fallback_providers"):
      if k in cfg:
          print(f"=== {k} ===")
          print(yaml.safe_dump(cfg[k], sort_keys=False))
  PY
  ```
- **Verify:** Confirms whether Nouride's existing `vercel` (`deepseek/deepseek-v4.1-flash`) provider covers everything or if any extra provider needs `nouride provider add <name> --kind openai|anthropic --url <base> --stdin`.

### T6.2, Inventory Hermes MCP servers from `config.yaml` (read-only, redacted)
- **Mode:** Parallel Group `P6-A` (with `T6.1`, `T6.3`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Read-only; masks values inside `env` or `headers` so no secret is written to logs.
- **Command:**
  ```bash
  python3 - <<'PY' | tee /srv/migrate/hermes-20261228/logs/t6.2-hermes-mcp.json
  import json, yaml
  cfg = yaml.safe_load(open("/srv/migrate/hermes-20261228/hermes-snapshot/config.yaml", encoding="utf-8"))
  mcps = cfg.get("mcp_servers") or {}
  safe = {}
  for name, spec in (mcps.items() if isinstance(mcps, dict) else []):
      s = dict(spec) if isinstance(spec, dict) else {"raw": str(spec)}
      if "env" in s and isinstance(s["env"], dict):
          s["env_keys_only"] = list(s["env"].keys())
          del s["env"]
      if "headers" in s and isinstance(s["headers"], dict):
          s["header_keys_only"] = list(s["headers"].keys())
          del s["headers"]
      safe[name] = s
  print(json.dumps(safe, indent=2))
  PY
  ```
- **Verify:** Lists every Hermes MCP server name (check none contain `__` or end in `_`), transport (`stdio`/`streamable-http`/`sse`), command/args or URL, and required secret env/header names.

### T6.3, List key names only from Hermes `.env` (read-only, zero values printed)
- **Mode:** Parallel Group `P6-A` (with `T6.1`, `T6.2`; max 3 concurrent) | **Depends on:** Phase 0
- **Safety:** Prints variable names ONLY (`cut -d= -f1`). Optionally previews with `nouride secret import` (dry-run without `--yes`, `0.8.64`), do **not** bulk-import without reviewing which keys are actually needed. Never copy `auth.json`.
- **Command:**
  ```bash
  grep -E '^[A-Za-z_][A-Za-z0-9_]*=' /root/.hermes/.env | cut -d= -f1 | sort -u \
    | tee /srv/migrate/hermes-20261228/logs/t6.3-hermes-env-keys.txt
  # Optional dry-run preview (never writes without --yes):
  # nouride secret import --stdin --as env < /root/.hermes/.env
  ```
- **Verify:** Key name list written with zero secret values anywhere in output.

### T6.4, Backup Nouride `config.toml` and `agents/mcp.toml` before Phase 6 writes
- **Mode:** Sequential | **Depends on:** `T6.1`, `T6.2`, `T6.3`
- **Safety:** Pre-Phase-6 backup.
- **Command:**
  ```bash
  umask 077
  tar -czf /srv/migrate/hermes-20261228/nouride-backup/pre-phase6-mcp.tar.gz \
    -C /srv/nouride/.nouride config.toml agents/mcp.toml agents/nourider/mcp.toml 2>/dev/null || \
  tar -czf /srv/migrate/hermes-20261228/nouride-backup/pre-phase6-mcp.tar.gz \
    -C /srv/nouride/.nouride config.toml
  chmod 0600 /srv/migrate/hermes-20261228/nouride-backup/pre-phase6-mcp.tar.gz
  ```
- **Verify:** Backup archive created (`0600`).

### T6.5, Import required secrets selectively from Hermes `.env` via `--stdin`
- **Mode:** Sequential | **Depends on:** `T6.4`
- **Safety:** Reads each selected key directly from `/root/.hermes/.env` into Python memory and pipes straight to `nouride secret set <name> --stdin` without printing or passing on any command line. Only imports keys explicitly listed in `stage/p6/needed-secrets.txt` (`ENV_KEY=nouride_secret_name`).
- **Command:**
  ```bash
  # Operator lists ONLY needed keys in format HERMES_ENV_KEY=nouride_secret_name (lowercase)
  # Example:
  # BRAVE_API_KEY=brave_search_api_key
  # GITHUB_TOKEN=github_token
  cat > /srv/migrate/hermes-20261228/stage/p6/needed-secrets.txt <<'EOF'
  # Add needed HERMES_KEY=nouride_secret_name lines here based on logs/t6.3-hermes-env-keys.txt
  EOF

  python3 - <<'PY'
  import subprocess
  env_map = {}
  with open("/root/.hermes/.env", encoding="utf-8") as f:
      for line in f:
          line = line.strip()
          if not line or line.startswith("#") or "=" not in line:
              continue
          k, v = line.split("=", 1)
          env_map[k.strip()] = v.strip().strip("'\"")

  with open("/srv/migrate/hermes-20261228/stage/p6/needed-secrets.txt") as f:
      for line in f:
          line = line.strip()
          if not line or line.startswith("#") or "=" not in line:
              continue
          src_k, dst_name = [x.strip() for x in line.split("=", 1)]
          if src_k not in env_map or not env_map[src_k]:
              print(f"SKIP missing/empty: {src_k}")
              continue
          res = subprocess.run(
              ["nouride", "secret", "set", dst_name, "--stdin", "--field", "source=hermes-migration"],
              input=env_map[src_k], text=True, capture_output=True, check=True
          )
          print(f"STORED: {dst_name} (from {src_k})")
  PY
  nouride secret
  ```
- **Verify:** `nouride secret` lists every intended secret name (no values printed).

### T6.6, Add any missing LLM providers (skip if `T6.1` showed none needed)
- **Mode:** Sequential | **Depends on:** `T6.5`
- **Safety:** Uses `--stdin` for API key; probes endpoint before saving (`cli_reference.md`).
- **Command:**
  ```bash
  # Only if T6.1 identified an extra provider needed:
  # read -rs -p "Provider API key: " PKEY; echo
  # printf '%s' "$PKEY" | nouride provider add <name> --kind openai --url <base_url> --stdin
  # unset PKEY
  nouride provider
  ```
- **Verify:** `nouride provider` lists all required providers cleanly.

### T6.7, Add Hermes MCP servers to Nouride library and enable for `nourider`
- **Mode:** Sequential | **Depends on:** `T6.5`
- **Safety:** Always passes `--agent nourider` so servers are enabled for `nourider`, and passes credentials ONLY via `--env-secret VAR=<secret_name>` or `--header Name=secret:<secret_name>` (`architecture_agents.md`). Runs sequentially to avoid concurrent edits to `agents/mcp.toml`.
- **Command:**
  ```bash
  # Template per server discovered in logs/t6.2-hermes-mcp.json:
  # Stdio example:
  # nouride mcp add --name <server_name> --command <exe> --arg <arg1> --arg <arg2> \
  #   --env-secret API_KEY=<nouride_secret_name> --agent nourider
  #
  # Streamable-HTTP example:
  # nouride mcp add --name <server_name> --url https://example.com/mcp \
  #   --header Authorization=secret:<nouride_secret_name> --agent nourider
  #
  # OAuth remote server (if status shows "needs login"):
  # nouride mcp login --server <server_name>

  nouride config check
  nouride mcp | tee /srv/migrate/hermes-20261228/logs/t6.7-mcp-status.txt
  ```
- **Verify:** `nouride config check` validates `agents/mcp.toml` with exit `0`; `nouride mcp` shows each server connected for `nourider` with no missing-secret errors and no `>16KB` core-tool bloat warning.

### T6.8, Seal secret store backup passphrase (recommended safety hardening)
- **Mode:** Sequential | **Depends on:** `T6.5`
- **Safety:** Per `manual_maintenance.md` & `architecture_storage.md`, without `nouride secret seal --stdin` (≥12 char passphrase kept **off-box**), scheduled Nouride config snapshots hold no secrets.
- **Command:**
  ```bash
  # Skip if already sealed (check config.toml for [daemon] backup_seal)
  grep -q 'backup_seal' /srv/nouride/.nouride/config.toml && echo "Already sealed" || {
    read -rs -p "Backup seal passphrase (>=12 chars, store off-box): " PASS; echo
    printf '%s' "$PASS" | nouride secret seal --stdin
    unset PASS
  }
  ```
- **Verify:** `[daemon] backup_seal` present and config snapshot with `secrets.sealed` created.

### T6.9, Run `nouride doctor` and `nouride config check`
- **Mode:** Sequential | **Depends on:** `T6.6`, `T6.7`, `T6.8`
- **Safety:** Read-only.
- **Command:**
  ```bash
  nouride config check
  nouride doctor | tee /srv/migrate/hermes-20261228/logs/t6.9-doctor.txt
  ```
- **Verify:** Both commands exit `0` with zero critical warnings.

### Phase 6 Rollback
```bash
# [CONFIRM REQUIRED] Remove added MCP servers and restore pre-Phase-6 config/mcp.toml
# nouride mcp rm <server_name>
tar -xzf /srv/migrate/hermes-20261228/nouride-backup/pre-phase6-mcp.tar.gz -C /srv/nouride/.nouride
nouride agent reload nourider
nouride config check
```

### Phase 6 Verification Checklist
- [ ] `T6.1` & `T6.6`: All needed LLM providers present in `nouride provider`.
- [ ] `T6.5`: Required secrets stored in `data/secrets.enc` via `--stdin`; `auth.json` and `.env` never copied to git/staging.
- [ ] `T6.7`: `nouride mcp` lists all migrated MCP servers enabled and healthy for `nourider`; `nouride config check` passes.
- [ ] `T6.8`: Secret backup seal verified (and `/etc/nouride/nouride.env` key location documented).

---

## Phase 7: Cutover, Enable Automations & Decommission Hold

**Phase Execution Plan (max 3 concurrent):**
`T7.1` -> `T7.2` -> `T7.3` -> `T7.4` -> `T7.5` -> `[P7-A: T7.6, T7.7, T7.8]` -> `T7.9`

### T7.1, Take pre-cutover Nouride backup and export
- **Mode:** Sequential | **Depends on:** Phases 1–6 verified
- **Safety:** Clean pre-cutover restore point.
- **Command:**
  ```bash
  umask 077
  nouride db backup
  nouride export --out /var/tmp/nouride-pre-cutover-20261228.tar.gz --no-secrets
  mv /var/tmp/nouride-pre-cutover-20261228.tar.gz /srv/migrate/hermes-20261228/nouride-backup/
  chmod 0600 /srv/migrate/hermes-20261228/nouride-backup/nouride-pre-cutover-20261228.tar.gz
  nouride db verify
  ```
- **Verify:** `nouride db verify` exits `0` and pre-cutover export archive is `0600`.

### T7.2, Stop and disable `hermes-gateway` service (keep all files/units intact)
- **Mode:** Sequential | **Depends on:** `T7.1`
- **Safety:** **`[CONFIRM REQUIRED]`**, Production cutover point. Stops polling and Hermes cron; leaves `/root/.hermes`, `/opt/hermes-source`, and systemd unit files untouched for ≥30-day rollback.
- **Command:**
  ```bash
  systemctl stop hermes-gateway
  systemctl disable hermes-gateway
  systemctl is-active hermes-gateway || echo "Confirmed stopped"
  ```
- **Verify:** `systemctl is-active hermes-gateway` reports `inactive`.

### T7.3, Swap Telegram secret to production Hermes bot token (Path A only; skip if Path B)
- **Mode:** Sequential | **Depends on:** `T7.2` (must run ONLY after `hermes-gateway` is confirmed stopped!)
- **Safety:** Replaces `telegram-nourider` secret value via `--stdin`, then restarts Nouride cleanly.
- **Command:**
  ```bash
  # Path A ONLY (after confirming hermes-gateway is inactive):
  read -rs -p "Paste PRODUCTION Hermes Telegram bot token: " PROD_TG_TOKEN; echo
  printf '%s' "$PROD_TG_TOKEN" | nouride secret set telegram-nourider --stdin \
    --field site=telegram.org \
    --field used_by=telegram:nourider
  unset PROD_TG_TOKEN
  nouride restart --wait
  curl -fsS http://127.0.0.1:18254/health; echo
  nouride gateway
  ```
- **Verify:** `/health` returns `"status":"ok"` and `"telegram:nourider":"connected"` on the production bot token with zero conflict errors in `nouride logs -n 50`.

### T7.4, Enable all 12 migrated Nouride cron jobs
- **Mode:** Sequential | **Depends on:** `T7.2`, `T7.3`
- **Safety:** Safe now that `hermes-gateway` is stopped (no double execution).
- **Command:**
  ```bash
  grep -oE 'id=[^ )]+' /srv/migrate/hermes-20261228/logs/t5.7-cron-created.txt | cut -d= -f2 | while read -r id; do
    [ -n "$id" ] && nouride cron enable "$id"
  done
  nouride cron | tee /srv/migrate/hermes-20261228/logs/t7.4-cron-enabled.txt
  ```
- **Verify:** `nouride cron` lists all 12 jobs as enabled.

### T7.5, Live Telegram production end-to-end test (DM + memory recall + skill read)
- **Mode:** Sequential | **Depends on:** `T7.3`, `T7.4`
- **Safety:** Interactive verification on the live production Telegram bot.
- **Steps:**
  1. Send a DM to the production Telegram bot from moo (`599604156`): ask it to recall an old Hermes conversation fact, look up a fact in `hermes-memory`, and confirm one active migrated skill is available.
  2. Check from CLI:
     ```bash
     nouride turns --agent nourider --limit 3
     nouride logs -n 50 --level warn
     ```
- **Verify:** Production bot answers promptly, recalls Hermes episode + knowledge + `USER.md` prefs, and logs show no errors.

### T7.6, Verify memory, knowledge, and people integrity (read-only)
- **Mode:** Parallel Group `P7-A` (with `T7.7`, `T7.8`; max 3 concurrent) | **Depends on:** `T7.5`
- **Safety:** Read-only.
- **Command:**
  ```bash
  nouride memory episodes --limit 10
  nouride knowledge
  nouride people
  ```
- **Verify:** Episodes, `hermes-memory` collection, and `moo`'s People entry (notes + Telegram IDs) all intact.

### T7.7, Verify skills, MCP servers, and one post-cutover manual cron run
- **Mode:** Parallel Group `P7-A` (with `T7.6`, `T7.8`; max 3 concurrent) | **Depends on:** `T7.5`
- **Safety:** Read-only checks + one idempotent cron job run.
- **Command:**
  ```bash
  nouride skills nourider -v | head -n 30
  nouride mcp
  # Run one safe idempotent cron job by ID:
  # nouride cron run "<SAFE_JOB_ID>"
  nouride cron
  ```
- **Verify:** Active skills, MCP connections, and 12 enabled cron jobs all healthy; manual cron run succeeds.

### T7.8, Final health, doctor, and Hermes-stopped confirmation
- **Mode:** Parallel Group `P7-A` (with `T7.6`, `T7.7`; max 3 concurrent) | **Depends on:** `T7.5`
- **Safety:** Read-only.
- **Command:**
  ```bash
  curl -fsS http://127.0.0.1:18254/health; echo
  nouride status
  nouride doctor
  systemctl is-active hermes-gateway || echo "OK: hermes-gateway remains stopped"
  ls -ld /root/.hermes /opt/hermes-source
  ```
- **Verify:** `/health` is `ok`, `nouride doctor` exits `0`, `hermes-gateway` is `inactive`, and Hermes files remain intact for rollback.

### T7.9, 30-day soak & decommission hold (NO deletion until ≥2027-01-27)
- **Mode:** Sequential | **Depends on:** `T7.6`, `T7.7`, `T7.8`
- **Safety:** **`[CONFIRM REQUIRED, DO NOT EXECUTE BEFORE 2027-01-27]`**. Keep `/root/.hermes`, `/opt/hermes-source`, and `/srv/migrate/hermes-20261228` intact for at least 30 days. Only after a clean 30-day soak decide whether to remove Hermes from `home-nixos` flake and scrub `/srv/migrate/hermes-20261228`.
- **Command (record soak date only):**
  ```bash
  echo "Cutover completed $(date -Iseconds). Earliest decommission review: $(date -d '+30 days' +%F)" \
    | tee /srv/migrate/hermes-20261228/logs/t7.9-soak-marker.txt
  ```
- **Verify:** Soak marker recorded; zero Hermes source/data directories deleted.

### Phase 7 Rollback (Emergency Revert to Hermes)
```bash
# [CONFIRM REQUIRED] Revert Telegram polling & cron back to Hermes cleanly
# 1. Disable Nouride cron jobs and remove/disable Telegram gateway so tokens never collide
grep -oE 'id=[^ )]+' /srv/migrate/hermes-20261228/logs/t5.7-cron-created.txt | cut -d= -f2 | while read -r id; do
  [ -n "$id" ] && nouride cron disable "$id"
done
nouride gateway rm telegram:nourider
nouride restart --wait
# 2. Bring Hermes back up
systemctl enable --now hermes-gateway
systemctl is-active hermes-gateway
```

### Phase 7 Verification Checklist
- [ ] `T7.1`: Pre-cutover DB backup verified + export archive saved.
- [ ] `T7.2`: `hermes-gateway` stopped and disabled; `/root/.hermes` and `/opt/hermes-source` untouched.
- [ ] `T7.3`: Production Telegram bot connected in Nouride with zero dual-poller conflicts.
- [ ] `T7.4`: All 12 Nouride cron jobs enabled.
- [ ] `T7.5`–`T7.8`: Live production DM, recall, knowledge, skills, MCP, cron, `/health`, and `nouride doctor` all pass.
- [ ] `T7.9`: 30-day decommission hold recorded.

---

## Final End-to-End Sign-Off Checklist

- [ ] **Health & Diagnostics:** `curl -fsS http://127.0.0.1:18254/health` returns `"status":"ok"` with `"telegram:nourider":"connected"`; `nouride config check` and `nouride doctor` exit `0`.
- [ ] **D1 Combined Profile:** All 11 profile DBs (41 sessions, 519 messages) and root DB sessions (per D2/D4) are merged into `default` under `nourider`; no extra per-profile agents created; profile `SOUL.md` notes folded into `nourider/SOUL.md` (`IDENTITY.md` headline ≤150 chars).
- [ ] **Memory Vault & Retention:** `nouride memory episodes --limit 10` shows imported Hermes episodes; `nouride memory episodes "<known phrase>" --person admin` finds old Hermes history; `[memory] transcript_days = 0` prevents compaction of May–June 2026 transcripts.
- [ ] **Knowledge Base:** `nouride knowledge` lists `hermes-memory` (and `hermes-history` if fallback was used); `nouride knowledge search` returns migrated infra/homelab facts.
- [ ] **People & Access:** `nouride people` shows `admin` (`moo`) with `USER.md` notes and verified human `telegram:<uid>` IDs only (no bot ID `8291635011`); `nouride access` is in `allowlist` mode with `telegram:nourider:<uid>` approved.
- [ ] **Telegram Native Gateway:** Bot token stored in `data/secrets.enc` via `--stdin`, bound to `nourider`, `[alerts]` configured to `telegram:nourider` + moo's chat ID, group privacy verified, `/commands` menu populated, live DM answered.
- [ ] **Skills:** `nouride skills --all` lists deduplicated Hermes skills with zero built-in shadowing, zero `author:` lines, zero secret leaks, and non-core skills disabled in `agents/nourider/skills.toml` to keep prompts lean.
- [ ] **Cron & Scripts:** `nouride cron` lists all 12 enabled jobs with `--gateway`, `--chat`, `--agent`, `--tz Asia/Jakarta`; scripts reside in `workspace/shared/scripts/`; at least one script job and one agent job verified via `nouride cron run`.
- [ ] **MCP & Secrets:** `nouride mcp` lists all Hermes MCP servers enabled and healthy for `nourider`; secrets stored exclusively via `--stdin` (`data/secrets.enc`), zero secrets in git/config/logs, backup seal configured.
- [ ] **Cutover & Rollback Readiness:** `hermes-gateway` is stopped and disabled; `/root/.hermes`, `/opt/hermes-source`, and `/srv/migrate/hermes-20261228/nouride-backup/` are preserved intact for ≥30 days.
