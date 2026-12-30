---
type: how-to
tags: [skp, e-tpp, ruang-gtk, kemendikdasmen, jakarta, browse, verification, kinerja]
created: 2026-12-30
last_verified: 2026-12-30
status: current
---

# Verify 2026 SKP status in e-TPP Jakarta against the Ruang GTK guide

## Overview

A 2026 teacher SKP was checked in e-TPP DKI Jakarta after following the guide at `https://s.id/PengelolaanKinerjaRGTK`. The important finding: that guide is for **Ruang GTK** (`guru.kemendikdasmen.go.id`), not e-TPP. The guide never mentions e-TPP.

- e-TPP is the DKI Jakarta local performance/TPP system. Its 2026 SKP menu has 4 RHK Utama (Tugas Pokok), Lampiran SKP, quarterly realisasi, and separate Penilaian Perilaku.
- Ruang GTK is the Kemendikdasmen Pengelolaan Kinerja platform. The guide requires Pelaksanaan Tugas Pokok, Praktik Kinerja, Pengembangan Kompetensi, and Perilaku Kerja, then principal approval, then the teacher clicks "Sepakati dan Kirim".
- e-TPP approval does not prove Ruang GTK is complete, and the reverse is also true.

## Time estimate

Total check: about 25-30 minutes (estimate; not precisely timed). Measured or short steps:

- Downloading the 110-page guide PDF: a few seconds (24.3 MB).
- `pdftotext` extraction: under 1 second (3,655 lines).
- e-TPP page checks: a few seconds per page; browser interaction was the bulk of the time.
- No single command took over a minute. Ruang GTK login handoff took under a minute but was not completed.

## Workspace setup

```bash
mkdir -p /home/moo/code/projects/SKP
cd /home/moo/code/projects/SKP
```

The workspace was set as the session directory with `tools.opencode.session.move`. Output files:

- `panduan-guru-satdik-pemerintah.pdf`
- `panduan-guru-satdik-pemerintah.txt`
- `verification-report.md`
- `etpp-skp-2026-status.jpeg`
- `etpp-tw1-belum-isi.jpeg`

## Step 1: Open the guide microsite and identify the correct guide

Opened `https://s.id/PengelolaanKinerjaRGTK` with browse. The page lists:

- Kepmendikdasmen 271/O/2025
- Several "Panduan Substansi & Teknis" links
- For a guru ASN at a government school, the relevant one is **Pengelolaan Kinerja Guru ASN di Satdik Pemerintah** (Google Drive file id `1PkZpQExFey2_g5IiPVvR2waiLeUz8UrY`).

Download the PDF directly:

```bash
curl -sL "https://drive.google.com/uc?export=download&id=1PkZpQExFey2_g5IiPVvR2waiLeUz8UrY" \
  -o /home/moo/code/projects/SKP/panduan-guru-satdik-pemerintah.pdf
file /home/moo/code/projects/SKP/panduan-guru-satdik-pemerintah.pdf
pdftotext -layout /home/moo/code/projects/SKP/panduan-guru-satdik-pemerintah.pdf \
  /home/moo/code/projects/SKP/panduan-guru-satdik-pemerintah.txt
wc -l /home/moo/code/projects/SKP/panduan-guru-satdik-pemerintah.txt
```

Result: PDF version 1.4, 110 pages, 24.3 MB; extracted text is 3,655 lines. The document is version 12 May 2026.

Useful searches in the extracted text:

```bash
grep -n -i "ruang gtk\|kemendikdasmen\|etpp\|e-kinerja\|sinkro" \
  /home/moo/code/projects/SKP/panduan-guru-satdik-pemerintah.txt
grep -n "BAB III\|Tahap Perencanaan\|Praktik Kinerja\|Pengembangan Kompetensi" \
  /home/moo/code/projects/SKP/panduan-guru-satdik-pemerintah.txt
```

## Step 2: Verify what the guide requires

From BAB II and BAB III of the guide:

- SKP planning has three RHK variables: Pelaksanaan Tugas Pokok, Praktik Kinerja, Pengembangan Kompetensi, plus Perilaku Kerja as part of the SKP.
- Praktik Kinerja: choose 1 of 8 indicators, then complete Diskusi Persiapan, Observasi Praktik Kinerja with the principal, Rencana Tindak Lanjut, and Refleksi Tindak Lanjut. It cannot be finished by the teacher alone.
- Pengembangan Kompetensi: choose 1 indicator, perform the activity, write a reflection in Ruang GTK.
- Perilaku Kerja: 7 BerAKHLAK aspects with expectations.
- Planning flow: teacher clicks `Ajukan Perencanaan` and `Konfirmasi`; principal clicks `Setujui Perencanaan`; teacher then clicks `Sepakati dan Kirim` and confirms.
- SKP establishment deadline: 31 January of the current year.
- Platform table 3.1 names Ruang GTK for planning, implementation, and assessment. e-Kinerja BKN receives data flow. e-TPP is not mentioned.

## Step 3: Verify e-TPP status with browse

Opened `https://etpp.jakarta.go.id/` (HTTPS initially returned `ERR_CONNECTION_CLOSED`; navigating to `http://etpp.jakarta.go.id/` redirected to HTTPS and worked).

The browser was already logged in. Check these pages:

1. **Manajemen Kinerja Pegawai -> Kinerja Pegawai** (`/my-kinerja`)
   - Read the status badge next to the year.
   - Check `Riwayat SKP` for approval history.
   - Open tabs: `Kelola Data Kinerja`, `Lampiran SKP`, `Lihat Data Kinerja`, `Realisasi Data Kinerja`.

   In this check for 2026:
   - SKP status: **Disetujui**. Riwayat SKP showed approval on 27 July 2026. This is after the guide's 31 January deadline.
   - All 4 RHK Utama indicators: **Tervalidasi**.
   - Pejabat Penilai: **Telah sesuai**.
   - Lampiran SKP: 6 text entries (Dukungan Sumber Daya 3, Skema Pertanggung Jawaban 1, Konsekuensi 2).
   - `Rencana Hasil Kerja Tambahan` was empty.

2. **Realisasi Data Kinerja** (`/my-kinerja` tab)
   - Filter by Triwulan and status: `Tidak ada realisasi` (none), `Belum isi realisasi` (N/A), `Sudah isi realisasi` (A/I), `Sudah divalidasi` (V).
   - Triwulan 1 + N/A returned 4 target outputs: Program Semester TW 1, RPP Per Triwulan TW 1, Daftar Hadir Peserta Didik Bulanan TW 1, Himpunan Bahan Ajar / Media Pembelajaran TW 1. All had Realisasi `-`.
   - Triwulan 4 + A/I returned 7 target outputs. All had Realisasi `1 Dokumen` but Validasi `-`. Validation must come from the Pejabat Penilai.
   - The page showed the input window for Triwulan 4: 18 December 2026 to 5 January 2027.
   - `Jadwal Kelola Rencana Aksi` showed "Jadwal Saat Ini sedang ditutup", so plan typos cannot be edited directly without reopening or help from the Pejabat Penilai.
   - `Lihat` detail for TW 4 RHK 1 showed an uploaded file `realisasi_indikator_dan_renaksi_skp_tw_2026.pdf` (98.8 KB).

3. **Data-quality issues found in the SKP**
   - `Menyusun Dokumen Himpunan Bahan Ajar / Media Pembelajaran` had KK/output `Daftar Hadir Peserta Didik Bulanan` (copy-paste mismatch).
   - `Menyusun Laporan Sumatif Akhir Semester` had KK `Tersusunnya Laporan Program` (incomplete wording).
   - `Menyusun Laporan Program Tindak Lanjut Hasil Pembelajaran Akhir Semester` had TW 4 output `Laporan Sumatif Akhir Semester...` (wrong output copied).
   - Typos: `Llaporan menjadi guru wali`, `Dokumen pendukung lainnnya`, `makan akan diprioritaskan`.
   - `Rencana Hasil Kerja Tambahan` was empty.

4. **Dialog Kinerja** (`/dialog-kinerja/kelola`)
   - December 2026 showed Total Dialog 0, Dialog berhasil diinput 0, Dialog belum input 0.
   - `Cek Capaian Kinerja` (`/input/cek-capaian-kinerja`) showed `Dialog Kinerja (5%) 0` and `Pengurang: 0%`. Confirm with the atasan whether this affects TPP.

5. **Penilaian Perilaku Saya** (`/penilaian-perilaku/lihat-hasil-penilaian-perilaku-pegawai`)
   - Rows shown: MEI, JUNI, JULI, AGUSTUS, SEPTEMBER, NOVEMBER, DESEMBER 2026.
   - **Oktober 2026 was missing.**
   - Values were "Sesuai Ekspektasi" except December "Diatas Ekspektasi".

6. **Evaluasi Kinerja** (`/evaluasi-kinerja/lihat-evaluasi-kinerja`)
   - Selecting `Tahunan` and clicking `Tampilkan` returned "Evaluasi kinerja belum tersedia". This may just mean the evaluation is not open yet.

## Step 4: Check Google Drive evidence

Using the browser's Google Drive session at `https://drive.google.com/drive/u/3/home`, search each term via the Drive search URL:

```text
https://drive.google.com/drive/u/3/search?q=SKP
https://drive.google.com/drive/u/3/search?q=Triwulan%201
https://drive.google.com/drive/u/3/search?q=Triwulan%204
https://drive.google.com/drive/u/3/search?q=Pengelolaan%20Kinerja
```

Findings:

- Search for `SKP` found a 2024 SKP PDF, not a 2026 SKP file.
- Search for `Triwulan 1` found evidence folders/files such as `TO1.2 Program Semester` and `TO1.3 Rencana Pelaksanaan Pembelajaran`.
- Search for `Triwulan 4` found folders/files for Laporan Sumatif Akhir Semester, Laporan Program Tindak Lanjut, Laporan Menjadi Guru Wali, and Laporan Pelaksanaan Tugas Tambahan.
- Therefore the missing TW 1 realisasi appears to be an e-TPP input gap, not missing evidence files.

## Step 5: Check Ruang GTK (not completed)

Opened `https://guru.kemendikdasmen.go.id/pengelolaan-kinerja/landing`, then clicked `Masuk`. The login page says: "Gunakan email belajar.id atau email aktif yang terhubung Ruang GTK."

Clicking the Google sign-in button opened a Google OAuth popup. It hit account selection and then a Google sign-in/password/verification challenge. A browse `handoff` was offered, but the sign-in did not finish. The login tab stayed on the Google challenge page.

What was not verified:

- Whether Ruang GTK has a 2026 perencanaan kinerja for this account.
- Ruang GTK status: belum diisi, diajukan, disetujui, or sudah disepakati.
- Praktik Kinerja observation progress, Pengembangan Kompetensi reflection, Perilaku Kerja assessment, and annual predicate in Ruang GTK.
- Whether e-Kinerja BKN has the 2026 data.
- Whether the 2026 SKP was agreed via `Sepakati dan Kirim` in Ruang GTK.

To finish that check, the user must sign in to Ruang GTK with the correct belajar.id or linked Google account, then inspect the `Pengelolaan Kinerja` menu.

## Fix attempt

A follow-up attempt to fix the e-TPP gaps found that the UI blocks all of them:

- Triwulan 1 `Input Realisasi` buttons are disabled for all 4 pending outputs. The `Lihat` detail modal has no edit control. The visible schedule only covers Triwulan 4 input.
- Triwulan 4 validation is a Pejabat Penilai action, not available to the account owner.
- `Kelola Data Kinerja` shows only `Lihat` buttons, with no edit, add, or delete controls, because `Jadwal Saat Ini sedang ditutup`. `Lampiran SKP` is also view-only.
- Penilaian Perilaku for October 2026 is view-only.
- Ruang GTK login still requires the user's Google password/verification.

The workspace has a ready-to-send correction request at `/home/moo/code/projects/SKP/permintaan-perbaikan-skp.md`.

## Ruang GTK follow-up

After the user confirmed the Ruang GTK login, the guru menu showed:

- Pelaksanaan Tugas Pokok: statement checkbox already checked and disabled.
- Pengembangan Kompetensi: `Dokumen Refleksi sudah dikirim ke Kepala Sekolah`.
- Praktik Kinerja: observation was complete with rating `Dilakukan Tapi Belum Efektif`, and RTL was already sent. The final `Refleksi dan Evaluasi Tindak Lanjut` form was empty (8 fields at 0/500).
- Fix: filled all 8 reflection fields (main Pilihan Belajar plus the three Ruang GTK learning modules), clicked `Kirim` then `Kumpulkan`. Result: `Pelaksanaan Praktik Kinerja selesai!` and `Berhasil kirim Refleksi dan Evaluasi Tindak Lanjut!`.
- E-Kinerja sync: clicking `Coba lagi` failed with `HTTP-Response : 405 Not Allowed err : error response from BKN service`, timestamp 31 December 2026 04:13 WIB. `https://kinerja.bkn.go.id/skp` returned 503 `SEDANG PEMELIHARAAN`. Retry after maintenance or use `Sinkro Ruang GTK` in E-Kinerja.
- The 2026 Target Perilaku update banner was informational; the indicator was not changed because observation and RTL were already complete.

The e-TPP blockers above are unchanged.

## Gotchas

- `https://etpp.jakarta.go.id/` can fail with `ERR_CONNECTION_CLOSED` on a direct HTTPS navigation; opening `http://etpp.jakarta.go.id/` redirects to HTTPS and works.
- e-TPP uses two different concepts: the SKP record (`Disetujui`) and per-quarter realisasi (`Belum isi realisasi` / `Sudah isi realisasi` / `Sudah divalidasi`). A green SKP status does not mean quarterly realisasi is complete.
- The "Realisasi Data Kinerja" table shows nothing until both the Triwulan and Status filters are chosen and `Tampilkan` is clicked.
- e-TPP's Lampiran SKP here contained narrative text entries, not uploaded files. Uploaded realisasi evidence appeared inside the `Lihat` detail modal.
- Ruang GTK and e-TPP are separate systems. Do not treat e-TPP status as proof of Ruang GTK completion.
- The guide's technical steps use Google Drive-hosted PDFs; the `s.id` page is only a microsite with links.

## References

- [Pengelolaan Kinerja Ruang GTK microsite](https://s.id/PengelolaanKinerjaRGTK)
- [Panduan Pengelolaan Kinerja Guru ASN di Satdik Pemerintah (Google Drive)](https://drive.google.com/file/d/1PkZpQExFey2_g5IiPVvR2waiLeUz8UrY/view)
- [e-TPP DKI Jakarta](https://etpp.jakarta.go.id/)
- [Ruang GTK / Pengelolaan Kinerja](https://guru.kemendikdasmen.go.id/pengelolaan-kinerja/landing)
- [Pusat Informasi ULT: Tentang Sinkro di E-Kinerja](https://pusatinformasi.ult.kemendikdasmen.go.id/hc/id/articles/40472411656217-Tentang-Sinkro-di-E-Kinerja)
- [BKD DKI e-book on integrated performance information systems](https://dokumenasn.jakarta.go.id/prd-webbkd/filemanager/userfiles/file/EBook_Panduan_Integrasi_Sistem_Informasi_Penilaian_Kinerja_Pegawai.pdf)
