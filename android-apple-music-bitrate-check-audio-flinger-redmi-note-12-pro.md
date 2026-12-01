---
type: investigation
tags: [android, apple-music, audioflinger, bitrate, lossless, hi-res, redmi-note-12-pro, ruby, adb, dumpsys, bit-perfect, root, magisk, hidl, xiaomi, snowsky-disc, usb-hal, mtk, uac2]
created: 2026-11-26
last_verified: 2026-12-01
status: current
---

# Is Apple Music on Android playing the right bitrate? (Redmi Note 12 Pro 5G, adb)

Question: the phone is attached over adb, Apple Music is playing. Is the app decoding and feeding the **correct native sample rate** (lossless / hi-res), or is it falling back to AAC 256 and/or resampling internally?

Answer, measured: **the app is correct, the phone's output path is not.** Apple Music opens an `AudioTrack` at the source rate (44100 Hz for a CD-rate track, 192000 Hz for a 24/192 track, same app version, same session), but every track lands in a 48 kHz `MIXER` thread (`AudioOut_15`, HAL `PCM_32_BIT`, `AUDIO_DEVICE_OUT_WIRED_HEADPHONE`), so 192 kHz is resampled down to 48 kHz before the internal DAC. `BitPerfect` is `false` on the track row.

Follow-ups answered below: why `BitPerfect` is false even with a USB DAC, which open-source players call the Android 14 API, whether the missing port is a Xiaomi-wide problem, and whether rooting can enable it (short answer: no, not for Apple Music).

A third case was measured later the same day: the FiiO Snowsky DISC in USB DAC mode. There AudioFlinger really did run at 192 kHz, yet the phone's USB HAL opened the device at 48 kHz and the DISC saw only 48000 on the wire. That is a different failure from the jack case, and it is the one that matters for the DISC question (see the DISC section below and [[diskos-usb-dac-sample-rate-48k-2026-12-01]]).

## Time estimate

About 10 minutes of hands-on work, plus two passive waits that are measured here: 45 s and 90 s of network sampling, and 3 x 4 s audio_flinger polls. Roughly 1 of those 10 minutes went to fighting a flapping USB cable (see Gotchas). The 2026-12-01 follow-up (USB re-check plus the bit-perfect, Xiaomi and root research) added about an hour of desk work and 15 minutes on the device.

## Device state

```bash
adb devices -l
adb shell 'getprop ro.product.model; getprop ro.build.version.release; getprop ro.build.version.sdk'
adb shell 'dumpsys package com.apple.android.music | grep -E "versionName|versionCode"'
adb shell 'pm list packages -U | grep apple'
```

| Item | Value |
|---|---|
| Device | `22101316G`, codename `ruby` (Redmi Note 12 Pro 5G), MTK |
| Android | 14 (SDK 34), MIUI/HyperOS |
| Apple Music | `com.apple.android.music` 7.0.3 (versionCode 1626), uid **10953** |
| Playback | Apple Music PID 31742, MEDIA_SESSION `PLAYING` |
| Output | 3.5 mm jack, `AUDIO_DEVICE_OUT_WIRED_HEADPHONE` |
| Root | none (`su` not present), so `/proc/<pid>/maps` and app data are unreadable |

Track under test: Surfaces, *Sunday Best* / "Where the Light Is" (album is badged **Hi-Res Lossless** and **Dolby Atmos** in the app). The same song was first seen at 44.1 kHz, then at 192 kHz after the quality setting was raised, which makes it a clean before/after on one file.

## The commands that actually answer the question

```bash
# what does the app hand to AudioFlinger right now
adb shell 'dumpsys media.audio_flinger' | awk '/^Output thread/{th=$0} /Tracks of which/{print th; getline; getline; print "   "$0}'

# full dump, keep it for the thread header (sample rate, HAL format, device)
adb shell 'dumpsys media.audio_flinger' > flinger.txt

# what the app claims to be playing
adb shell 'dumpsys media_session' | grep -A15 com.apple.android.music
```

Track-row columns are, in order: `Type Id Active Client(PID) Session PortId S Flags Format ChnMask SRate ST Usg CT Gdb LdB RdB VSdB Server FrmCnt FrmRdy F Underruns Flushed BitPerfect Latency`.

## Evidence

### 44.1 kHz state (10:10), same song

```
Output thread ..., name AudioOut_15, tid 1821, type 0 (MIXER):
  Sample rate: 48000 Hz
  HAL format: 0x3 (AUDIO_FORMAT_PCM_32_BIT)
  Output devices: 0x8 (AUDIO_DEVICE_OUT_WIRED_HEADPHONE)
  1 Tracks of which 1 are active
           2278    yes  31742   10129    2329 A  0x000 00000005 00000003  44100  3   1  0  -19 ...  false  354.44
```

### 192 kHz state (10:12, held for three 4 s polls)

```
           2281    yes  31742   10081    2332 A  0x000 00000005 00000003 192000  3   1  0  -23 ...  false  397.74
           2281    yes  31742   10081    2332 A  0x000 00000005 00000003 192000  ...  false  396.98
           2281    yes  31742   10081    2332 A  0x000 00000005 00000003 192000  ...  false  397.27
```

Field readout:

| Field | Value | Meaning |
|---|---|---|
| `Client` | 31742 | matches `pidof com.apple.android.music`, so the track is Apple Music's, not a system sound |
| `Format` | `00000005` | `AUDIO_FORMAT_PCM_FLOAT` (0x3 is `PCM_32_BIT`, 0x5 is float, 0x6 is `PCM_24_BIT_PACKED`) |
| `SRate` | `44100` then `192000` | the app follows the source rate, no fixed internal resample |
| `Chn mask` | `00000003` | stereo |
| `F Underruns` | `0` | not glitching |
| `BitPerfect` | `false` | the framework flags this track as non-bit-perfect |

### Where the 192 kHz actually goes

The only active output thread is a 48 kHz `MIXER` (`AudioOut_15`) on the wired headphone device. AudioFlinger resamples any track whose rate differs from the mixer thread rate, so 192 kHz is converted to 48 kHz before the HAL. There is no direct/offload thread at 192 kHz for it to escape to; the 96 kHz threads in the dump are historical/standby (they belonged to a USB headset that was unplugged earlier).

HAL format on the output is `PCM_32_BIT`, so 24-bit depth survives the trip, the sample rate does not.

## Ruling out "it's just AAC 256"

AAC in Apple Music tops out at 44.1/48 kHz, so a 192000 Hz `AudioTrack` cannot be an AAC decode. It proves the hi-res lossless tier is active and the app is not downsampling, at least on the client side.

Network volume is useless for confirming this on a downloaded song: wifi `rx_bytes` measured **120,747 B in 90 s (1.3 KB/s)** on the 44.1 k track and **61,091 B in 45 s (~10 kbps)** on the 192 k one. Both were offline files, so the stream bitrate is not observable from traffic. If you need to measure an online stream, read `/proc/net/dev` (`wlan0` rx) before and after a 60-90 s window; per-uid numbers are not available without root.

Also ruled out: `dumpsys media.codec` on this build prints `Can't find service: media.codec`, and `dumpsys media.metrics` holds **zero** `mime=audio` records for uid 10953 (only `video/hevc` for the animated artwork), so Apple Music decodes audio in its own native stack rather than through Java `MediaCodec`. There is no codec-name trail to read; the sample rate on the AudioTrack is the strongest available signal.

### Decoder evidence from the app's own native stack (2026-12-01 re-check)

An earlier version of this note said there is no codec trail to read. That is true for `MediaCodec`, but Apple Music's own native renderer logs the ALAC header, which is stronger evidence than the `AudioTrack` rate alone:

```bash
adb -s 192.168.50.3:5555 logcat -d | grep -iE "SVAudioRendererNative|audioTrackData"
```

```
D SVAudioRendererNative: ALAC Decoder output format: FormatID:1819304813 SampleRate:192000 BitsPerChannel:24 ChannelsPerFrame:2 FramesPerPacket: 1 BytesPerFrame:6 BytesPerPacket: 6 FormatFlags: 12 Reserved: 0
D AudioTrack: [audioTrackData][fine] 30s(...) : pid 23389 uid 10953 sessionId 18377 sr 192000 ch 2 fmt 5  mMaxAmplitude 32756
```

Readout that session (same track, Surfaces *Sunday Best* / *Where the Light Is*, jack connected):

| Layer | Value | Source |
|---|---|---|
| ALAC decode | 192000 Hz, 24-bit, 2 ch | `SVAudioRendererNative` |
| App `AudioTrack` | `sr 192000 ch 2 fmt 5` (float), session 18377, pid 23389 | `logcat` + `dumpsys media.audio_flinger` |
| Mixer thread `AudioOut_15` | `Sample rate: 48000 Hz`, `HAL format: 0x3 (PCM_32_BIT)`, `Output devices: 0x8 (WIRED_HEADPHONE)` | `dumpsys media.audio_flinger` |
| Wired Headphones port 4064 | `sampling rates: 44100, 48000` | `dumpsys media.audio_policy` |
| Track row | `SRate 192000`, `BitPerfect false` | `dumpsys media.audio_flinger` |

This confirms both the lossless tier (24/192 ALAC, not AAC 256) and the 4:1 resample on the jack. One extra wrinkle visible on this build: the output thread's effect chain carries **MiSound** (`5b8e36a5-...`) and **Dolby DAP** (`9d4921da-...`) on session 0, so the jack path is not only resampled but also processed by the vendor sound effects. The `AudioOut_15` dump also shows `No FastMixer` and `AUDIO_OUTPUT_FLAG_DEEP_BUFFER`, i.e. a plain mixer thread, not a direct/offload path.

Reproduce:

```bash
adb -s 192.168.50.3:5555 shell "dumpsys media.audio_flinger" > af.txt
grep -nE "Standby: no|Sample rate:|HAL format:|Output devices:" af.txt
adb -s 192.168.50.3:5555 shell "dumpsys media.audio_policy" | grep -A2 "Wired Headphones"
adb -s 192.168.50.3:5555 logcat -d | grep -iE "SVAudioRendererNative"
```

Why `BitPerfect` is false, and what that does not mean:

```bash
adb -s 192.168.50.3:5555 shell "dumpsys media.audio_policy | grep -ci 'bit-perfect'"   # 0
adb -s 192.168.50.3:5555 shell "dumpsys media.audio_policy | grep -A1 'Preferred mixer audio configuration:'"  # empty
```

- `BitPerfect` in the track table is a routing flag, not a quality score. It is true only when AudioFlinger sent the track through a **bit-perfect mix port** (`AUDIO_OUTPUT_FLAG_BIT_PERFECT`), which the app must opt into with `AudioMixerAttributes` / `MIXER_BEHAVIOR_BIT_PERFECT` (Android 14 API).
- Bit-perfect mode means no mixing, no volume adjustment and no effects: the PCM goes to the HAL as-is. Those are exactly the three things this jack path does (4:1 resample, about -19 dB software gain at the current volume index, MiSound + Dolby DAP).
- AOSP only defines the feature for **USB** devices, and even there the vendor has to add the flag. On stock this phone's policy contains zero `bit-perfect` strings, so no port can set the flag, jack or USB. A root policy overlay can add the string, but the HIDL HAL has no bit-perfect path (see "Can root enable it?" below).
- Apple Music never calls `setPreferredMixerAttributes`, so it would read `false` even on a device that had the port.

So `false` is the expected value here, not a second defect. The separate, measured problem is the 192 -> 48 kHz resample.

### What other people report (2026-12-01 research)

This is a known pattern, not something specific to this phone or to the JA11:

- **AOSP**: preferred mixer attributes are mandatory for USB audio on Android 14, but the bit-perfect attribute is optional and only exists in the AIDL HAL. Vendors must add `AUDIO_OUTPUT_FLAG_BIT_PERFECT` to a dynamic mix port, and only USB devices may use it.
- **Bit-Perfect Audio Detector** (open-source app, Android 14+): "having Android 14 is not enough: the manufacturer must enable it in the phone's audio configuration, and the music app must request it." Its verdict comes from `AudioManager.getSupportedMixerAttributes(dac)` containing `MIXER_BEHAVIOR_BIT_PERFECT`.
- **namida issue #1281** (Samsung A55, One UI 8): Poweramp claimed bit-perfect, but `audio_flinger` showed `BitPerfect false` with volume applied. The maintainer's reply: "a real bit-perfect track shows `BitPerfect true` on its own bit-perfect output ... your ROM doesn't offer Android's bit-perfect mode".
- **Apple Community**: an open feature request asking Apple to use the Android 14 API for USB DACs in Apple Music. Not implemented as of this check.

Device checks for this phone:

```bash
adb shell "dumpsys media.audio_policy | grep -ci bit-perfect"        # 0
adb shell "dumpsys media.audio_policy | grep 'hifi_playback'"        # 0x0000 (AUDIO_OUTPUT_FLAG_NONE)
adb shell pm path com.apple.android.music                            # base.apk
adb pull <base.apk> am.apk && unzip -o -q am.apk 'classes*.dex' -d amdex
grep -a -c setPreferredMixerAttributes amdex/*.dex                   # 0 in all four dex files
```

On stock, two independent gates fail: the ROM exposes no bit-perfect port, and Apple Music never requests one. Either one alone is enough to keep the flag false.

### Open-source players that call the bit-perfect API (checked 2026-12-01)

GitHub code search for `setPreferredMixerAttributes` (the only way to turn the flag on) finds these among the maintained open-source players:

| App | Repo | License | Notes |
|---|---|---|---|
| Shuttle2 | [timusus/Shuttle2](https://github.com/timusus/Shuttle2) | Apache-2.0 | local files plus Jellyfin/Emby/Plex/Navidrome; its own doc comment admits the track is 16-bit PCM, so 24-bit files are truncated |
| Booming Music | [mardous/BoomingMusic](https://github.com/mardous/BoomingMusic) | GPL-3.0 | checks `getSupportedMixerAttributes` and calls `setPreferredMixerAttributes` |
| PixelPlayer OSS | [PixelPlayerHQ/PixelPlayerOSS](https://github.com/PixelPlayerHQ/PixelPlayerOSS) | GPL-3.0 | offline player, on F-Droid |
| Rhythm | [cromaguy/Rhythm](https://github.com/cromaguy/Rhythm) | GPL-3.0 | local library |
| ArchiveTune | [rukamori/ArchiveTune](https://github.com/rukamori/ArchiveTune) | GPL-3.0 | local files plus YouTube Music |
| Mornye | [mornyeapp/Mornye](https://github.com/mornyeapp/Mornye) | LGPL-3.0 | Flutter plus Rust |
| BitChord | [kushagrasinghx/BitChord](https://github.com/kushagrasinghx/BitChord) | GPL-3.0 | YouTube Music client, advertises "bit-perfect USB exclusive output" |

Source-available but not OSI open source: **Namida** ([namidaco/namida](https://github.com/namidaco/namida), custom EULA). It supports the Android 14 API *and* has its own USB direct path that works on any Android version.

Not supported: **Auxio** still has [issue #1210](https://github.com/OxygenCobalt/Auxio/issues/1210) open (feature request, as of 2026-10-20).

Important for this phone: on stock, all the API-based apps above will report "not supported" or fall back to the normal mixer, because `grep -ci bit-perfect` in its policy is 0. Only an app that drives the USB DAC itself can reach bit-perfect here: Namida's USB direct access, UAPP, or Poweramp's USB direct mode.

### Is the missing port a known Xiaomi problem? (checked 2026-12-01)

Yes, as far as the available crowd data goes, and the cause is visible in the HAL.

The Bit-Perfect Audio Detector site publishes its anonymous reports at `https://bitperfectaudiodetector.com/data/reports.json`. Snapshot of 69 reports on 2026-12-01:

- **11 Xiaomi / Redmi / POCO entries, Android 14 through 17, all 11 `bitPerfect: false`**: Xiaomi 17, 11T, Mi 9T Pro, 13 Pro, 15T Pro, 18 Pro, POCO X6 Pro, X7 Pro, X8 Pro Max, Redmi 15 4G, Redmi Note 9 Pro.
- Across every brand only **Google (5)** and **OnePlus (1)** have `confirmed` entries; Samsung (11), Motorola (13), Nothing (4), vivo (4), OPPO (2) and Xiaomi (11) are all `no`.

So it is a Xiaomi-wide pattern in that dataset, not a defect of this unit. The dataset is self-selected and small, so treat it as strong evidence rather than a census.

Cause on this device:

```bash
adb shell lshal | grep audio
# android.hardware.audio@7.0::IDevicesFactory/default     <- HIDL, not AIDL
adb shell grep -E '<module name=' /vendor/etc/audio_policy_configuration.xml
# <module name="primary" halVersion="3.0">
adb shell getprop ro.vendor.audio.hifi   # false
```

AOSP states the bit-perfect attribute "is optional and is supported only in the AIDL implementation of the Audio HAL". This phone runs the HIDL 7.0 audio HAL, so on stock the port does not exist. Xiaomi kept HIDL on this MTK platform; a fix would require a ROM that migrates the audio HAL to AIDL.

### Can root enable it? (checked 2026-12-01)

No, not on its own, and for Apple Music not even with a policy edit. Three separate things have to be true.

**1. A USB-routable port with the flag.** This is the only part root can change. A Magisk overlay can add `AUDIO_OUTPUT_FLAG_BIT_PERFECT` to the dynamic `hifi_playback` mix port (or to `usb_device output` in `usb_audio_policy_configuration.xml`). The framework side can carry it: the phone's own `/system/lib64/libaudiohal@7.0.so` contains the string `AUDIO_OUTPUT_FLAG_BIT_PERFECT`, so `DeviceHalHidl` will not reject it during flag conversion.

```bash
adb -s 192.168.50.3:5555 pull /system/lib64/libaudiohal@7.0.so /tmp/libaudiohal70.so
strings /tmp/libaudiohal70.so | grep -c AUDIO_OUTPUT_FLAG_BIT_PERFECT   # 1
```

What the MediaTek HIDL HAL does with the extra flag is undefined. It has no bit-perfect code path (AOSP only defines one for AIDL), so the realistic outcomes are: the flag is silently ignored (the detector then reports a false "yes" while the DSP still processes the stream), the output fails to open (no sound), or, by luck, it opens untouched.

**2. The app must request it.** `setPreferredMixerAttributes` is per-app. Apple Music's dex has 0 references to it (checked), so a policy edit alone changes nothing for Apple Music. Root would need an LSPosed hook that calls the API inside Apple Music's process, or a patched and re-signed APK, which breaks Apple's signature checks and DRM.

**3. The HAL must honour it.** Not applicable here: HIDL 7.0 has no bit-perfect contract.

What root *does* fix is the part that was audibly wrong: the software volume (`G db -25`) and the effects. With root you can force the media stream to index 15, turn off MiSound and Dolby, and keep the mixer at the source rate (the JA11 already opens at 192 kHz), giving rate-matched, unity-gain output. That is transparent in practice but still not reported as `BitPerfect`, because the flag describes the API route, not the signal.

A custom ROM does not help either: on MediaTek, LineageOS and similar reuse the vendor HIDL audio HAL, so the port stays absent unless the ROM ships a new AIDL HAL.

## Verdict

| Layer | Rate | Correct? |
|---|---|---|
| Apple's stream / app decode | 192 kHz (44.1 kHz on the other track) | yes, native rate |
| App's `AudioTrack` | 192000 Hz, float, stereo | yes |
| AudioFlinger mixer thread (3.5 mm) | 48000 Hz | resampled |
| 3.5 mm DAC | 48 kHz, 32-bit | not the source rate |
| AudioFlinger mixer thread (JA11 USB) | 192000 Hz on 2026-12-01 (96000 Hz on 2026-11-26) | rate-matched in the later run |
| JA11 DAC | 192 kHz / 32-bit on 2026-12-01 | the source rate, unchanged |
| AudioFlinger thread (DISC USB) | 192000 Hz | correct, but not what the wire carried |
| DISC gadget capture | 48000 Hz, S32_LE | resampled inside the vendor HAL |

So "is it playing the correct bitrate" splits in two: the app is delivering the right stream at the right rate; the phone then resamples it, 4:1 on the jack. Over USB the result depends on the phone's HAL, not only on the dongle's advertised rates: the first JA11 run capped at 96 kHz and resampled 2:1, the 2026-12-01 run opened at 192 kHz and passed the rate through, and the DISC, which advertises 192 kHz as well, was still opened at 48 kHz. Even when the rate is right the flag stays false, because true bit-perfect needs `AUDIO_OUTPUT_FLAG_BIT_PERFECT`, which stock MIUI did not expose on the sibling Redmi 10 test either (see [[android-apple-music-usb-dac-bit-perfect-redmi-10-selene]]).

## With a USB DAC attached (FiiO JadeAudio JA11, 2026-11-26 session)

Plugging the dongle in changes the ceiling, not the behaviour. The app keeps requesting the source rate; in that session Android opened a 96 kHz output thread for the USB device instead of the 48 kHz jack thread. The 2026-12-01 re-check below shows the same dongle at 192 kHz.

```
Output thread ..., name AudioOut_1A5, tid 6098, type 0 (MIXER):
  Sample rate: 96000 Hz
  HAL frame count: 4096
  HAL format: 0x3 (AUDIO_FORMAT_PCM_32_BIT)
  HAL buffer size: 32768 bytes
  Output devices: 0x4000000 (AUDIO_DEVICE_OUT_USB_HEADSET)
  Timestamp stats: ... localSR(95999.8, ...)
  2 Tracks of which 1 are active
           2289    yes  31742   10081    2343 A  0x000 00000005 00000003 192000 ... false  381.52
```

- Same 24/192 track, same app: `AudioTrack` **192000 Hz** -> mixer thread **96000 Hz** -> DAC. The resample is now 2:1 instead of the jack's 4:1.
- `localSR(95999.8)` in the timestamp stats is the HAL clock measured at ~96 kHz, so the 96 kHz is real and steady, not just a declared rate.
- `BitPerfect` is still `false`, and there is no bit-perfect port anywhere in the policy: the USB routes are `Mix; Sink: "USB Headset Out"` fed by `primary output`, `deep_buffer`, `fast`, `hifi_playback` (a MIUI mix port with `AUDIO_OUTPUT_FLAG_NONE`), so it is a normal mixer, not a direct path.

Why 96 kHz and not 192: the phone's USB audio HAL advertises this dongle with a hard ceiling of **44100, 48000, 88200, 96000** in `dumpsys media.audio_policy`, even though the JA11 is sold as 384 kHz/32-bit. `dumpsys usb` identifies it as `FIIO / JadeAudio JA11`, port `USB Headset Out`, `card=1;device=0`.

Rate fidelity spot-checks while switching tracks with the DAC attached (all `Client 31742`):

| Track | AudioTrack rate | Format | Note |
|---|---|---|---|
| Dua Lipa, "Break My Heart" | 48000 | PCM float | a genuine 48 k master, the app did not force 48 k |
| SHE IS SUMMER, "CALL ME IN YOUR SUMMER" | 44100 | **PCM 16-bit** | 16-bit content, 44.1 k passed through untouched |
| Surfaces, "Where the Light Is" | 192000 | PCM float | hi-res, capped to 96 k by the USB HAL |

So the app is rate-faithful on both outputs; the loss happens in the phone's HAL.

### 2026-12-01: the same JA11 now opens at 192 kHz

Plugged in again, the dongle is advertised with `sampling rates: 44100, 48000, 88200, 96000, 176400, 192000` (port 4080, `card=1;device=0`), and Android opened the USB output thread at the full source rate:

```
Output thread AudioOut_555: Sample rate 192000 Hz, HAL PCM_32_BIT,
  Output devices 0x4000000 (USB_HEADSET), AudioStreamOut flags 0 (NONE),
  localSR(191987), 0 Effect Chains
Track 3763 (pid 23389): SRate 192000, Format float, G db -25, BitPerfect false
```

So in this state there is **no resampling at all**: 24/192 ALAC -> 192 kHz mixer -> PCM_32 -> JA11. The 96 kHz ceiling recorded on 2026-11-26 was not reproducible; it was probably tied to the dongle's firmware state at the time (V2.1 was reflashed on 2026-11-30).

`BitPerfect` is still `false`, for the same structural reasons as the jack: the policy has no bit-perfect port (`grep -ci 'bit-perfect'` = 0, preferred mixer configuration empty) and Apple Music does not call `setPreferredMixerAttributes`. On top of that the software volume is at index 7 of 15, about -25 dB of gain, so samples are scaled in the mixer. At index 15 the gain is 0 dB and the float -> int32 conversion is transparent for 24-bit data, but the flag stays false because it reports the API route, not the signal.

### 2026-12-01, evening: the Snowsky DISC is opened at 48 kHz

Same phone, same app version, same 24/192 track, with the FiiO Snowsky DISC in USB DAC mode instead of the JA11. The app and AudioFlinger behave exactly as they did with the dongle. The wire does not.

| Layer | Measured | Source |
|---|---|---|
| ALAC decode | 192000 Hz, 24-bit, stereo | `SVAudioRendererNative` |
| App `AudioTrack` | `sr 192000 ch 2 fmt 5` | `logcat` |
| MTK HiFi start | `samplerate = 192000 HifiState = 0` | `AudioPolicyManagerCustomImpl` |
| AudioFlinger thread | `AudioOut_5FD`, 192000 Hz, `USB_HEADSET`, `localSR(192000)` | `dumpsys media.audio_flinger` |
| MTK USB HAL open | `sample_rate 48000`, `flag 8`, `mDevice = 0x4000000` | `AudioALSAPlaybackHandlerMixer` |
| DISC UAC2 capture | `S32_LE`, 2 ch, **48000**, buffer 3840 | `/proc/asound/FIIOUAC2Gadget/pcm0c/sub0/hw_params` |
| DISC DAC out (`pcmC0D3p`) | `S32_LE`, **48000** | `/proc/asound/card0/pcm3p/sub0/hw_params` |

The DISC's own log agrees with the wire, not with the framework:

```
dmesg: GET_CUR SAM_FREQ 48000, SET_CUR SAM_FREQ 48000 (repeated)
       no 192000 request at any point
UAC_SRATE ==== UAC_SRATE=48000        (player uevent, every stream start)
hw_ptr: 72201648 -> advancing ~48096 frames/s
```

So three different rates coexist in one playback: 192 kHz in the app and the mixer thread, 48 kHz in the ALSA stream, and 48 kHz in the DISC. That combination is impossible in stock AOSP: `PlaybackThread::readOutputParameters_l()` does `mSampleRate = mOutput->getAudioProperties().sample_rate`, so the thread rate is the HAL stream rate by construction. A thread that reports 192 kHz while its ALSA stream runs at 48 kHz means the vendor HAL is reporting one rate upward and driving another, with software SRC in between.

#### How the rate is chosen: the AOSP 14 chain

| Layer | Decides? | What it decides |
|---|---|---|
| `UsbAlsaManager` / `UsbAlsaDevice` (Java) | no | only reports `card=N;device=M` present |
| AudioPolicyManager | **candidate rate** | USB ports are declared *dynamic* (no profile in `usb_audio_policy_configuration.xml`), so `pickAudioProfile()` chooses from the HAL-fetched list |
| USB HAL `adev_open_output_stream()` | **final ALSA rate** | honours the request only if it is in the profile, otherwise substitutes the profile default |
| AudioFlinger mixer thread | no | copies the HAL rate, resamples every track whose rate differs |
| `snd-usb-audio` | no | issues `SET_CUR SAM_FREQ` only when the host rate differs from `GET_CUR` |

Three facts narrow the DISC case down:

- **The HAL never asked for 192 kHz.** `set_sample_rate_v2v3()` in `sound/usb/clock.c` reads `GET_CUR` and writes `SET_CUR` only on a mismatch; the DISC's dmesg shows 48000 for both, so the rate was chosen inside the phone, not requested by the device.
- **Advertisement is not the discriminator.** The DISC offers nine discrete rates from 32000 to 384000, 192000 included, and its OUT endpoint (1023-byte max packet) can carry 192 kHz/32-bit stereo with room to spare. The JA11, on the same phone and app, opened at 192 kHz. Two devices that both advertise 192 kHz got different rates.
- **Stock AOSP would have defaulted to 96000, not 48000.** `std_sample_rates[]` is `{96000, 88200, 192000, ...}` and `profile_get_default_sample_rate()` returns its first entry. The 48 kHz pin is therefore MTK's choice, not AOSP's rate table. This is a different mechanism from the "96 kHz lock" that `usb-samplerate-unlocker` patches.

What is **not** proven is why MTK picked 48000 for this particular device. The tidy theory (the HAL copies the device's current `GET_CUR` clock) does not survive contact with the evidence: after a DISC reboot the clock read 44100 at enumeration and the host still streamed 48000. The choice is internal to the closed HAL, and settling it needs either an attach-time log from `AudioALSAPlaybackHandlerUsb` (not printed on this build) or the clock-warm test below.

#### What would actually change it

1. **Root, then force the HAL's default rate.** `mtk-usb-rate-order` rewrites the 13-entry `std_sample_rates[]` in `/vendor/lib{,64}/libalsautils.so` so 192000 sits first, and `profile_get_default_sample_rate()` then returns 192000. `USB_SampleRate_Changer` rewrites the audio policy XML and reloads audioserver (`--usb-only` mode exists); `Auto Samplerate Changer` packages the same approach as a Magisk/KernelSU module and reports Apple Music tested at 44.1/48/96/192. All three need root; this phone has no `su`, so bootloader unlock comes first. The patch changes the default for every USB device, and MTK's offload path has a separate 96 kHz lock that `usb-samplerate-unlocker` addresses. Whether the DISC then opens at 192 kHz is unproven: the JA11 shows the HAL *can* do 192 kHz, not that it will for the DISC.
2. **Warm the DISC's clock, then reattach it.** The DISC follows whatever the host streams (a Linux PC already drove it at 96000), and the JA11's 192 kHz state plausibly came from earlier use. The test: play a 192 kHz stream to the DISC from a PC, unplug, replug into the phone, then read `hw_params` and `dmesg` on the DISC. If the HAL opens at 192000, the lever is the device's current clock and no root is needed. If it still opens at 48000, the pin is in the policy/HAL and only root can move it. Not run yet; it needs two cable moves.
3. **Non-solutions.** The Android 14 bit-perfect API needs an AIDL HAL and an app that calls `setPreferredMixerAttributes` (this ROM is HIDL 7.0; Apple Music has zero hits). A third-party USB-direct player cannot play Apple Music's DRM content. A DISC-side setting does not exist: the DISC already advertises 192 kHz and simply follows the host, so there is nothing to raise on that end ([[diskos-usb-dac-sample-rate-48k-2026-12-01]]).
4. **A different host.** An iPhone 15 or later (USB-C) or a USB-C iPad is reported to drive a UAC2 DAC at the track's rate automatically, including the DISC: the iOS Music app switches the device's rate per song. Community reports say Lightning iPhones are capped at 48 kHz for plain PCM unless the Lightning to USB 3 Camera Adapter is used. The DISC's own local playback handles files at full rate, but it cannot run Apple Music.

## Gotchas

- **The USB cable kept dropping.** Kernel log: `usb 1-4: USB disconnect` then `device descriptor read/64, error -110` on a loop, every few seconds. `adb devices` would show the device, then lose it mid-command. Workaround that made the session usable: `adb tcpip 5555` then `adb connect <phone-ip>:5555`, and run everything against `192.168.50.3:5555`. Wireless debugging was already enabled on the phone.
- **`/sys/class/net/wlan0/statistics/rx_bytes` is permission denied for the shell user** on this build. `/proc/net/dev` is readable and carries the same rx counter.
- **`dumpsys netstats detail` is useless for minute-scale measurement**: buckets are `bucketDuration=7200` (2 h).
- **No root**: `su` absent, `/proc/31742/maps` denied, so the app's loaded decoder libs can't be listed and its settings XML can't be read. The quality setting was confirmed indirectly (the 44.1 -> 192 switch) and by the in-app album badges.
- **Apple Music is a Media3/media-session app but not a MediaCodec audio client**, so all the usual "grep logcat for `c2.*alac.decoder`" recipes give nothing on this app.

## What was not verified

- Bit depth. The track is `PCM_FLOAT`; float cannot tell 16 from 24 bit. 192 kHz only exists in Apple's lossless tier (which is 24-bit), so 24/192 is the safe inference, not a direct read.
- Whether the 44.1 kHz track was ALAC 16/44.1 or AAC 256. Same song at 44.1 kHz before the setting change, but with no codec trail and an offline file, both look identical to `audio_flinger`.
- The resampler quality. Android's mixer resampler is not bit-perfect, but how audible the 192 -> 48 conversion is was not measured, and no listening test was done.
- Whether a policy overlay that adds `AUDIO_OUTPUT_FLAG_BIT_PERFECT` actually yields a clean stream on this HIDL HAL. The phone is not rooted, so this was not tested. Based on the code, the framework would accept it; the vendor HAL behaviour is unknown.
- Why MTK's USB HAL chose 48000 for the DISC while choosing 192000 for the JA11. The device-clock theory is contradicted by the DISC's own boot-time `GET_CUR` of 44100, and the HAL prints no attach-time rate decision on this build.
- Whether warming the DISC's clock to 192 kHz before attach changes the HAL's choice, and whether a rooted rate-table patch would survive MTK's offload path for this device. Both are proposed tests, not results.

## References

- [Preferred mixer attributes on USB devices (AOSP)](https://source.android.com/docs/core/audio/preferred-mixer-attr), mandatory for USB on Android 14; `AUDIO_OUTPUT_FLAG_BIT_PERFECT` optional, AIDL HAL only, USB only.
- [Improve audio playback (Android Developers)](https://developer.android.com/media/platform/improve-audio-playback), `MIXER_BEHAVIOR_BIT_PERFECT` means no mixing, volume adjustment or effects.
- [AudioMixerAttributes API reference](https://developer.android.com/reference/android/media/AudioMixerAttributes), `MIXER_BEHAVIOR_BIT_PERFECT = 1`.
- [Bit-Perfect Audio Detector (branches78)](https://github.com/branches78/Bit-Perfect-Audio-Detector), manufacturer + app must both opt in; detection via `getSupportedMixerAttributes`.
- [namida issue #1281: Can't enable bit perfect mode on Android 14+](https://github.com/namidaco/namida/issues/1281), same symptom on a Samsung A55; `BitPerfect false` even when a player claims otherwise.
- [Lossless USB audio support in Apple Music (Apple Community)](https://discussions.apple.com/thread/255445496), open request for Apple to adopt the Android 14 bit-perfect API.
- [Bit perfect Android? (r/AppleMusic)](https://www.reddit.com/r/AppleMusic/comments/16uq1yq/bit_perfect_android/)
- [Android 14 supports bit-perfect USB audio (Audio Science Review)](https://www.audiosciencereview.com/forum/index.php?threads/android-14-supports-bit-perfect-usb-audio.44675/)
- [About lossless audio in Apple Music (Apple Support, updated 2026-11-12)](https://support.apple.com/en-us/HT212183), Android section confirms lossless is supported with a wired connection and that rates above 48 kHz may need an external DAC.
- [AOSP `audio-base.h` format enum](https://android.googlesource.com/platform/system/media/+/refs/heads/main/audio/include/system/audio-base.h) — `AUDIO_FORMAT_PCM_FLOAT = 0x5`, `AUDIO_FORMAT_PCM_32_BIT = 0x3`.

- [Shuttle2](https://github.com/timusus/Shuttle2) and [BitPerfectOutput.kt](https://github.com/timusus/Shuttle2/blob/main/android/playback/src/main/java/com/simplecityapps/playback/BitPerfectOutput.kt) (Apache-2.0, 16-bit output caveat in its own comment).
- [BoomingMusic](https://github.com/mardous/BoomingMusic) (GPL-3.0, `getSupportedMixerAttributes` + `setPreferredMixerAttributes`).
- [PixelPlayer OSS](https://github.com/PixelPlayerHQ/PixelPlayerOSS) (GPL-3.0), [Rhythm](https://github.com/cromaguy/Rhythm) (GPL-3.0), [ArchiveTune](https://github.com/rukamori/ArchiveTune) (GPL-3.0), [Mornye](https://github.com/mornyeapp/Mornye) (LGPL-3.0), [BitChord](https://github.com/kushagrasinghx/BitChord) (GPL-3.0).
- [Namida](https://github.com/namidaco/namida) (custom EULA, source-available) and its [playback docs](https://docs.namida.app/features/playback/) (Bit-perfect and USB direct access sections).
- [Auxio issue #1210](https://github.com/OxygenCobalt/Auxio/issues/1210) (bit-perfect request still open).
- [Bit-Perfect Audio Detector crowd reports](https://bitperfectaudiodetector.com/data/reports.json) (fetched 2026-12-01: 11/11 Xiaomi no, Google and OnePlus the only confirmed).
- [AIDL Audio HAL (AOSP)](https://source.android.com/docs/core/audio/aidl-implement) (bit-perfect only in the AIDL HAL implementation).
- [BitPerfect DAC Magisk module (varunpilankar)](https://github.com/varunpilankar/BitPerfect-DAC), root module that pins the USB mixer rate; its README explicitly says it does not make apps request Android's bit-perfect mode and does not guarantee bit-perfect output.
- [AOSP `IOProfile::refreshMixerBehaviors` / `AudioPolicyManager`](https://github.com/omnirom/android_frameworks_av/blob/master/services/audiopolicy/common/managerdefinitions/src/IOProfile.cpp), a mix port only gets `AUDIO_MIXER_BEHAVIOR_BIT_PERFECT` if its flags contain `AUDIO_OUTPUT_FLAG_BIT_PERFECT`, independent of HAL type.
- [HIDL `AudioOutputFlag` enum](https://github.com/LineageOS/android_hardware_interfaces/blob/lineage-21.0/audio/common/6.0/types.hal), no `BIT_PERFECT` value (the enum stops at `INCALL_MUSIC = 0x10000`).
- [Poweramp: No Resample / Bit Perfect Mode guide](https://forum.powerampapp.com/topic/31368-no-resamplebit-perfect-mode-guide/), bit-perfect via Poweramp's own USB path on a Xiaomi POCO, not the Android flag.
- [Open-source bit-perfect USB Audio driver for Android (Head-Fi)](https://www.head-fi.org/threads/open-source-bit-perfect-usb-audio-driver-for-android-%E2%80%94-v0-1-0-released.980278/), UAC2 driver over usbdevfs, bypasses AudioFlinger entirely.
- [AOSP `audio_hal.c` (USB HAL rate resolution)](https://android.googlesource.com/platform/hardware/libhardware/+/refs/heads/android14-release/modules/usbaudio/audio_hal.c), requested rate honoured only if in the profile, otherwise replaced by the profile default.
- [AOSP `alsa_device_profile.c`](https://android.googlesource.com/platform/system/media/+/refs/heads/android14-release/alsa_utils/alsa_device_profile.c), `std_sample_rates[]` order and `profile_get_default_sample_rate()`.
- [AOSP `Threads.cpp`](https://android.googlesource.com/platform/frameworks/av/+/refs/heads/android14-release/services/audioflinger/Threads.cpp), `mSampleRate = mOutput->getAudioProperties().sample_rate`.
- [AOSP `AudioPolicyManager.cpp`](https://android.googlesource.com/platform/frameworks/av/+/refs/heads/android14-release/services/audiopolicy/managerdefault/AudioPolicyManager.cpp), dynamic-profile `pickAudioProfile()` at USB attach.
- [AOSP `usb_audio_policy_configuration.xml`](https://android.googlesource.com/platform/frameworks/av/+/refs/heads/android14-release/services/audiopolicy/config/usb_audio_policy_configuration.xml), USB mix ports carry no profiles.
- [Linux `sound/usb/clock.c` (v6.1.60)](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/plain/sound/usb/clock.c?h=v6.1.60), `GET_CUR` read and `SET_CUR` write only on a mismatch.
- [yzyhk904/USB_SampleRate_Changer](https://github.com/yzyhk904/USB_SampleRate_Changer), root script that rewrites the audio policy and reloads audioserver.
- [yzyhk904/usb-samplerate-unlocker](https://github.com/yzyhk904/usb-samplerate-unlocker), the `std_sample_rates[]` patch and MTK 96 kHz offload lock.
- [ArupEn1/Auto-Samplerate-Changer-Android](https://github.com/ArupEn1/Auto-Samplerate-Changer-Android), Magisk/KernelSU module with Apple Music rate reports.
- [iPhone 15/16/17 USB-C PCM sample rate (Steve Hoffman forum)](https://forums.stevehoffman.tv/threads/iphone-15-17-usbc-pcm-sample-rate.1233732/), Lightning PCM capped at 48 kHz, USB 3 Camera Adapter needed above it.
- [BitPerfect for iOS support page](https://www.bitperfect.pro/support/), third-party MusicKit player claiming 24/192 to USB-C DACs without resampling, which shows the iOS stack permits it.

Related: [[android-apple-music-usb-dac-bit-perfect-redmi-10-selene]], [[mediatek-usb-audio-hal-mt6768-reverse-engineering]], [[diskos-usb-dac-sample-rate-48k-2026-12-01]], [[redmi-note-12-pro-hyperos-duplicate-storage-folders-2026-11-19]], [[bitchord-android-usb-exclusive-mode-uac-driver]].
