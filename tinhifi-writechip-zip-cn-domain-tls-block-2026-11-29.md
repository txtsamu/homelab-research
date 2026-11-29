---
type: troubleshooting
tags: [tinhifi, ueeshop, cloudflare, tls-handshake, curl, mirror, download, dac-firmware, kt02h20, fedora]
created: 2026-11-29
last_verified: 2026-11-29
status: current
---

# `tinhifi.cn` file download fails with TLS alert 40 — fetch from `tinhifi.com` instead

## Symptom

The user asked to download `https://tinhifi.cn/u_file/2406/14/file/writechip.zip`
(the TINHIFI DAC firmware/QE flashing tool from their
[DAC Custom EQ page](https://tinhifi.com/pages/eq)). Every client on this Fedora
workstation failed at the **TLS handshake**, before any HTTP request was sent:

```
$ curl -sSL -o writechip.zip https://tinhifi.cn/u_file/2406/14/file/writechip.zip
curl: (35) TLS connect error: error:0A000410:SSL routines::ssl/tls alert handshake failure
HTTP 000 size=0 time=0.0087s
```

So the problem was not the file, not Cloudflare-the-company, and not a missing
User-Agent header (a header cannot matter, the handshake dies first).

## What was ruled out

| Probe | Result | Conclusion |
|---|---|---|
| `openssl s_client -connect tinhifi.cn:443 -servername tinhifi.cn` | `SSL alert number 40`, 7 bytes read, no certificate returned | server-side rejection, not a local trust-store problem |
| same with `-tls1_2` | identical alert 40 | not a TLS-version negotiation issue |
| `curl --resolve tinhifi.cn:443:104.18.9.146` (second CF edge IP) | identical alert 40 | not one bad anycast node |
| `curl https://www.cloudflare.com` | HTTP 200 | Cloudflare in general is reachable from this host |
| `wget` (GnuTLS path) | `Handshake error` | not an OpenSSL-specific bug |
| `/usr/local/bin/curl_chrome116` (BoringSSL, Chrome 116 ClientHello) | `SSLV3_ALERT_HANDSHAKE_FAILURE` | **not** TLS-fingerprint blocking; a real browser would hit the same wall |
| `http://tinhifi.cn/...` | 301 redirect to the `https://` URL | no plain-HTTP escape hatch |
| `dig +short AAAA tinhifi.cn` | empty | no IPv6 path to try |
| local proxy ports (`7890`, `1080`, `80808`, `3128`, ...) | none open; only a `tun0` IPv6 tunnel, and `ip route get 104.18.8.146` went via LAN `br0` | no local proxy to sidestep with |
| third-party fetch proxies (`api.codetabs.com/v1/proxy`, `api.allorigins.win/raw`) | **HTTP 522** for both the zip *and* the site homepage | origin behind Cloudflare is flaky/down for everyone, seen from a different network too |
| `archive.org/wayback/available?url=tinhifi.cn/...` | `"archived_snapshots": {}` | never archived, no Wayback copy |

Takeaway: `tinhifi.cn` rejects this source IP (or this region) at the TLS layer,
and the origin looks unhealthy from other networks as well. Not fixable from the
client side.

## The fix: same store, the `.com` domain

`tinhifi.cn` and `tinhifi.com` are two domains on the **same ueeshop account**
(same `UPAR/UPAR372` template assets), so `/u_file/...` paths exist on both, and
the same physical file is also reachable straight off the ueeshop CDN.

```
$ curl -sSIL https://tinhifi.com/u_file/2406/14/file/writechip.zip
HTTP/2 200
content-type: application/zip
content-length: 22500965

$ curl -sSIL https://ueeshop.ly200-cdn.com/u_file/UPAR/UPAR372/2406/14/file/writechip.zip
HTTP/2 200
content-type: application/zip
content-length: 22500965
```

(the bare `ueeshop.ly200-cdn.com/u_file/2406/14/file/writechip.zip` returns 404;
the `UPAR/UPAR372/` account prefix is required)

Working download command, one line:

```
cd "/home/moo/Documents/Default Project" && curl -sSL -A "Mozilla/5.0" -o writechip.zip "https://tinhifi.com/u_file/2406/14/file/writechip.zip" -w "HTTP %{http_code} size=%{size_download} time=%{time_total}s\n"
```

## Verification

```
$ curl ... -w "HTTP %{http_code} size=%{size_download} time=%{time_total}s\n"
HTTP 200 size=22500965 time=0.241936s

$ ls -lh writechip.zip
-rw-r--r--. 1 moo moo 22M Nov 29 18:34 writechip.zip

$ sha256sum writechip.zip
a681153a968976cc02b943be5f0b3914845c3a7edecc6beb55d43bb3ee7ce157  writechip.zip

$ unzip -t writechip.zip | tail -1
No errors detected in compressed data of writechip.zip.

$ unzip -l writechip.zip | tail -2
---------                     -------
 47368583                     32 files
```

Contents (32 files, 47 MB uncompressed) confirm it is the TINHIFI DAC flasher:

```
KT_USB_APP.exe                   22.2 MB   flashing app
KT02H20_1.0.17.ini                      26   chip config
KT02H20_TINHIFI.bin                 62.8 KB   TINHIFI firmware image
writechip/KT_BOOT_TOOL_1.0.58.exe   23.7 MB   bootloader tool
writechip/ktRES/{devcon,driver}.exe, readme.pdf   USB driver install helpers
writechip/Log/*log.txt              vendor's own historical run logs
```

Useful payload if you only want the firmware image on Linux (skip the `.exe`s):

```
$ unzip -o writechip.zip KT02H20_TINHIFI.bin KT02H20_1.0.17.ini
$ sha256sum KT02H20_TINHIFI.bin
9aca008fbc8a7faf9925002d4f65340b0820147cec55b2b4020de979d89e0bc9  KT02H20_TINHIFI.bin
$ wc -c KT02H20_TINHIFI.bin
62784 KT02H20_TINHIFI.bin
$ cat KT02H20_1.0.17.ini
[KT_CONFIG]
CustomVID=0
```

That is the TINHIFI-flavoured `KT02H20` image, the same "no 31B2 descriptor at
`0x116C`" build described in [[kt02h20-generic-31b2-1052-crossflash-ja11-v21-2026-11-27]],
and it can be written from Linux with `ktflash` instead of `KT_USB_APP.exe`.

## Gotchas

- `file writechip.zip` reports **`data`, not `Zip archive data`** even though
  `unzip -t` passes cleanly. The archive is fine; don't "repair" it.
- It is a **Windows-only** toolchain (`KT_USB_APP.exe`, `KT_BOOT_TOOL_*.exe`,
  `devcon.exe`). On Linux you need a Windows VM / Wine with USB passthrough for
  the chip to enumerate; the driver installers are Windows `.exe` too.
- The vendor keeps its own `writechip/Log/` run logs in the zip (Oct–Dec 2023
  timestamps). Harmless, but it means the zip is not deterministic and `sha256`
  will only match this exact upload.
- `curl_chrome116` being on PATH made the fingerprint test cheap. It is worth
  keeping around: any site that behaves differently for curl vs. Chrome gets
  settled in one command.
- Cloudflare **520/522** through a third-party proxy is a useful cross-check:
  it distinguishes "my IP is blocked" from "the origin itself is sick" without
  needing a VPN.

## Time estimate

Total wall clock: **about 3 minutes** (11:32 → 11:34 local).

| Step | Time | Basis |
|---|---|---|
| failing downloads + TLS/openssl/browser-fingerprint probes | ~45 s | measured, each probe < 2 s |
| proxy + Wayback cross-checks | ~30 s | measured, two 20–45 s timeouts partially overlapped |
| reading the `tinhifi.com/pages/eq` page to find the mirror | ~10 s | measured, 216 KB page |
| `tinhifi.com` HEAD probes for four URL variants | ~5 s | measured |
| actual 22 MB download | **0.24 s** | measured (CDN edge cache) |

No long-running steps; nothing to schedule.

## Not verified

- Whether `tinhifi.cn` is blocked only from this ISP/region or globally. Only two
  networks were tested (this host, and the codetabs/allorigins egresses), and
  those two gave *different* failure modes (TLS alert vs. 522), which suggests
  both an edge-level block here and a separate origin problem.
- Whether the `.com` mirror is officially blessed or merely a side effect of the
  shared ueeshop account. It serves byte-identical size and a clean zip, and
  `tinhifi.com/pages/eq` is the page the vendor itself publishes, so the content
  provenance is the vendor's.

## References

- [TINHIFI DAC Custom EQ page](https://tinhifi.com/pages/eq) — vendor page that links the `tinhifi.cn` zip ("Latest released chips Download: writechip")
- [TINHIFI official store](https://tinhifi.com/) — the `.com` mirror domain
- [archive.org Wayback availability API](http://archive.org/wayback/available?url=tinhifi.cn/u_file/2406/14/file/writechip.zip) — confirmed no archived copy

Related notes: [[kt02h20-generic-31b2-1052-crossflash-ja11-v21-2026-11-27]],
[[ktflash-rust-toolkit-linux-kt02h20-reflash-2026-11-26]],
[[fiio-ja11-stuck-bootloader-recover-wrong-firmware-2026-11-27]]
