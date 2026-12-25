# docling with formula enrichment is the Conversion parser *(Superseded)*

> **Superseded:** Once deterministic PDF rebuild rules (`rebuild_tables`, `rebuild_formulas`, `figure_regions`, `clause_headings` — ADRs 0005, 0010, 0011) outperformed docling on ISO 11898-1 (**27/27 vs 17/27** tables, **14/14 vs 0/14** formulas), docling was only acting as a 1.3 GB PyTorch layout-box locator. It was replaced by `src/bvp/conversion/adapters/pymupdf.py` (pure PyMuPDF + `TextLayer`, ~7.7 s vs 120+ s, zero ML dependencies, 2 direct runtime dependencies: `pydantic` and `pymupdf`). See [ADR 0018](0018-conversion-uses-pymupdf-alone.md).

We convert Specifications with docling 2.158 (`do_ocr=False`, `TableFormerMode.ACCURATE`, picture images on, formula enrichment on), run on CPU. The choice comes from a scored bake-off on ISO 11898-1 (90 pages, 97 Clauses in its contents, 43 Figures, 60 NOTE/EXAMPLE blocks), rerun with `uv run bvp-bakeoff`; scores are in `metrics/bakeoff.json`.

| Candidate | Wall time | Clause IDs | Titles | Start pages | Words vs PDF | Informative | Figure recall | Caption anchoring² |
| :-- | --: | --: | --: | --: | --: | --: | --: | --: |
| docling + formula enrichment | 511 s¹ | 1.000 | 1.000 | 1.000 | 0.97 | 0.933 | 0.581 | 0.977 |
| docling | 187 s¹ | 1.000 | 1.000 | 1.000 | 0.95 | 0.933 | 0.581 | 0.977 |
| pymupdf4llm (no ML) | 18 s | 1.000 | 0.917 | 0.949 | 1.34 | 0.967 | 0.581 | 0.977 |
| marker (`no_ocr`, CPU) | 10 s | 0.567 | 0.505 | 0.567 | 0.95 | 0.183 | 0.023 | 0.767 |

¹ Includes the first-run model download.
² Each `Figure N —` caption placed under the right Clause (compared at the depth the contents list) on the right page, with or without a crop. Figure recall is the stricter score: it also needs a crop paired with the caption.

docling is the only candidate with perfect Clause structure, and its text is neither lost nor repeated. pymupdf4llm repeats about a third of the text (the 1.34 word ratio) and gets some titles and start pages wrong. marker in `no_ocr` mode drops whole headings (e.g. 5.4 to 5.7 on p. 17) and extracts one image in the whole document. A CPU run of marker is fast, so time did not rule it out; its output did. Formula enrichment costs 2.7× the time but is worth it: plain docling detects all 14 formulas and keeps the text of none, while enrichment recovers all 14 as LaTeX. Conversion runs once per Specification, so the time is cheap.

## What the bake-off also showed

- **Figure labels are not text in this PDF.** Every Figure is drawn with outlined vector paths: the Figure regions hold no text-layer characters at all (`figure_label_words_in_text_layer: 0`). So no parser can leak labels into the body without OCR, and the leakage metric is recorded as not measurable. Figure content can only come from an image, which supports the planned vision-model transcription.
- **Figure recall is weak for every parser.** docling and pymupdf4llm each capture 25 of 43, for different reasons. docling reads 17 frame-layout Figures as tables, with the Figure caption as the table caption and no image. pymupdf4llm crops most Figures but often writes images apart from their captions (31 of its crops are uncaptioned), and the harness pairs a caption only with an image right next to it. Captions locate every Figure from the raw PDF, so Figure crops should be rendered by caption-anchored regions with PyMuPDF, independent of the parser. *(Superseded by ADR 0003: docling's own table images give 40 of 43 crops, so PyMuPDF crops are not needed.)*

## Settled (#7)

The table gold exists, and docling reads Tables far better than the alternatives: mean cell accuracy over the 27 Table parts is 0.933, against 0.224 for pymupdf4llm and 0.009 for marker. Those two give one header row and no merged cells, so they cannot match a spanning header, but that is a loss for Mining too. They were scored this once and then removed, with their runners, adapters and dependency (ADR 0007).

## Open at the time

*(Table accuracy is settled above; Figure crops by ADR 0005.)* This choice is provisional on two scores. Table cell accuracy and the three Figure-crop checks need hand-labelled gold data (`specs/local/gold/CHECKLIST.md`, produced by the harness). Until it is filled in, those scores read `null`. If pymupdf4llm turns out far ahead on tables, revisit this choice. Its repeated text and weaker structure would still need fixing first.

## Considered options

- pymupdf4llm 2.2 on its legacy rule-based path: the baseline with no ML. Its default layout model and OCR were turned off so it stays a true baseline.
- marker-pdf 2.2.1 in `no_ocr` mode, run in its own `uvx` environment because its pins clash with docling's.
- OCR stayed off for every candidate: the PDF is born-digital, and OCR swaps characters such as `0`/`O` in hex values and bit names.
