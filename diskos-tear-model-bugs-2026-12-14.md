---
type: investigation
tags: [diskos, snowsky-disc, testing, tear, model-based-testing, python, state, backup-generations, prune, bug, fix, bun]
created: 2026-12-14
last_verified: 2026-12-14
status: current
---

# Tear models for the diskOS installer: a backup generation that prunes itself half-dead

Repo `txtsamu/diskos`, branch `dev`. The models were written against HEAD `8d86dac` ("Document USB DAC
mode: UAC2 path, rate display, volume and limits") with no tracked change; the bug they found was then
fixed in `8ffdd49` ("Keep the restore pad out of backup generations; make discard remove the generation
directory") and pushed to `origin/dev` (`8d86dac..8ffdd49`).

The request was to read tear's skill page and hunt for bugs by writing Tear models, tracking state
in a model only when necessary. Python is not one of tear's host languages (TypeScript, Rust, Swift,
Kotlin), so the models drive the real Python through a line-oriented bridge process: a tear local
host spawns `python3 app_*.py` per trial and every action is a JSON line in, JSON line out. The
harness lives in `~/toolchains/tools/probes/diskos-tear-2026-12-14/` (not in the repo).

## Time estimate

| Step | Wall clock | Kind |
|---|---|---|
| Install Bun to `~/toolchains/bun` (`bun.sh/install`) | about 10 s | estimate |
| `bun add -d @anomaly/tear` in the harness | 1.77 s | measured (tool output) |
| First bridge + `state.tear.ts` running | about 25 min | estimate, includes debugging the tear API |
| `archive.tear.ts` and `flash.tear.ts` | about 25 min | estimate |
| `state.tear.ts` 40 runs / 14 steps | 2.43 s | measured (`time`) |
| `archive.tear.ts` 100 runs / 10 steps | 3.15 s | measured (`time`) |
| `flash.tear.ts` 30 runs / 3 steps | 1.32 s | measured (`time`) |
| `run.sh` (all three) | 6.3 s and 6.9 s over two runs | measured (`time`) |
| Minimal non-tear reproduction | 0.03 s | measured (`time`), the 96 MiB tail is a sparse `truncate` |
| The fix: two source edits and three regression tests | about 10 min | estimate |
| `python3 -m unittest discover -s tests` after the fix | 116 s, 622 tests | measured |

## The harness

```
~/toolchains/tools/probes/diskos-tear-2026-12-14/
  bridge.ts          spawn one python3 per trial, line protocol, error handling
  app_state.py       real state.* + service._ensure_full_size
  app_archive.py     real pseudofs.Archive + buildfs.ArchiveFS
  app_flash.py       real service._flash_with_backup, scripted flasher.flash (stands in for the NAND writer)
  state.tear.ts      model: backup generations
  archive.tear.ts    model: rootfs archive edits
  flash.tear.ts      model: backup settlement per flash outcome
  repro_prune_leak.py  regression check for the finding, no tear (exit 1 if the leak is present)
  run.sh
```

Run:

```sh
cd ~/toolchains/tools/probes/diskos-tear-2026-12-14
export PATH=$HOME/toolchains/bun/bin:$PATH
./run.sh
```

Two host details matter and cost time if rediscovered:

- **`ctx.dataDir` is the same for every trial of a run.** A host that writes files must make its own
  per-trial subdirectory and remove it in `close`, or state leaks from one trial into the next. This
  was proven with a throwaway model whose `open` threw when the second trial's `dataDir` differed
  from the first; it never threw.
- tear's `expect(actual, name)` only has `toEqual` and `toMatch` (no `toBe`), and the second argument
  is the failure identity, not a message.

## The models and what they found

`./run.sh` on the clean tree:

```text
== state ==
FAIL test state-generations (state.tear.ts) — 8/9 passed, 1 failed (126 steps)
  replay: tear test state.tear.ts --test state-generations --replay tpbt1_VFBCVAEBz8JOkh6xdQ4FAAEHAAAAAAAACwAAAAAACw4AAAAAAAEOAAAAAAAGEQAAAAAA5m81
== archive ==
PASS test archive-edits (archive.tear.ts) — 100/100 passed, 0 failed (1000 steps)
== flash ==
PASS test backup-settlement (flash.tear.ts) — 30/30 passed, 0 failed (90 steps)
```

| Model | Real code driven | Invariants | Result |
|---|---|---|---|
| `state` | `stage_stock_generation`, `promote_generation`, `discard_generation`, `prune_generations`, `pointer_status`, `stock_paths`, `have_stock_image`, `service._ensure_full_size` | a pointer that says `ok` names a committed, complete generation and its stock pair hashes to the stored SHA-256; every generation `_gen_names()` lists is a complete backup; once a pointer has been `ok` it never becomes absent/damaged | **failed** before the fix, real bug below; passes 40/40 after `8ffdd49` |
| `archive` | `pseudofs.Archive` + `ArchiveFS.replace_file/mkdir/unlink` with hardlinks, xattrs, symlinks (including a cycle and an escaping link) | the edited archive still dumps and re-parses; the dumped manifest equals the in-memory manifest; declared sizes and SHA-256 match `read_bytes`; paths stay canonical; hardlink groups list themselves | passes, 100/100 |
| `flash` | `service._flash_with_backup` for six flash outcomes (success, base refusal, pre-launch failure, gate-confirmed failure, unknown result, interrupt) | success and a gate-confirmed failure commit the pending backup; a refusal or pre-launch failure discards it and keeps the previous one; an unknown result or interrupt keeps it pending and must not commit it | passes, 30/30 |

Shrunk counterexample for `state` (`--twice` reproduces it):

```text
1. save
2. stage                                    -> g0002
3. pad                                      -> stock.bin.restorepad, size 100663296
4. save                                     -> g0003 becomes current
5. discard g0001                            -> {"removed": false}
   failure: assert:generation-complete
```

Replay command:

```sh
bunx tear test state.tear.ts --test state-generations \
  --replay tpbt1_VFBCVAEBz8JOkh6xdQ4FAAEHAAAAAAAACwAAAAAACw4AAAAAAAEOAAAAAAAGEQAAAAAA5m81 --twice
```

### Proof the models can fail (planted bugs, each reverted)

- `state.discard_generation`: dropped the `gen == current_generation()` guard. `state.tear.ts` failed
  on `assert:pointer-survives` in a 6-step trace: promote, then discard the current generation turned
  `pointer_status()` into `damaged`.
- `service._ensure_full_size` (after the fix): put the padded copy back inside the generation
  directory. The re-added `assert:generation-no-strays` invariant in `state.tear.ts` failed in an
  8-step trace with `expected 'stock.bin,stock.json,stock.sha256', observed
  'stock.bin,stock.bin.restorepad,stock.json,stock.sha256'`.
- `buildfs.ArchiveFS.unlink`: removed the block that promotes a hardlink alias to hold the inode
  before the origin is deleted. `archive.tear.ts` failed at step 1 on `assert:summary-succeeds`
  (`KeyError: b'd/f'` after `unlink parent/f`).
- `service._flash_with_backup`: changed the `BaseRefused` settlement from `discard` to `promote`.
  `flash.tear.ts` failed on `assert:refused-keeps-previous` (`expected null, observed 'g0001'`).

Gotcha: after reverting a planted edit with `cp file.bak file`, a stale `.pyc` can still match when
the source mtime (whole seconds) and size are unchanged - `discard` and `promote` are the same length.
The flash model then kept failing against clean source (`service.py` line 97 printed `discard` while
the bytecode called `promote`). `rm -rf diskos_installer/__pycache__` fixed it. Always clear the
pycache after a plant/revert cycle.

## The bug: `prune_generations` cannot remove a generation holding `stock.bin.restorepad`

Minimal reproduction (no tear), before the fix:

```sh
cd ~/toolchains/tools/probes/diskos-tear-2026-12-14
python3 repro_prune_leak.py
```

```text
repadded saved stock image 12 -> 100663296 bytes for the 768-block writer
current generation: g0002
generations: ['g0001', 'g0002', 'g0003', 'g0004']
prune removed: []
g1 directory entries: ['stock.bin.restorepad']
discard g1 again: False
bytes still held: 100663296
restorepad: state/stock/g0001/stock.bin.restorepad
generations after prune: ['g0001', 'g0002', 'g0003', 'g0004']
```

Chain, in call order:

1. `service.do_restore` restores a saved backup and calls
   `service._ensure_full_size(state.stock_paths()[0], rep)` (`diskos_installer/service.py:259`).
   For a saved image shorter than `IMG_SIZE` (the code explicitly supports old 580-block/76 MB
   backups) it copies the image to `<image>.restorepad`, truncates to `IMG_SIZE`, and never deletes
   it (`service.py:139-157`). The copy lands inside the **current generation's directory**,
   `stock/g000N/`, because `stock_paths()` returns `stock/g000N/stock.bin`.
2. Later that generation stops being current (a new install/restore stages and promotes another
   generation). `service._stage_stock` calls `state.prune_generations(new_gen)`
   (`service.py:70`).
3. `state.prune_generations` picks the old generation and calls `discard_generation`
   (`state.py:298-307`). `discard_generation` unlinks `stock.bin`, `stock.sha256`, `stock.json`
   first and only then calls `os.rmdir` (`state.py:280-295`). The `.restorepad` file makes `rmdir`
   fail; the function returns `False` **after** the three files are gone.
4. `prune_generations` only appends names whose discard returned `True`, so the half-deleted
   generation never appears in `removed` and `_stage_stock` logs nothing. `_gen_names()` still lists
   it (it is a `gNNNN` directory), so every later prune retries, deletes nothing, and fails `rmdir`
   again.

Blast radius:

- **Disk never shrinks**: up to 96 MiB (the copied old backup plus zero padding; the tail is sparse)
  is held forever by a directory that prune cannot remove. The docstring of `prune_generations`
  says the point is to bound "the ~96 MiB-each accumulation".
- **The invariant "a generation is a complete backup" stops holding**: `_gen_names()` lists a
  directory with no `stock.bin`, no SHA and no manifest.
- **Latent, not currently reachable**: `promote_generation` validates only the name
  (`if gen not in _gen_names()`, `state.py:270`). Promoting such a ghost would write
  `stock/current.json` pointing at a missing `stock.bin`; `stock_image_exists()` and
  `have_stock_image()` would then be false and `do_restore` would fail `E141`. No current flow
  promotes a ghost generation, so this is a hardening gap, not a live failure.
- The same half-delete happens for **any** unexpected file in a generation directory (a user's file,
  antivirus, `.DS_Store` on macOS): the backup's own files are destroyed while the directory stays.

Why the state model catches it as `generation-complete`: the model keeps `pad` as an action and
asserts that every listed generation has all three files. It is not tracking a shadow copy of the
app's logic; it records only which generation it just staged, because the app cannot tell it that.

### The fix (applied in `8ffdd49`)

Two source edits, both in the direction the earlier draft of this note suggested, plus three
regression tests:

- `diskos_installer/service.py`, `_ensure_full_size`: the padded copy is written to
  `state.build_dir()` as `<basename>.restorepad` (so `state/build/stock.bin.restorepad`) instead of
  beside the image. A generation directory now only ever holds `stock.bin`, `stock.sha256` and
  `stock.json`. The scratch file is a fixed name, so repeated restores overwrite one 96 MiB file
  rather than accumulating; `remove`/`wipe_all` deletes it with the rest of the state dir.
- `diskos_installer/state.py`, `discard_generation`: replace the "unlink the three files, then
  `os.rmdir`" sequence with `shutil.rmtree(..., ignore_errors=True)` and report success by asking
  whether the directory is really gone. The current-generation and `gNNNN` guards stay first. Any
  unexpected entry (a stray file, an old `.tmp`, an antivirus artifact) can no longer wedge prune
  or destroy a backup while leaving a ghost generation behind.
- `tests/test_state.py`, new `GenerationTests`: the pad lands in `build/` and the generation keeps
  exactly three entries; prune reclaims a repadded old backup; a stray file does not block
  `discard_generation`.
- `state.tear.ts` (harness, not in the repo): the `generation-no-strays` invariant is back, and the
  model passes 40/40.

`promote_generation` was deliberately left as it is. It still trusts the name, because no current
flow promotes a generation it did not just stage, and adding validation there would change restore
behaviour beyond this bug.

Proof the new tests can fail: re-planting the old pad location fails
`test_the_restore_pad_lands_in_scratch_not_in_the_backup_generation`
(`PosixPath('.../stock/g0001') != PosixPath('.../build')`); re-planting the old `discard_generation`
fails `test_a_stray_file_does_not_wedge_discard` (`False is not true`). Each plant was reverted and
the pycache cleared.

Verification after the fix:

```text
$ python3 -m unittest tests.test_state
Ran 9 tests in 0.007s
OK

$ ./run.sh
== state ==
PASS test state-generations (state.tear.ts) — 40/40 passed, 0 failed (560 steps)
== archive ==
PASS test archive-edits (archive.tear.ts) — 100/100 passed, 0 failed (1000 steps)
== flash ==
PASS test backup-settlement (flash.tear.ts) — 30/30 passed, 0 failed (90 steps)

$ python3 repro_prune_leak.py
current generation: g0002
generations after prune: ['g0002', 'g0003', 'g0004']
prune removed: ['g0001']
reclaimed: True
pad location: state/build/stock.bin.restorepad
g0001 directory exists: False entries: []
bytes still held by g0001: 0
$ echo $?
0
```

Full discovery after the fix: `Ran 622 tests in 116.068s`, `FAILED (failures=1, skipped=37)`, the one
failure being `test_gui_theme.AppFlows.test_height_budget_at_100_percent` (`app._scrolling` true,
1366x768 height budget). It fails identically in a clean worktree at HEAD `8d86dac`, so it is a
pre-existing environment issue, not caused by this change. `tools/checkpoint.sh` (source hygiene,
error codes, agent docs, the Windows flash suite, `make -C ui check-theme`) passed and committed
`8ffdd49`.

## What was not verified

- No flash, no device, no Windows host, no GUI.
- `.restorepad` was produced by calling `service._ensure_full_size` directly, not through a full
  `do_restore` (that needs a real FiiO firmware zip or a squashfs image plus the squashfs tools).
  The call and the file location are the same code path; the flash stage was not exercised, before
  or after the fix.
- The scratch pad is not deleted when `do_restore` finishes; it stays in `state/build/` at a fixed
  name until the next restore overwrites it or `remove` deletes the state dir. That is bounded and
  outside the generation namespace, but it is not zero.
- Real disk allocation for the 96 MiB file depends on the filesystem; on tmpfs the truncated tail is
  sparse, on a normal disk the copied backup bytes are real.
- `discard_generation` failing because of permissions or a mount (only a stray file and the pad were
  tested).
- The archive and flash models cover the actions listed above; they do not cover concurrent
  installer processes (the CLI/GUI run-lock is a separate mechanism) or `wipe_all`.

## References

- [tear skill page (src/skills/tear/SKILL.md)](https://raw.githubusercontent.com/anomalyco/tear/dev/skills/tear/SKILL.md)
- [tear host protocol v4](https://raw.githubusercontent.com/anomalyco/tear/dev/web/book/src/content/docs/reference/host-protocol.mdx)
- [tear book: hosts](https://github.com/anomalyco/tear/blob/dev/web/book/src/content/docs/mbt/hosts.mdx)
- [Bun install script](https://bun.sh/install)
- [@anomaly/tear on npm](https://www.npmjs.com/package/@anomaly/tear)
- Code read: `diskos_installer/state.py`, `service.py`, `buildfs.py`, `pseudofs.py`, `flasher.py`,
  `basegate.py`, `readiness.py`, `imagebuild.py`, `gui_entry.py`, `flash_child.py`

Related: [[diskos-flash-dev-7ef8932-2026-12-11]], [[diskos-readiness-fixes-7ef8932-2026-12-10]],
[[diskos-dev-readiness-check-7867d07-2026-12-10]],
[[diskos-flawed-logic-audit-workstream-4-2026-12-05]].
