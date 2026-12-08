---
type: how-to
tags: [pdf, reportlab, pypdf, form-filling, insurance]
created: 2026-12-08
last_verified: 2026-12-08
status: current
---

# Filling a non-fillable PDF form by overlay (reportlab + pypdf)

An insurer's motor-vehicle claim form arrived as a flat PDF with no AcroForm fields. Printing and scanning was not an option, so the text was drawn on top of the original pages with reportlab, then merged back with pypdf. This is the reusable recipe, including the coordinate math that actually matters and the three layout traps that cost the most time.

## Time estimate

| Step | Time |
|---|---|
| Extract text positions with `pdftohtml -xml` | under 1 s |
| Write the overlay script | 15-20 min (one pass) |
| Build + merge | about 1 s per run (`python3 fill.py`) |
| Render pages to PNG and eyeball | about 1 s per run (`pdftoppm`) |
| Layout iteration (overflow, markers, signature) | 15-25 min, 6-8 rebuild cycles |
| Total | about 40 min measured wall clock |

The build and render loop is fast, so the loop is cheap. The expensive part is deciding *where* text goes inside cells of fixed height.

## 1. Confirm there are no form fields, and map the page

```bash
pdfinfo forms.pdf
pdftohtml -xml -hidden -i forms.pdf /tmp/opencode/forms.xml
```

`pdftohtml -xml` gives every text run with `top`, `left`, `width` and `height` in a 1.5x pixel space, page height 1188 for a 792 pt letter page. That 1.5 factor is the whole game:

```text
x_pt = left / 1.5
y_pt = 792 - (top + height) / 1.5     # baseline of the printed label
```

Print the dump filtered to the region you care about instead of reading the whole XML:

```bash
python3 - <<'PY'
import re, html
for line in open('/tmp/opencode/forms.xml', encoding='utf-8'):
    if '<text ' in line:
        a = dict(re.findall(r'(\w+)="([^"]*)"', line))
        top = int(a.get('top', 0))
        if 595 <= top <= 760:
            txt = html.unescape(re.sub(r'<[^>]+>', '', line)).strip()
            print(f"top={top:>4} left={a.get('left'):>4} w={a.get('width'):>4} | {txt[:90]}")
PY
```

## 2. Draw the overlay on a matching page size

Use `letter` only if `pdfinfo` says `612 x 792 pts`. Otherwise the overlay lands offset by the page-size delta.

```python
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from reportlab.lib.colors import HexColor

c = canvas.Canvas("/tmp/opencode/overlay.pdf", pagesize=letter)
```

Value text starts just right of the printed label, not at the label's `left`. A workable rule of thumb from this form: value x = label x + label width, then nudge 2-3 pt right. Wrap long values with a width measured by `stringWidth`, because `drawString` never wraps and silently runs into the next column.

## 3. Merge overlay onto the original

pypdf 6 removed the old pattern of merging into pages that are not attached to a writer. This works:

```python
from pypdf import PdfReader, PdfWriter

over = PdfReader("/tmp/opencode/overlay.pdf")
writer = PdfWriter(clone_from="/path/to/forms.pdf")
for i, page in enumerate(writer.pages):
    page.merge_page(over.pages[i])
with open("/path/to/forms-terisi.pdf", "wb") as f:
    writer.write(f)
```

`writer = PdfWriter(); writer.add_page(orig.pages[i])` now raises `Calling PageObject.replace_contents() for pages not assigned to a writer is deprecated` and produces a broken file. Use `clone_from`.

Harmless noise: `Object count 58 exceeds defined trailer size 57` from the source PDF. It does not affect rendering.

## 4. Verify by rendering, not by trusting the script

```bash
pdftoppm -png -r 100 forms-terisi.pdf /tmp/opencode/check-page
```

Then open the PNGs. Also check the text layer:

```bash
pdftotext -layout forms-terisi.pdf - | grep -n "ISI:"
```

That grep is how leftover placeholders get caught before sending.

## Gotchas that cost time

1. **Row height, not label position, sets the wrap budget.** A row from `top=604` to `top=635` is 22.7 pt tall. Three 5.8 pt lines at 6.2 leading need 12.4 pt of baseline travel but the first baseline starts near the row top, so the third line lands under the next blue section band and gets covered. Fix: shorten the text to two lines, or drop the font. Compute the boundary with the same 1.5 factor: `y_row_bottom = 792 - 635/1.5`.
2. **Blue section headers are opaque and merge last.** Text you think is inside a white cell will disappear behind a header drawn earlier in the source page, because `merge_page` puts the overlay behind nothing; the overlay is on top, but the *header rectangle* is part of the base page, so it only hides text that falls outside the cell the header belongs to. The visible symptom is text sliced at the band edge. The real fix is fitting the text inside the cell.
3. **Signature blocks are parentheses, not lines.** A form that prints `(          )` under a dotted place/date line expects the name inside the parens. Measure the paren span in points and size the font so `stringWidth(name)` is under that span; at 6.5 pt a 38-character Indonesian name overruns and the opening paren clips the first letter. 5.2-5.6 pt fits.

## 5. Keep the original untouched

Write to a new filename (`forms-terisi.pdf`). Keep the blank `forms.pdf` on disk: it is the reference for coordinate re-checks, and a surveyor may ask for a clean copy.

## Not verified

- Whether the insurer accepts a digitally typeset form instead of a wet-ink signature on the printed sheet. The declaration clause only requires the signature, not the medium.
- Rendering in Adobe Acrobat specifically; only poppler (`pdftoppm`, `pdftotext`) and LibreOffice were used.

## References

- [pypdf PageObject.merge_page](https://pypdf.readthedocs.io/en/stable/modules/PageObject.html)
- [pypdf PdfWriter](https://pypdf.readthedocs.io/en/stable/modules/PdfWriter.html)
- [ReportLab User Guide, chapter 2: graphics and text](https://docs.reportlab.com/reportlab/userguide/ch2_graphics/)
- [poppler pdftohtml](https://poppler.freedesktop.org/)

Claim-content research (chronology wording, self-inflicted damage cover, rejection reasons) was read in-browser earlier in the session; those URLs were not captured, so they are not listed here rather than guessed.
