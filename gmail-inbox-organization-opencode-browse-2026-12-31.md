---
type: how-to
tags: [gmail, browser-automation, opencode, browse, gmail-labels, inbox-triage, subagent]
created: 2026-12-31
last_verified: 2026-12-31
status: current
---

# Organizing Gmail inboxes with OpenCode browse

The user asked to "use opencode browse then manage my gmail", clarified "organize", and then added a second Gmail account with "also spawn and organize this https://mail.google.com/mail/u/1/#inbox". The work was done through the real browser (Brave on Fedora) with the `browse` MCP tools. Two accounts were handled: account `u/0` in the main session, and account `u/1` in a spawned general subagent using its own tab (`gmail-u1`) and group (`gmail-organize-u1`).

Nothing was deleted, marked spam, sent, or replied to. Only labels were created/applied, and low-value label groups (promos, newsletters, and in a follow-up social updates on both accounts) were archived.

A follow-up request ("archive not important email", then "Do it on both accounts") archived the `Social Updates` conversations on `u/0` and the `Social` conversations on `u/1`, leaving only Security, Services, Subscriptions (and Personal on `u/1`) in the inboxes.

For account `u/0` the user picked the plan: **"Labels, then archive low-value (Recommended)"**. The same plan was given to the subagent handling `u/1`.

## Time estimate

Total wall-clock for the session was about **35 minutes** (measured from the first `browse` tab timestamp at 01:44 UTC to final verification around 02:20 UTC). The subagent worked on `u/1` concurrently with the main session on `u/0`.

| Step | Time | Kind |
|---|---|---|
| Open Gmail tab, inspect inbox, scan first pages, ask user for plan | ~5 min | measured (01:44 to question answer) |
| Create custom labels on `u/0` | ~2 min | estimated |
| Bulk label `u/0`: Subscriptions, Security, Social Updates, Promo Deals, Newsletters, Services | ~18 min | estimated; Social Updates alone was 1,813 conversations |
| Archive Promo Deals (296) and Newsletters (109) on `u/0` | ~3 min | estimated |
| Verification queries on `u/0` | ~2 min | measured from final search timestamps |
| Spawned subagent on `u/1` | concurrent, ~3 min reported | reported by subagent |
| Write session note and push | ~3 min | estimated |

## Environment and prerequisites

- OpenCode with the `browse` MCP server connected to the user's real browser. `tools.browse.status()` showed `brave-fedora` connected.
- The browser already had both Gmail accounts signed in. `https://mail.google.com/mail/u/0/#inbox` is the default account; `/u/1/` is the second account.
- Gmail search and bulk actions were driven with real UI tools: `tools.browse.tabs`, `navigate`, `snapshot`, `click`, `fill`, `press`, `wait_for`, and `eval` for reading state only.

## Labels created on u/0

Six custom labels were created from the left sidebar `Create new label` dialog:

- `Subscriptions`
- `Security`
- `Social Updates`
- `Promo Deals`
- `Newsletters`
- `Services`

### Gotcha: two names are reserved by Gmail

Gmail rejected `Social` and `Promotions` with:

```
Sorry, you can't create a label named "social" (it's a reserved system label). Please try another name:
Sorry, you can't create a label named "promotions" (it's a reserved system label). Please try another name:
```

The working names used were `Social Updates` and `Promo Deals`. Gmail also has built-in `Social`, `Promotions`, `Updates`, and `Forums` category labels, which appear in the label menu alongside custom labels.

The label creation loop used the dialog selectors:

- text input: `[role="alertdialog"] input[type="text"]`
- submit: `[role="alertdialog"] >> role=button[name="Create"]`
- reopen dialog: `[role="button"][aria-label="Create new label"]`

## Bulk labeling recipe

The reliable pattern after each search was:

1. Put the query into `input[aria-label="Search mail"]` and press Enter.
2. Wait about 2.4 to 3 seconds for results.
3. Click the header select-all checkbox via a fresh `snapshot` (the header line is `- checkbox [ref=...]` without a quoted row label).
4. Open the visible `Labels` toolbar button.
5. Read the target label's `aria-checked` state from `menuitemcheckbox` elements before clicking.
6. Only if state is `false`, click the label menu item and read the toast, for example `50 conversations added to "Security".`
7. Re-run the search with `-label:"<Label>"` to get the next unlabeled batch when there are more than 50 matches.

### Critical gotcha: never blindly click the label menu checkbox

Gmail's search index can lag briefly behind bulk label writes. A `-label:"Social Updates"` search right after applying the label can still return conversations that were just labeled. If the script blindly clicks the label menu item, Gmail toggles the label **off** for already-labeled conversations. During this session that produced toasts like:

```
50 conversations removed from "Social Updates".
44 conversations removed from "Social Updates".
```

The fix was to inspect the target `menuitemcheckbox` `aria-checked` value before clicking:

- `false`: safe to click, adds the label to the whole selected batch.
- `true` or `mixed`: close the menu with Escape, wait, and re-search instead of clicking.
- The lost 94 conversations were re-added with a fresh search and verified by `in:inbox -label:"Social Updates"`.

### Critical gotcha: Gmail's Next results pagination with active selection

Clicking `Next results` while rows are selected can keep the old selection or otherwise leave the page in a confusing state. For bulk writes, re-search with `-label:"<Label>"` between batches instead of paging through results with an active selection. For read-only counts, fresh search plus `Next results` with no selection worked.

### Sidebar counts are not total label counts

The numbers next to labels in the Gmail left sidebar did not match total conversations in the label (for example, `Promo Deals 295` in the sidebar while 296 were archived). The sidebar figures behave like unread counts. To get totals, search `in:inbox label:"<Label>"` and paginate read-only, or read toasts during each bulk write. Examples from verification:

- `in:inbox label:Subscriptions` -> 39
- `in:inbox label:Security` -> 79 across 2 result pages (50 + 29)
- `in:inbox label:Services` -> 46
- `in:inbox label:"Social Updates"` -> 1,813 across 37 result pages

## Queries used on u/0

### Subscriptions

```
in:inbox from:(maplestar OR patreon)
```

39 conversations labeled. Kept in inbox.

### Security

```
in:inbox (subject:security OR subject:login OR subject:"log in" OR subject:"verify your" OR subject:"recovery code" OR subject:"verification code" OR subject:"two-factor" OR subject:"Reset password" OR subject:"Action Required" OR subject:"Your Code" OR subject:"Confirm your email" OR subject:"Verify email" OR subject:binding OR subject:"perangkat baru" OR subject:"linked to your Grok") -from:hhf
```

79 conversations labeled. `-from:hhf` was needed because an HHF newsletter subject containing "Security Summary" otherwise matched. Kept in inbox.

### Social Updates

First batch:

```
in:inbox from:(linkedin OR facebook OR reddit OR instagram OR tiktok) -label:"Security"
```

Then additional senders found in the remainder scan:

```
in:inbox from:(twitter OR threads OR twitch) -label:"Security"
```

Total after verification: **1,813** conversations labeled. Initially kept in inbox; in the follow-up all 1,813 were archived from the inbox (see the follow-up section below).

### Promo Deals

Main batch:

```
in:inbox from:(deezer OR terabox OR mega OR glassdoor OR qwen OR grok OR idnremote OR shopee OR videodb OR monid OR antigravity OR workspace OR pinterest) -label:"Security"
```

Smaller follow-up queries:

```
in:inbox from:(gojek OR fydeos OR "Google AI Studio") -label:"Security"
in:inbox from:"YouTube Kids" -label:"Security"
in:inbox from:gemini -subject:"Important updates" -label:"Security"
in:inbox from:perplexity -subject:"Terms of Service" -subject:"Welcome to Perplexity" -label:"Security"
in:inbox from:myheritage -subject:"terms and conditions" -label:"Security"
```

Total archived: **296** conversations. Kept label, removed Inbox.

### Newsletters

Main batch:

```
in:inbox (from:"Vinh Giang" OR from:hhf OR subject:"HHF Technology Forums") -label:"Security"
```

Follow-up for KASKUS article digests:

```
in:inbox from:kaskus subject:"Baca:" -label:"Security"
```

Total archived: **109** conversations. Kept label, removed Inbox.

### Services (remainder catch-all)

After the categories above were labeled, the remaining unlabeled inbox conversations were all service/account notices. The batch query was:

```
in:inbox -label:Subscriptions -label:Security -label:"Social Updates" -label:"Promo Deals" -label:Newsletters -label:Services
```

46 matching conversations labeled `Services` and kept in inbox.

## Archiving low-value mail

For each of `Promo Deals` and `Newsletters`, the loop was:

1. Search `in:inbox label:"<Label>"`.
2. Select all results on the page via the header checkbox.
3. Click the visible `Archive` toolbar button from a fresh snapshot.
4. Read the toast, for example `50 conversations archived.`
5. Repeat until the search returned zero rows.

Results:

- `Promo Deals`: 6 batches, 50 + 50 + 50 + 50 + 50 + 46 = **296 archived**
- `Newsletters`: 3 batches, 50 + 50 + 9 = **109 archived**

Verification after archiving:

- `in:inbox label:"Promo Deals"` -> 0
- `in:inbox label:Newsletters` -> 0
- `in:inbox -label:Subscriptions -label:Security -label:"Social Updates" -label:"Promo Deals" -label:Newsletters -label:Services` -> 0

## Follow-up: archive social mail on both accounts

After reviewing the remaining inbox volume, the user asked to archive the non-important social mail on both accounts.

### u/0: archive Social Updates

Repeated loop until no matches:

1. Search `in:inbox label:"Social Updates"`.
2. Wait for results to settle (the search for older 2023-era messages loaded noticeably slower; waiting about 5 seconds before selecting avoided selection getting cleared by a late page refresh).
3. Select all with the header checkbox.
4. Click `Archive` from a fresh snapshot and read the toast.
5. Repeat. The last batch was 34 conversations.

Verification:

- `in:inbox label:"Social Updates"` -> No matches (0 visible rows)
- `in:inbox -label:Subscriptions -label:Security -label:Services` -> No matches (0 visible rows)
- `in:inbox` read-only pagination -> 4 pages, total 164 conversations (50 + 50 + 50 + 14)
- Remaining inbox labels: Subscriptions 39, Security 79, Services 46

### u/1: archive Social

A second general subagent was spawned for `u/1` with its own `gmail-u1` tab. It searched `in:inbox label:Social`, selected all 18 conversations, archived once, and saw the toast `18 conversations archived.`

Verification:

- Inbox before: 103 conversations; after: 85 conversations (confirmed by pagination page 2 showing `51–85 of 85`)
- `in:inbox label:Social` -> 0 rows
- Other inbox labels unchanged: Security 32, Subscriptions 9, Services 43, Personal 1
- Subagent closed its tab

### Follow-up gotcha: stale Gmail DOM after a search finishes empty

After archiving all matching conversations, Gmail showed `No matches` but stale hidden DOM rows and stale count text (`1–50 of 164`) from the prior results remained. Check visible rows (`offsetParent !== null`) plus the visible `No matches` text, not stale count labels. The read-only `in:inbox` pagination check gave the trustworthy total of 164.

## Final follow-up: archive all remaining inbox conversations

The user then said: "bro just categorize and archive all according to label i want my inbox clean" and "do on both accounts". All remaining conversations already had labels, so the remaining action was to archive the entire inbox on both accounts while keeping labels intact.

### u/0

Loop: search `in:inbox`, wait about 5 seconds, select all via header checkbox, click the `Archive` snapshot ref, read toast, repeat.

- Batches: 50 + 50 + 50 + 14 = **164 conversations archived**
- Final verification: `in:inbox` returned `No matches` / 0 visible rows
- Labels remained intact; sidebar showed Newsletters, Promo Deals, Security, Services, Social Updates, Subscriptions
- Inbox count badge disappeared
- Tab closed

### u/1

Handled by a spawned subagent in its own `gmail-u1` tab.

- Before: 85 conversations in `in:inbox` (the `Inbox (48)` badge was the unread count, not the total)
- Batches: 50 + 35 = **85 conversations archived**
- Final verification: `in:inbox` shows `No matches`, 0 visible rows, and no count on the Inbox link
- Labels intact: Security 32, Subscriptions 9, Services 43, Personal 6 in the label overall (the inbox subset was 1)
- Nothing deleted, marked spam, marked read, or sent; no labels were removed
- Subagent closed its `gmail-u1` tab

## Follow-up: clear promo/seller spam from Subscriptions

The user asked to list the `Subscriptions` label on both accounts and identify which were pure selling/promo spam, then said "Clear promo/seller spam".

Queries and actions:

- **u/0:** searched `label:Subscriptions from:patreon (subject:"Get exclusive access" OR subject:"Last chance for 40%" OR subject:"Get 40% off your first month" OR subject:"and 2 more")`. This matched exactly 14 messages: 10 Patreon offer/upsell emails plus 4 Maplestar-via-Patreon "and 2 more" digest emails. Selected all 14 and clicked Delete; toast: `14 conversations moved to Trash.`
  - Remaining `label:Subscriptions`: 25 (23 Maplestar content posts + 2 Patreon account notices).
- **u/1:** searched `label:Subscriptions from:"Google One" subject:"Get started with the Gemini app"`, matched 1 message, selected it, clicked Delete, and verified `No matches`. The remaining 8 Subscriptions are receipts, invoices, renewals, and account notices.

Nothing was reported as spam; deletion moves messages to Trash, not permanent removal. Both tabs were closed after verification.

## Follow-up: audit old subscription/promo mail on u/1

The user asked to check whether there were old subscription emails or promos on `u/1` beyond the current labels.

Read-only searches in the new u/1 Gmail UI (search via direct `#search/<encoded query>` URL because the new UI uses an "Ask Gmail" box instead of the classic `Search mail` input):

- `label:Subscriptions` -> 8 conversations (Vercel, OpenCode Console renewal, Cloudra x2, Netflix, Google One welcome, Google Play trial receipt, OpenCode receipt)
- `label:Promotions` -> 60 conversations across 2 pages (10 on page 2). Recent examples: Vercel, Dicoding Bootcamp, Maya, Grok Build Team, IDCloudHost, GismaPro, ether.fi, AI Camp, Zorin OS, Netflix promos, Ollama, OpenRouter, OpenKodo, Cloudra, PikaPods, Google AI Pro, Pijak, Sales Dicoding, Superlogical.
- `category:purchases` -> **104 conversations** across 3 pages, far beyond the 8 in Subscriptions. 86 match subscription/billing keywords. Examples: Google Play receipts/renewals/cancellations (64), Seakun.id + Xendit Google Gemini subscription (12), Netflix (5), OpenAI/ChatGPT (3), OpenRouter receipt, Vercel, OpenCode (4 total), Cloudflare Registrar domain renewal, YouTube Premium cancellation, Apple Music family invites, plus one-off purchases (Domino's, Optik Melawai, Lynk.id, Udemy, games).
- `category:promotions` -> at least **300 conversations** in 6 pages and still not done. Many are NOT in the custom `Promotions` label: `category:promotions -label:Promotions` returned at least **200 conversations** in 4 pages and still not done. Senders include Gramedia Digital (67 in first 6 pages), Netflix (37), Dicoding/Dicoding Bootcamp/Sales Dicoding, Ollama (12), Instagram (14), IBM, Pijak, AI Camp, Akademi Digital Nusantara, Termius News, Microsoft Elevate.

Conclusion: yes, there is a large backlog of old subscription receipts/cancellations in `category:purchases` and old promos in the built-in Promotions category, much of it outside the custom labels. Nothing was modified during this check.

## Follow-up: sort u/1 purchases and promotions, trash dead promos

The user agreed to sort the u/1 backlog into labels and trash dead items.

### UI setup

The u/1 Gmail view uses the simpler toolbar by default, which puts labels under `More` > `Label as`. To expose a direct `Labels` button:

1. Open `More email options` with messages selected.
2. Click `Switch to advanced toolbar`.

Bulk labeling then works with:

1. Search a `-label:` query via direct `#search/<encoded query>` URL.
2. Select all visible rows with the header checkbox.
3. Click toolbar `Labels`.
4. Click the matching `role=menuitemcheckbox` label in the menu. Clicking the checkbox applies the label immediately (no separate Apply click needed).
5. Verify the toast, for example `50 conversations added to "Subscriptions".`

### Subscriptions

- `category:purchases` had 104 conversations.
- Searched `category:purchases -label:Subscriptions`, applied `Subscriptions` in batches of 50 + 49 = 99 added.
- Existing `Subscriptions` label already covered some purchases.
- Verified `category:purchases -label:Subscriptions` returns `No matches`.

### Promo Deals

- u/1 had an existing custom label `Promotions` with 60 conversations, separate from the built-in `category:promotions`.
- Renamed the custom label to `Promo Deals` via `Settings` > `Labels` > edit on the `Promotions` custom row, preserving its 60 conversations. Built-in category Promotions remains untouched.
- Searched `category:promotions -label:"Promo Deals"`, which had 1,427 unlabeled conversations.
- Applied `Promo Deals` in batches until none remained (1,449 additions; 1,487 total in `category:promotions`).
- Verified `category:promotions -label:"Promo Deals"` returns `No matches`.
- Custom `Promo Deals` label total is 1,509; the extra 22 were already in the old custom `Promotions` label but outside the built-in promotions category.

### Trash old promos

- Searched `category:promotions older_than:1y`, which returned 887 conversations.
- Repeated select all + toolbar `Delete` (moves to Trash, recoverable) in 18 batches: 17 batches of 50 plus one batch of 37.
- Verified `category:promotions older_than:1y` returns `No matches`.
- 600 recent promotion conversations remain archived under `Promo Deals`.
- Two conversations also carried `Subscriptions`, so the final `Subscriptions` count is 105.

### Final u/1 verification

- `in:inbox` -> `No matches` (0 visible rows)
- Settings label counts: `Promo Deals` 622, `Subscriptions` 105, `Security` 32, `Services` 43, `Personal` 6, `Newsletters` 21, `Digests` 4, `Marketing` 9, `Cold outreach` 1
- `category:promotions older_than:1y` -> `No matches`
- `category:purchases -label:Subscriptions` -> `No matches`
- `category:promotions -label:"Promo Deals"` -> `No matches`
- Tab `gmail-sort1` closed after verification

## Spawned subagent for u/1

A general subagent was spawned in the background with a scoped prompt: use its own tab `gmail-u1` and group `gmail-organize-u1`, handle only `https://mail.google.com/mail/u/1/#inbox`, and follow the same label-plus-archive plan. It reported:

- Account inbox before: 176 conversations (82 unread in sidebar/title)
- Inbox after: 103 conversations (48 unread)
- Archived: 73 conversations; nothing deleted, marked spam, sent, or replied to
- Labels created: `Security`, `Services`, `Subscriptions`
- Existing custom labels reused: `Promotions`, `Newsletters`, `Personal`
- Built-in `Social` label used because Gmail reserves the name as a system label
- Labeled: Promotions 60 (archived), Newsletters 13 (archived), Security 32, Subscriptions 9, Services 43, Social 18, Personal 1
- Verification queries showed inbox labels summing to the 103 remaining inbox conversations
- Follow-up: the 18 Social conversations were archived, leaving 85 inbox conversations (Security 32, Subscriptions 9, Services 43, Personal 1)
- The subagent closed its `gmail-u1` tab at the end

## Files and tabs

- Main session opened tab id `gmail` in group `gmail-organize`. It was closed with `tools.browse.tabs({action:"close", tabs:["gmail"]})` after verification.
- The subagent opened and closed its own `gmail-u1` tab.
- This note was written to `~/code/homelab-research/` (the repo root; the `~/homelab-research` shorthand is not present in the current home layout).

## Gotchas summary

- Gmail reserves `Social` and `Promotions` as system label names; use alternatives like `Social Updates` and `Promo Deals`.
- Never blindly click a label menu item after a `-label:` search; check `aria-checked` first to avoid toggling labels off during search index lag.
- Gmail selection can persist across `Next results`; re-search instead of paging with a selection for bulk writes.
- Sidebar label counts are not reliable totals; count via search pagination or action toasts.
- Gmail search results page DOM includes stale hidden rows from previous views. Filter to visible rows (`offsetParent !== null`) or use fresh snapshots.

## Related

- [[browser-excel-canvas-odoo-reimbursement-2026-12-29]]
- [[btech-reimburse-cookie-cli-2026-12-29]]
- [[nouride-erp-reimburse-automation-2026-12-30]]
