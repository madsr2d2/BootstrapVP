# Figure crops are cut from Verified Figures with PyMuPDF, not taken from docling

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): there are no Figure crops. The model and the reviewer both see the whole page.

> Revised by [ADR 0017](0017-sources-are-verified-on-requirement-cards.md): a Figure not verified yet gets a provisional crop for derivation, never pinned into the clause records; it is checked on the cards of the Requirements citing it.
>
> Since [ADR 0018](0018-conversion-uses-pymupdf-alone.md) there is no docling: PyMuPDF makes both the clause records and the crops, and every crop still comes from the region found from the caption or drawn by the reviewer.

Every Figure crop the vision step sees is rendered with PyMuPDF from its Verified Figure's region: the region found from its caption and confirmed in Figure review (#4), or the box the reviewer drew. Crops are padded by 4 pt and rendered at 220 dpi, which puts the smallest Figure labels (10 pt) at about 30 px. A Figure that is not verified gets no crop. The vision step loads crops through one function, which refuses the lot if any Figure is unverified, was re-reviewed after its crop was cut, or has lost its crop file. Each crop's provenance is written beside the Conversion output (`figure-crops.json`): Figure number, caption, page, region, who set the region, crop source, padding, resolution, and the verdict it was cut under.

This reverses ADR 0003's "PyMuPDF caption-anchored crops are not needed as a fallback". Two things changed:

- **The requirement.** Figures carry Normative content that the prose does not repeat, so every crop must be right, not most of them. Downstream work depends on it.
- **The measurement** (#5). Against the 43 verified regions, docling's crop agrees (IoU ≥ 0.9) for 34 Figures. Even among those 34, 4 crops leave part of the verified region out, by up to 13 pt (Figure 35). Agreement is a triage signal, not a guarantee. The other 9 are unpaired, mispaired or misaligned, as measured in #2 (ADR 0003). Each crop's provenance keeps docling's IoU, so the comparison can be re-run. PyMuPDF renders the verified region itself, so it is right whenever the review is.

The issue asked us to pick per Figure, using docling's crop where it matches. Measured: 43 crops from PyMuPDF, 0 from docling. One source also keeps the provenance simple.

## Considered options

- **docling's crop where IoU ≥ 0.9, PyMuPDF elsewhere**: rejected. IoU ≥ 0.9 still let 4 crops clip their Figure.
- **docling's crop where it fully contains the verified region**: rejected. It would save nothing (rendering all 43 takes about a second) and adds a second crop source to trust and trace.

## Consequences

- docling still supplies the clause records. `bvp-convert` replaces each Figure entry's crop and region with the verified ones, and drops the parser's crop for any Figure not verified.
- A Figure docling misses entirely still gets its crop, but has no Clause to sit in. In ISO 11898-1 that is Figure 28, whose caption docling drops. `bvp-convert` reports it. Placing it belongs with keeping all Conversion text (#6).
- PyMuPDF rounds each crop edge out to a whole pixel, so crops are up to 2 px larger than the padded region, never smaller.
