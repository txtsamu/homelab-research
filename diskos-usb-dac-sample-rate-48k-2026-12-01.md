---
type: investigation
tags: [fiio, snowsky-disc, diskos, usb-dac, uac2, sample-rate, 48khz, 192khz, firmware, ghidra, kernel, configfs, negative-result]
created: 2026-12-01
last_verified: 2026-12-01
status: current
---

# DISC USB DAC: is there a hidden way to run above 48 kHz?

Question: does the FiiO/Snowsky DISC expose any supported or hidden lever (UI setting, settings-DB key, config file, control-protocol opcode, configfs write, firmware patch) that changes the sample rate of its USB DAC input above 48 kHz, and can any of them actually produce 192 kHz?

Short answer: **no device-side setting exists, and none is needed.** The DISC always enumerates as a UAC2 gadget that advertises nine rates from 32 kHz to 384 kHz, and then simply follows whatever rate the *host* streams. 48 kHz means the host's audio engine is sending 48 kHz. 192 kHz is reachable by changing the host's output format, not by any command to the DISC.

Analysis was done on the official **V2.57** firmware decompilation (`~/projects/diskos/firmware-decompiled`, commit `f7a9137`) plus read-only inspection of the live device over `ssh disc`. Device-side tests were limited to reads after one destructive configfs experiment went wrong (see "Hazards").

## What the device actually does

1. **The gadget is always UAC2.** `FUN_0046d240` in `decomp/mq_player/src/part002_004586cc.c:12186` builds `/sys/kernel/config/usb_gadget/uac_demo` and branches on its first argument: `1` → `uac1.a`, anything else → `uac2.a`. Both call sites pass `2`:
   - `decomp/mq_player/src/part003_004a59e0.c:40822` (`usb_func_change_handler`)
   - `decomp/mq_player/src/part003_004a59e0.c:41250` (`loop_mode_handle_thread`)

   ```c
   iVar2 = FUN_0046d240(2,0xac44);   // 0xac44 = 44100
   ```

   The `uac1` path is dead code in this firmware. Only two callers exist, and both select UAC2.

2. **The creation-time rate is 44100, and there is exactly one writer.** Inside the UAC2 branch:
   - `c_srate` ← `snprintf("%d\n", param_2)` = `"44100\n"` (`:12387`)
   - `p_srate` ← the fixed string at `DAT_006c5b0c` = `"48000\n"` (`:12396`)
   - `c_ssize` ← literal `"4\n"` (`:12384`)
   - `p_ssize` ← `DAT_006c5a04` = `"2\n"` (`:12393`)
   - `c_chmask`/`p_chmask` ← `"0x03\n"` (2 channels)

   `grep` over the whole decompiled `mq_player` shows `c_srate`/`p_srate` opened only in this function. Nothing at runtime ever writes them again, from the UI, the control protocol, or the settings DB.

3. **The gadget advertises 9 rates up to 384 kHz.** `afunc_setup` (`decomp/kernel/src/usb_audio_00.c:1666`) answers a class-IN request on selector 2 (sample frequency range) by building a 110-byte block (`__n = 0x6e`) from the kernel global `sample_rate[]`, with `cntrl_r = 9` subranges (`:1759-1776`). Reading that array from the live device with `devmem` (physical `0x6f1fe8`, kseg0 alias of `0x806f1fe8`) gives:

   ```
   32000 44100 48000 88200 96000 176400 192000 352800 384000
   ```

   So 192 kHz and 384 kHz are already offered to the host by the descriptor reply. There is no 48 kHz cap in the advertisement.

4. **The endpoint is not the cap either.** The static UAC2 OUT endpoint template at kernel `0x808c67d0` reads `07 05 01 09 FF 03 02 00`; `afunc_bind` copies interval and packet size in from `0x808c67de`/`0x808c67e0`:

   ```
   devmem 0x8c67d0 32 -> 0x09010507
   devmem 0x8c67d4 32 -> 0x000203FF     # wMaxPacketSize = 0x03FF = 1023
   devmem 0x8c67e0 32 -> 0x000103FF     # source of the bind-time patch
   ```

   192 kHz / 32-bit / stereo needs 768 bytes per millisecond, well under 1023. The endpoint can carry it.

5. **SET_CUR on the sample-frequency control is accepted and ignored.** `afunc_setup` rejects any request that is not class-IN (`(bRequestType & 0x60) != 0x20` → `-0x7a`). The direction-zero branch only validates `wIndex` and `wValue` and falls through to the length bookkeeping; it never reads the OUT data stage, never writes `c_srate`. The device learns the real rate from the stream itself: `u_audio_iso_complete` (`:531`) maps packet size to a rate (table up to `0xbb800` = 768000), stores it in `opts+0x6c`, and queues the uevent work.

6. **The uevent and the `aa1b` message are display-only.**
   - `uac2_sendevent_work` (`:1308`) emits `UAC_STATE`, `UAC_SRATE=%d`, `UAC_FORMAT=%s` via `kobject_uevent_env`.
   - `mq_player` parses `UAC_SRATE=` in `FUN_0046f7b0` (`part002_004586cc.c:13354`) into event `0x11`; the handler `FUN_004e5788` (`part003_004a59e0.c:40880`) just logs `"srate = %d, format = %d\n"`.
   - The literal `"aa1b"` sits in `mq_player` next to `on_uac_event_callback` (string block at file offset `0x2e1c3c`), i.e. the player is the sender. `mq_ui` receives it in `FUN_0041e1b0` (`part001_00403118.c:17070`), prints `UAC_SRATE_CHANGE: %d`, and calls `FUN_00475f90` (`part002_004563c8.c`), which sets an LVGL label string. The label switch keys are `0x20`→"32K", `0x30`→"48K", `0x58`→"88K", `0x60`→"96K", `0xb0`→"176K", `0xc0`→"192K", `0x160`→"352K", `0x180`→"384K", default "44K", `0`→"PCM". No configfs, ALSA, or DB write exists anywhere on that path.

7. **No UI item, no DB field, no config file.** `fw-text/usr/project/config/ui/set_menu/audio_setting.json` has 35 items including "USB DAC mode" and "USB AUDIO", but no sample-rate row. The UI binary has no rate-setting string beyond `UAC_SRATE_CHANGE`. `/usr/data/fiio/sysconfig.db` is 0 bytes on this unit.

## Why 48 kHz is the host's choice, not the DISC's

Live proof, after a clean reboot:

```
c_srate = 44100     # fresh gadget, i.e. GET_CUR answers 44100 at enumeration
p_srate = 48000
/sys/class/udc/*/state = suspended, then configured
dmesg: send_uac2_sample_change_uevent: uac2_status 1, uac sample rate 48000 format 0
/proc/asound/card1/pcm0c/sub0/hw_params:
    format: S32_LE
    channels: 2
    rate: 48000 (48000/1)
```

The host saw a device whose current-rate control read 44100, and still streamed 48000. It is not copying the device's current value; it is picking from its own configuration (48 kHz is the default for Windows shared mode, PulseAudio/PipeWire defaults, and most phone stacks). The DISC then follows the packet size it actually receives. That is the whole mechanism.

## Ranked levers

| # | Lever | Mechanism | Yields 192 kHz? | Risk | Evidence |
|---|---|---|---|---|---|
| 1 | **Host output format** (Windows: Sound → DISC → Properties → Advanced → Default Format; Linux: `pcm.*.rate`/`default-sample-rate`; macOS: Audio MIDI Setup) | Host resamples or opens the stream at the chosen rate; DISC follows packet size | **Yes**, supported | none to the device | Live `hw_params` + uevent show the device tracking host rate; FiiO's own FAQ says the displayed rate follows the host's default format |
| 2 | **Host app exclusive / bit-perfect mode** (WASAPI exclusive, ASIO, UAPP, `hw:` device) | App opens the stream at the source rate, bypassing the mixer | **Yes**, per track | none to the device | Same mechanism as #1; FiiO's E17K FAQ spells out the DS/WaveOut vs exclusive distinction |
| 3 | Kernel `sample_rate[]` patch (advertise only 176400/192000/352800/384000) | Host can only pick from the advertised subranges | Theoretically yes, by force | High: removes CD-rate support, may make the device unusable in shared mode; needs a kernel rebuild | `usb_audio_00.c:1759-1776`, live array at `0x806f1fe8` |
| 4 | Firmware patch of the creation arg (`FUN_0046d240(2, 0xac44)` → `0x2ee00`) | Changes GET_CUR before streaming | **No.** Host ignored 44100 at boot and streamed 48000 anyway | Medium (reflash, signature/OTA path) | `part003_004a59e0.c:40822`, `:41250`; boot-time observation above |
| 5 | configfs write while bound | `f_uac2_opts_c_srate_store` returns `-EBUSY` unless the bind refcount at `opts+0xa4` is 0 | **No** | **Very high: unbinding deadlocks** | `usb_audio_00.c:1549-1625`; hang reproduced, see Hazards |
| 6 | FiiO Control app / BLE opcode | Wireless control path (`fiio_link_16B_cmd_handler`) | **No** opcode exists | n/a | No rate command in the protocol; `aa1b` is device→UI display only |
| 7 | UAC1 fallback (`FUN_0046d240(1, …)`) | Would expose UAC1 descriptors | **No**, and UAC1 tops out lower | Medium | Dead branch: both callers pass `2` |
| 8 | Settings DB / config file key | A persisted rate preference read at gadget creation | **No key exists** | n/a | `audio_setting.json`, UI strings, 0-byte `sysconfig.db` |

Only rows 1 and 2 are real, supported answers. Rows 3 and 4 are the only device-side changes that do anything at all, and row 4 is proven ineffective.

### Android is the exception: rows 1 and 2 have no user-facing control

On Windows, macOS and a normal Linux desktop the host's output format is a setting, so the DISC follows it. Stock Android has no such setting: AudioPolicyManager picks one rate from the HAL's dynamic profile at USB attach, AudioFlinger copies that rate into its mixer thread and resamples every track to it, and the app only states what it wants. Measured with this DISC on the Redmi Note 12 Pro (2026-12-01, Apple Music 24/192): the app opened at 192000, AudioFlinger ran `AudioOut_5FD` at 192000, and yet the MTK USB HAL opened the device at `sample_rate 48000`, so `pcmC0D3p` and the DISC's `pcm0c` both sat at 48000 and the DISC's dmesg saw only 48000. The DISC advertised 192 kHz throughout; the phone ignored it.

On that host the only paths are root (rewrite `libalsautils.so`'s `std_sample_rates[]`, or the audio policy, and reload audioserver) or warming the DISC's clock before attach, neither of which is proven for this phone. The phone-side measurements and the exact AOSP decision chain are in [[android-apple-music-bitrate-check-audio-flinger-redmi-note-12-pro]].

## The experiment that settles 192 kHz on your hardware

It needs the host, not the DISC. Set the host's output for the DISC to 192000 Hz (Windows: Sound → Playback → DISC → Properties → Advanced → Default Format → 32 bit, 192000 Hz; or use an exclusive-mode player), then read the DISC:

```sh
ssh disc 'cat /proc/asound/card1/pcm0c/sub0/hw_params; dmesg | grep "uac sample rate" | tail -3'
```

Expected: `rate: 192000 (192000/1)` and `uac sample rate 192000`. Both are read-only checks. If `hw_params` stays at 48000 while the host claims 192 kHz, then the host is resampling before the USB link and the setting did not take.

## Hazards (learned the hard way)

Do **not** try to change the rate through configfs on a running device. Writing `""` to `.../uac_demo/UDC` starts `afunc_unbind → snd_card_free`, which blocks because `mq_player` still holds the UAC capture PCM open. Observed:

```
afunc_disable:enter#########
configfs-gadget gadget: unbind function 'uac2_func'/8581f700
afunc_unbind:enter#########
# then nothing; the shell sits in state D at wchan=snd_card_free
```

dmesg froze for 15 minutes, two shells went to `D`, the UDC went from `configured` to `powered`, and USB audio stayed dead. The only recovery was `reboot -f`; the gadget came back healthy (`c=44100 p=48000 c_ssize=4 p_ssize=2`, host re-enumerated and streamed 48000). The vendor kernel has no timeout in that teardown path, and the community mod firmware explicitly dropped its "USB DAC receive lifecycle" patch as withdrawn, which is consistent with this being a known-fragile area.

Practical consequence: the value in `c_srate` only matters before the first stream anyway, and the host ignores it, so there is nothing to gain from that write.

## Not verified

- **No direct 192 kHz capture on this unit.** The attached host is a separate machine; only 48 kHz streams were observed. The host-side test above is the missing step.
- **Analog/DAC behaviour at 192 kHz over USB.** The vendor claims 384 kHz/32-bit; local file playback presumably exercises high rates, but the USB path at 192 kHz was not measured. `c_ssize=4` (S32_LE) is what the host uses; the fixed `p_ssize=2` only affects the device→host (recording) direction.
- **Which host OS/driver is attached.** If a FiiO Windows driver is installed, its control panel may have its own rate selection.
- **Whether any host refuses the 352.8/384 kHz entries.** Untested and irrelevant to the 192 kHz goal.

## Time estimate

About 2 hours of analysis, plus a forced reboot after the configfs hang. The read-only host-side check at the end takes under a minute.

## References

- DISС product page (vendor claim): <https://www.fiio.com/disc>
- FiiO, "DISC 如何使用USB DAC功能" (only a mode switch, no rate option): <https://www.fiio.com/newsinfo/1108646.html>
- FiiO, DISC working modes explained (纯音 / USB DAC / USB AUDIO / storage): <https://cn.fiio.com/service-details/1022.html>
- FiiO, DISC FAQ index: <https://www.fiio.com/DISC_faq>
- FiiO, "Regarding the sample rate / bit depth display of the E17K" (displayed rate follows the host's default format under DS/WaveOut): <https://www.fiio.com/newsinfo/69542.html>
- FiiO JP support, DISC USB DAC usage: <https://support.fiio.jp/hc/ja/articles/58147245038617-Snowsky-DISCのUSB-DAC機能-USBサウンドカード-の使用方法について>
- FiiO forum, DISC USB DAC latency thread: <https://forum.fiio.com/note/showNoteContent.do?id=202603060312580037476>
- Community mod firmware, DISI-02 release notes (withdrawn "USB DAC receive lifecycle" patch, new USB DAC home page): <https://github.com/Luxumwww/fiio-disc-mod-firmware/releases>
- Windows "Advanced" tab instructions for USB audio format: <https://learn.microsoft.com/en-us/answers/questions/1283827/how-to-detect-prevent-windows-from-changing-my-usb>
- Same class of "stuck at 48 kHz" report on another FiiO device (KA1), for the pattern: <https://www.reddit.com/r/FiiO/comments/15zi6t2/fiio_ka1_pc_driver_only_48_khz/>

## Related

- [[diskos-usb-audio-reverse-engineering-mq-player]] — the opposite direction: DISC as USB host driving an external dongle ("USB AUDIO" mode)
- [[kt02h20-tinhifi-44100-tinyalsa-hang-2026-11-30]] — how the player negotiates rates with a downstream dongle, and another 44.1 kHz refusal
- [[diskos-firmware-re-status-2026-11-22]] — decompilation workspace and tooling
- [[android-apple-music-bitrate-check-audio-flinger-redmi-note-12-pro]] — the phone side: Apple Music at 192 kHz, AudioFlinger at 192 kHz, MTK HAL at 48 kHz
- [[mediatek-usb-audio-hal-mt6768-reverse-engineering]] — `libalsautils` rate-table order and the `mtk-usb-rate-order` patch
