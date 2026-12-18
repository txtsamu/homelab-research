---
type: investigation
tags: [gaming, hardware, radeon, rx-7800-xt, ryzen-7950x, fedora, steam, proton, aaa]
created: 2026-12-18
last_verified: 2026-12-18
status: current
---

# Can this PC run the latest AAA games? (Dec 2026 hardware check)

Question asked 2026-12-18: does my PC play the latest AAA game. No game was named, so the audit checked the machine against general 2026 AAA requirements (Battlefield 6 as an official-spec anchor, Crimson Desert and GTA 6 PC outlook for context).

## Verdict

Yes, at 1440p, this is still a strong AAA machine. It clears the recommended specs of Battlefield 6 and sits in the 1440p upper-mid range for 2026 releases. The limits are heavy ray tracing / path tracing and native 4K, plus Linux anti-cheat compatibility for some multiplayer titles. GTA 6 is console-only as of this date; PC is whitelisted for 2027.

## Hardware found

| Part | Detected |
|---|---|
| CPU | AMD Ryzen 9 7950X (16C/32T) |
| RAM | 64 GiB (61 GiB visible), 8 GiB swap |
| GPU | AMD Radeon RX 7800 XT, 16 GiB VRAM (secondary Raphael iGPU 512 MiB not used for games) |
| Display | 2560x1440 @ 180 Hz |
| OS / kernel | Fedora Linux 44, 7.3.9-200.fc44.x86_64 |
| Graphics stack | amdgpu + RADV (Mesa 26.3.2), Vulkan 1.4.363 |
| Storage | 475 GB root, 276 GB free |
| Gaming tools | Steam, Proton 9/10/11/Experimental/Hotfix, gamescope, MangoHud, GameMode |

## Commands used

```bash
lscpu | grep -E "Model name|^CPU\(s\)|Thread|Core|Max MHz"
free -h
lspci -nn | grep -Ei "vga|3d"
for d in /sys/class/drm/card*/device; do [ -e "$d/mem_info_vram_total" ] && echo "$d: $(($(cat $d/mem_info_vram_total)/1024/1024)) MiB"; done
vulkaninfo --summary | grep -E "deviceName|driverName|apiVersion"
glxinfo -B | grep -E "OpenGL renderer|OpenGL version|Device"
xrandr | grep -E " connected|\*"
df -h /
grep -h -o '"name"[^,]*' ~/.steam/steam/steamapps/appmanifest_*.acf
```

## What that means for AAA games

- **CPU**: 7950X is well above what current games need (recommended BF6 is Ryzen 7 3700X class). Not a bottleneck.
- **RAM**: 64 GiB clears the 16 GB minimum/recommended tier with headroom.
- **GPU**: RX 7800 XT is a 1440p-targeted card. Relative to Battlefield 6's recommended RX 6700 XT, it is roughly a tier or more faster in raster. For Cyberpunk 2077-class heavy titles, expect ~40 FPS native 1440p Ultra and 60+ with FSR Quality. Ray tracing is RDNA3's weak spot; use FSR plus medium/high RT rather than native RT Ultra.
- **Display**: native 1440p avoids the 4K tax; 180 Hz panel is great for esports and lighter titles, while 2026 AAA releases will land mostly in the 60-100 FPS band with upscaling.
- **VRAM**: 16 GB avoids the 8/10 GB texture-limit problems that hit cards like the RTX 3060 Ti / RX 6700 XT at 1440p Ultra + RT.
- **Linux caveat**: single-player AAA works well through Proton, but kernel-level anti-cheat titles may block online play. Battlefield 6 (Javelin anti-cheat, Secure Boot/TPM requirement) does not run on Linux/Proton as of 2026. Check ProtonDB per title before buying a multiplayer game.
- **GTA 6**: console release 2026-11-19; PC not out at the time of writing, reportedly 2027. Not a Linux or hardware limitation.

## Time estimate

About 1 minute of local inspection plus 4 web searches; no builds or installs were run. Measured wall clock for the inspection commands was a few seconds.

## References

- [Battlefield 6 system requirements - EA](https://www.ea.com/games/battlefield/battlefield-6/system-requirements)
- [Battlefield 6 PC requirements - PCGamesN](https://www.pcgamesn.com/battlefield-6/system-requirements)
- [Crimson Desert benchmark - TechSpot](https://www.techspot.com/article/3104-crimson-desert-benchmark/)
- [Crimson Desert PC performance review - IGN](https://www.ign.com/articles/crimson-desert-pc-performance-analysis)
- [Radeon RX 7800 XT 1440p performance - Tom's Hardware](https://www.tomshardware.com/reviews/amd-radeon-rx-7800-xt-review/3)
- [GTA 6 PC requirements outlook](https://www.gta-6.com/gta-6-pc-requirements)
- [Battlefield 6 Linux compatibility - caniplayonlinux](https://caniplayonlinux.com/games/battlefield-6/)
- [Battlefield 6 Javelin anti-cheat and Secure Boot - Tom's Hardware](https://www.tomshardware.com/video-games/battlefield-6s-javelin-anti-cheat-secure-boot-requirement-could-kill-its-steam-deck-support)
