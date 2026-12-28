---
type: investigation
tags: [hermes, nouride, migration, memory, sessions, skills, cron, telegram, home, plan]
created: 2026-12-28
last_verified: 2026-12-28
status: draft plan, nothing executed yet; D1 decided 2026-12-28 (one combined profile)
---

# Migrate Hermes Agent data to Nouride

Request: plan the migration of Hermes Agent v1.1.1 data (full memory and history) into
Nouride on `home`, with the plan recorded in this repo.

Everything below was measured read-only on 2026-12-28. Nothing was changed on `home`,
in Nouride, or in Hermes. Commands run as root on `home` (the Nouride daemon runs as
root on this host, so `/root/.hermes` is readable directly; the earlier permission wall
from 2026-12-25 no longer applies).

## Short version

There is no importer for Hermes in Nouride (`nouride import` only accepts a Nouride
export). So the migration is a set of converters that read Hermes' SQLite and JSON and
write Nouride's Markdown vault, knowledge base, skill pool, people records and cron
jobs. Five data classes carry the value:

1. **Memories** (`MEMORY.md`, `USER.md`, per-profile copies) -> Nouride person notes and
   facts, agent `MEMORY.md`, and knowledge base.
2. **Conversation history** (3,395 sessions, 143,935 messages across the root database
   and the 11 profile databases, plus 1,458 JSONL files) -> Nouride memory episodes
   (Markdown, one per session), then `nouride memory reindex`. All profiles merge into
   the single `default` profile (D1 decided).
3. **Skills** (302 root + 1,520 profile copies) -> Nouride skill pool, deduplicated.
4. **Cron jobs** (12 in `cron/jobs.json`) -> `nouride cron add` jobs with the scripts
   copied alongside.
5. **Config and connections** (providers, MCP servers, Telegram bot) -> Nouride config,
   `nouride mcp add`, `nouride gateway add`. Secrets stay out of git and go through
   `nouride secret set --stdin`.

## What Hermes holds (measured 2026-12-28)

Hermes lives at `/root/.hermes` (HERMES_HOME), source at `/opt/hermes-source`, gateway
service `hermes-gateway` running as root.

| Path | Size | Content |
|---|---|---|
| `state.db` | 750 MB | 51 tables; `sessions` 3,354 rows, `messages` 143,416 rows, `system_prompts` 969, `gateway_routing` 463, `state_meta` 1,125, `session_admissions` 932, `tool_attempts` 952 |
| `sessions/` | 406 MB | 1,458 JSONL files (older/alternate store; first record is a tool-schema dump) |
| `profiles/` | 605 MB | 11 profiles: audio, critic, dev, device, diskos, finance, net, ops, orvix, research, uiux. Each has `config.yaml`, `SOUL.md`, `profile.yaml`, `memories/`, `skills/`, `state.db` (0.5-4.6 MB) |
| `skills/` | 42 MB | 53 category dirs, 302 `SKILL.md` files |
| `memories/` | 8 KB | `MEMORY.md` 4,593 B, `USER.md` 1,681 B, plus `.bak` files |
| `cron/` | 5.3 MB | `jobs.json` (12 jobs), `executions.db` (1,000 rows), `deliveries.db` (442 rows), scripts referenced from `/root/.hermes/scripts` |
| `config.yaml` | 33 KB | model, providers, MCP servers, telegram, toolsets, memory settings |
| `.env`, `auth.json` | secrets | API keys, OAuth tokens. Never copied into this repo |
| `SOUL.md` (root) | 0 B | empty; profile `SOUL.md` files are real (1-2 KB each) |
| other | ~5 GB | `cache`, `node`, `lsp`, `tools`, `installs`, `claude-staging`, `checkpoints`, `logs`, `backups`, `runtime`, `environments`, `plugins`, `hooks` |

Session history span: 2026-05-07 to 2026-12-28. 1,358 sessions have messages; 2,320
have a title. By source: telegram 2,427; cron 369; claude_code 359; api_server 111;
subagent 34; cli 24; oneshot 22; local 5; acp 2; gui 1. By profile: default 3,001;
homelab 224; fedora 129.

Profile memory files are near-identical copies of the root ones (4,039 B `MEMORY.md`,
1,386 B `USER.md` each). Profile skill counts range 5 (audio) to 202 (orvix), 1,520
total, mostly copies of the root pool.

## What Nouride has today (measured 2026-12-28)

- Nouride v0.8.73, one agent `nourider`, model `deepseek/deepseek-v4.1-flash` via
  provider `vercel` (already matching Hermes' current model).
- Memory vault at `/srv/nouride/.nouride/memory/`: episodes as Markdown under
  `episodes/YYYY/MM/`, profiles under `people/<key>.md`, `shared.md`, `agents/<id>.md`,
  `tags/`. Nightly pass at 01:00, semantic search off.
- Knowledge base at `/srv/nouride/.nouride/knowledge/` (empty).
- Skill pool at `/srv/nouride/.nouride/agents/skills/` (empty; 21 built-in skills ship
  with the binary).
- People: `admin.toml` with name `moo`, web id only. No Telegram ids yet.
- One gateway: `web:dashboard`. No Telegram connection.
- No Hermes importer. `nouride import` restores a Nouride export only.

## Mapping table

| Hermes | Nouride target | Method |
|---|---|---|
| `memories/USER.md` (user prefs, caveman mode, rules) | moo's person notes and facts (`person` tool, `people/admin.toml`, `memory/people/admin.md`) | split on `§`, classify each line as note or fact, write via `person` |
| `memories/MEMORY.md` (agent working notes) | `nourider`'s `MEMORY.md` (its persona pack) and/or knowledge collection `hermes-memory` | split on `§`, keep durable conventions in `MEMORY.md`, rest as knowledge docs |
| profile `memories/*.md` | folded into the single combined profile: knowledge collection `hermes-memory` | D1 decided: one combined profile, no per-profile agents |
| profile `SOUL.md`, `profile.yaml` | merged into `nourider`'s `IDENTITY.md` and `SOUL.md` as role notes; no separate agents | D1 decided: one combined profile |
| profile `state.db` `sessions` + `messages` | merged into the same episode set as `default`; profile name kept as a tag | 11 profile DBs, 41 sessions, 519 messages |
| `state.db` `sessions` + `messages` | memory episodes `episodes/YYYY/MM/<id>.md` (status `summarized`, transcript included) | Python converter, then `nouride memory reindex` |
| `sessions/*.jsonl` | same episodes, only where a session is missing from `state.db` | dedupe by session id |
| `skills/**/SKILL.md` | skill pool `agents/skills/<name>/SKILL.md` | convert frontmatter, dedupe, skip `.archive`, review via `nouride skills` |
| `cron/jobs.json` + scripts | `nouride cron add` jobs | `--command` for `no_agent` scripts, `--message` for agent jobs, `--tz Asia/Jakarta` |
| `config.yaml` MCP servers | `nouride mcp add` | list first, add with secrets via `--env-secret` |
| Telegram bot token | `nouride gateway add --platform telegram` | token via `secret set --stdin`, ids in access allowlist |
| `.env`, `auth.json` | `nouride secret set --stdin` | manual, never in git |
| `gateway_routing` (463 rows) | mapping for people ids / chat bindings | read only, used to fill `people` and allowlist |
| `plugins/`, `hooks/`, `checkpoints/`, `cache/`, `node/`, `lsp/`, `tools/`, `installs/`, `claude-staging/`, `logs/`, `backups/`, `runtime/`, `environments/` | not migrated | out of scope, see below |

## Phases

### Phase 0: safety net and inventory (30 min)

1. Snapshot Nouride: `nouride db backup` and tar the memory vault.
2. Snapshot Hermes read-only: `cp -a` of `state.db` (with WAL checkpoint or sqlite
   backup API), `cron/jobs.json`, `memories/`, `skills/`, `profiles/*/memories`,
   `profiles/*/SOUL.md`, `config.yaml` into `/srv/migrate/hermes-snapshot-20261228/`
   (0700). Do not copy `.env` or `auth.json` into git.
3. Record counts as baseline for verification (sessions 3,354, messages 143,416, skills
   302, cron 12, profiles 11).
4. Decide D1-D4 below before writing anything.

### Phase 1: memories and people (1-2 h)

1. Parse `memories/USER.md` into lines on `§`. Each line is a preference or rule about
   moo: write the stable ones as `person` notes, the rest as `person` facts. Example
   lines seen: caveman mode, `/etc/hosts` ordering, cron timezone WIB, "show the plan
   first and wait for confirmation".
2. Parse `memories/MEMORY.md` into lines on `§`. Durable working conventions go to
   `nourider`'s `MEMORY.md` via `memory_write`. Machine facts (k3s on home, TrueNAS IP,
   MikroTik, immich LB, etc.) belong in knowledge collection `hermes-memory` or
   `shared.md` proposals, not in agent notes.
3. Add moo's Telegram ids to People when the gateway is added: 599604156 (samu DM),
   5030760003 (linearxt), 8291635011 (primary bot undeliverable). Source: Hermes
   `USER.md` and `gateway_routing`.
4. Verify: `person` output shows the lines; `nouride memory reindex` passes.

### Phase 2: conversation history (2-4 h)

1. Write `hermes_to_nouride_episodes.py`:
   - Read `state.db` read-only (`file:...?mode=ro` URI).
   - For each session with messages: build an episode Markdown file with frontmatter
     `id`, `type: episode`, `status: summarized`, `kind` (dm/group/cron), `chat`,
     `started`, `ended`, `day`, `agents`, `people`, `tags`, `importance`, `summary`,
     and a transcript body of `HH:MM · role` lines. Use the session `title` as the
     summary seed; where empty, first user message truncated.
   - Map `source`/`profile_name` to agent and chat fields. Map `user_id` to people keys.
   - Read each of the 11 `/root/.hermes/profiles/*/state.db` files too and merge their
     sessions into the same episode set, tagged with the profile name. D1 decided: one
     combined profile, everything lands under `default`.
   - Skip or mark private: `cron` sessions can go to a separate collection or low
     importance. `subagent` sessions can be skipped or grouped under their parent.
2. Run the converter into a staging dir first, count files, spot check 5 episodes
   (a Telegram DM, a cron run, a claude_code import, a group, a subagent).
3. Copy into `/srv/nouride/.nouride/memory/episodes/YYYY/MM/`, then run
   `nouride memory reindex` and `nouride memory embed` (if semantic search is turned on).
4. Verify: `nouride memory episodes --limit 5` shows imported ids; `memory` search for
   a known phrase returns the Hermes episode; total episode count matches sessions with
   messages (1,358 root + profile sessions with messages) plus existing ones.
5. Rollback: delete the imported episode files, reindex.

Open question for Phase 2: Nouride's episode schema is normally produced by the daemon
from its turn log. Writing files directly is supported by the "files are the truth"
design and `reindex`, but the exact frontmatter fields the indexer expects must be
confirmed on a test episode before the bulk run. If direct files are rejected, fallback
is one knowledge document per session in collection `hermes-history` via
`nouride knowledge add`.

### Phase 3: skills (1-2 h)

1. Inventory root skills: 302 `SKILL.md` across 53 category dirs; note `.archive`
   entries and duplicates (same name in different categories).
2. Convert frontmatter to Nouride shape: `name`, `description`, optional `requires`,
   `needs_tools`, `author`. Hermes uses `name`, `description`, `category`, `tags`.
3. Dedupe by name; skip `.archive`; keep the root copy when profile copies are
   identical (compare hashes).
4. Install into `/srv/nouride/.nouride/agents/skills/<name>/SKILL.md` (or through
   `nouride skills install` for a draft review). Review with `nouride skills --all` for
   missing software (`needs_tools`).
5. Verify: count in pool, `nouride skills nourider -v` lists them, spot check 5 skills
   load.

### Phase 4: cron jobs (1 h)

1. Read `cron/jobs.json`: 12 jobs, 8 `no_agent` scripts and 4 agent jobs.
   - Scripts: proxmox-backup-status, camofox-auto-update, mattpocock-skills-sync,
     pas-btech-chat-html, pas-btech-media-safety-archive, Research archive sync
     watchdog, Camofox nightly restart, immich-trash-auto-cleanup, log-rotator.
   - Agent jobs: Daily Claude session report, proxmox-backup-autofix, Daily Hermes
     efficiency research.
2. Copy referenced scripts from `/root/.hermes/scripts/` to a Nouride-accessible folder
   and create jobs with `nouride cron add --name ... --cron "<expr>" --tz Asia/Jakarta`
   plus `--command` or `--message`.
3. Keep Hermes jobs running (disabled only at cutover) until each Nouride job has one
   successful run.
4. Verify: `nouride cron` lists 12 jobs, run one script job manually.

### Phase 5: config, MCP, gateway, secrets (1-2 h)

1. Providers: already on Vercel `deepseek/deepseek-v4.1-flash`; confirm Hermes
   `config.yaml` has no extra provider Nouride needs.
2. MCP servers: list from Hermes `config.yaml` (`mcp_servers`), add each with
   `nouride mcp add`, secrets via `--env-secret VAR=<secret>`.
3. Telegram: create bot connection with `nouride gateway add --platform telegram
   --name telegram-nourider --agent nourider --stdin`, token through
   `nouride secret set --stdin`. Add moo's Telegram id to access allowlist.
4. Secrets: import needed keys from Hermes `.env` one by one with
   `nouride secret set <name> --stdin`. Do not bulk-copy `auth.json`.
5. Verify: `nouride gateway list` shows telegram connected, one test DM answered.

### Phase 6: cutover and decommission (1 h)

1. Stop Hermes gateway (`systemctl stop hermes-gateway`), keep files and unit intact.
2. Run one end-to-end check in Nouride: Telegram DM, memory recall of an old Hermes
   fact, one cron job, one skill read.
3. Keep `/root/.hermes` and `/opt/hermes-source` for at least 30 days as rollback.
4. Only then decide whether to remove Hermes from `home-nixos` flake.

## Decisions needed before execution

- **D1: profiles. DECIDED 2026-12-28: one combined profile.** Hermes has 11 specialist
  profiles (audio, critic, dev, device, diskos, finance, net, ops, orvix, research,
  uiux), but moo wants a single profile combining all of them. Every profile's sessions
  and messages merge into `default` (41 sessions, 519 messages across the 11 profile
  databases; 3,395 sessions and 143,935 messages in total including root). Profile
  `SOUL.md` and `memories` fold into the one `nourider` agent and knowledge base, no
  per-profile Nouride agents.
- **D2: history depth.** Import all 3,354 sessions or only the 1,358 with messages and
  skip `cron`/`subagent` noise. Recommendation: import 1,358 with messages; keep cron
  runs as low-importance episodes or skip.
- **D3: credentials in memories/skills.** The earlier Evonic migration found 71 files
  with credential-looking lines and 8 token-shaped strings in Hermes skills/memories.
  Recommendation: scrub secrets from imported skills and knowledge docs, store real
  keys only via `nouride secret set`.
- **D4: old JSONL vs state.db.** `sessions/` has 1,458 JSONL files, `state.db` has
  3,354 sessions. Recommendation: `state.db` is the primary source; use JSONL only for
  sessions missing from the DB.

## Out of scope (not migrated)

Caches, node/lsp/tools/installs, claude-staging, checkpoints, logs, backups, runtime
sockets, environments, audio/image caches, `.env` and `auth.json` as files. Hermes
remains installed and untouched until cutover.

## Verification checklist

- [ ] `nouride memory episodes --limit 10` shows imported Hermes sessions
- [ ] `memory` search for a known phrase from Hermes returns the right episode
- [ ] `nouride knowledge list` shows `hermes-memory` (and `hermes-history` if used)
- [ ] `nouride skills --all` lists imported skills with no missing software surprises
- [ ] `nouride cron` lists 12 jobs, one manual run succeeds
- [ ] `nouride mcp` lists Hermes MCP servers
- [ ] `nouride gateway list` shows telegram connected, test DM answered
- [ ] `person` shows moo's notes and facts from `USER.md`
- [ ] all 11 profile sessions and messages present in the combined `default` set
- [ ] Hermes service still stopped, files retained for rollback
