---
type: investigation
tags: [waydroid, apple-music, fedora, pipewire, usb-dac, anisette, fairplay, ja11, android]
created: 2026-12-04
last_verified: 2026-12-04
status: historical
---

# Apple Music bit-perfect on Waydroid (Fedora 44, JA11): reachable, then reverted

Attempted the *Apple Music Bit-Perfect Hi-Res Playback on Linux* gist on Fedora 44 with a FiiO JadeAudio JA11 USB DAC. The stack came up: Waydroid 1.6.3 with the Android 13 GAPPS image, Apple Music 4.5.0 installed natively x86_64, the gist's patched audio HAL applied, and Apple's auth endpoints reachable from inside the guest. It stopped at Apple ID **commerce** authentication, blocked by anisette. Everything was then **fully removed** at the user's request (see [Cleanup](#cleanup)).

Result: no playback was verified. Keep this note as the map of what is known, so the next attempt starts at the anisette step instead of re-running the first four hours.

## Time estimate

| Phase | Wall clock | Note |
|---|---|---|
| Package install + Waydroid init (VANILLA) | ~15 min | most of it is the OTA image download |
| Re-init to GAPPS image | ~10-15 min | second full image download |
| NDK r27d download + extract | ~5 min | 1.1 GB archive, estimate |
| Patched HAL build | ~4 min | measured, `build-audio.sh` |
| Play Store injection + sign-in | ~15 min | Google account, certification screen |
| Apple Music 7.0.3 diagnosis | ~60 min | offline banner + TLS + anisette log reading |
| 4.5.0 swap + HAL re-apply | ~20 min | measurable: 135 MB APK install is ~1-2 min once Waydroid is thawed |
| Cleanup and verification | ~10 min | measured |

Total: roughly 3.5-4.5 h of interactive work, not counting the user's own sign-in attempts. Figures without "measured" are estimates from order-of-operations, not stopwatch numbers.

## Environment

- Fedora 44, Wayland, Secure Boot on, PipeWire 1.6.12.
- Waydroid 1.6.3 from the Fedora repo (`waydroid`, `waydroid-selinux`), Android 13 (SDK 33), x86_64.
- DAC: FiiO JadeAudio JA11, USB, stereo `S32_LE`, 44.1-384 kHz. Unplugged for the whole test (a detail that only bit us at verification time).
- Apple Music source: the user's own phone (7.0.3, arm64) and then, for the swap, APKPure's 4.5.0 universal APK.

## What was installed and built

```sh
sudo dnf install waydroid waydroid-selinux bpftrace lzip sqlite
```

Fedora's build needs explicit OTA URLs, unlike the distro-agnostic instructions:

```sh
sudo waydroid init -s GAPPS -r lineage \
  -c https://ota.waydro.id/system -v https://ota.waydro.id/vendor
```

The gist's payload builds against the vendor audio HAL:

```sh
cd ~/apple-music-bitperfect/gist
bash build-audio.sh /home/moo/apple-music-bitperfect/android-ndk-r27d
bash apply-audio.sh --check      # -> "Android 13 x86-64 audio policy, ALSA and routing ABI checks passed."
```

`apply-audio.sh` probes sudo with `sudo -p ... -v`, which fails when sudoers is NOPASSWD per-command (this box). Equivalent manual apply:

```sh
waydroid session stop
sudo python3 -I audio-overlay.py --state /var/lib/waydroid apply payload --uid <APP_UID>
```

The installer writes, under `/var/lib/waydroid/overlay`:

- `vendor/lib64/hw/audio.primary.waydroid.so` (patched HAL)
- `vendor/lib/hw/audio.primary.waydroid.so`
- `vendor/etc/audio_policy_configuration.xml`
- `system/lib64/libwaydroid_native_audio.so` (LD_PRELOAD shim)
- `system/etc/init/audioserver.rc` with `setenv WAYDROID_NATIVE_AUDIO_UID <uid>`

The UID is baked into `audioserver.rc`, so **every reinstall of Apple Music needs the overlay re-applied** with the new UID. Confirmed by reading it back:

```sh
adb shell grep WAYDROID_NATIVE_AUDIO_UID /system/etc/init/audioserver.rc
```

## Finding 1: "You're Offline" is a version problem, not a network problem

Android connectivity reported the guest `VALIDATED`, DNS worked, `amp-api.music.apple.com` answered, FairPlay license sessions succeeded (`ckcLength: 1488`). The app still showed "You're Offline / Turn off Airplane mode".

Upstream Waydroid issue 1514 maps the behavior by app version: 4.7.2 works but restricts lossless on Ethernet, 4.8.0 and later show exactly this offline error because Waydroid presents an Ethernet transport. Play Store installs 7.0.3 (`versionCode 1626`), which is in the broken range.

APKPure's 4.5.0 (`versionCode 1330`, `minSdk 23`, `targetSdk 33`) is a **universal APK with native `lib/x86_64/`**, 18 `.so` per ABI, so no ARM translation sits in the audio path:

```sh
curl -L -o am450-universal.apk \
  "https://d.apkpure.com/b/APK/com.apple.android.music?versionCode=1330&nc=&sv=23"
adb install -r -g am450-universal.apk
```

4.5.0 launched straight into the license agreement, then browsed store content with no offline banner. The version pin in the gist is load-bearing.

## Finding 2: Apple Root CA - G3 is trusted by neither Fedora nor the Android image

The first instinct, "you're offline because it cannot reach Apple", was wrong but the TLS check found a real secondary bug:

```sh
adb shell curl -sS -o /dev/null -w '%{http_code} ssl=%{ssl_verify_result}\n' \
  https://gsd.apple.com/auth/container/signin     # -> 000 ssl=19
```

`gsd.apple.com` chains to **Apple Root CA - G3**, `gsa.apple.com` to the legacy **Apple Root CA**. Neither was in Fedora's bundle (`grep -ci apple /etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem` -> 0) nor in the guest's 125-entry `/system/etc/security/cacerts`.

Fingerprints were checked against Apple's published roots before trusting them:

```sh
curl -O https://www.apple.com/certificateauthority/AppleRootCA-G3.cer
openssl x509 -inform DER -in AppleRootCA-G3.cer -noout -fingerprint -sha256
# 63:34:3A:BF:...:3E:91:79  (matches the live chain's root exactly)

curl -O https://www.apple.com/appleca/AppleIncRootCertificate.cer
openssl x509 -inform DER -in AppleIncRootCertificate.cer -noout -fingerprint -sha256
# B0:B1:73:0E:...:F0:24
```

Host side:

```sh
sudo trust anchor --store AppleRootCA-G3.cer
sudo trust anchor --store AppleIncRootCertificate.cer
```

Guest side: `/system` is read-only in the container, so certs go into the host-side overlay, named by OpenSSL's old subject hash:

```sh
# hash = openssl x509 -in cert.pem -noout -subject_hash_old
sudo install -m 644 AppleRootCA-G3.pem /var/lib/waydroid/overlay/system/etc/security/cacerts/3bb9af01.0
sudo install -m 644 AppleRootCA-old.pem /var/lib/waydroid/overlay/system/etc/security/cacerts/d278c9fa.0
```

After a session restart both endpoints answered `401` (correct: unauthenticated), guest included. This is worth keeping in any future attempt; it is independent of the app version.

## Finding 3: sign-in authenticates, commerce does not, anisette returns -1

With TLS fixed, the Apple ID web flow worked end to end:

```
POST https://gsd.apple.com/auth/otp/validate  -> 200
x-apple-dsid: <present>, idms auth + hb tokens, PET token, username echoed
```

Then, one step later:

```
accounts: Starting a basic authentication.
network: The request does not support the Anisette type. type = Version 1
network: Failed to set Anisette headers. error = {"category":"ams.jni","Code":500,...}
Action [AMSIDMSAuthenticationCompleteAction] failed after 708ms: commerceAuthenticationFailed
a: anisetteRequest(-1) failed with
```

Provisioning itself answered 200 (`grandslam/MidService/startMachineProvisioning`, `.../finishMachineProvisioning`) and the app wrote `/data/data/com.apple.android.music/files/adi.pb` (627 bytes). The native OTP call (`anisetteRequest`) still returned -1, so the commerce step had no `X-Apple-I-MD` headers.

Two confounders mean this is **not** proven to be a hard blocker:

1. Those logs were captured while Play Store was replacing 4.5.0 with 7.0.3 underneath the running process. The bag request even reported `productVersion=7.0.3` for the app that was supposedly 4.5.0, which is how the swap was noticed.
2. The web container provisions ADI during the auth flow; the app's own provider had already failed 30 s earlier in the same process. A second sign-in attempt *after* provisioning existed was never tried.

The cheap next test on a fresh install: attempt sign-in twice, restarting the app in between, and confirm `adi.pb` predates the second attempt.

## Finding 4: Waydroid freezes the container and hangs adb

`lxc-freeze` fires when the Waydroid UI window goes away (`waydroid.log`: `Received transaction: 3`, then `lxc-freeze`, state `FROZEN`). Symptom looks like a hung guest: `adb shell`, `pm`, and even `sudo lxc-attach` all time out with no output.

```sh
sudo lxc-unfreeze -P /var/lib/waydroid/lxc -n waydroid
```

Also: a `waydroid session start` launched from a tool call dies with the call; run it under `setsid nohup ... &` so the session survives.

## Cleanup

Everything below was performed and verified on 2026-12-04. `status: historical` because nothing of it remains.

```sh
waydroid session stop
sudo systemctl stop waydroid-container && sudo systemctl disable waydroid-container

# host trust anchors added for Apple
sudo trust anchor --remove /etc/pki/ca-trust/source/Apple_Root_CA_-_G3.p11-kit
sudo trust anchor --remove /etc/pki/ca-trust/source/Apple_Root_CA.p11-kit
sudo update-ca-trust

# our PipeWire drop-in (10-allowed-rates.conf is the user's, untouched)
rm ~/.config/pipewire/pipewire.conf.d/99-ja11-native-rates.conf
systemctl --user restart pipewire.socket pipewire-pulse.socket

sudo rm -rf /var/lib/waydroid ~/.local/share/waydroid
rm -f ~/.local/share/applications/waydroid.*.desktop
sudo rm -rf /run/waydroid-lxc /var/lib/misc/dnsmasq.waydroid0.leases
sudo firewall-cmd --permanent --zone=trusted --remove-interface=waydroid0
sudo firewall-cmd --reload

sudo dnf remove -y waydroid waydroid-selinux bpftrace lzip sqlite
rm -rf ~/apple-music-bitperfect          # needed sudo: root-owned __pycache__ from the script run
```

Verification output after cleanup:

```
rpm -q waydroid waydroid-selinux -> package ... is not installed
ls /var/lib/waydroid -> No such file or directory
ip link show waydroid0 -> Device "waydroid0" does not exist
trust list --filter=ca-anchors | grep -ci apple -> 0
```

Notes on cleanup scope:

- `~/.local/state/wireplumber/{default-routes,default-nodes}` still contain JA11 entries (volumes, chosen profile). Those predate this session and are the user's own listening state, so they were left alone.
- The Google account was used to sign in to Play inside the guest; that state went away with the image.
- The guest's GSF Android ID was read out but **never submitted** to `google.com/android/uncertified`, so no external registration needs reverting.

## What was not verified

- Playback at any rate. The JA11 was unplugged for the whole session (`/proc/asound/cards` had no card 3), so `verify-bit-perfect.sh` never ran.
- Whether the patched HAL actually produces native-rate PCM through this GAPPS image, since no track ever played with a signed-in account.
- Whether 4.5.0's anisette path works on Waydroid at all. The failure is real but was observed under a half-swapped install.
- `set-stream-switching.sh` (Hi-Res rendition pinning) was never exercised.

## References

- [Apple Music Bit-Perfect Hi-Res Playback on Linux (gist)](https://gist.github.com/aksh1618/83915c2cd88b521f344a6498971851ec) — the overlay, HAL patches, and verifier used here.
- [waydroid/waydroid issue 1514 — Apple Music no internet](https://github.com/waydroid/waydroid/issues/1514) — version-by-version Ethernet behavior; the reason 4.5.0 is pinned.
- [willbeez/waydroid-apple-music](https://github.com/willbeez/waydroid-apple-music) — working Play-version setup on Android 13 GAPPS, plus the rooted-device warning workaround.
- [Apple PKI — root and intermediate certificates](https://www.apple.com/certificateauthority/) — where the two roots were downloaded and fingerprint-checked.
- [Apple lossless audio guide](https://support.apple.com/en-us/118295) — Hi-Res Lossless ceiling and DAC requirement.
- [Waydroid ADB guide](https://docs.waydro.id/faq/using-adb-with-waydroid) — `192.168.240.112:5555` transport and key authorization.
- [APKPure — Apple Music 4.5.0](https://apkpure.com/apple-music-app/com.apple.android.music/download/4.5.0) — universal 4.5.0 APK with x86_64 libs (`versionCode=1330`).

Related: [[wrapper-v2-apple-music-fps-podman-fedora-2026-11-18]], [[android-apple-music-bitrate-check-audio-flinger-redmi-note-12-pro]], [[redmi-note-12-pro-ruby-apple-music-192khz-jack-vs-usb-dac]], [[kt02h20-tinhifi-firmware-onto-ja11-crossflash-2026-11-29]], [[diskos-usb-dac-sample-rate-48k-2026-12-01]].
