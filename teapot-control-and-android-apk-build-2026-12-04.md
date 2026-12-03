---
type: how-to
tags: [teapot, self-host, cloudflare-workers, hono, d1, bun, wrangler, flutter, android, apk, iroh, rustup, android-ndk, gradle, fedora]
created: 2026-12-04
last_verified: 2026-12-04
status: current
---

# Teapot: local control plane + Teapot Android APK build

Teapot ([ManifoldSystems/teapot](https://github.com/ManifoldSystems/teapot)) is a
Tailscale-style personal mesh on iroh. It needs three pieces:

| Repo | Role |
|---|---|
| `teapot` | Rust agent (exit node + local proxy) |
| `teapot-control` | control plane, Hono on Cloudflare Workers, D1 + Durable Objects |
| `teapot-app` | Flutter Android app that turns a phone into an exit node |

This note covers two things done in one session on the Fedora workstation:
running `teapot-control` locally, and building the Android app into an APK.
Neither repo ships binaries; both are source-only by design.

## Time estimate

Measured on this box, not guessed:

| Step | Time |
|---|---|
| Clone `teapot-control`, install bun, `bun install` | ~2 min (`bun install` itself 1.5 s) |
| Local D1 migrations + first `wrangler dev` boot | ~30 s |
| Flutter SDK download (1.41 GB tarball) | 1:24 |
| Flutter 3.38.10 download (dead end) | 1:06 |
| Flutter 3.44.9 download | ~1-2 min (not timed, no progress meter) |
| Android NDK 28.2.13676358 download/install | ~2 min |
| Failed builds (3.50.1 twice, 3.38 pub solve) | 46 s + 1 s + seconds |
| First real `flutter build apk --debug` attempt (died at cargokit) | 1:42 |
| Same build after rustup + Android targets | 1:05 |
| `--split-per-abi` rebuild (warm Gradle/Rust cache) | 29 s |

Total wall clock for both parts: roughly 25 minutes, dominated by the two 1.3+ GB
Flutter downloads (the 3.38 one was wasted).

## Environment before starting

Fedora 44, kernel 7.3.6. Already present: Node 22.23.1, git 2.56.1, Java 25,
Android SDK at `~/Android/Sdk` (platforms 36/37, build-tools 35/36, NDK 27),
system cargo 1.100, `~/tools/jdk-21.0.12.1+1`. Missing: bun, Flutter, rustup,
NDK 28.2.

## Part 1 - teapot-control locally

```bash
# bun (not packaged usefully on Fedora)
curl -fsSL https://bun.sh/install | bash        # installs to ~/.bun/bin

git clone https://github.com/ManifoldSystems/teapot-control.git ~/projects/teapot-control
cd ~/projects/teapot-control
export PATH="$HOME/.bun/bin:$PATH"
bun install                                     # 1.5 s, 48 packages

# secrets: CONTROL_SECRET must be >= 32 chars, ADMIN_TOKEN is the dashboard password
umask 077
{ echo "CONTROL_SECRET=$(openssl rand -hex 32)"; \
  echo "ADMIN_TOKEN=$(openssl rand -hex 16)"; } > .dev.vars

bun run migrate:local                           # 0001..0005 apply to local D1
bun run dev --port 8787                         # http://localhost:8787
```

The local D1 lives under `.wrangler/state/v3/d1`; the placeholder
`database_id` in `wrangler.jsonc` is fine for local dev. No Cloudflare login is
needed for any of this.

Verification actually run:

```
GET  /login       -> 200
GET  /            -> 302 (redirect to /login without cookie)
POST /login token -> 302 Location: /  + Set-Cookie: teapot_admin=...; HttpOnly; Secure; SameSite=Lax
```

`Secure` on the cookie is why plain `http://` logins in a browser need
`localhost` (treated as secure) rather than a LAN IP.

Deploying to Cloudflare is the same project plus `wrangler login`,
`bunx wrangler d1 create teapot-control` (paste the id into `wrangler.jsonc` or
`wrangler.local.jsonc`), `bun run migrate:remote`, `wrangler secret put` for
both secrets, then `BASE=https://... bun run deploy`. That was **not** done here
(no Cloudflare auth on the box), so the deploy path is untested.

## Part 2 - Android APK

The app is not in the `teapot` repo. It is `ManifoldSystems/teapot-app`
(Flutter + `iroh_flutter`), version 1.1.0+2, `applicationId
com.manifoldsystems.teapot`, minSdk 24, compile/target SDK 36.

### Dead ends worth not repeating

1. **Flutter 3.50.1 (latest stable, Dart 3.14) fails on this project.**
   `Your project's Gradle version (8.14.0) is lower than Flutter's minimum
   supported version of 9.3.1.` The project pins Gradle 8.14 and AGP 8.11.1.
   Passing `--android-skip-build-dependency-validation` gets past the version
   check and then dies on a real API break:
   `'com.android.build.api.dsl.ApplicationExtension.getDefaultConfig()'`.
   Upgrading Gradle to 9.x would drag AGP/Kotlin with it, so not worth it.
2. **Flutter 3.38.10 (Dart 3.10.9) looks right from `pubspec.yaml`
   (`sdk: ^3.10.7`) but cannot resolve.** `flutter_foreground_task 11.0.3`
   requires Dart `^3.12.0`, so pub suggests 3.50.1 again.
   So the loose constraint in `pubspec.yaml` is stale; the real floor is Dart 3.12.
3. **Flutter 3.44.9 (Dart 3.12.2) is the sweet spot.** Resolves deps, and its
   Gradle requirements are satisfied by the project's Gradle 8.14 / AGP 8.11.1.

### Working recipe

```bash
# SDK: keep versions side by side under ~/tools
cd ~/tools
curl -fsL -o f.tar.xz https://storage.googleapis.com/flutter_infra_release/releases/stable/linux/flutter_linux_3.44.9-stable.tar.xz
mkdir -p flutter-3.44.9 && tar xf f.tar.xz -C flutter-3.44.9 --strip-components=1 && rm f.tar.xz

# NDK 28.2 (iroh_flutter wants r28+ for 16 KB page alignment); was on 27
export JAVA_HOME=$HOME/tools/jdk-21.0.12.1+1
~/Android/Sdk/cmdline-tools/latest/bin/sdkmanager --sdk_root=$HOME/Android/Sdk "ndk;28.2.13676358"

# rustup + Android targets: iroh_flutter builds Rust through cargokit,
# and cargokit hard-requires rustup (system Fedora cargo is not enough)
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --no-modify-path --default-toolchain stable --profile minimal
export PATH="$HOME/.cargo/bin:$PATH"
rustup target add aarch64-linux-android armv7-linux-androideabi x86_64-linux-android i686-linux-android

# build
git clone https://github.com/ManifoldSystems/teapot-app.git ~/projects/teapot-app
cd ~/projects/teapot-app
export PATH="$HOME/.cargo/bin:$HOME/tools/flutter-3.44.9/bin:$PATH"
export ANDROID_HOME=$HOME/Android/Sdk JAVA_HOME=$HOME/tools/jdk-21.0.12.1+1
flutter config --android-sdk "$ANDROID_HOME"
flutter pub get
flutter build apk --debug                 # universal: all ABIs, 145 MB
flutter build apk --debug --split-per-abi # per-ABI, arm64 slice 115 MB
cp build/app/outputs/flutter-apk/app-debug.apk            /home/moo/teapot-app-1.1.0-debug.apk
cp build/app/outputs/flutter-apk/app-arm64-v8a-debug.apk  /home/moo/teapot-app-1.1.0-debug-arm64.apk
```

Notes:

- JDK 21 is required. The box default is Java 25, which Gradle 8.14/AGP 8.11
  do not support.
- `flutter pub get` rewrites `pubspec.lock` (it reported "Changed 25
  dependencies" with 3.44.9). Do a `git checkout pubspec.lock` if you want the
  checked-in lockfile back.
- Gradle warns that `iroh_flutter` wants NDK 29.0.14206865 while the project
  pins 28.2.13676358 and the other plugins want 27. The build succeeds with
  28.2; bump to 29 only if you hit a link/runtime problem.
- Release builds are gated: `android/app/build.gradle.kts` throws unless
  `android/key.properties` plus a release keystore exist (see
  `CONTRIBUTING.md#release-signing`). So this is a debug-signed APK.

## Verification

```
$ ls -lh /home/moo/teapot-app-1.1.0-debug*.apk
-rw-r--r--. 1 moo moo 145M teapot-app-1.1.0-debug.apk
-rw-r--r--. 1 moo moo 115M teapot-app-1.1.0-debug-arm64.apk

$ sha256sum teapot-app-1.1.0-debug.apk
4c30d785ab755c6125eef7213356b7cab45f471b0b67f3b809a83971ff7deb2d

$ aapt2 dump badging ... | head -1
package: name='com.manifoldsystems.teapot' versionCode='2' versionName='1.1.0'

$ apksigner verify --print-certs ...
Signer #1 certificate DN: C=US, O=Android, CN=Android Debug

$ unzip -l ... | grep lib/.*\.so   -> arm64-v8a, armeabi-v7a, x86_64
```

## Installing on the phone

```bash
adb install -r /home/moo/teapot-app-1.1.0-debug-arm64.apk
```

Then open the app, go to Settings, set **Control URL**. New installs have no
default server, and `http://127.0.0.1:8787` only works for a control plane
running on the phone itself. For a phone on the same Wi-Fi as this workstation,
either use the workstation's LAN address (and make wrangler dev listen beyond
loopback with `--ip 0.0.0.0`), or deploy control to Cloudflare and use that
URL. A build can bake in a default with
`--dart-define=TEAPOT_CONTROL=https://teapot.example.com`.

## Gotchas

- Repo names are easy to mix up: `teapot` = Rust agent, `teapot-control` =
  Cloudflare control plane, `teapot-app` = Android/Flutter client.
- `wrangler dev` on this box auto-detects "running in an AI agent" and prints a
  Local Explorer API block; harmless.
- Flutter is pinned in practice by two things at once: the app's dependencies
  (Dart >= 3.12) and the project's Gradle/AGP pins (needs a Flutter that still
  allows Gradle 8.14). 3.44.9 satisfies both; 3.38 and 3.50 do not.
- `iroh_flutter` compiles Rust on every clean build. Budget a couple of minutes
  the first time per ABI, seconds afterwards.

## Not verified

- The APK was never installed or launched on a device; only built, badged and
  signature-checked.
- Cloudflare deployment of the control plane (no account login on this box).
- Release signing / keystore creation.
- End-to-end mesh traffic (needs two networks plus an approved device).

## References

- https://github.com/ManifoldSystems/teapot-control
- https://github.com/ManifoldSystems/teapot
- https://github.com/ManifoldSystems/teapot-app
- https://storage.googleapis.com/flutter_infra_release/releases/releases_linux.json
- https://docs.flutter.dev/release/archive
- https://github.com/flutter/flutter/blob/3.44.9/packages/flutter_tools/lib/src/android/gradle_utils.dart

Related: [[oxigram-fork-build-on-fedora-2026-11-23]], [[android-vpn-jsch-stream-order-and-ipv6-leak-2026-11-27]]
