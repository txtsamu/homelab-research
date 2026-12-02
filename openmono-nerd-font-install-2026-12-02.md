---
type: how-to
tags: [fonts, openmono, opencode, cosmic-term, fedora, terminal, fontconfig, nerd-fonts]
created: 2026-12-02
last_verified: 2026-12-02
status: current
---

# Installing OpenMono Nerd for OpenCode (Fedora 44 / COSMIC)

## Summary

OpenCode's terminal UI has no font setting of its own. Its glyphs come from the
terminal emulator, which on this box is `cosmic-term` 1.11.0 on Fedora 44. So
"install the font for OpenCode" means: install OpenMono Nerd system-wide for the
user, then point `cosmic-term` at the family `OpenMono Nerd`.

OpenMono Nerd is the terminal build of OpenMono (an Iosevka derivative made by
Anomaly for OpenCode). It differs from plain OpenMono in one important way: every
glyph, every Nerd Fonts icon included, is exactly one cell wide, so columns never
drift. Plain OpenMono draws arrows and some symbols two cells wide, which is fine
in an editor and breaks a terminal grid.

## Time estimate

Measured on 2026-12-02, wired connection:

| Step | Wall clock |
| --- | --- |
| Download `OpenMonoAll-1.001.zip` (108 MB) | ~40 s (measured: 08:42:5x to 08:43:27) |
| Extract + copy 186 TTFs into place | ~7 s (measured: 08:43:27 to 08:43:34) |
| `fc-cache -f` + verification | ~2 s |
| **Total hands-on** | **about 2 minutes** |

Not included: restarting `cosmic-term`, which is manual and instant. Download time
is the only variable part; on a slower link budget 2 to 4 minutes.

## Steps

### 1. Download the all-in-one release

The release ships separate zips per family plus one bundle. The bundle is worth it
if you also want the editor font and the silly variant:

```bash
mkdir -p /tmp/opencode/openmono
cd /tmp/opencode/openmono
curl -fL --retry 2 -o OpenMonoAll-1.001.zip \
  https://github.com/anomalyco/openmono/releases/download/v1.001/OpenMonoAll-1.001.zip
```

At the time of writing `v1.001` (published 2026-11-28) is the latest tag. Asset
sizes: `OpenMonoAll-1.001.zip` 107.8 MB, `OpenMonoNerd-1.001.zip` 10.9 MB alone,
`OpenMono-1.001.zip` 48.6 MB, `OpenMonoKinky-1.001.zip` 48.3 MB.

If you only want the terminal font, swap the URL for
`OpenMonoNerd-1.001.zip` and skip the OpenMono/Kinky copy lines below.

### 2. Extract

```bash
unzip -q -o OpenMonoAll-1.001.zip -d extracted
find extracted -maxdepth 2 -type d | sort
```

Layout: `OpenMono-1.001/`, `OpenMonoKinky-1.001/`, `OpenMonoNerd-1.001/`, each
with `ttf/`, and OpenMono/Kinky also with `woff2/`. The Nerd folder carries
`NERD-FONTS.md` and a `licenses/` directory with one file per icon set.

### 3. Install per family (do not merge directories)

```bash
cd /tmp/opencode/openmono/extracted
install -d ~/.local/share/fonts/OpenMono \
           ~/.local/share/fonts/OpenMonoNerd \
           ~/.local/share/fonts/OpenMonoKinky
cp OpenMono-1.001/ttf/*.ttf          ~/.local/share/fonts/OpenMono/
cp OpenMonoNerd-1.001/ttf/*.ttf      ~/.local/share/fonts/OpenMonoNerd/
cp OpenMonoKinky-1.001/ttf/*.ttf     ~/.local/share/fonts/OpenMonoKinky/
cp OpenMono-1.001/OFL.txt            ~/.local/share/fonts/OpenMono/
cp OpenMonoNerd-1.001/NERD-FONTS.md  ~/.local/share/fonts/OpenMonoNerd/
cp -r OpenMonoNerd-1.001/licenses    ~/.local/share/fonts/OpenMonoNerd/
```

Separate directories make removal trivial later: delete one folder, re-run
`fc-cache -f`. No `sudo`, no `/usr/share/fonts` writes, no package manager
involvement.

### 4. Rebuild the font cache

```bash
fc-cache -f ~/.local/share/fonts
```

### 5. Verify fontconfig sees the families

```bash
fc-list : family | grep -i openmono | sort -u
fc-match "OpenMono Nerd"
fc-match "OpenMono Nerd:bold"
```

Expected tail of the output:

```
OpenMono Nerd
---
OpenMonoNerd-Regular.ttf: "OpenMono Nerd" "Regular"
OpenMonoNerd-Bold.ttf: "OpenMono Nerd" "Bold"
```

`fc-match` is the real test. `fc-list` only proves the files parsed; `fc-match`
proves the family name resolves to the right file.

### 6. Point cosmic-term at it

Font settings live under `~/.config/cosmic/com.system76.CosmicTerm/v1/`, one
plain RON value per file. Back up first, then write `font_name`:

```bash
d=~/.config/cosmic/com.system76.CosmicTerm/v1
cp -a "$d" "$d.bak-$(date +%Y%m%d-%H%M%S)"
printf '"OpenMono Nerd"\n' > "$d/font_name"
cat "$d/font_name"    # must print "OpenMono Nerd" with the quotes
```

Then fully exit `cosmic-term` (close every window, or `pkill cosmic-term`, which
will also kill any OpenCode session running inside it) and start it again. The
settings GUI path works too: cosmic-term's font picker can list `OpenMono Nerd`
directly now.

Optional adjustments already present in this install, worth knowing about:
`font_size` was 18 and `font_size_zoom_step_mul_100` was 200. Both are plain
numbers in the same directory if you want to tune size.

### 7. Optional: editor and other terminals

Applied on this machine on 2026-12-02 (after backing up both files):
`~/.config/Code/User/settings.json` and `~/.config/zed/settings.json` now name
`OpenMono` for buffers and `OpenMono Nerd` for their integrated terminals. Zed's
copy uses `"buffer_font_features": { "calt": true }` to keep ligatures on.

The README's settings, reproduced so this note stands alone:

VS Code `settings.json`:

```json
{
  "editor.fontFamily": "OpenMono",
  "editor.fontLigatures": true,
  "terminal.integrated.fontFamily": "OpenMono Nerd"
}
```

Zed `settings.json`:

```json
{
  "buffer_font_family": "OpenMono",
  "buffer_font_features": { "calt": true, "cv01": true, "cv04": true },
  "terminal": { "font_family": "OpenMono Nerd" }
}
```

Other terminals, one line each: Ghostty `font-family = OpenMono Nerd`; WezTerm
`config.font = wezterm.font("OpenMono Nerd")`; kitty `font_family OpenMono Nerd`;
Alacritty `[font.normal]` then `family = "OpenMono Nerd"`.

## Verification actually run

```
$ fc-list ':family=OpenMono Nerd' | wc -l
4
$ du -sh ~/.local/share/fonts/OpenMono*
102M  .../OpenMono
13M   .../OpenMonoNerd
100M  .../OpenMonoKinky
$ fc-match "OpenMono Nerd"
OpenMonoNerd-Regular.ttf: "OpenMono Nerd" "Regular"
```

Full family enumeration showed all 90 OpenMono styles, all 90 OpenMono Kinky
styles, and the single `OpenMono Nerd` family with 4 faces. The 90 styles are
9 weights x 5 widths x upright/italic.

The two editor configs were validated by parsing them after the edit (VS Code
with `json.load`, Zed after stripping its `//` comments and trailing commas,
since it is JSONC and would fail a plain `json.load`):

```
vscode: ok, 7 keys
zed: ok, buffer_font_family= OpenMono terminal= {'font_family': 'OpenMono Nerd'}
```

Backups taken before editing:
`~/.config/Code/User/settings.json.bak-20261202-084810` and
`~/.config/zed/settings.json.bak-20261202-084810`.

Not verified by command: that `cosmic-term` actually renders with the new face
after restart. There is no CLI to query the running app's resolved font, and
restarting the terminal would have killed the OpenCode session doing the install.
The config file format was checked against `cosmic-term`'s `src/config.rs`, where
`font_name` is a plain `String` (hence the mandatory quotes), and against
`fontdb`, whose Linux loader scans `~/.local/share/fonts` even when it does not
link fontconfig, so the family will be visible to the app.

## Gotchas

- **Quotes are part of the value.** cosmic config stores RON scalars, so a String
  field needs `"OpenMono Nerd"` in the file. Writing it bare gives a parse error
  and the app silently falls back to its default (`Noto Sans Mono`). The
  `app_theme` file next to it reads `Dark` with no quotes, which is why this trips
  people up: that field is an enum, not a String.
- **Restarting is the whole install, but it is destructive here.** cosmic-term
  reads config at process start. `pkill cosmic-term` kills the OpenCode TUI under
  it mid-session. Do it deliberately, not casually.
- **Two families, two jobs.** `OpenMono` in an editor (two-cell arrows, better
  spacing), `OpenMono Nerd` in a terminal (one cell for everything). Setting
  plain `OpenMono` as a terminal font produces misaligned boxes and icon columns.
- **Some font pickers hide OpenMono.** They only list families where every glyph
  has the same advance width, so `OpenMono` and `OpenMono Kinky` can be absent
  while `OpenMono Nerd` shows. That is expected behavior, not a broken install.
- **Ligatures are on by default** (`calt`) and preserve cell counts, so columns
  stay aligned. To disable: Ghostty `font-feature = -calt`, kitty
  `disable_ligatures always`, WezTerm `harfbuzz_features = { "calt=0" }`.
- **OpenCode Desktop needs nothing.** Since 1.001 it bundles OpenMono with the
  Nerd icons for code blocks and its built-in terminal. Only the terminal TUI
  depends on the system font.
- **Three long arrows are missing** from the Nerd build on purpose: `⟵ ⟶ ⟷`
  cannot be one cell wide, so the patcher output drops them.

## Related

- [[cosmic-de-install-fedora43]]
- [[flameshot-shortcut-cosmic-fedora43]]
- [[fedora-43-to-44-cosmic-upgrade-2026-11-30]]
- [[opencode-operating-rules-system-prompt-2026-11-12]]

## References

- [anomalyco/openmono README](https://github.com/anomalyco/openmono)
- [OpenMono Nerd icon provenance and licences](https://github.com/anomalyco/openmono/blob/dev/fonts/OpenMonoNerd/NERD-FONTS.md)
- [OpenMono releases](https://github.com/anomalyco/openmono/releases/latest)
- [openmono.com](https://openmono.com)
- [Nerd Fonts](https://www.nerdfonts.com)
- [cosmic-term config source](https://github.com/pop-os/cosmic-term/blob/master/src/config.rs)
- [fontdb system font loading](https://github.com/RazrFalcon/fontdb/blob/master/src/lib.rs)
- [OpenCode changelog v2.4.3 (bundled OpenMono in Desktop)](https://opencode.ai/changelog/v2.4.3)
