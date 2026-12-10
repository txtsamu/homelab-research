---
type: how-to
tags: [diskos, snowsky-disc, usb-dac, uac2, sample-rate, bitrate, bit-perfect, alsa, hw_params, ssh, debug-mode]
created: 2026-12-11
last_verified: 2026-12-11
status: current
---

# Read the Disc's real playback rate over SSH (USB DAC mode, `hw_params` + frame count)

Question: "check my snowsky disc via debug mode ssh, i want to know if the current music is playing correct bitrate or not."

Short answer for this session: the Disc was in **USB DAC** mode (`src_mode=1`), fed by an external host, and whatever rate the host sent was also the rate on the disc's DAC DMA. At every sample, both sides matched: `96000`/`96000`, then `44100`/`44100`, then `48000`/`48000` within a couple of minutes, as the host changed tracks. No resampling happened on the Disc. Whether that equals the *file's* native rate depends on the host's output mode, which the Disc cannot see.

Repo `/home/moo/code/projects/diskos/diskos` at `7ef8932` (`2026-12-10T22:25:08+07:00`), the image flashed earlier the same morning. The Disc was reachable over the key-only SSH (`Host disc`, port 2222, `192.168.50.29`, DHCP had moved it from the old `.57`). `pdbg=1` was set, so Debug Mode/persistent access was on too.

Companion docs: [[diskos-usb-dac-sample-rate-48k-2026-12-01]] (why the gadget always advertises 9 rates and follows the host), [[fiio-snowsky-disc-diskos-flash-fedora]] (key SSH setup), [[diskos-persistent-debug-checkboxes]], [[pipewire-native-sample-rate-usb-dac-cosmic-volume-keys]] (the host side of the same question).

## Time estimate

About 15 minutes from first SSH to the last reading (03:02 to 03:15 WIB, device clock), of which the fixed waits were one 10 s frame-count window and one 2 s window. The reads themselves are sub-second. The Disc then dropped off Wi-Fi (`No route to host`), so the number below is the last snapshot, not a live monitor.

## 1. Confirm the mode before believing any rate

```sh
ssh disc 'cat /usr/data/diskos.conf | grep -E "src_mode|usb_audio_on"'
# src_mode=1
# usb_audio_on=0
```

`ui/srcswitch.h` maps `SRCSWITCH_MODE_USB_DAC 1`, so the Disc was a DAC for a host, not playing its own card. Cross-checks:

```sh
ssh disc 'ls /sys/kernel/config/usb_gadget; cat /sys/class/udc/*/state /sys/class/udc/*/maximum_speed'
# uac_demo
# configured
# high-speed
```

## 2. Find which PCMs are live and who owns them

```sh
ssh disc 'for f in /proc/asound/card*/pcm*/sub0/status; do echo "== $f"; cat $f; done'
# card0/pcm0p..pcm2p, pcm4p..pcm9c: closed
# card0/pcm3p/sub0/status: state: RUNNING  owner_pid: 1755
# card1/pcm0c/sub0/status: state: RUNNING  owner_pid: 1755
```

`card1/pcm0c` is the UAC2 gadget's capture side (the stream arriving from the host); `card0/pcm3p` is `DMA3 playback` (`/proc/asound/card0/pcm3p/info`), the I2S feed to the CS43131. Both owned by the same pid, which is:

```sh
ssh disc 'cat /proc/1755/cmdline | tr "\0" " "'
# mq_player
```

The clincher for "USB DAC passthrough, not local file playback" is the fd list: `mq_player` had `/dev/snd/pcmC0D3p` and `/dev/snd/pcmC1D0c` open and **no music file at all**, only the SQLite DBs. A local track keeps its file open for the whole play.

## 3. Read the negotiated format on both ends

```sh
ssh disc 'cat /proc/asound/card1/pcm0c/sub0/hw_params; cat /proc/asound/card0/pcm3p/sub0/hw_params'
```

First sample (03:05 WIB):

```
format: S32_LE
channels: 2
rate: 96000 (96000/1)
period_size: 1920
buffer_size: 7680
----
format: S32_LE
channels: 2
rate: 96000 (96000/1)
period_size: 3840
buffer_size: 7680
```

Same rate on both sides. The gadget's stored defaults are not the answer and should not be quoted as the current rate:

```sh
ssh disc 'for f in c_srate p_srate c_ssize p_ssize c_chmask p_chmask; do printf "%s=" $f; cat /sys/kernel/config/usb_gadget/uac_demo/functions/uac2.a/$f; done'
# c_srate=44100  p_srate=48000  c_ssize=4  p_ssize=2  c_chmask=3  p_chmask=3
```

`c_ssize=4` explains the `S32_LE` container: the wire format is 32-bit regardless of the source's 16/24-bit depth.

## 4. Prove the stream is real, not a stale `RUNNING`

A pointer delta over a fixed wall-clock window gives the actual frames per second:

```sh
ssh disc 'A=$(date +%s);
  H1=$(awk "/hw_ptr/{print \$3}" /proc/asound/card1/pcm0c/sub0/status);
  D1=$(awk "/hw_ptr/{print \$3}" /proc/asound/card0/pcm3p/sub0/status);
  sleep 10;
  H2=$(awk "/hw_ptr/{print \$3}" /proc/asound/card1/pcm0c/sub0/status);
  D2=$(awk "/hw_ptr/{print \$3}" /proc/asound/card0/pcm3p/sub0/status);
  B=$(date +%s);
  echo "elapsed=$((B-A))s uac_in=$((H2-H1)) dac_out=$((D2-D1))";
  echo "uac_in_hz=$(((H2-H1)/(B-A))) dac_out_hz=$(((D2-D1)/(B-A)))"'
# elapsed=10s uac_in=441485 dac_out=437472
# uac_in_hz=44148 dac_out_hz=43747
```

At that moment `hw_params` said `44100` on both ends, so the measured throughput is 44.1 kHz within measurement error. One trap: a 2 s window rounded badly here (the earlier attempt showed 42,336 and 4,414 "Hz" because the shell's elapsed time was not the 2 s it looked like). Use 10 s or more, and print the elapsed seconds.

## 5. See the rate follow the host, track by track

The kernel logs a uevent every time the packet size implies a new rate:

```sh
ssh disc 'dmesg | grep "uac sample rate"'
```

History from this boot (uptime seconds, `[   ]`):

```
[  234] 44100     [  288] 192000    [  513] 44100
[  538] 48000     [  565] 96000     [  804] 44100
[  811] 192000    [  950] 44100     [  972] 44100
[  992] 48000     [  993] 48000     [ 1004] 44100
[ 1273] 48000
```

That pattern (44.1 for CD-rate, 48, 96, 192 for hi-res, switching within a second) is the host opening each track at its own rate, and the Disc following. It is also the practical proof of the mechanism in [[diskos-usb-dac-sample-rate-48k-2026-12-01]]: `SET_CUR` is ignored, the rate comes from the packet size.

## 6. Optional: look at the screen

There is no on-screen rate indicator in this theme (the captured home screen was just the clock). The framebuffer capture still works:

```sh
ssh disc 'cat /sys/class/graphics/fb0/pan'                    # 0,0
ssh disc 'dd if=/dev/fb0 bs=518400 count=1 2>/dev/null' > fb.raw
python3 -c "from PIL import Image; Image.frombytes('RGBA',(360,360),open('fb.raw','rb').read()).transpose(Image.ROTATE_180).convert('RGB').save('disc.png')"
```

Gotcha: do not put `cat pan` in the same redirect as the `dd`; that adds 4 bytes of `0,0\n` at the front and shifts the whole image (seen as garbage colours, no error).

## What the answer actually means

- The Disc side is transparent: input rate == DAC rate at every sample (96/96, 44.1/44.1, 48/48). No resample stage is in the path.
- "Correct bitrate" cannot be judged from the Disc alone in USB DAC mode. The Disc sees decoded PCM. If the host's output mode resamples (shared-mode Windows, PipeWire default sink rate, most Android stacks), the Disc faithfully plays the resampled rate. The observed 44.1/48/96/192 switching says this host was opening per track natively.
- The wire rate at 48 kHz / 32-bit / stereo is 3.072 Mbit/s; at 44.1 kHz it is 2.8224 Mbit/s. That is container width, not the source codec's bitrate (MP3 128/320 kbps, FLAC, etc. are not visible here).

## Not verified

- Which host was feeding it. It was not this Fedora box: `lsusb` had no `2972:0158`/`0525` gadget. The Disc cannot identify its USB host, so the host's output mode and the source files' native rates were not checked.
- Source bit depth. The UAC container is always `S32_LE`; whether the host sent 16- or 24-bit samples is not visible on the Disc.
- Long-run drift or underrun behaviour. The Disc dropped off Wi-Fi right after the last read (`No route to host`), so no long capture was taken.
- DSD or any non-PCM format; `format 0` and `S32_LE` throughout.
- Digital volume/EQ are separate from rate: `dac_volume=70` and `eq_slot=11` were set, so the samples are not bit-identical to the host's stream even though the rate is.

## References

No web sources were used; the web search tool returned an error in this session. Everything above came from the live Disc and the kernel-source analysis already recorded in [[diskos-usb-dac-sample-rate-48k-2026-12-01]] (`usb_audio_00.c`, `afunc_setup`, `u_audio_iso_complete`).

## Related

- [[diskos-usb-dac-sample-rate-48k-2026-12-01]] — why the device has no rate setting and follows the host
- [[fiio-snowsky-disc-diskos-flash-fedora]] — key-only SSH and Debug Mode
- [[diskos-persistent-debug-checkboxes]] — `pdbg`, the `src_mode`/`wifi_on` boot path
- [[pipewire-native-sample-rate-usb-dac-cosmic-volume-keys]] — host-side rate switching on Fedora
- [[diskos-usb-dac-app-stream-rate-pcm-dsd-volume]] — the USB DAC event/rate display work
