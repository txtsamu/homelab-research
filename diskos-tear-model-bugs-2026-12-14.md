---
type: investigation
tags: [diskos, snowsky-disc, testing, tear, model-based-testing, python, state, backup-generations, prune, bug, bun]
created: 2026-12-14
last_verified: 2026-12-14
status: current
---

# Tear models for the diskOS installer: a backup generation that prunes itself half-dead

Repo `txtsamu/diskos`, branch `dev`, HEAD `8d86dac` ("Document USB DAC mode: UAC2 path, rate
display, volume and limits"). No tracked file in the repo was changed; `tools/checkpoint.sh`
still ends with `checkpoint: no tracked changes`.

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
  repro_prune_leak.py  minimal reproduction of the finding, no tear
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
| `state` | `stage_stock_generation`, `promote_generation`, `discard_generation`, `prune_generations`, `pointer_status`, `stock_paths`, `have_stock_image`, `service._ensure_full_size` | a pointer that says `ok` names a committed, complete generation and its stock pair hashes to the stored SHA-256; every generation `_gen_names()` lists is a complete backup; once a pointer has been `ok` it never becomes absent/damaged | **fails**, real bug below |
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

Minimal reproduction (no tear):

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

### Possible fixes (not applied)

- Create the padded copy under `state.build_dir()` / a temp file, or delete `<image>.restorepad`
  when `do_restore` is done with it. That keeps generation directories to exactly the three files
  every other code path assumes.
- Make `discard_generation` not destroy the backup before it knows the directory can go: check for
  unexpected entries first, or remove the tool-owned generation directory with `shutil.rmtree`
  (after the current-generation check) so a stray file cannot wedge it.
- Have `promote_generation` verify the manifest, image and stored SHA before writing the pointer.

## What was not verified

- No flash, no device, no Windows host, no GUI.
- `.restorepad` was produced by calling `service._ensure_full_size` directly, not through a full
  `do_restore` (that needs a real FiiO firmware zip or a squashfs image plus the squashfs tools).
  The call and the file location are the same code path; the flash stage was not exercised.
- Real disk allocation for the 96 MiB file depends on the filesystem; on tmpfs the truncated tail is
  sparse, on a normal disk the copied backup bytes are real.
- `discard_generation` failing because of permissions or a mount (only a stray file was tested).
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
