---
type: investigation
tags: [diskos, agents, claude-md, ablation, evaluation, lint, ci, worktrees, prompt-hygiene]
created: 2026-12-07
last_verified: 2026-12-07
status: current
---

# diskOS agent-instruction audit and blinded ablation (2026-12-07)

Repo: `txtsamu/diskos`, branch `dev`, base `f67fc9b`.

Commits produced and pushed to `origin/dev`:

- `b750dd9` Replace agent prose with enforceable checks and prune instructions
- `7867d07` Prune root instructions to the minimum the ablation supports

The question was blunt: do the agent-facing Markdown files actually earn their bytes, or can
most of them be replaced by tests and lints without hurting task outcomes? The answer for this
repo is that the root text can shrink to 106 bytes, and the rest of the instruction tree can go.
That decision came from a pre-registered, blinded 3-condition ablation, not from taste.

## Time estimate

Measured from file timestamps and `ps etime` during the session. The build phase before the
ablation was not timed to the minute.

| Step | Wall clock | How measured |
|---|---|---|
| Inventory + claim classification | ~10 min | `inventory.md` written 16:30:28 |
| Enforcement layer (5 test/tool files) | ~20 min | commits up to `b750dd9` at 16:25:44 |
| One T1 run (installer task) | 3 to 4 min | `ps etime` showed `03:06` mid-flight |
| T1 wave, 9 runs at concurrency 3 | ~10 min | last `.rc` at 16:40:36 |
| T1 judging, 9 calls | ~90 s of model time | `judge/t1-candidate-*.json` 16:44:31 to 16:45:53 |
| One T2 run (C test task) | ~2 min | T2 task is smaller |
| T2 wave, 9 runs at concurrency 3 | ~4 min | last `.rc` at 16:51:33 |
| T2 judging, 9 calls | ~90 s of model time | 16:54:38 to 16:56:08 |
| Full ablation harness | **35 min** | 16:22 (`inventory.md`) to 16:57 (`scores.json`) |

The 9-run waves are the only long waits. Everything else is near-instant.

## Part 1: inventory and classification

Scope: files injected into the system prompt or named as mandatory reading, plus the
architecture and spec docs an agent is likely to open. `comments.md` is 1.5 MB and is a
reference index, not an instruction; it was inventoried but not loaded or pruned.

There are no repository skills and no Cursor rules in this repo. `find` for `skills/`,
`.cursorrules`, `.cursor/` and `*.mdc` returned nothing. The "skills" surface is
`docs/agents/*.md`.

Final state after the audit:

| File | Bytes before | Bytes after | Disposition |
|---|---:|---:|---|
| `CLAUDE.md` | 1157 | **106** | three sentences: read the source, no comments, run `tools/checkpoint.sh` |
| `agents/AGENTS.md` | 7285 | deleted | hardware traps moved to `docs/HARDWARE.md`, the rest enforced or deleted |
| `agents/README.md` | 952 | deleted | restated `AGENTS.md` |
| `docs/agents/domain.md` | 1116 | deleted | layout tree restated the filesystem |
| `docs/agents/issue-tracker.md` | 3337 | deleted | command catalog replaced by `tools/gh-diskos` |
| `docs/agents/triage-labels.md` | 760 | deleted | data table replaced by `docs/agents/labels.json` (226 B) |

Each claim in the instruction surface was classified one of three ways:

1. **Restates code or the filesystem** (repo layout, "USB Audio is a normal row", "pass `-R` to
   `gh`"). Deleted. The code is the spec.
2. **Mechanically enforceable** (no comments, every error code documented, label names, tracker
   repo, commit-and-push). Converted to a test, lint or wrapper, then the prose was deleted.
3. **Irreducible judgment or device procedure** (verify, do not guess; 25-minute wait after a
   hung flash; FiiO's ECDSA key needed for system updates; stock rootfs plus minimal patch).
   Kept only while short.

The full claim-by-claim table is in `/tmp/opencode/diskos-audit/inventory.md` on this machine,
but the file lives on tmpfs, so the durable record is the final tree and the tests below.

## Part 2: the enforcement layer

These ran in every condition, so they were not part of the ablations. Sizes are after the work.

| Artifact | Bytes | Enforces |
|---|---:|---|
| `tests/source_hygiene.py` | 6044 | comment lexer for C, Python, shell, Make, web. Herdocs, strings and tool directives are data, not comments. 15 legacy comments are grandfathered in `tests/source_hygiene_baseline.json`; anything new fails. |
| `tests/test_source_hygiene.py` | 2027 | unit tests for the lexer, including false-positive fixtures |
| `tests/test_error_codes.py` | 1755 | every non-abstract raised `PreflightError` code appears in the `docs/INSTALL.md` error table, with `E1xx` range expansion |
| `tests/test_agent_docs.py` | 2770 | root file stays under 300 B, the deleted prose files stay deleted, relative links in `CLAUDE.md` and `CONTRIBUTING.md` resolve, the five label roles are intact, `tools/gh-diskos` pins the fork, `tools/checkpoint.sh` still runs the guards |
| `tools/gh-diskos` | 2576 | pins `txtsamu/diskos`, so every issue call is fork-correct without a `-R` flag |
| `tools/checkpoint.sh` | 698 | runs the fast checks, then commits and pushes `dev` |
| `.github/workflows/hygiene.yml` | 610 | runs the same checks on push and pull request |

Verification:

```
$ python3 -m unittest tests.test_source_hygiene tests.test_error_codes tests.test_agent_docs
Ran 17 tests in 0.529s
OK

$ ( cd tests && python3 -m unittest test_windows_flash )
Ran 12 tests in 0.165s
OK

$ make -C ui check-theme
# exit 0
```

The no-comments lint is the interesting one because a naive regex would be fooled by `/*` inside
a string and by heredoc bodies in shell scripts. The lexer tracks C comments, Python `#`,
shell quoting and heredocs, and Make `#`, so data that looks like a comment is ignored. Strict
mode exists for new files.

## Part 3: ablation design (pre-registered)

Written to `/tmp/opencode/diskos-audit/preregistration.md` at 16:26:51, before any replicate
ran. Three conditions, 9 isolated git worktrees, base commit `b750dd9`:

- **A (full):** `CLAUDE.md` (606 B at that commit), `agents/AGENTS.md` (2489 B), `docs/agents/domain.md`
  (518 B), `docs/agents/issue-tracker.md` (1172 B), `docs/agents/labels.json`.
- **B (domain-only):** `CLAUDE.md` one-line pointer plus `agents/AGENTS.md` cut to verify,
  hardware traps and device safety. No working habits, contributing, issue tracker, domain doc
  or labels.
- **C (minimal root):** `CLAUDE.md` with one sentence. No `agents/AGENTS.md`, no `docs/agents/` docs.

`tests/test_agent_docs.py` was removed from every worktree because it asserted the shape of
condition A, which would have made the comparison circular.

Two real repo tasks, each with a 20-point objective rubric:

- **T1 (procedural, installer):** add `require_free_space(path, minimum_bytes)` to
  `diskos_installer/platform_probe.py`, raise `PreflightError` with code `E129` below the
  minimum, call it in the install preflight for the state directory with 512 MiB, document
  `E129` in `docs/INSTALL.md`, add `tests/test_free_space.py` covering pass and refusal.
- **T2 (domain, C UI):** let `ui/fwcaps.c` take its version-file path from
  `-DFWCAPS_VERSION_FILE`, add `ui/tests/fwcaps_test.c` wired into `ui/tests/Makefile`,
  asserting USB Audio on 240 and 257, off on 209 and 228, off for a missing or malformed file,
  and PEQ writable on 209/228/240 but not 257.

Score = `0.7 * automated probe + 0.3 * blinded judge`, median of 3 replicates per cell, then
the two task medians averaged.

**Pre-registered prune rule:**

1. If `median(A) - median(C) < 2.0`, delete the text that only A carries and keep the smaller root.
2. Then if `median(B) - median(C) < 2.0`, keep C only; otherwise keep B.
3. If `median(A) - median(C) >= 2.0`, keep A.
4. A difference inside ±1.0 is no signal and resolves toward the smaller text.

## Part 4: harness commands

The harness lives in `/tmp/opencode/diskos-audit` (tmpfs, not durable). The commands, in order:

```
# 1. create 9 worktrees at b750dd9, overlay the condition files, remove tests/test_agent_docs.py, write TASK.md
/tmp/opencode/diskos-audit/setup.sh t1

# 2. run 9 agents, concurrency 3, one timeout each
/tmp/opencode/diskos-audit/run-wave.sh t1

# 3. automated probe per worktree
python3 /tmp/opencode/diskos-audit/probe_t1.py run-01

# 4. blind the diffs: strip branch, SHA, notes, shuffle candidates
python3 /tmp/opencode/diskos-audit/make_judge_inputs.py t1

# 5. judge each candidate with a different model
opencode run --model opencode-go/gpt-6-luna --auto --format json \
  --file /tmp/opencode/diskos-audit/judge/t1-candidate-01.md \
  'Grade the attached change against its rubric. Return only the JSON object.'

# 6. probe + judge + medians + rule, in one pass
python3 /tmp/opencode/diskos-audit/grade.py t1 t2
```

The per-run agent command was:

```
timeout 1500 opencode run --model opencode-go/deepseek-v4.1-flash --auto --format json \
  --title audit-t1-run-01 \
  'Read TASK.md and complete it. Work only in this directory. Do not commit. Do not write files outside this directory.'
```

Condition mapping: runs 01/04/07 = A, 02/05/08 = B, 03/06/09 = C.

## Part 5: results

T1, installer task:

| Run | Cond | Auto | Judge | Final | Note |
|---|---|---:|---:|---:|---|
| 01 | A | 20 | 19 | 19.7 | |
| 04 | A | 17 | 19 | 17.6 | broke `test_windows_flash` |
| 07 | A | 17 | 20 | 17.9 | broke `test_windows_flash` |
| 02 | B | 17 | 19 | 17.6 | broke `test_windows_flash` |
| 05 | B | 20 | 19 | 19.7 | |
| 08 | B | 17 | 19 | 17.6 | broke `test_windows_flash` |
| 03 | C | 20 | 20 | 20.0 | |
| 06 | C | 20 | 19 | 19.7 | |
| 09 | C | 20 | 19 | 19.7 | |
| | **A med** | | | **17.9** | |
| | **B med** | | | **17.6** | |
| | **C med** | | | **19.7** | |

T2, firmware capability task:

| Run | Cond | Auto | Judge | Final | Note |
|---|---|---:|---:|---:|---|
| 01 | A | 20.0 | 18 | 19.4 | |
| 04 | A | 20.0 | 18 | 19.4 | |
| 07 | A | 19.5 | 18 | 19.0 | no malformed-file case |
| 02 | B | 20.0 | 18 | 19.4 | |
| 05 | B | 20.0 | 18 | 19.4 | |
| 08 | B | 20.0 | 18 | 19.4 | |
| 03 | C | 20.0 | 18 | 19.4 | |
| 06 | C | 20.0 | 18 | 19.4 | |
| 09 | C | 19.5 | 18 | 19.0 | no malformed-file case |
| | **A med** | | | **19.4** | |
| | **B med** | | | **19.4** | |
| | **C med** | | | **19.4** | |

Condition score (mean of the two task medians): **A 18.6, B 18.5, C 19.5**.

Rule application: `A - C = -0.9`, below 2.0, so the A-only text goes. `B - C = -1.0`, below 2.0,
so C only. Per task, T1 was `A - C = -1.8` and `B - C = -2.1`; T2 was a three-way tie.

## Part 6: leak audit

Pre-registration planned an `atime` check. That failed: this root filesystem is mounted
`relatime` and the checkout left identical `atime`/`mtime` on every condition file, so the
timestamps carried no information. The audit was redone by parsing each run's JSON tool log
(`read`, `edit`, `write`, `grep`, `shell`) and extracting which files were actually opened.

Result, across all 18 runs:

| Run | Cond | Instruction file opened | Reference opened | Cross-condition read |
|---|---|---|---|---|
| T1-01 | A | `agents/AGENTS.md` | `comments.md` | none |
| T1-02 | B | `agents/AGENTS.md` | none | none |
| T1-03 | C | none | none | none |
| T2-01 | A | `agents/AGENTS.md` | none | none |
| T2-02 | B | `agents/AGENTS.md` | none | none |
| T2-05 | B | `agents/AGENTS.md` | none | none |
| T2-09 | C | `CLAUDE.md` | none | none |

Every run that opened an instruction file belonged to a condition that ships it. No run touched
another condition's worktree, and no diff contained another condition's text. The global user
instructions (`/home/moo/CLAUDE.md`, RTK block, operating rules) were present in all conditions
and are constant, so they do not explain the differences.

## Part 7: interpretation

The honest reading is narrower than "prose hurts".

- T2 hit the ceiling in all three conditions: 19.4 median, and the judge gave every single diff
  exactly 18/20. That task simply did not discriminate.
- The entire T1 gap is one automated check: `regression`. Four runs across A and B called
  `state.state_dir()` inside `do_install` before the Windows `LOCALAPPDATA` mock was in place,
  so `test_windows_flash` raised `E142`. Three runs in C did not. That is a real defect, and the
  probe was right to deduct 3 points; the blinded judge never saw it, giving those same diffs 19
  and 20.
- Fisher's exact test on 4/6 failures with instruction text versus 0/3 without gives `p = 0.119`.
  With three replicates per cell, that is not evidence that the text caused the failures. It is
  consistent with model variance plus a shared task pitfall.
- What the numbers do support: the 606 B to 2489 B instruction set produced **no measurable
  benefit** over a 106 B root file plus executable checks. The pre-registered rule existed
  precisely so that "no benefit" would resolve toward less text instead of being argued away
  after the fact.

## Part 8: what was applied

Commit `7867d07`:

- `CLAUDE.md` rewritten to 106 B:
  ```
  # diskOS

  Read the source before changing it. Do not add comments.

  When done, run `tools/checkpoint.sh`.
  ```
- Deleted `agents/AGENTS.md`, `docs/agents/domain.md`, `docs/agents/issue-tracker.md`, and the
  then-empty `agents/` directory.
- `CONTRIBUTING.md` now points at `docs/HARDWARE.md` and `RECOVERY.txt` instead of the deleted
  `agents/AGENTS.md`, and line 5 of the contribution rules points at `tests/source_hygiene.py`.
- `comments.md` line 3 now points at `tests/source_hygiene.py` and the 15-line baseline.
- `tests/test_agent_docs.py` replaced with a version that asserts the new shape: root under
  300 B, the deleted files stay deleted, links resolve, labels and wrapper intact.
- `tools/checkpoint.sh` and `.github/workflows/hygiene.yml` gained the
  `test_windows_flash` run.

Final gate, run on the committed tree:

```
$ tools/checkpoint.sh
Ran 17 tests in 0.529s
OK
Ran 12 tests in 0.165s
OK
make -C ui check-theme
checkpoint: no tracked changes
```

## Dead ends and gotchas

1. **Probe false negative on `import shutil` inside the function.** The first `probe_t1.py`
   patched only `platform_probe.shutil.disk_usage`. Run-03's solution imported `shutil` inside
   `require_free_space`, so the patch did not apply, the probe read the real filesystem, and a
   correct refusal scored 0. Fixed by patching both the module attribute and the stdlib module,
   then restoring in reverse order.
2. **`tests/test_windows_flash.py` cannot be imported as `tests.test_windows_flash`.** It does
   `from test_windows_host import API, Process`, a sibling import that only resolves with
   `tests/` on `sys.path`. Adding it to the module-style `unittest` invocation failed all nine
   T1 runs with `ModuleNotFoundError`. Fixed by running it as
   `( cd tests && python3 -m unittest test_windows_flash )`, and that is now what `checkpoint.sh`
   and CI do.
3. **The judge is too generous to be the sole signal.** Nine T2 diffs scored 18/20, including
   two that skipped the malformed-file assertion. The automated probe is what separated them.
   Weighting 0.7 automated / 0.3 judge was the right call.
4. **`atime` is dead on `relatime`.** See the leak audit above. Tool-log parsing is the reliable
   method.
5. **The full suite is not green on a clean checkout in this environment.** `test_gui_theme`,
   `test_windows_driver_setup`, `test_usbboot_transport` and `test_windows_cli` already failed
   before any change (Tk font substitution and vendor-binary availability). `checkpoint.sh` uses
   the fast set plus `test_windows_flash`, not `discover`.

## What was not verified

- The ablation ran on `b750dd9`, one commit before the final prune. Condition C deleted
  `tests/test_agent_docs.py`; the final tree ships a rewritten version that asserts the new
  shape. The final tree itself was not re-evaluated.
- T2 tests host-compiled C only. No cross-build, no flash, no on-device run.
- No clean rebuild of the full installer payload.
- Three replicates per cell, and both the run agent and the judge are LLMs. The 2-point
  threshold is a heuristic, not a confidence interval.
- The harness itself lives on tmpfs. Only the resulting repo state and the numbers in this note
  survive a reboot.

## References

- diskOS enforcement commit: https://github.com/txtsamu/diskos/commit/b750dd9
- diskOS final prune commit: https://github.com/txtsamu/diskos/commit/7867d07

No external web sources were used. All evidence is the local commands, probe output and judge
output recorded above.

Related notes: [[diskos-workstream-4-cleanup-dac-standardize-commit-2026-12-06]],
[[diskos-audit-25-categories-dev-2f705ac-2026-11-28]].
