---
type: build-log
tags: [diskos, snowsky-disc, dev, tests, makefile, sanitiser, mock, libusb, packaging, pyinstaller, licenses, tkinter, source-hygiene, commit]
created: 2026-12-10
last_verified: 2026-12-10
status: current
---

# Four defects found by the pre-flash check, fixed in `7ef8932`

Repo `txtsamu/diskos`, branch `dev`, commit `7ef8932`, pushed to `origin/dev` (`7867d07..7ef8932`).
Follow-up to [[diskos-dev-readiness-check-7867d07-2026-12-10]], which found the problems and left
them alone.

The request was "fix it" after that readiness report, then "just use sudo yourself i approve, make
sure the code not causing error to fix this computer, check previous error writeup on
homelab-research". The host-safety clause matters here: one of the python tests runs the device
script with the real `fuser` in `PATH`, and a previous session's `serial_stop` killed the desktop
session that way. That path is guarded since `07e9794` (`payload/diskos-debug.sh` only releases real
serial and pts nodes), so the suites were safe to run straight. They were.

## Time estimate

| Step | Wall clock | Kind |
|---|---|---|
| Reproduce each failure and find the root cause | about 12 min | estimate |
| Four edits | about 4 min | estimate |
| `python3-tkinter` install (2.2 MiB, slow mirror) | 1 m 51 s | measured from dnf progress |
| Clean host suite, three runs | about 3 min each | estimate |
| Full python discovery, two runs | 30 s and 31 s | measured (`Ran 619 tests in 29.943s`, `31.016s`) |
| Image rebuild without `--ui` | 2 s | measured |
| **Total** | **about 30 min** | estimate |

## The four fixes

| File | Defect | Fix |
|---|---|---|
| `ui/tests/Makefile` | Absolute paths baked into test binaries; a moved checkout left every binary stale and `make` never rebuilt them | A `$(TMP)/build-path` stamp holding `TESTS_DIR`, written at parse time when the content differs; every test depends on it |
| `tests/usbboot_transport_mock.c` | `memset(data, 'X', *actual)` with `*actual = -1` (scenario 4) and `len + 1` (scenario 5) | Clamp to `*actual > 0 && *actual <= len` |
| `build/diskos-installer.spec` | `_license_files` never got `curl.txt` and `Apache-2.0-mbedTLS.txt`, added by `7ee7567` | Both added to the hardcoded list |
| `payload/mq_ui` | Bundled UI was the 2026-10-19 build (`c3c602c0`, 4,285,004 B) | Replaced with the current build (`9db5b66c`, 5,538,836 B) |

### 1. Stale test binaries after a move

The readiness check already had the diagnosis: `strace` showed `m3u_test` opening
`/home/moo/projects/diskos/diskos/ui/tests/.tmp/m3u_test/song.db`, a path that stopped existing on
2026-12-09. The test Makefile passes `-D*_TEST_DIR='"$(TMPABS)/..."'` with `TMPABS` absolute, so the
path is compiled in, and nothing in the dependency graph notices a relocation.

The first attempt was wrong and worth recording. A `FORCE` prerequisite inside a stamp rule:

```make
$(BUILD_PATH): FORCE
	@printf '%s\n' '$(TESTS_DIR)' | cmp -s - $(BUILD_PATH) || printf '%s\n' '$(TESTS_DIR)' > $(BUILD_PATH)
```

That makes the stamp a phony-dependent target, so GNU make reconstitutes it on every run and every
test depending on it is permanently out of date. Verified with `make -n m3u_test`: a second dry run
still printed the `cc` line after a real build. The working shape moves the check to parse time, so
the stamp is only rewritten when the path actually differs:

```make
BUILD_PATH := $(TMP)/build-path

$(shell mkdir -p $(TMP); [ "$$(cat $(BUILD_PATH) 2>/dev/null)" = "$(TESTS_DIR)" ] || printf '%s\n' '$(TESTS_DIR)' > $(BUILD_PATH))
```

plus `$(BUILD_PATH)` in `TEST_RULE`'s prerequisite list. Behaviour, with `make -n m3u_test` as the
probe:

```console
# same path, after a build
make: 'm3u_test' is up to date.

# stamp overwritten with a foreign path
$ make -n m3u_test | grep -c '^cc'
1

# restored and rebuilt, then dry run again
$ make -n m3u_test | grep -c '^cc'
0
```

Two accepted warts: the stamp is created during make parsing even for `make -n`, and `make clean`
deletes `.tmp` including it (harmless, it is recreated).

### 2. The segfaulting transport mock

`test_usbboot_transport` failed with `returncode -11` on case 4, direction 1, on `dev` **and** on
`main`, so it was a pre-existing harness bug rather than a transport bug. The mock's
`libusb_bulk_transfer` finishes with:

```c
if(scenario == 4) *actual = -1;
if(scenario == 5) *actual = len + 1;
...
memset(data, 'X', *actual); return 0;
```

Scenario 4 turns `*actual` into `-1`, which as a `size_t` is `SIZE_MAX`, so the memset walks off the
end of a 10-byte stack buffer. Scenario 5 writes one byte past it: a silent overflow, invisible
because the harness compiles with plain `gcc -O2` and no sanitisers. Both scenarios exist precisely
to test that the transport rejects a bogus `actual`, so the mock must report the value without
writing the buffer:

```c
if(*actual > 0 && *actual <= len) memset(data, 'X', *actual);
return 0;
```

### 3. Missing licence notices in the Windows package

`test_spec_inventory_is_complete_and_exact_on_every_platform` compared the PyInstaller spec's `datas`
against every file in `licenses/` and reported two extras on the Windows side only:

```
+  'licenses/Apache-2.0-mbedTLS.txt': 'licenses',
+  'licenses/curl.txt': 'licenses',
```

`7ee7567` ("Use libcurl with mbedTLS for reusable HTTPS connections") added both notices and the
`NOTICE.md` rows, but `build/diskos-installer.spec` carries a hand-written `_license_files` string
for the Windows sidecars, and it was never updated. The UI links `libcurl.a` and
`libmbedtls.a` statically, so the packaged `mq_ui` contains that code and the notices belong in the
package. Adding the two names is the fix; the alternative, teaching the test to ignore them, would
license a shipped binary wrong.

### 4. Bundled UI two months behind

`payload/mq_ui` is what `install` bakes when `--ui` is omitted, and it was the 2026-10-19 build.
Copied `ui/mq_ui` over it after checking that no test pins its bytes (`tests/test_git_blobs.py`
only checks the ELF magic, `test_windows_cli.py` only uses the name in a `git status` fixture).

Verified end to end by building an image with **no** `--ui` flag:

```console
$ ./diskos-installer install --firmware .../SNOWSKY_DISC_update_20260909_v257.zip --variant public < /dev/null
✓ image built: .../diskos_public.bin (100663296 bytes) md5=a562c67a249522204c6c481403b2f2ca
! aborted before flashing (nothing written to the device).

$ unsquashfs -cat .../diskos_public.bin opt/diskos/mq_ui | md5sum
9db5b66c7df3ba39f69c8c58b9dd003b
$ md5sum payload/mq_ui
9db5b66c7df3ba39f69c8c58b9dd003b
```

The `--ui` flag stays the explicit way to flash a custom build, but forgetting it is no longer a
silent downgrade.

## Host package installed

```console
$ sudo dnf install -y python3-tkinter
Complete!
```

`python3-tkinter` 3.14.10 plus `tk` 9.0.2, 2.2 MiB, 1 m 51 s on a slow mirror. That clears seven
python errors across `test_gui_theme` and `test_windows_driver_setup`:

```console
$ python3 -m unittest tests.test_gui_theme tests.test_windows_driver_setup
Ran 122 tests in 0.167s
OK (skipped=85)
```

## Verification after the fixes

```console
$ make -C ui/tests clean && make -C ui/tests check
RC=0
$ grep -c '^--- ' /tmp/opencode/hosttests3.log
55
```

```console
$ python3 -m unittest discover -s tests -p 'test_*.py'
Ran 619 tests in 30.900s
OK (skipped=159)
```

That is the whole suite green, twice in a row, against `failures=3, errors=7` at the start of the
session. The skipped count moved 156 to 159 because the three `FontChoice` cases now skip on a
font that is absent here instead of erroring on a missing module.

The gate set and the lint targets are clean:

```console
$ python3 -m unittest tests.test_source_hygiene tests.test_error_codes tests.test_agent_docs
Ran 17 tests in 0.516s
OK
$ ( cd tests && python3 -m unittest test_windows_flash )
Ran 12 tests in 0.170s
OK
$ make -C ui check-theme checkpunct check-spdx
checkpunct: clean
check-spdx: clean
```

Committed through the repo's own gate:

```console
$ tools/checkpoint.sh "Rebuild host tests when the checkout moves, ship curl and mbedTLS notices on Windows, refresh the bundled UI"
[dev 7ef8932] ...
 4 files changed, 9 insertions(+), 4 deletions(-)
To https://github.com/txtsamu/diskos.git
   7867d07..7ef8932  dev -> dev
```

## Gotchas

- **A phony prerequisite poisons an mtime stamp.** `FORCE` on the stamp target makes every dependent
  rebuild forever. Check with `make -n <one target>` twice, not once: the first run legitimately
  builds, the second is the one that tells the truth.
- **The stale-binary failure is silent.** `setup()` in `m3u_test` calls `exit(2)` when
  `sqlite3_open` fails, with no message, so the console shows two `ok:` lines and nothing else.
  `strace -e trace=openat` on the binary is faster than reading the test.
- **`diskos-installer` has no build-only switch**, but `confirm()` returns its default when stdin is
  not a tty, so `< /dev/null` builds the image and aborts before writing. Use that for any packaging
  check.
- **`payload/` holds more than the UI.** `diskos-bootprobe`, `diskos-artdec` and `diskos-launch` are
  still the 2026-10-19 builds. They are on-device helpers with their own `ui/tools/` sources and were
  left alone here; refreshing them is a separate decision.

## What was not verified

- No flash, no boot. The Disc is still on the 2026-11-28 image; `state.json` unchanged.
- No Windows build of the installer package. The spec change was verified only through
  `test_windows_cli`, which parses the spec on Linux with a mocked host tuple.
- The `dev` variant image (`--variant dev`) was not built; only `public`.
- `ui/mq_ui` was not rebuilt from scratch. Its `src_md5 242d30a3...` still matches the current
  sources, and no `ui/*.c` or `ui/*.h` changed in this session.

## References

No external sources. Everything used came from the repo: `ui/tests/Makefile`,
`tests/usbboot_transport_mock.c`, `src/usbboot/usbboot.c`, `build/diskos-installer.spec`,
`NOTICE.md`, `tests/test_windows_cli.py`, `tests/test_windows_release_inventory.py`,
`diskos_installer/ui.py`, plus [[diskos-dev-readiness-check-7867d07-2026-12-10]] and
[[diskos-workstream-4-cleanup-dac-standardize-commit-2026-12-06]] (the `07e9794` `fuser` guard).
