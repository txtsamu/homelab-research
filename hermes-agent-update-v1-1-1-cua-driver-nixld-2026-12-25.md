---
type: how-to
tags: [hermes, hermes-agent, home, nixos, update, cua-driver, nix-ld, systemd, home-nixos]
created: 2026-12-25
last_verified: 2026-12-25
status: current
---

# Update Hermes Agent on `home` to v1.1.1 and fix the cua-driver nix-ld libs

Request: "ssh to moo@home help me update my heremes agent".

Installed layout on `home`: git checkout at `/opt/hermes-source` (detached commit on the
`stable` channel), venv at `/opt/hermes-venv`, state under `/root/.hermes`, and two
NixOS-managed systemd units (`hermes-gateway`, `hermes-mcp`) defined in
`~/code/projects/home-nixos/hosts/home/mcp.nix` (deployed from
`github:txtsamu/home-nixos#home`). The `moo` user has passwordless sudo.

## Time estimate

About 10-15 min of wall clock from start to verified finish, including diagnosis and the
NixOS rebuild.

- Pre-check and plan: ~1 min (commands returned immediately).
- `hermes update --yes`: ~2-3 min (estimate; it drains in-flight turns, reinstalls
  Python/Node deps, rebuilds TUI/web UI/Webapp, restarts the gateway). Measured markers:
  update started around 06:33 WIB and the gateway came back at `06:35:44 WIB`.
- `nixos-rebuild switch`: ~1-2 min total; its activation/switch phase measured 50.076 s
  wall clock in the journal, the build part was not separately timed.
- `cua-driver` install after the rebuild: a few seconds (~30 MiB download).

## Steps

1. Check the installed version, update channel, and what the update would restart:

```bash
ssh moo@home 'sudo -n /opt/hermes-venv/bin/hermes --version; sudo -n /opt/hermes-venv/bin/hermes update --check; sudo -n /opt/hermes-venv/bin/hermes update --plan; sudo -n git -C /opt/hermes-source status -sb'
```

Result before the update:

```text
Hermes Agent v1.0.3 (2026.9.24) · stable · local 0d1146454c1f
Update available — run 'hermes update'
stable v1.1.1 (4f19896848cf)
Profiles: default, audio, critic, dev, device, diskos, finance, net, ops, orvix, research, uiux
Running services to restart (1): gateway [default] pid 4696 — systemd @ 0d114645
## HEAD (no branch)      # clean working tree
```

The detached HEAD is expected for the `stable` channel. Disk had 36G free.

2. Run the update non-interactively:

```bash
ssh moo@home 'sudo -n /opt/hermes-venv/bin/hermes update --yes 2>&1 | tee /tmp/hermes-update-20261225.log'
```

Key lines from the run:

- `Switching to source commit 4f19896848`; paused `hermes-gateway` to wait for in-flight
  turns, then restarted it after the dependency step.
- Reinstalled Python deps, prepped Node deps, rebuilt TUI + web UI + Webapp renderer.
- Migrated config v58 → v61 on the non-default profiles (default was already current).
- `Update complete! (v1.0.3 → v1.1.1) [detached @ 4f19896848c]`.
- Three warnings: (a) `Update follow-up 'launch_files' did not finish: systemd system
  unit: Read-only file system: '/etc/systemd/system...'` (expected on NixOS, where the
  units are store symlinks; change them in `home-nixos`, not via `hermes update`);
  (b) `cua-driver was not installed: staged entry failed verification`;
  (c) an old autostash `stash@{0}` from 2026-09-06 is >7 days old (left in place, not
  touched).

3. Verify the update and gateway health:

```bash
ssh moo@home 'sudo -n /opt/hermes-venv/bin/hermes --version 2>&1 | grep "Hermes Agent"; sudo -n /opt/hermes-venv/bin/hermes update --check; sudo -n systemctl is-active hermes-gateway hermes-mcp; sudo -n systemctl show -p ActiveEnterTimestamp -p MainPID hermes-gateway'
```

Result:

```text
Hermes Agent v1.1.1 (2026.9.24) · stable · local 4f19896848cf
Up to date with the latest release (stable v1.1.1 (4f19896848cf))
active
active
ActiveEnterTimestamp=Fri 2026-12-25 06:35:44 WIB
MainPID=214974
```

`journalctl -u hermes-gateway --since "5 minutes ago" -p warning` showed no entries.

## cua-driver failure and fix

`hermes pm install cua-driver` kept failing its post-unpack probe with the truncated error
`.../tree/cua-driver --version exite...`. Reproducing by hand showed the real cause:

```bash
ssh moo@home 'mkdir -p /tmp/cua-test && cd /tmp/cua-test && curl -sL -o cua.tar.gz https://github.com/trycua/cua/releases/download/cua-driver-rs-v0.82.1/cua-driver-rs-0.82.1-linux-x86_64-binary.tar.gz && tar xzf cua.tar.gz && ./cua-driver --version; ldd ./cua-driver | grep "not found"'
```

```text
./cua-driver: error while loading shared libraries: libxkbcommon.so.0: cannot open shared object file
        libxkbcommon.so.0 => not found
        libX11.so.6 => not found
        libXi.so.6 => not found
        libXtst.so.6 => not found
```

`programs.nix-ld.enable = true` was already set (from the earlier `uv` fix), but its
library set only had the NixOS defaults, not these X11 libs; and the Hermes gateway unit's
`Environment` did not include `NIX_LD_LIBRARY_PATH` (NixOS's `environment.sessionVariables`
only covers login shells, not systemd units).

Fix in `home-nixos` (`hosts/home/mcp.nix`, commit `135e7f3`):

```nix
programs.nix-ld.libraries = with pkgs; [
  libxkbcommon
  libX11
  libXi
  libXtst
];
```

and add `NIX_LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib` to the
`Environment` list of both `systemd.services.hermes-gateway` and
`systemd.services.hermes-mcp`.

Deploy from the repo (per README, never from a local checkout on the host):

```bash
ssh moo@home 'sudo -n sh -c "cd /root && /run/current-system/sw/bin/nixos-rebuild switch --flake github:txtsamu/home-nixos#home --refresh 2>&1 | tee /tmp/nixos-rebuild-home-20261225.log"'
```

The switch activated a new generation and `starting the following units:
hermes-gateway.service, hermes-mcp.service`.

4. Install and verify `cua-driver`:

```bash
ssh moo@home 'sudo -n /opt/hermes-venv/bin/hermes pm install cua-driver; sudo -n /opt/hermes-venv/bin/hermes computer-use status; sudo -n systemctl is-active hermes-gateway hermes-mcp'
```

```text
✓ cua-driver
cua-driver: installed at /root/.hermes/tools/cua-driver-0.82.1-linux-x64/cua-driver (0.82.1)
  ✓ Runtime contract ready (Hermes PM pin).
active
active
```

Also verified the rebuilt `nix-ld` library dir now contains `libxkbcommon.so.0`,
`libX11.so.6`, `libXi.so.6`, `libXtst.so.6`, and `/proc/$(systemctl show -p MainPID
--value hermes-gateway)/environ` includes
`NIX_LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib`.

## Gotchas

- Running `/opt/hermes-venv/bin/hermes` directly prints: `the dependency environment is
  built for Python 3.14, but this process runs Python 3.13; keeping this interpreter's
  own packages`. Harmless for CLI admin commands; the gateway runs with the venv python.
- `hermes update` cannot edit NixOS-managed `/etc/systemd/system` units. Its
  `launch_files` follow-up warning is expected; deploy unit changes through `home-nixos`
  instead.
- Each new generic-Linux binary Hermes vendors may need more libs in
  `programs.nix-ld.libraries` (this session added the X11 set for `cua-driver`).
- Old autostash entries from previous updates are reported but not auto-dropped; review
  them with `git -C /opt/hermes-source stash list`.
- The pre-existing warning about the dependency env targeting Python 3.14 while CLI runs
  3.13 is cosmetic here.

## References

- [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) - source
  checkout at `/opt/hermes-source`; diagnosis came from `pm/packages.py`
  (`CuaDriver`, `BinaryPackage.verify`) and `pm/package.py` (`probe_base_env` strips
  `LD_LIBRARY_PATH`, so the probe needs the libs available through NixOS's loader).
- [trycua/cua cua-driver-rs v0.82.1 release](https://github.com/trycua/cua/releases/tag/cua-driver-rs-v0.82.1) -
  the artifact Hermes pins in `pm/lock.json`.
- NixOS `nixos/modules/programs/nix-ld.nix` in the pinned nixpkgs tree - defines
  `programs.nix-ld.libraries` and the `/run/current-system/sw/share/nix-ld/lib` path.
- [txtsamu/home-nixos](https://github.com/txtsamu/home-nixos) - commit `135e7f3` for the
  nix-ld + service environment change.

## Related

- [[hermes-update-broken-git-and-nixos-uv]]
- [[hermes-gateway-restart-2026-12-18]]
- [[home-moo-directory-organization-2026-12-25]]
