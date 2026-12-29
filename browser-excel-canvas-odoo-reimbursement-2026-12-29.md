---
type: how-to
tags: [odoo, browse, browser-automation, sharepoint, excel-web, opencode, reimbursement]
created: 2026-12-29
last_verified: 2026-12-29
status: current
---

# Reading a canvas-rendered Excel Online sheet and filing Odoo reimbursements with browse

How to pull a per-day shift schedule out of a view-only SharePoint Excel workbook and use it to file two Odoo reimbursement records (`Transportasi WFO` and `Meal Allowance`) through the `browse` browser bridge.

## Time estimate

About 28 minutes wall clock, measured from the browse relay start (`06:58 UTC` / `13:58 WIB`) to the second Odoo save (`07:26:02 UTC` / `14:26:02 WIB`).

- Reading the 31-day December row cell by cell from the canvas sheet: roughly 15 minutes of the total (most of the session). Reading one month took 31 keypress plus formula-bar reads.
- Filing each reimbursement record once the numbers were known: under a minute each; the second record was saved at `07:26:02 UTC`, about 42 s after the first at `07:25:20 UTC`.
- Dead ends that cost time: clipboard copy attempts and one Odoo session expiry.

## Context

- Browser: Brave on the Fedora workstation, paired to `browse` 0.4.0; the OpenCode Browse extension was already installed but Brave was not running. Starting it with `DISPLAY=:1 WAYLAND_DISPLAY=wayland-1` brought the extension online.
- Target: ERP behind Microsoft SSO (`erp.btech.id`, Odoo 17 custom app `bt_personal_act`).
- Source: SharePoint Excel Online workbook shared view-only, opened in an Excel web iframe.

## 1. Read the shift schedule from Excel on the web

The workbook opens in `iframe#WacFrame_Excel_0` (origin `excel.officeapps.live.com`) inside the SharePoint tab. Key facts:

- Sheet tabs are `role=tab` inside the iframe and can be clicked by snapshot text (`Worksheet Desember`) or via `eval` in the frame.
- The grid is painted on `<canvas class="ewr-sheettable">`. There are no `role=gridcell` elements and no cell text in the DOM. `document.querySelectorAll('[role=gridcell]')` returns 0.
- Clipboard shortcuts did not work: `Shift+Space` selected the row, but `Ctrl+C` and the ribbon Copy button never updated the system clipboard (`wl-paste` kept showing the previous test text). Do not build on copy/paste.

What does work is keyboard navigation plus the formula bar. Click a cell inside the grid so `document.activeElement` becomes `gridKeyboardContentEditable_textElement`. The name box and formula bar are ordinary DOM inputs:

- Name box: `#FormulaBar-NameBox-input` (value like `G8`)
- Formula bar text: `#formulaBarTextDivId` (innerText)

Updates are asynchronous, so after every keypress poll the name box until it changes before trusting the formula bar:

```js
// eval inside frame "#WacFrame_Excel_0"
(async () => {
  const get = () => ({
    nb: document.getElementById('FormulaBar-NameBox-input').value,
    fb: document.getElementById('formulaBarTextDivId').innerText,
  });
  const t0 = Date.now();
  while (Date.now() - t0 < 5000) {
    await new Promise(r => setTimeout(r, 100));
    const g = get();
    if (g.nb !== 'OLD_CELL') { await new Promise(r => setTimeout(r, 200)); return get(); }
  }
  return get();
})()
```

Loop `tools.browse.press({ tab, key: "ArrowRight" })` and poll until the name box changes for each cell.

December sheet layout for this workbook:

| Column | Meaning |
|---|---|
| A | No |
| B | Nama |
| C | Position |
| D | Email |
| E | WhatsApp link |
| F | Work arrangement (`On-Premise`) |
| G..AK | Day 1..31 of the month (`G` = date 1, `W` = date 17, `AK` = date 31) |
| AM | Shifting count formula |
| AN | OFF count formula |
| AO | Lembur |
| AP | Normal Day |
| AQ | Overtime formula |

Cross-check the reading method against a month that already has a filed reimbursement: read the November sheet row 8 and compare with the existing Nov 2026 descriptions. It reproduced the exact lists (Shift 1: Nov 7, 8, 14, 15, 21, 22; Shift 3: Nov 2, 3, 9, 10, 16, 17, 23, 24, 30), so the column mapping is trustworthy.

## 2. Inspect the Odoo model with JSON-RPC instead of clicking through fields

From the ERP tab, same-origin `fetch('/web/dataset/call_kw', ...)` works with the browser session cookies. Model name from the network entries: `bt_personal_act.reimburse`, category model `bt_personal_act.category_reimburse`.

Useful field mapping (`fields_get` output):

| UI label | Field | Notes |
|---|---|---|
| Category | `category_id` | many2one, required |
| Descriptions | `explanation` | text, required |
| Reimburse Date | `date` | date, required |
| Reimburse Amount | `amount` | monetary, required |
| Total WFO Days | `total_wfo` | integer, shown only for WFO category |
| WFO Reimburse Amount | `amount_wfo` | computed, stored; 40,000 x `total_wfo` |
| Evidence (External URL) | `external` | text |
| Evidence | `evidence` | binary upload |
| Period | `periodic` | readonly, server-set to the month after `date` |
| Status | `status` | starts `belum_diverifikasi` ("Submission") |

Read existing records with `search_read` to copy the exact previous-month conventions. In this deployment `periodic` is the month after the reimbursement date: a record dated `2026-11-29` belongs to "December 2026", and a record dated `2026-12-29` belongs to "January 2027".

Category facts read from `category_reimburse`:

- `Transportasi WFO` (id 4): `is_wfo=true`, `amount_wfo=40000`, counts all working shifts.
- `Meal Allowance` (id 5): description "Untuk Shift 2 dan 3", limit 1,200,000; only Shift 2 and Shift 3 days count, entered manually at 40,000 per day.

## 3. Fill the two records

### Transportasi WFO

1. Open a new Reimburse form and choose `Transportasi WFO` in `Kategori`.
2. The form reduces to `Kategori`, `Keterangan`, `Jumlah Hari WFO`, `Nilai Reimburse WFO`; date and amount are hidden and computed on save.
3. Fill `#total_wfo_0` with the total working-shift days, then press `Tab` (or blur). `tools.browse.fill` alone does not trigger Odoo's onchange until blur. The onchange rewrites `#explanation_0` to `Transportasi WFO - <N> Hari` and updates `Nilai Reimburse WFO` to `N x 40.000`.
4. Overwrite `#explanation_0` with the detailed breakdown after the blur, otherwise the onchange wipes it, for example:

   ```
   Transportasi WFO - 13 Hari

   Shift 1: 3 hari (Des 6, 19, 20)
   Shift 2: 2 hari (Des 26, 27)
   Shift 3: 8 hari (Des 1, 7, 14, 15, 21, 22, 28, 29)
   ```

5. Click `Simpan secara manual`.

### Meal Allowance

1. Open a new Reimburse form and choose `Meal Allowance` in `Kategori`.
2. The form shows `Kategori`, `Keterangan`, `Bukti`, `Bukti (URL eksternal)`, `Tanggal Reimburse`, `Nilai Reimburse`; there is no day-count field and the amount is typed manually.
3. Fill the text fields directly: `#explanation_0` (Shift 2 and Shift 3 days plus `10 x 40.000=400.000`), `#external_0` with the SharePoint workbook URL, `#date_0` with `29/12/2026` (DD/MM/YYYY was accepted), `#amount_0` with `400000`. After blur the amount normalizes to `400.000,00`; the date stays `29/12/2026`.
4. Click `Simpan secara manual`.

## 4. Verify the saved records

Re-read the created IDs with `search_read` from the page. Real result from this run (ids 52929 and 52930):

```json
[
  {
    "id": 52929,
    "category_id": [4, "Transportasi WFO"],
    "date": "2026-12-29",
    "periodic": "January 2027",
    "periodic_year": "2027",
    "total_wfo": 13,
    "amount": 520000,
    "amount_wfo": 520000,
    "submission_amount": 520000,
    "status": "belum_diverifikasi",
    "evidence": false,
    "external": false
  },
  {
    "id": 52930,
    "category_id": [5, "Meal Allowance"],
    "date": "2026-12-29",
    "periodic": "January 2027",
    "periodic_year": "2027",
    "total_wfo": 0,
    "amount": 400000,
    "amount_wfo": 0,
    "submission_amount": 400000,
    "status": "belum_diverifikasi",
    "external": "https://btech18.sharepoint.com/:x:/s/sc-staff2/<short-link>"
  }
]
```

## Gotchas

- Brave was installed and paired but not running; `browse.status` reported `paired-offline`. Starting Brave from a non-graphical shell needed `DISPLAY=:1 WAYLAND_DISPLAY=wayland-1 XDG_RUNTIME_DIR=/run/user/1000`.
- The Odoo session expired once after right-click-free navigation (`Sesi Odoo Kadaluwarsa` dialog); reopening the URL redirected to `/web/login` and clicking `Login with Microsoft` restored it through SSO without re-entering credentials.
- `tools.browse.click` by group-header text on the grouped list opened a record instead of expanding the group; use JSON-RPC for reads and the form UI for writes.
- Odoo's "Kolom-kolom invalid" alert from a fresh form can stack if a form is left half-filled; reloading the list URL discards the draft cleanly. No stray records were created.
- Previous-month pattern for evidence: the WFO record had no external URL or attachment; the Meal Allowance record had the SharePoint link in `Bukti (URL eksternal)` and no binary attachment. The new records follow that pattern.

## What was not verified

- No binary evidence file was uploaded (matching the previous month's records: `evidence: false`).
- Approval/verification flow was not tested; both records remain `belum_diverifikasi` awaiting a verifier.

Related: [[odoo-payslip-bulk-download-2026-11-18]]
