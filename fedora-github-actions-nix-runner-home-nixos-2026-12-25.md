---
type: how-to
tags: [github-actions, self-hosted-runner, nix, determinate-nix, selinux, fedora, home-nixos, ci, systemd]
created: 2026-12-25
last_verified: 2026-12-25
status: current
---

# Self-hosted GitHub Actions Nix CI runner on `moo@fedora` for `txtsamu/home-nixos`

Replaced slow/failing `ubuntu-latest` CI runs on [`txtsamu/home-nixos`](https://github.com/txtsamu/home-nixos) with a persistent self-hosted GitHub Actions runner on `moo@fedora` (32 cores, 61 GiB RAM, 228 GiB free NVMe, SELinux `Enforcing`) backed by Determinate Nix (`2.36.1`).

## Time estimate

Measured wall-clock times from the 2026-12-25 setup:

- **Total setup + first full CI verification:** **~3m 30s** (measured).
- **Determinate Nix install on Fedora (with SELinux policy):** **12s** (measured).
- **Runner download + registration + user systemd start:** **~15s** (measured).
- **First full CI run (`51669524769`, cold `/nix/store` -> full `nixosConfigurations.home` closure build):** **1m 48s** (measured; subsequent runs reuse `/nix/store` and finish in ~10–20s).

## Why CI failed previously

1. Run `51668767219` failed `checks.x86_64-linux.formatting` (`./hosts/home/databases.nix: not formatted` — fixed via `nix fmt` in commit `8bd3baa`).
2. `ubuntu-latest` hosted runners have limited CPU/disk and redownload the entire NixOS 26.11 closure every run (causing run `51668671113` to time out).

## Steps & commands

### 1. Install Determinate Nix on Fedora (handles SELinux `Enforcing`)

```bash
curl --proto '=https' --tlsv1.2 -sSf -L https://install.determinate.systems/nix \
  | sh -s -- install linux --no-confirm
/nix/var/nix/profiles/default/bin/nix --version
# nix (Determinate Nix 3.26.0) 2.36.1
```

### 2. Download, register, and start the self-hosted runner as a systemd user unit

Installed under `~/toolchains/tools/actions-runner-home-nixos` (keeping `~` tidy) and run as a lingering user unit (`~/.config/systemd/user/github-runner-home-nixos.service`) so SELinux permits execution from `~/toolchains` cleanly as user `moo`:

```bash
RUNNER_DIR=/home/moo/toolchains/tools/actions-runner-home-nixos
mkdir -p "$RUNNER_DIR"
TAG=$(gh api repos/actions/runner/releases/latest --jq '.tag_name')
VER="${TAG#v}"
curl -fsSL -o "/tmp/opencode/actions-runner-${VER}.tar.gz" \
  "https://github.com/actions/runner/releases/download/${TAG}/actions-runner-linux-x64-${VER}.tar.gz"
tar xzf "/tmp/opencode/actions-runner-${VER}.tar.gz" -C "$RUNNER_DIR"
rm -f "/tmp/opencode/actions-runner-${VER}.tar.gz"

cd "$RUNNER_DIR"
REG_TOKEN=$(gh api -X POST repos/txtsamu/home-nixos/actions/runners/registration-token --jq '.token')
./config.sh --unattended --replace \
  --url https://github.com/txtsamu/home-nixos \
  --token "$REG_TOKEN" \
  --name fedora \
  --labels fedora,nix \
  --work _work

printf 'PATH=/nix/var/nix/profiles/default/bin:/usr/local/bin:/usr/bin:/bin\n' >> .env
```

Systemd user unit (`~/.config/systemd/user/github-runner-home-nixos.service`):

```ini
[Unit]
Description=GitHub Actions Runner (txtsamu/home-nixos on fedora)
After=network-online.target nix-daemon.socket
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/home/moo/toolchains/tools/actions-runner-home-nixos
ExecStart=/home/moo/toolchains/tools/actions-runner-home-nixos/run.sh
Restart=always
RestartSec=10
KillMode=process
KillSignal=SIGTERM
TimeoutStopSec=5min

[Install]
WantedBy=default.target
```

Enable lingering & start:

```bash
sudo loginctl enable-linger moo
systemctl --user daemon-reload
systemctl --user enable --now github-runner-home-nixos.service
gh api repos/txtsamu/home-nixos/actions/runners \
  --jq '.runners[] | {name, status, busy, labels: [.labels[].name]}'
```

### 3. Update `.github/workflows/ci.yml` with public-repo security guard

Because `txtsamu/home-nixos` is a **public** repository, `ci.yml` guards the self-hosted job so untrusted external fork PRs can never execute on `moo@fedora`:

```yaml
jobs:
  check:
    runs-on: [self-hosted, linux, x64, fedora]
    if: github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository
    steps:
      - uses: actions/checkout@v7
      - name: nix flake check
        run: nix flake check --show-trace
      - name: Build system closure
        run: |
          nix build -L .#nixosConfigurations.home.config.system.build.toplevel
          echo "toplevel: $(readlink -f result)" >> "$GITHUB_STEP_SUMMARY"
```

Also removed `cachix/install-nix-action` and the hosted-runner `sudo rm -rf /usr/share/dotnet ...` disk cleanup step so the workflow never touches host directories on `fedora`.

## Verification

- `nix fmt && nix flake check --show-trace`: `✅ checks.x86_64-linux.formatting`, `✅ nixosConfigurations.home`
- Commit `8bd3baa` pushed to `txtsamu/home-nixos` and pulled on `home`.
- GitHub Actions run [`51669524769`](https://github.com/txtsamu/home-nixos/actions/runs/51669524769) completed with `conclusion: success` in **1m 48s** (all steps green: `checkout`, `nix flake check`, `Build system closure`).

## Maintenance notes

- Periodically reclaim old store paths on `fedora` if `/nix/store` grows: `nix-collect-garbage --delete-older-than 30d`.
- Manage the runner service with `systemctl --user {status,restart,stop} github-runner-home-nixos.service` and `journalctl --user -u github-runner-home-nixos.service`.

## Related

- [[k3s-to-nixos-native-migration-execution-2026-12-24]]
- [[home-nixos-disaster-recovery-runbook-2026-12-24]]

## References

- [Determinate Nix Installer](https://github.com/DeterminateSystems/nix-installer)
- [GitHub Docs: Self-hosted runner security for public repositories](https://docs.github.com/en/actions/hosting-your-own-runners/managing-self-hosted-runners/about-self-hosted-runners#self-hosted-runner-security)
- [actions/runner releases](https://github.com/actions/runner/releases)
