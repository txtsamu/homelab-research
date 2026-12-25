---
type: troubleshooting
tags: [cosmic-desktop, cosmic-term, fractional-scaling, opencode, tui, fedora, wayland, rpm, rendering]
created: 2026-12-26
last_verified: 2026-12-26
status: current
---

# COSMIC Terminal fractional scaling draws horizontal hairline cracks in TUI apps (opencode)

At 114% display scale, `cosmic-term` rendered coloured/styled TUI rows (opencode and other TUIs) with horizontal hairline lines running through them. The cause is upstream cosmic-term PR #924: style-run quads were positioned with raw floating-point pixels while background quads snapped to whole pixels, so fractional scaling left seams between cells. Fedora 44 shipped cosmic-term 1.12.0-2 (built 2026-11-26), which predates the 2026-12-09 merge of that one-line fix. I rebuilt the Fedora SRPM with the upstream patch and installed the local `cosmic-term-1.12.0-3` build.

## Time estimate

Total wall-clock: **about 20 minutes**, of which the `rpmbuild -ba` run was **12:29.85** measured wall clock (`05:53:21` to `06:02:45` for the binary RPM; packaging debuginfo continued until the full run finished, with `/usr/bin/time -v` reporting `Elapsed (wall clock) time: 12:29.85`, `Exit status: 0`).

| Step | Time | Kind |
|---|---|---|
| Research upstream issue/PR and confirm installed version predates fix | ~5 min | estimate |
| Download SRPM, install build deps, edit spec | ~2 min | measured (`05:51` to `05:53`) |
| `rpmbuild -ba` (vendored Rust release build, 32 cores) | 12:30 total; ~9.5 min to binary RPM, rest debuginfo packaging | measured (build.log birth `05:53:21`, binary RPM `06:02:45`, `time -v` elapsed `12:29.85`) |
| Install RPM and verify | < 1 min | measured |

## Environment

- Fedora Linux 44 Workstation, COSMIC on Wayland
- `cosmic-term-1.12.0-2.fc44` from `updates` (built Thu 26 Nov 2026)
- `cosmic-comp-1.12.0-2.fc44`, `cosmic-randr-1.12.0-2.fc44`
- Display DP-2 at 2560x1440, custom fractional scale **114%** (`cosmic-randr list`)
- `opencode v2.6.7`; terminal font `OpenMono Nerd` at size 18

## Symptom

opencode's TUI inside COSMIC Terminal showed horizontal lines / broken rows, most visible on coloured text and background-highlighted rows. Other terminals did not show it (reported in opencode issue #23452 and cosmic-term issue #877, which is linked to opencode).

## Diagnosis

Checked the local display scale and package build date:

```bash
cosmic-randr list
# Scale: 114%

rpm -q cosmic-term
# cosmic-term-1.12.0-2.fc44.x86_64

rpm -qi cosmic-term | grep -E "Version|Release|Build Date"
# Version     : 1.12.0
# Release     : 2.fc44
# Build Date  : Thu 26 Nov 2026 07:38:50 AM WIB

dnf list --showduplicates cosmic-term
# cosmic-term.x86_64  1.12.0-2.fc44  updates
```

Upstream status at the time of the fix:

- `pop-os/cosmic-term` PR #924 "Fixes bad-looking hairline cracks in the terminal at fractional scaling" changes only `src/terminal_box.rs`: adds `snap: true` to the style-run quad so it snaps to whole pixels like the background quads.
- The PR was merged on 2026-12-09 (commit `8fa75e19`), after the 1.12.0 tag and after Fedora's 1.12.0-2 build.
- `master` was 13 commits ahead of tag `epoch-1.12.0`, but no newer cosmic-term release or Fedora update existed as of 2026-12-26.

Separate but related opencode-side rendering issues, already handled upstream in opencode and not the cause of the hairline cracks here:

- opencode issue #23452: logo animation and loading bar redraw artifacts in cosmic-term. Closed by removing the logo animation in opencode PR #33633.
- opencode issue #48378: fallback-only glyph U+2B1D (`⬝`) in the `esc interrupt` scanner caused streaks. Fixed by switching the inactive glyph to `·` (U+00B7).

## Fix: rebuild cosmic-term 1.12.0-2 with PR #924

All commands run from `/tmp/opencode/cosmic-term-build`.

1. Download and unpack the Fedora SRPM:

```bash
mkdir -p /tmp/opencode/cosmic-term-build && cd /tmp/opencode/cosmic-term-build
dnf download --source cosmic-term
rpm2cpio cosmic-term-1.12.0-2.fc44.src.rpm | cpio -idm --quiet
```

2. Fetch the upstream one-line patch:

```bash
curl -sL "https://github.com/pop-os/cosmic-term/commit/8fa75e19.patch" \
  -o cosmic-term-924-fractional-scaling-snap.patch
```

3. Install build dependencies and the compiler:

```bash
sudo dnf builddep -y cosmic-term.spec
sudo dnf install -y rustc
```

`rustc --version` reported `rustc 1.100.1 (20ddd0171 2026-11-25) (Fedora 1.100.1-1.fc44)`. Note the package name is `rust-1.100.1`, not `rustc`; `rpm -q rustc` says not installed while `dnf` says rust is already present.

4. Edit `cosmic-term.spec`:

- Replace `Release:        %autorelease` with `Release:        3` (the `rpmautospec-rpm-macros` package is not installed on this box, and `%autorelease` would otherwise need it).
- Add after `Source2:`:

```spec
Patch0:         cosmic-term-924-fractional-scaling-snap.patch
```

- Add a top `%changelog` entry for 1.12.0-3 noting the backport of PR #924.

5. Build (vendored Rust build, offline):

```bash
mkdir -p rpmbuild
/usr/bin/time -v rpmbuild \
  --define "_topdir $PWD/rpmbuild" \
  --define "_sourcedir $PWD" \
  -ba cosmic-term.spec > build.log 2>&1
```

The build succeeded and applied the patch. Verified from the build log and source tree:

```bash
grep -n "rpmuncompress.*924" build.log
# + /usr/lib/rpm/rpmuncompress /tmp/opencode/cosmic-term-build/cosmic-term-924-fractional-scaling-snap.patch
# + /usr/bin/patch -p1 -s --fuzz=0 --no-backup-if-mismatch -f

grep -n -B4 -A2 "snap: true" \
  rpmbuild/BUILD/cosmic-term-1.12.0-build/cosmic-term-epoch-1.12.0/src/terminal_box.rs
# 569: bounds: Rectangle::new(
# 570:     self.view_position + $pos_offset,
# 571:     Size::new($width, $style_line_height),
# 572: ),
# 573: snap: true,
```

6. Install the local RPM:

```bash
sudo dnf install -y ./rpmbuild/RPMS/x86_64/cosmic-term-1.12.0-3.x86_64.rpm
rpm -q cosmic-term
# cosmic-term-1.12.0-3.x86_64
rpm -q --changelog cosmic-term | head -2
# * Sat Dec 26 2026 Local Build <root@localhost> - 1.12.0-3
# - Backport upstream PR #924: snap style-run quads at fractional scaling
cosmic-term --version
# cosmic-term 1.12.0
```

7. Close **all** cosmic-term windows and open a new one, then run opencode again. Running cosmic-term processes keep the old mapped binary until restarted.

## Gotchas

- The version string still says `1.12.0`; the local release suffix `-3.fc44` is what distinguishes the patched build from Fedora's `-2.fc44`.
- `rpmbuild -ba` also produced debuginfo/debugsource RPMs and spent extra time compressing them after the main binary RPM was already written. Adding `%global debug_package %{nil}` to the spec (or using a mock config without debuginfo) skips that.
- Rebuilding from the Fedora SRPM is a local workaround, not a permanent fix. A future Fedora update should replace it with upstream cosmic-term 1.13+; if Fedora repackages 1.12.0 with the patch, compare release numbers.
- Other fractional-scale workarounds without rebuilding: set COSMIC display scale to an integer (100% or 200%), or use a different terminal emulator. The hairline cracks are a cosmic-term rendering bug, not an opencode bug.
- Not verified visually in this session: the fix was installed while the user's cosmic-term/opencode session was live, so no cosmic-term window was restarted. User must reopen cosmic-term and confirm the horizontal lines are gone.
- If lines persist after restart, check the other cosmic-term TUI issues (box-drawing glyph line height, issue #388, and fallback glyph metrics, cosmic-term issue #785 / cosmic-text #503). PR #924 fixes the hairline cracks only.

## Rollback

```bash
sudo dnf downgrade cosmic-term
```

(or reinstall `cosmic-term-1.12.0-2.fc44.x86_64` from the Fedora updates repo).

## References

- [opencode issue #23452: Display rendering issues in COSMIC terminal (loading bar shifts window, lines in logo)](https://github.com/anomalyco/opencode/issues/23452)
- [opencode PR #33633: tui: remove logo animation](https://github.com/anomalyco/opencode/pull/33633)
- [cosmic-term PR #924: Fixes bad-looking hairline cracks in the terminal at fractional scaling](https://github.com/pop-os/cosmic-term/pull/924)
- [cosmic-term commit 8fa75e19 (PR #924 merge)](https://github.com/pop-os/cosmic-term/commit/8fa75e1969875ba3b62dec815771bb8a6f39ed4f)
- [cosmic-term issue #877: Horizontal bars for TUI app](https://github.com/pop-os/cosmic-term/issues/877)
- [cosmic-term issue #388: Line height should be configurable](https://github.com/pop-os/cosmic-term/issues/388)
- [opencode issue #48378: TUI esc interrupt scanner streaks in COSMIC Terminal](https://github.com/anomalyco/opencode/issues/48378)
- [cosmic-term issue #869: Text becomes corrupted/unreadable after some time](https://github.com/pop-os/cosmic-term/issues/869)
