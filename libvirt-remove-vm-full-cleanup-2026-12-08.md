---
type: how-to
tags: [libvirt, kvm, qemu, virsh, vm, cleanup, fedora, storage-pool, br0, selinux]
created: 2026-12-08
last_verified: 2026-12-08
status: current
---

# Removing a libvirt/KVM VM completely (domain, disks, autostart, runtime dirs)

A single KVM guest (`debian13`) was running on this Fedora 44 workstation with autostart enabled and a virtio NIC bridged onto the host bridge `br0`. The goal was a full removal of that guest: power it off, drop the persistent definition and its autostart, delete its two storage files, and clear runtime leftovers. The storage pool also held unrelated lab images (Rocky cloud bases, a discovery ISO, an `ex188` cache), so blanket-deleting the pool was explicitly out of scope.

This note is the recipe that was actually run, including the two traps that cost time: a sudo/glob misfire that made stale directories look absent, and `virsh vol-list` showing entries for files that were already deleted.

## Time estimate

Total wall clock: **about 4 minutes** from the first inspection command to the final verification grep. This is estimated from shell and file timestamps (first backup file at 17:02, last directory change at 17:04); individual destructive steps were not wrapped in `time`.

| Step | Time | Kind |
|---|---|---|
| Inspect domain, disks, snapshots, network, pool | ~30 s | estimated |
| Back up the domain XML | under 1 s | estimated |
| Force off and undefine the domain | ~2 s | measured in the shell flow |
| Delete 2.2 GB of images plus the VM log | under 1 s (`rm` does not copy data) | measured |
| Purge 9 stale runtime directories | under 1 s | estimated |
| Verification (four greps plus listings) | ~5 s | measured |

The dominant cost is the inspection pass, not the removal. Deletion itself is instant because it unlinks files rather than zeroing them.

## Environment

- Fedora Linux 44 Workstation, x86_64, SELinux enforcing
- libvirt 12.0.0 (`virsh --version`)
- Modular libvirt daemons: `virtqemud` active, `libvirtd` inactive. This is normal on Fedora 44; `virsh` talks to `virtqemud`, so an inactive `libvirtd` is not a problem.
- Storage pool `images` (directory pool) at `/var/lib/libvirt/images`
- Guest NIC on host bridge `br0`; the libvirt `default` network on `virbr0` existed but was not used by this guest

## 1. Scope check before touching anything

```bash
sudo virsh list --all
sudo virsh net-list --all
sudo virsh pool-list --all
```

Observed:

```
 Id   Name       State
--------------------------
 1    debian13   running

 Name      State    Autostart   Persistent
--------------------------------------------
 default   active   yes         yes

 Name     State    Autostart
------------------------------
 images   active   yes
```

One domain only. That matters: the pool contains files that are not this VM's, so the cleanup has to target exact paths, never the whole pool.

## 2. Map everything the domain owns

```bash
sudo virsh dominfo debian13
sudo virsh domblklist debian13 --details
sudo virsh snapshot-list debian13
sudo virsh domiflist debian13
sudo virsh vol-list images
```

Key findings:

- **Disks:** `/var/lib/libvirt/images/debian13.qcow2` (vda, 2.2 GB) and `/var/lib/libvirt/images/debian13-seed.iso` (sda cdrom, 366 KB)
- **Autostart:** `enable`, and the domain was `Persistent: yes`
- **Snapshots:** none. `checkpoint/` and `snapshot/` runtime dirs were empty, so no `--snapshots-metadata` or `--checkpoints-metadata` was needed
- **Managed save:** `no`, so no `--managed-save` handling
- **NVRAM:** none; `/var/lib/libvirt/qemu/nvram/` was empty
- **Network:** `vnet0` on bridge `br0`. That is a host bridge, not a libvirt-managed network, so there is no libvirt network object to remove. The `default` network on `virbr0` was unrelated.
- **Pool contents to preserve:** `discovery_image_ocp-lab-414-test.iso`, `ex188-image-cache`, `restore.sh`, `snapshot.sh`, and the two Rocky cloud base images

Check what a destructive `undefine` would have hit, and why the explicit path was chosen: `virsh undefine --remove-all-storage` only deletes volumes managed by libvirt in storage pools, and per the man page it removes **only the top level image of a backing chain**; backing stores are kept because they may be shared. It would also have removed the seed ISO as just another volume. Explicit deletion keeps the blast radius obvious.

## 3. Back up the domain XML first

```bash
mkdir -p /home/moo/libvirt-backup
sudo cp /etc/libvirt/qemu/debian13.xml /home/moo/libvirt-backup/debian13-domain.xml
sudo chown moo:moo /home/moo/libvirt-backup/debian13-domain.xml
```

The XML is root-only (0600) in `/etc/libvirt/qemu/`, so the copy is the only cheap way back if the guest definition is needed later. It is a full definition: disks, MAC, machine type, CPU mode.

## 4. Power it off

Graceful would be `sudo virsh shutdown debian13` plus a wait for `shut off`. Here the choice was a hard power cut because guest state did not matter:

```bash
sudo virsh destroy debian13
sudo virsh list --all
```

```
Domain 'debian13' destroyed

 Id   Name       State
---------------------------
 -    debian13   shut off
```

`destroy` is the equivalent of pulling the plug. It is only acceptable when nothing running inside the guest needs to survive.

## 5. Check for a backing chain before deleting the disk

Do this while the guest is off; a running domain holds a write lock and `qemu-img` fails with "Failed to get shared write lock" (that error was seen while the VM was still running, which is expected).

```bash
sudo qemu-img info /var/lib/libvirt/images/debian13.qcow2
```

```
image: /var/lib/libvirt/images/debian13.qcow2
file format: qcow2
virtual size: 20 GiB (21474836480 bytes)
disk size: 2.19 GiB
...
```

No `backing file:` line, so this is a standalone image and deleting it cannot orphan a shared base.

## 6. Undefine the domain

```bash
sudo virsh undefine debian13 --nvram
```

```
Domain 'debian13' has been undefined
```

This removed three things at once:

- `/etc/libvirt/qemu/debian13.xml` (the persistent definition)
- the autostart symlink, leaving `/etc/libvirt/qemu/autostart/` empty
- `/var/lib/libvirt/qemu/domain-1-debian13/` (the runtime dir of the active domain)

`--nvram` was passed defensively. There was no NVRAM file, so it was a no-op; on libvirt 12.0.0, if a domain does have an NVRAM file and neither `--nvram` nor `--keep-nvram` is given, the undefine fails.

## 7. Delete the storage files and the guest log

```bash
sudo rm -f /var/lib/libvirt/images/debian13.qcow2
sudo rm -f /var/lib/libvirt/images/debian13-seed.iso
sudo rm -f /var/log/libvirt/qemu/debian13.log
```

Then refresh the pool. `virsh vol-list` can keep showing entries for files removed behind its back:

```bash
sudo virsh pool-refresh images
sudo virsh vol-list images
```

After the refresh only the unrelated lab files remained. Before the cleanup the pool reported 4.5 GB; after, 2.3 GB, so roughly **2.2 GB reclaimed** (`du` on the directory agrees). Available space on `/` barely moves because the workstation disk is 475 GB.

## 8. Purge the stale runtime directories

`/var/lib/libvirt/qemu/domain-*` held nine directories for guests undefined long ago (`classroom`, `node1`, `node2`, `ex188-lab`). Each contains only `master-key.aes` and a dead `monitor.sock`, so they are safe to remove once `virsh list --all` is empty.

```bash
sudo sh -c 'ls -d /var/lib/libvirt/qemu/domain-*'
```

```
/var/lib/libvirt/qemu/domain-13-classroom
/var/lib/libvirt/qemu/domain-14-node1
/var/lib/libvirt/qemu/domain-15-ex188-lab
/var/lib/libvirt/qemu/domain-36-classroom
/var/lib/libvirt/qemu/domain-37-node1
/var/lib/libvirt/qemu/domain-38-node2
/var/lib/libvirt/qemu/domain-41-classroom
/var/lib/libvirt/qemu/domain-42-node1
/var/lib/libvirt/qemu/domain-45-node2
```

```bash
sudo rm -rf /var/lib/libvirt/qemu/domain-13-classroom \
                /var/lib/libvirt/qemu/domain-14-node1 \
                /var/lib/libvirt/qemu/domain-15-ex188-lab \
                /var/lib/libvirt/qemu/domain-36-classroom \
                /var/lib/libvirt/qemu/domain-37-node1 \
                /var/lib/libvirt/qemu/domain-38-node2 \
                /var/lib/libvirt/qemu/domain-41-classroom \
                /var/lib/libvirt/qemu/domain-42-node1 \
                /var/lib/libvirt/qemu/domain-45-node2
```

Note the `sudo sh -c '...'` wrapper. See the gotcha below; the obvious `sudo ls -d /var/lib/libvirt/qemu/domain-*` gives a wrong answer.

## 9. Verify nothing is left

```bash
sudo virsh list --all
sudo virsh vol-list images
sudo ls -lah /var/lib/libvirt/qemu/
sudo ls -la /etc/libvirt/qemu/autostart/
ps aux | grep qemu-system | grep -v grep
sudo grep -rl "debian13" /etc/libvirt /var/lib/libvirt /var/log/libvirt
sudo grep -rl "52:54:00:50:00:60" /var/lib/libvirt/dnsmasq /var/lib/misc
```

Expected and observed at the end:

- `virsh list --all`: header only, no domains
- `/var/lib/libvirt/images/`: only the lab images and scripts
- `/var/lib/libvirt/qemu/`: only the empty `checkpoint`, `dump`, `nvram`, `ram`, `save`, `snapshot` dirs
- `/etc/libvirt/qemu/`: only `networks/` and the empty `autostart/`
- no `qemu-system` process
- both greps for the domain name and its MAC return nothing (exit 1)

The MAC grep covered local dnsmasq lease files. A lease could still exist on the upstream LAN router, because the guest was bridged onto `br0`; that lease expires on its own and is invisible from this host.

## Gotchas (the parts worth remembering)

1. **`sudo` does not expand globs as root.** `sudo ls -d /var/lib/libvirt/qemu/domain-*` expands the glob in *your* shell first. `/var/lib/libvirt/qemu` is mode `0751`, so an unprivileged shell cannot list it, the glob fails to match, and `ls` reports "No such file or directory". That reads exactly like "the directories are gone" and it briefly did. Use `sudo sh -c 'ls -d ...'`, `sudo find`, or list the names explicitly. The dirs were there the whole time.
2. **`virsh vol-list` on a directory pool can be stale after `rm`.** Files deleted outside libvirt still appeared until `virsh pool-refresh images`. Verify with `ls` and refresh before concluding a file survived.
3. **`--remove-all-storage` is narrower than the name suggests.** Only libvirt-managed volumes are deleted, only the top-level image of a qcow2 chain is removed (backing stores stay), and a cdrom seed ISO is treated as a volume too. Explicit `rm` of two known paths is easier to audit.
4. **`destroy` is not `shutdown`.** It is a hard power cut. Use it only when guest state is disposable.
5. **Never clean the whole pool.** This pool mixed the deleted guest with Rocky cloud bases, a discovery ISO, and scripts. Delete exact paths.
6. **`virsh net-list` is not evidence about the guest's network.** `domiflist` is. Here the guest was on `br0`, while the only libvirt network (`default` on `virbr0`) was unused and left alone.

## What was not verified

- That the guest held nothing of value. This was a user decision to force off; no guest-side check was possible after `destroy`.
- Host networking beyond `br0` being `UP` before and after. The bridge was not modified, but no traffic test was run.
- Whether the unrelated lab images are still wanted. They were deliberately untouched.
- The upstream LAN router's DHCP lease for MAC `52:54:00:50:00:60`. It is outside this host and was not inspectable.

## Commands at a glance

```bash
sudo virsh list --all
sudo virsh dominfo debian13
sudo virsh domblklist debian13 --details
sudo virsh snapshot-list debian13
sudo virsh domiflist debian13
sudo virsh vol-list images
sudo cp /etc/libvirt/qemu/debian13.xml /home/moo/libvirt-backup/debian13-domain.xml
sudo virsh destroy debian13
sudo qemu-img info /var/lib/libvirt/images/debian13.qcow2
sudo virsh undefine debian13 --nvram
sudo rm -f /var/lib/libvirt/images/debian13.qcow2 /var/lib/libvirt/images/debian13-seed.iso
sudo rm -f /var/log/libvirt/qemu/debian13.log
sudo virsh pool-refresh images
sudo sh -c 'ls -d /var/lib/libvirt/qemu/domain-*'
sudo rm -rf /var/lib/libvirt/qemu/domain-*
sudo virsh list --all
sudo grep -rl "debian13" /etc/libvirt /var/lib/libvirt /var/log/libvirt
```

Only run the blanket `rm -rf` on the `domain-*` paths after confirming `virsh list --all` is empty and the listed directories belong to guests that no longer exist.

## Related

- [[workstation-access-proxmox-nat-lab-subnet-2026-12-03]]
- [[home-vm-reboot-hangs-k3s-killall-self-stop-2026-11-28]]
- [[fedora43-workstation-debloat-service-and-cache-audit-2026-11-28]]
- [[home-disk-usage-audit-and-log-retention-2026-11-06]]

## References

- `man virsh` on the host, libvirt 12.0.0: `undefine` semantics for `--nvram`/`--keep-nvram`, `--storage`, and `--remove-all-storage`, including the note that only the top-level image of a backing chain is removed.
- Red Hat Enterprise Linux 9, *Configuring and managing virtualization*, "Deleting virtual machines": <https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/9/html/configuring_and_managing_virtualization/assembly_deleting-virtual-machines_configuring-and-managing-virtualization>
