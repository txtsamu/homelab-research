---
type: investigation
tags: [kt02h20, tinhifi, ja11, fiio, jadeaudio, snowsky-disc, diskos, mq_player, tinyalsa, alsa, 44-1khz, firmware, ld-preload, resampling, negative-result, fedora]
created: 2026-11-30
last_verified: 2026-11-30
status: current
---

# TINHIFI KT02H20 at 44.1 kHz: tinyalsa rejects it, and forcing it is unsafe

**Device:** Snowsky Disc, stock `mq_player` (4,601,368 bytes, MIPS32r2 LE), FiiO JA11 reflashed with `KT02H20_TINHIFI.bin` (`31b2:2003`, firmware 1.0.1)
**Host:** Fedora 43, `ssh disc` (192.168.50.29:2222, key-only root)
**Verdict:** this dongle cannot play 44.1 kHz on this player. `mq_player` asks the kernel for the device's minimum rate, gets `48000`, and refuses the file. A `LD_PRELOAD` shim that widened the check and resampled 44.1 to 48 kHz got the player to start the track; within eight seconds the track stopped and Wi-Fi went down, and the Disc stayed off the network for 15 hours until a manual power cycle. Do not force 44.1 kHz on this dongle. Revert to FiiO V2.2 if CD-rate playback matters.

## Time estimate

| Step | Time | Kind |
|---|---|---|
| Reproduce the 44.1 failure and read the player log | about 15 min | estimated; failure lines bracket it at 22:41 and 23:10 |
| Disassemble `mq_player`, locate the rate check | about 40 min | estimated |
| Write and cross-build `libpcmfix.so` | about 20 min | estimated |
| Deploy the wrapper, hit the `pgrep` restart loop, fix it | about 25 min, loop at 23:30:07, clean start at 23:31:07 | partly measured |
| 44.1 test from start to system down | 12 s (`23:32:41` to `23:32:53`) | measured |
| Recovery to the next boot | 15 h 23 min (`23:32:53` to `14:56:18`) | measured; manual power cycle |

The focused steps sum to about 1 h 40 min. The artifacts in the working directory span `18:57` to `23:32`, so the wall clock including the dead ends was about 4 h 35 min. The long recovery is not work time; it is how long the Disc stayed unreachable until it was power-cycled.

## 1. The baseline: 44.1 is refused, 48 kHz plays

With the dongle attached, the kernel exposes exactly the four rates in the TINHIFI descriptor:

```
$ aplay -D hw:1,0 --dump-hw-params /dev/zero
RATE: [48000 384000]
```

A 44.1 kHz file never reaches the USB device. The player rejects it during `pcm_device_config()`:

```
[2026-11-29 22:41:00.011] [ERROR ] pcm_control.c: 337> Unable to open PCM device 0 (cannot set hw params: Unknown error -22)
[2026-11-29 23:10:15.712] [ERROR ] pcm_control.c: 538> error config pcm params
[2026-11-29 23:10:15.713] [ERROR ] player_output.c: 1110> pcm device config failed
[2026-11-29 23:10:15.715] [ERROR ] local_player.c: 441> audio_track_create error!
```

`-22` is `EINVAL`. A 48 kHz file on the same dongle produces `sample_rate=48000 ... audio_track_create ok!` and plays. The library is not involved: the files on the SD card are CD-rate, and the player opens the output at the file's native rate with no fallback.

The player also logs its own idea of the range, derived from `/proc/asound/card1/stream0`:

```
2026-11-28 21:39  max_rate = 384000, min_rate = 44100   <- JA11 on FiiO V2.2
2026-11-29 18:50  max_rate = 384000, min_rate = 48000   <- JA11 on TINHIFI 1.0.1
```

That line is a red herring for fixing it. Editing a copy of `stream0` changes `audio_router_manager`'s `min_rate`, but the playback gate uses a different source (next section), so the files still fail.

## 2. The gate is tinyalsa, not alsa-lib

`mq_player` links both libraries, but the USB playback path goes through tinyalsa:

```
$ readelf -d mq_player_dev | grep NEEDED
  ... libasound.so.2
  ... libtinyalsa.so.1
  ... libswresample.so.3

$ objdump -T mq_player_dev | grep -E "pcm_(open|write|params|close)"
00000000      DF *UND*   pcm_write
00000000      DF *UND*   pcm_params_get_min
00000000      DF *UND*   pcm_params_get_max
00000000      DF *UND*   pcm_params_get
00000000      DF *UND*   pcm_open
00000000      DF *UND*   pcm_close
```

The failing function is at `0x477c0c`. The interesting part:

```
00477c34: jal   0x827370            ; pcm_params_get(card, device, flags)
00477c44: addiu $a1, $zero, 6       ; PCM_PARAM_RATE
00477c4c: jal   0x826ab0            ; pcm_params_get_min(params, RATE)
00477c54: sltu  $v1, $s1, $v0       ; requested < min ?
00477c58: bnez  $v1, 0x477ddc       ; yes -> reject

00477c5c: addiu $a1, $zero, 6
00477c60: jal   0x826aa0            ; pcm_params_get_max(params, RATE)
00477c68: sltu  $v1, $v0, $s1       ; max < requested ?
00477c6c: bnez  $v1, 0x477d78       ; yes -> reject
```

The PLT slots resolve through the GOT to exactly those symbols (`0x838384` is `pcm_params_get_min`, `0x838380` is `pcm_params_get_max`, `0x8385b4` is `pcm_params_get`). The same function then checks channels (param 5) and sample bits (param 3) the same way.

`pcm_params_get_min()` in tinyalsa does not read `stream0` and does not go through alsa-lib's `plug`; it asks the kernel's hw-params ioctl on `/dev/snd/pcmC1D0p`. With the TINHIFI firmware the kernel's answer is `48000`, so `44100 < 48000` and the function returns failure before `pcm_open()` is attempted. That is why every host-side ALSA trick failed:

- bind-mounting a modified `/usr/share/alsa/alsa.conf` with `pcm.!hw` redefined as `type plug` only affects `snd_pcm_open()` clients;
- an `LD_PRELOAD` shim on `snd_pcm_open()` (rewriting `hw:` to `plughw:`) never saw the USB open;
- a fake `stream0` changed the player's own `min_rate` log line, not tinyalsa's capability query.

`alsa.conf`, the `plug` plugin, and `min_rate=44100` in a fake `stream0` cannot fix this dongle on this player.

## 3. The shim: widen the check, resample, write 48 kHz

The experiment was a MIPS `libpcmfix.so` with four hooks:

1. `pcm_params_get_min(params, PCM_PARAM_RATE)` returns `44100` when the real answer is `48000`. This gets the config past `0x477c0c`.
2. `pcm_open(card=1, ...)` maps the rate to the TINHIFI family and opens at the mapped rate:

   ```c
   static int map_rate(int r) {
       switch (r) {
       case 44100:  return 48000;
       case 88200:  return 96000;
       case 176400: return 192000;
       case 352800: return 384000;
       }
       return r;
   }
   ```

3. `pcm_write()` converts with `libswresample.so.3` (`swr_alloc_set_opts`, `swr_init`, `swr_convert`) and writes the converted frame count.
4. `pcm_close()` frees the `SwrContext` and buffers.

The source is at `/tmp/opencode/alsasrc/pcmfix.c` (ephemeral). It rebuilds for the Disc with the diskOS toolchain:

```
/opt/mipsel-n2008-musl-cross/bin/mipsel-linux-musl-gcc -O2 -fPIC -shared -nostdlib \
  -o libpcmfix.so pcmfix.c
```

The build emits a `logf` builtin warning (the function shadows `math.h`'s `logf`), but produces a valid `ELF 32-bit LSB shared object, MIPS, MIPS32 rel2`. The deployed copy was 7,816 bytes. The source rebuilds to 7,528 bytes with no `NEEDED` entries; that rebuild was not deployed.

Deployment, all runtime-only:

```
mkdir -p /usr/data/bin
cp /usr/bin/mq_player /usr/data/bin/mq_player
cp libpcmfix.so /usr/data/
cat > /usr/data/mq_player.wrap <<'EOF'
#!/bin/sh
export LD_PRELOAD=/usr/data/libpcmfix.so
export PATH=/usr/data/bin:$PATH
exec mq_player "$@"
EOF
chmod +x /usr/data/bin/mq_player /usr/data/mq_player.wrap
mount --bind /usr/data/mq_player.wrap /usr/bin/mq_player
```

The `exec mq_player` (bare name, resolved through the modified `PATH`) is not cosmetic. The supervisor uses `pgrep -x mq_player`, which matches the full `argv[0]`. A wrapper that exec'd `/usr/data/bin/mq_player` kept `argv[0]` as that path, so `pgrep -x` never matched and `fiio_init.sh` restarted the player every 7 seconds:

```
Sun Nov 29 23:30:07 WIB 2026 - mq_player Restarting
Sun Nov 29 23:30:14 WIB 2026 - mq_player Restarting
Sun Nov 29 23:30:21 WIB 2026 - mq_player Restarting
...
Sun Nov 29 23:30:57 WIB 2026 - mq_player Restarting
```

That loop also bounces `wpa_supplicant` and `udhcpc` on each restart. The player came up cleanly at `23:31:07` once the wrapper used the bare name.

Restarting the player is the risky part. `mq_player` must not stay dead: the MCU hard-reboots the Disc about 10 seconds after it disappears. The test put the wrapper in place and relied on the supervisor's respawn, which arrived in time. Do not do this casually.

## 4. The 44.1 test, and the outage

The player accepted the shim, and the track started:

```
[2026-11-29 23:32:41.305] [NOTICE] player_output.c: 1057> ====================audio_track_create==========
[2026-11-29 23:32:41.334] [INFO  ] pcm_control.c: 390> OK
[2026-11-29 23:32:41.335] [INFO  ] player_output.c: 1131> bits_per_sample=32 channels=2 sample_rate=44100 stream_type=0
[2026-11-29 23:32:41.345] [WARN  ] player_output.c: 1230> audio_track_create ok!
[2026-11-29 23:32:41.405] [INFO  ] player_output.c: 1589> [START]:enter g_config_t->exit_flag=0, work_mode=1
[2026-11-29 23:32:41.407] [INFO  ] player_output.c: 1605> [START]:exit g_config_t->exit_flag=0, work_mode=1
[2026-11-29 23:32:48.248] [INFO  ] player_output.c: 1423> [audio_track_stop] lock control_mutex begin
[2026-11-29 23:32:49.315] [WARN  ] network.c: 282> network card: wlan state is down
[2026-11-29 23:32:53.089] [INFO  ] uevent_listener.c: 321> event = 0, action = -1, param1 = 0, param2 = 0
```

Then the log stops. The next line in the same file is `2026-11-30 14:56:18`, after a manual power cycle:

```
[2026-11-30 14:56:18.202] [INFO  ] db_manager.c: 114> ALL db open success!
```

`process_failed.txt` has no entry after `23:30:57`, so the supervisor did not record a player crash at `23:32`. Logging stopped and Wi-Fi went down, and the Disc did not come back on its own. The exact cause was not captured: there was no serial console, no core dump, and no kernel log from that boot. The candidates are the shim blocking or faulting in `pcm_write`, the USB device wedging, or a power event. The timing is not proof of causation, but it is close enough to stop.

After the cold boot the dongle was gone from the bus:

```
$ lsusb
Bus 001 Device 001: ID 1d6b:0002            # root hub only
$ cat /proc/asound/cards
 0 [x2000          ]: x2000 - x2000
```

If it was still plugged in, it did not re-enumerate on that boot. A physical unplug/replug was not done in this session, so it is unverified whether the dongle itself is wedged or the port simply came up without it.

## 5. Cleanup

The bind mount disappeared with the power cycle. The files on `/usr/data` did not:

```
rm -f /usr/data/libpcmfix.so /usr/data/mq_player.wrap /usr/data/pcmfix.log
rm -rf /usr/data/bin
```

Verified after cleanup:

```
$ ls -l /usr/bin/mq_player
-rwxr-xr-x  1 root root 4601368 Sep  9 16:14 /usr/bin/mq_player
$ mount | grep mq_player      # no output
$ pidof mq_player
1154
```

`/usr/bin/mq_player` is the original 4,601,368-byte stock binary. The bind mount never wrote to it.

## 6. Conclusion

- **The dongle is flawed for this use.** TINHIFI 1.0.1 exposes only 48/96/192/384 kHz, and the stock player refuses anything below the kernel's minimum instead of resampling. CD-rate files do not play.
- **Forcing it is unsafe.** The one attempt that got past the check ended with the Disc off the network for 15 hours. Do not retry the shim.
- **The available fix is firmware, not the host.** Revert to FiiO V2.2 (see [[kt02h20-tinhifi-firmware-onto-ja11-crossflash-2026-11-29]], section 7) if 44.1 kHz matters. A player-side resampler could also work, but it would have to run before the rate check, not inside `pcm_write()`.
- **Keep the TINHIFI image only if every file is 48 kHz or higher.** Otherwise it is the wrong image for this player.

## Postscript: reverted to FiiO V2.1

Later on 2026-11-30 the dongle was reflashed from `31b2:2003` to the official FiiO JA11 V2.1 image (`470ba6c0270efd5885c8e9015c381e6279e6c2299d6795843de12c89c10adfff`, 67,312 bytes). It came back as `2972:0101`, UAC 1.0, `bcdDevice 2.10`, product `JadeAudio JA11`, card 3:

```
$ aplay -D hw:3,0 --dump-hw-params /dev/zero
FORMAT: S16_LE S24_3LE
CHANNELS: 2
RATE: [44100 96000]

$ speaker-test -D hw:3,0 -c 2 -r 44100 -t sine -f 1000 -l 1
...
Time per period = 4.990225
```

A clean 44.1 kHz tone. The dongle was not damaged by the experiment; the TINHIFI firmware was the problem. The V2.1 image boots in UAC 1.0, so it tops out at 96 kHz. The UAC 2.0 personality and its higher rates are a separate switch and were not tested here. Full commands: [[kt02h20-tinhifi-firmware-onto-ja11-crossflash-2026-11-29]], section 7.

## Cleanup on the Disc (2026-11-30)

Removed the test residue from `/usr/data`: `alsa-null.conf`, `alsa-src.conf`, `alsa.probe.conf`, `mq_player.start.log`, `fiio/biling_lrc.lrc`, and the 0-byte `fiio/db/music.db`, `/usr/data/sysconfig.db`, and `/usr/data/fiio/*.db` strays. No bind mounts remained, and `/usr/share/alsa/alsa.conf` is the stock 9,625-byte file with no `pcm.!hw` block.

The player's `SYSCONFIG` was compared field by field with the pre-test boot in `fiio_player.log.0` (2026-11-28 20:10). Only two fields differed:

| Field | Pre-test | During test | After cold boot | Restored |
|---|---|---|---|---|
| `AUDIO_VOLUME_SET` | 72 | 120 (23:28) | 98 | **72** |
| `VOL_MODE` | 1 | 0 (18:45) | 1 | 1 (already) |

`AUDIO_VOLUME_SET` was set back with:

```
sqlite3 /usr/data/fiio/db/sysconfig.db "update SYSCONFIG set AUDIO_VOLUME_SET=72 where ID=1;"
```

The value held across two checks 10 seconds apart, and the player logged no errors. The player reads it at boot, so a reboot is needed for the running process to use it. The main `VOLUME` was 55 at cleanup time because the user had lowered it; that was left alone.

## Gotchas

- **`pcm_params_get_min` is the gate, not `stream0`.** Faking `stream0` only changes the player's `min_rate` log line. tinyalsa asks the kernel directly.
- **`pcm_control.c: 390> OK` does not mean audio is flowing.** It means `pcm_device_config()` passed. The `[START]` lines follow, and the stream can still die after that.
- **`pgrep -x` matches the full `argv[0]`.** An `LD_PRELOAD` wrapper must `exec` the real player by bare name with `/usr/data/bin` first in `PATH`, or the supervisor restarts it forever.
- **A restart loop takes Wi-Fi with it.** `fiio_init.sh` bounces `wpa_supplicant` and `udhcpc` when it restarts the player, so a wrapper bug can look like a network failure.
- **Killing `mq_player` is dangerous.** The MCU hard-reboots the Disc about 10 seconds after the process disappears. Keep the respawn window in mind, and never leave it dead on purpose.
- **The bind mount is runtime-only; the files are not.** A reboot clears `/usr/bin/mq_player`, but `/usr/data/libpcmfix.so`, `/usr/data/mq_player.wrap`, and `/usr/data/bin/mq_player` survive until removed.
- **The shim lies globally, not per stream.** `pcm_params_get_min` returns 44100 for every card-1 query, including callers that are not the 44.1 path. That is one more reason it was diagnostic only.
- **The binary contains resampler strings** (`AudioCodecResampleInit`, `RESAMPLE_FFMPEG`, `RESAMPLE(44100)`), but no supported config key was found that makes the player resample for this output. The shim was the experiment because the normal path would not engage.

## What was not verified

- **Why the Disc went down.** No serial console, no core dump, and no kernel log from the `23:32` boot. The correlation with the 44.1 start is strong, not proven.
- **Whether the dongle survived.** It did: reflashed to FiiO V2.1 on 2026-11-30, `2972:0101`, 44.1 kHz tone confirmed (postscript above).
- **Whether a descriptor patch can restore 44.1.** Not attempted. It is the firmware-side fix; a player-side resampler is the other route, and neither was completed.
- **Whether a different resampler would be stable.** The shim was a diagnostic, not a product. A player-side resampler would need to sit before `pcm_device_config()`, not inside `pcm_write()`.
- **Playback on the Disc after the revert.** V2.1 was verified on Fedora (44.1 kHz tone). The Disc was not re-tested in this session.

## References

- [tinyalsa `pcm.h`](https://github.com/tinyalsa/tinyalsa/blob/master/include/tinyalsa/pcm.h) — `pcm_params_get_min` / `pcm_params_get_max` and the `pcm_param` enum (`PCM_PARAM_RATE = 6`)
- [tinyalsa source](https://github.com/tinyalsa/tinyalsa) — `pcm_params_get` reads the kernel hw-params, not a config file
- [ALSA project: Hardware Parameters](https://www.alsa-project.org/alsa-doc/alsa-lib/group___p_c_m___h_w___params.html) — rate range semantics behind `RATE: [48000 384000]`
- [FFmpeg libswresample](https://ffmpeg.org/libswresample.html) — `swr_alloc_set_opts`, `swr_convert`, `swr_get_out_samples`
- [ParkWardRR KT02H20 toolkit](https://github.com/ParkWardRR/fiio-ja11-jcally-jm12-moondropkt02-kt02h20-dac-amp-toolkit) — flash and unlock path for the revert
- [FiiO JA11 firmware thread](https://forum.fiio.com/note/showNoteContent.do?id=202406211150090736905) — official V2.2 image

Related notes: [[kt02h20-tinhifi-firmware-onto-ja11-crossflash-2026-11-29]], [[fiio-ja11-firmware-reverse-engineering-output-diagnosis-2026-11-26]], [[diskos-usb-audio-reverse-engineering-mq-player]], [[fiio-snowsky-disc-diskos-flash-fedora]], [[fiio-ja11-stuck-bootloader-recover-wrong-firmware-2026-11-27]], [[kt02h20-generic-31b2-1052-crossflash-ja11-v21-2026-11-27]]
