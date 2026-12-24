---
type: how-to
tags: [home, nixos, monitoring, passbolt, nextcloud, uptime-kuma, cgroup-exporter, cleanup, post-migration]
created: 2026-12-24
last_verified: 2026-12-24
status: current
---

# Post-migration fixes for `home` (Passbolt probe, stale ICMP targets, Nextcloud cron, leftovers)

Follow-up to [[k3s-to-nixos-native-migration-execution-2026-12-24]] and [[home-monitoring-post-migration-fix-plan-2026-12-24]], applying the open items from the 12:50 WIB re-check on `home` without touching Forgejo.

**Outcome:** `home-nixos` aligned to `origin/main` then fixed in local commit `f1ec049` (not pushed), deployed as NixOS generation 97 with clean revision metadata, `systemctl is-system-running` = `running`, 0 failed units, 66/66 `vmagent` targets up, Passbolt probe back on HTTP 200, Nextcloud cron clean, 0 new Passbolt 403s, `/root/.android` and stale Caddy logs removed.

## Time estimate

- **Total wall-clock time:** ~10 min measured from the first check at 13:02 WIB to final verification at 13:12 WIB.
- **Repo alignment and edits:** ~2 min.
- **Nextcloud appdata repair and cron test:** ~1 min.
- **`nixos-rebuild switch`:** ~2 min estimate (configuration build date 13:06:32, switch activation completed 13:06:38; the rebuild command itself was not wrapped in `time`).
- **Waiting for old scrape series to age out of the 5 min lookback before final probe counts:** ~5 min.

## 1. Align the `home-nixos` checkout first

The live checkout was on `main` at `c5147a9` with 59 staged paths; its index tree matched `origin/main` (`a4f5584`) exactly. Confirmed no untracked paths and that the old HEAD was an ancestor of `origin/main`, then reset:

```bash
ssh moo@home 'cd ~/home-nixos && git fetch origin &&
  echo "index tree: $(git write-tree)" &&
  echo "origin/main tree: $(git rev-parse origin/main^{tree})" &&
  git merge-base --is-ancestor HEAD origin/main &&
  test -z "$(git ls-files --others --exclude-standard)" &&
  git reset --hard origin/main && git status --short'
```

Both trees printed `8cbf0a14d371468d846349f366112d76ab891e7a`; checkout became clean at `a4f5584`.

## 2. Passbolt probe endpoint and Perses dashboard text

`http://127.0.0.1:8084/healthcheck.json` returned HTTP 403 (`Access restricted to administrators`), while `/auth/login` returned HTTP 200. Updated `hosts/home/apps/monitoring-scrape.nix`:

```diff
-              targets = [ "http://127.0.0.1:8084/healthcheck.json" ];
+              targets = [ "http://127.0.0.1:8084/auth/login" ];
```

The Perses `services-probes` dashboard had no per-target passbolt URL reference, only generic `blackbox-http` queries. Its ICMP panel description did mention the stale sweep addresses, so the description was updated through the Perses API after pruning (step 3):

```bash
curl -sS http://127.0.0.1:8083/api/v1/projects/default/dashboards/services-probes > /tmp/perses-dash.json
# replace "How many probes of each type were failing at each moment. blackbox-icmp has a constant baseline from the unused sweep addresses."
# with   "How many probes of each type were failing at each moment."
curl -sS -X PUT -H "Content-Type: application/json" \
  --data-binary @/tmp/perses-dash-new.json \
  http://127.0.0.1:8083/api/v1/projects/default/dashboards/services-probes
```

`PUT` returned HTTP 200 and a follow-up `GET` no longer contained `constant baseline`.

## 3. Prune the 8 stale ICMP blackbox targets

Determination: stale/unused, not legitimate targets needing an alert.

- All 8 were inherited from the pre-migration cluster `vmagent` config (`~/vmagent-home-config.backup-before-k8scluster-20261208.yml` has the identical block) and copied into `monitoring-scrape.nix` in Phase 6 (`bc09f2f`).
- They were absent from `vmalert` rules, other scrape jobs, and per-target Perses queries. The only Perses mention was the panel description calling them "unused sweep addresses".
- `ping` failed for all 8 and `ip neigh` showed `FAILED` or `INCOMPLETE` for each. `switch-22` briefly answered from 10:04 to 11:18 WIB then dropped again, consistent with a transient DHCP client on an old sweep address rather than a monitored switch.

Removed from `job_name = "blackbox-icmp"` in `hosts/home/apps/monitoring-scrape.nix`:

- `lan-14` (`192.168.50.14`), `lan-16` (`192.168.50.16`), `switch-22` (`192.168.50.22`), `switch-23` (`192.168.50.23`)
- `lan-53` (`192.168.50.53`), `lan-55` (`192.168.50.55`), `lan-59` (`192.168.50.59`), `switch-60` (`192.168.50.60`)

No alert rule was added because these were stale sweep entries, not expected services.

## 4. Uptime Kuma `samsung-tv`: left active, TV is powered off

Read-only MariaDB inspection (no Kuma DB change or backup needed):

```bash
ssh moo@home 'sudo mariadb -e "SELECT id,name,type,url,hostname,port,active,accepted_statuscodes_json,\`interval\` FROM kuma.monitor WHERE name LIKE \"%samsung%\";"'
```

- Monitor id `61`, name `samsung-tv`, type `http`, active `1`, URL `http://192.168.50.31:8001/api/v2/`, interval 300 s, 0 notification links.
- Latest heartbeat `0`: `connect EHOSTUNREACH 192.168.50.31:8001`. `ping 192.168.50.31` fails, ARP `INCOMPLETE`.
- Last successful heartbeat was `2026-12-24 01:36:25 UTC` (08:36 WIB) and prior days also had intermittent successes, matching a TV that is sometimes on and sometimes off rather than a dead/old IP.

Judgement: expected down while the TV is off; kept active so it resumes reporting when powered on.

## 5. Nextcloud cron: create missing `theming/global` appdata folder

`sudo -u nextcloud nextcloud-occ` failed with `Failed to start transient service unit: Access denied` because the NixOS `nextcloud-occ` wrapper uses `systemd-run --uid=nextcloud` when `CREDENTIALS_DIRECTORY` is unset; running it as root via `sudo nextcloud-occ` lets the wrapper create the transient unit correctly.

Repair without touching data:

```bash
ssh moo@home 'sudo -u nextcloud mkdir -p /mnt/nextcloud/data/data/appdata_ocu6weksn9y1/theming/global &&
  sudo stat -c "%u:%g %a %n" /mnt/nextcloud/data/data/appdata_ocu6weksn9y1/theming/global &&
  sudo nextcloud-occ files:scan-app-data theming &&
  sudo systemctl start nextcloud-cron.service'
```

`files:scan-app-data theming` reported 2 folders / 0 files; PostgreSQL `oc_filecache` then had `appdata_ocu6weksn9y1/theming` and `appdata_ocu6weksn9y1/theming/global`. The queued `OCA\Theming\Jobs\MigrateBackgroundImages` job ran and removed itself (`occ background-job:list` no longer lists it). No files in the folder are needed because there were no custom dashboard backgrounds to migrate.

## 6. Cleanup leftovers and `cgroup-exporter` noise

- **`/root/.android` (248M):** inspected first; contained the `android-cli` binary/bundle cache, analytics/tos files, and only an auto-generated `debug.keystore` (no `adbkey`, signing key, or credentials). No running `android-cli` process. Removed with `sudo rm -rf /root/.android` and verified absent.
- **Stale Caddy logs:** checked the live Caddy config (`hosts/home/proxy.nix`) and `/proc/<caddy-pid>/fd`; neither `access-kwall.lan.log` nor `access-route.lan.log` was open, and both vhosts were retired (`kwall` in `fbd3d30`, `route` earlier). Last mtimes were 2026-12-09 and 2026-10-19. Removed both. Other old-looking logs (`access-nas.lan.log`, `access-px1.lan.log`, `access-px2.lan.log`) belong to vhosts still defined in `proxy.nix`, so they were left alone.
- **`cgroup-exporter` errors:** `journalctl -u cgroup-exporter` shows `Error getting PID group path` with `err="open /proc/<pid>/cgroup: no such file or directory"` and occasional `pid=0` for `/system.slice`. Upstream [`treydock/cgroup_exporter`](https://github.com/treydock/cgroup_exporter) `collector/cgroupv2.go:334` iterates PIDs from `control.Procs(true)` and then re-reads `/proc/<pid>/cgroup`; a unit exiting between those steps produces this non-fatal race error. No suppression flag exists in the exporter flags/README. Left as non-fixable cosmetic noise; only 1 line since the current boot at 10:01 WIB, and `cgroup_*` metrics are still exported.

## 7. Commit and rebuild

Staged only the monitoring config change and committed locally on `home` (`main`, parent `a4f5584`), without pushing:

```bash
ssh moo@home 'cd ~/home-nixos &&
  git add hosts/home/apps/monitoring-scrape.nix &&
  git -c user.name=txtsamu -c user.email=tassamu@outlook.com commit -m "home: fix Passbolt probe and prune stale ICMP targets"'
# Result: f1ec049 1 file changed, 1 insertion(+), 33 deletions(-)
ssh moo@home 'sudo nixos-rebuild switch --flake /home/moo/home-nixos#home'
```

Rebuild activated generation 97. `vmagent.service` restarted with the new scrape config; Forgejo was not touched.

## Verification evidence (2026-12-24 ~13:12 WIB)

- `systemctl --failed`: `0 loaded units listed.`
- `systemctl is-system-running`: `running`
- `nixos-rebuild list-generations | head -2`: generation `97`, configuration revision `f1ec049892fc4ea8632204838fd3b9edef2a9434` (clean, no `-dirty`).
- `vmagent` `/api/v1/targets`: `targets 66 up 66 down 0`.
- VictoriaMetrics probe counts: `blackbox-icmp 18`, `blackbox-http 20`, `blackbox-dns 5`, `blackbox-internet 2`; query `probe_success{job=~"blackbox-.*"} == 0` returned `0 []`.
- Passbolt probe: only `http://127.0.0.1:8084/auth/login` remains, `probe_success = 1`, `probe_http_status_code = 200`.
- Passbolt journal since 13:06:35: 0 `healthcheck` entries, 0 HTTP 403 entries; recent lines show `"GET /auth/login HTTP/1.1" 200` every 30 s.
- Nextcloud cron since 13:04:20: 2 service starts (manual + timer), 0 `MigrateBackgroundImages` lines, 0 `level:3` log entries; `occ background-job:list` shows no Migrate job.
- Kuma remains healthy with monitor 61 unchanged and active; `samsung-tv` latest heartbeat is still `0` (`EHOSTUNREACH`), expected while TV is powered off.
- Cleanup: `sudo test ! -e /root/.android` prints `no-root-android`; `/var/log/caddy` has no `kwall`/`route` logs.
- `home-nixos` on `home`: `git status --porcelain=v1` empty, `git log --oneline -1` = `f1ec049 home: fix Passbolt probe and prune stale ICMP targets`.

## Gotchas and dead ends

1. **`nextcloud-occ` as `sudo -u nextcloud` is the wrong invocation on NixOS 26.11.** The wrapper's transient systemd unit fails with polkit/access denied for an unprivileged caller; `sudo nextcloud-occ ...` works because root runs `systemd-run` and the wrapper drops to `--uid=nextcloud` with credentials.
2. **Creating appdata folders on disk is not enough without a scan.** `files:scan-app-data theming` registered the new `theming` and `theming/global` rows in `oc_filecache` so Nextcloud's file API could see them and the queued job could finish.
3. **Old scrape series linger for 5 minutes.** Immediately after the vmagent restart, instant queries still returned the old `healthcheck.json` and removed ICMP `name` series from the lookback window. Wait >5 min before asserting counts; at 13:12 the old series were gone and 66/66 active targets were up.
4. **Dirty repo state blocked metadata rollout, not content.** The 59 staged paths had an index tree identical to `origin/main`; verify tree equality and untracked files before resetting instead of blindly `git checkout`.
5. **No Passbolt config, secrets, mirrors, or Forgejo service were modified.** No `nix-collect-garbage`, no TrueNAS snapshot/zvol deletion, and no broad cleanup outside the named leftovers.

## Remaining caveats

- `f1ec049` was pushed to `origin/main` on `2026-12-24` after the live verification.
- `nextcloud-update-db.service` ran during switch and exited 0 (`Done.`), but still printed the pre-existing `Cannot write into "config" directory!` warning even though `/mnt/nextcloud/data/config` and `config.php` are writable by `nextcloud`. Not investigated further in this session; unrelated to the cron failure.
- `samsung-tv` monitor remains active and will report down whenever the TV is off.
- `cgroup-exporter` will continue to emit occasional transient `/proc/<pid>/cgroup` race errors until upstream fixes or adds a suppression/filter option.

## Related

- [[k3s-to-nixos-native-migration-execution-2026-12-24]]
- [[home-monitoring-post-migration-fix-plan-2026-12-24]]
- [[home-nixos-disaster-recovery-runbook-2026-12-24]]
- [[forgejo-mirror-secret-key-recovery-2026-12-24]]

## References

- [treydock/cgroup_exporter (`collector/cgroupv2.go`, PID group path lookup)](https://github.com/treydock/cgroup_exporter)
- [treydock/cgroup_exporter README (flags and metrics)](https://github.com/treydock/cgroup_exporter/blob/master/README.md)
