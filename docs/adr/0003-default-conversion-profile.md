# Default Conversion profile: ADR 0002 plus table images, 16 threads

> **Superseded by [ADR 0018](0018-conversion-uses-pymupdf-alone.md)** (2026-12-24): docling and Conversion profiles are gone, and with them `DEFAULT_PROFILE`, `bvp.conversion.profiles` and the sweep. Kept as the record of what was measured.

The default Conversion profile is `docling-table-images` (`DEFAULT_PROFILE` in `bvp.conversion.profiles`). It is ADR 0002's settings (no OCR, TableFormer v1 accurate with cell matching, picture images, formula enrichment) plus two levers: `generate_table_images` on and 16 inference threads. The docling adapter treats a captioned table with no cells as a Figure, with the table's image as its Figure crop (see **Figure** in `GLOSSARY.md`). *(Superseded by ADR 0008: the caption decides, so a table block is a Figure when its caption is `Figure N —`, with or without cells.)* We chose the profile by measurement: a sweep of named profiles, each one lever on top of its base, scored with the bake-off harness (`uv run bvp-bakeoff`) on ISO 11898-1. Scores, wall times and per-stage profiling are in `metrics/bakeoff.json`.

## Scores against #1

| | #1 (ADR 0002) | Baseline rerun | **Default profile** |
| :-- | --: | --: | --: |
| Wall time (CPU) | 511 s¹ | 421 s | **190 s** |
| Clause IDs / titles / start pages | 1.000 | 1.000 | 1.000 |
| Words vs PDF | 0.969 | 0.965² | 0.965 |
| Informative recall | 0.933 | 0.933 | 0.933 |
| Figure recall | 0.581 (25 of 43) | 0.581 | **0.930 (40 of 43)** |
| Figure crop alignment³ | n/a | 0.512 (21 of 41) | **0.854 (35 of 41)** |
| Caption anchoring | 0.977 | 0.977 | 0.977 |

¹ Includes the first-run model download.
² Slightly below #1's 0.969. That is not lost text: the adapter no longer emits an empty table's caption a second time, as table text. Every later row uses the same adapter, so the rerun is the fair baseline. *(Since #6 the adapter also stops emitting a captioned table's caption a second time beside the table, so every docling word ratio in this ADR now reads about 0.003 lower: 0.962 for the default profile. See ADR 0006.)*
³ New in this sweep: the share of Figures whose crop overlaps its own caption-anchored region (`load_figure_regions`) with IoU ≥ 0.5. Recall only asks that a crop exists, so a crop of the wrong Figure still counts towards it. 41 of the 43 Figures have a located region (all except Figures 1 and 43).

The 15 frame-layout Figures on pp. 36–47 that docling reads as empty tables now get their crops. #2 counted 17, but in the converted document exactly 15 Figure captions sit on cell-less tables. Of these crops, 14 overlap the caption-anchored region with IoU 0.93 to 0.97. The 15th belongs to a mispairing on p. 37 (see known gaps), so the crops themselves are not badly cut.

**Update (2026-12-11, #4):** the Figure registry now locates all 43 Figures (Figures 1 and 43 have a Key between drawing and caption, which the region search now includes), and a human has verified all 43 regions in Figure review, none needing a redrawn box. Against these verified regions, docling's crops align for 35 of 43 Figures (0.814): Figure 1's crop is unpaired, and Figure 43's leaves out its Key. Crops for the vision step are therefore cut from Verified Figures (#5), not taken from docling.

## Where the time goes

One profiling run per profile (`settings.debug.profile_pipeline_timings`, saved per run as `profiling.json`). In the 4-thread baseline, formula enrichment (`doc_enrich`) takes 352 of 416 s, layout 48 s, table structure 41 s and page parsing 4 s. With 16 threads, enrichment drops to 141 s and the whole Conversion to 186 s, with identical output. Page stages run concurrently, so their totals can add up to more than the pipeline's total. Speed was not a goal beyond this; batch sizes and ONNX stay out of scope.

## The sweep

| Profile (one lever on its base) | Wall time | Figure recall | Crop alignment | Verdict |
| :-- | --: | --: | --: | :-- |
| `docling-formula`: ADR 0002, 4 threads | 421 s | 0.581 | 0.512 | baseline |
| `docling`: formula enrichment off | 85 s | 0.581 | 0.512 | loses all 14 formulas (ADR 0002) |
| `docling-threads16`: 16 threads | 192 s | 0.581 | 0.512 | 2.2× faster, same output |
| **`docling-table-images`**: table images on | 190 s | 0.930 | 0.854 | **default** |
| `docling-no-separators`: reading-order separators off | 198 s | 0.930 | 0.854 | text identical to the default: no effect on this PDF |
| `docling-heading-hierarchy`: heading hierarchy on | 195 s | 0.930 | 0.854 | changes only Markdown heading levels, and only 101 of 257 numbered headings get their Clause ID's depth. Clause records take depth from the ID, so there is nothing to gain. |
| `docling-table-crops-layout`: experimental layout engine | 503 s | 0.000 | n/a | emits the whole document as 89 tables: not a general layout engine |
| `docling-tableformer-v2`: TableFormer v2 | 248 s | 0.581 | 0.512 | builds cell grids for the frame-layout Figures, so they stop being Figures |
| `docling-no-cell-matching`: cell matching off | 194 s | 0.581 | 0.512 | same as v2: e.g. a 3 × 13 grid for a Figure on p. 37 whose labels have no text layer |

The table engine stays TableFormer v1 with cell matching, **provisionally**. Table cell accuracy reads `null` until the table gold in `specs/local/gold/` is filled in, so no table engine has a measured table score yet. TableFormer v2 and cell-matching-off both cost 15 Figures. Even if they read tables better, they would need the Figure rule rebuilt on something other than "no cells". Rerun `docling-tableformer-v2` and `docling-no-cell-matching` once the gold exists, then confirm or replace this choice. `granite_vision_table` was dropped from the sweep after more than an hour on CPU (ADR 0004).

**Confirmed (2026-12-12, #7).** With all 27 Table parts verified, the provisional choice stands. An alternative needed at least 3 more Tables entirely right and a higher mean (ADR 0008). Both alternatives have fewer and a lower one, at the same Figure recall under the caption rule:

| Table engine | Tables entirely right | Mean cell accuracy |
| :-- | --: | --: |
| **TableFormer v1, cell matching on** | **23 of 27** | **0.933** |
| TableFormer v1, cell matching off | 15 of 27 | 0.836 |
| TableFormer v2 | 10 of 27 | 0.766 |

The gold leans towards v1: 23 of its grids are v1's own, confirmed by a human, so an equally valid reading by another engine counts against it. But the lead is far past that doubt, and v2 also leaves 78 `dropped table cell` misses against v1's 13. v2 does read Table 12 and the abbreviations on p. 12 better; v1's 4 wrong grids are corrected by hand.

## Known gaps

No setting in the sweep changed any of these. The Figure ones are scored per profile as `figure_gaps` (uncaptioned crops, Figure numbers whose caption is never found).

- **Caption mispairing on p. 37.** docling attaches the captions of Figures 10, 11 and 12 each to the drawing below it. Figure 10's drawing comes out uncaptioned, the crops labelled 10–12 show the next Figure down, and Figure 13 gets a second crop. Turning reading-order separators off did not help.
- **Figure 1 (p. 6) is cropped but unpaired.** Its drawing comes out uncaptioned, apart from its caption.
- **Figure 8 (p. 36) has no crop**, and **Figure 28's caption (p. 53) is missing**, as in #1. Figure 29's crop on the same page overlaps its region only partly (IoU 0.41).
- **7 uncaptioned pictures** (pp. 1, 2, 6, 37, 38 and two on p. 90). The p. 6 one is Figure 1's drawing and the p. 37 one is Figure 10's. The pp. 1, 2 and 90 ones are front- and back-matter images, not Figures.
- **4 of 60 NOTE/EXAMPLE blocks are not found** (informative recall 0.933).

The PyMuPDF caption-anchored crops (41 of 43 located) are not needed as a fallback. Recall is 40 against their 41, and docling's crops are well cut. The 6 misaligned Figures come from caption pairing, not cropping. If the p. 37 mispairing matters downstream, pair crops to captions by region instead. That is a narrower fix than rendering every crop with PyMuPDF. *(Superseded by ADR 0005: crops for the vision step are rendered with PyMuPDF from Verified Figures, because even agreeing docling crops can clip a Figure.)*

## Why we do not tune per PDF yet

An adaptive loop could tune docling's settings for each PDF against that PDF's own reference signals: its contents list, caption counts and NOTE counts. Those are the very signals the bake-off scores with. A loop that optimises them would overfit to its own yardstick, and the scores would stop telling us anything. We also have only one Specification, so there is no evidence yet that a profile fails to carry over from one document to another. So each converted Specification records the one default profile it used (`profile.json` beside the output).

Revisit when a second Specification (#3) converts measurably worse under the default profile than this one does. Hand-checked gold beyond the reference signals is also needed, so the tuning target is not the scoring target.
