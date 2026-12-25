# PDF-to-Markdown Extraction Workflow (`norma`)

> **Historical, do not follow.** This is the first plan, written before the project was called BootstrapVP. Conversion works differently now: see [ADR 0018](docs/adr/0018-conversion-uses-pymupdf-alone.md) and the [README](README.md).

## 1. Objective

Convert dense, born-digital technical specifications (such as ISO 11898-1:2024) into **clean, structurally accurate, provenance-tagged Markdown**. This intermediate Markdown representation must preserve exact clause hierarchies, merged-cell bit-field tables, mathematical formulas, and page anchors so downstream LLM mining and deterministic grounding (`rapidfuzz`) operate reliably.

---

## 2. Intended Workflow

### Step 1: Layout-Aware Parsing

Instead of dumping raw PDF text streams, run a layout-aware parser that combines programmatic PDF text extraction with local computer vision models:

* **Text & Coordinates:** Extract native character streams with exact `(x, y)` bounding boxes.
* **Layout Detection:** Classify page regions (`Section-header`, `Text`, `Table`, `Picture`, `Footnote`, `Page-header`, `Page-footer`) and strip repeating headers/footers.
* **Table Reconstruction:** Use a dedicated table-structure model (e.g., `TableFormerMode.ACCURATE`) to preserve row/column spans and merged cells in bit-field tables.
* **Formula Enrichment:** Convert inline and display equations (e.g., CRC polynomials, bit-timing formulas) into LaTeX rather than flattened plain text.
* **OCR Disabled:** For born-digital ISO PDFs, explicitly disable OCR (`do_ocr = False`) to avoid character-substitution errors (`0` vs. `O`, `1` vs. `l`) in hex codes and bit definitions.

### Step 2: Visual & Diagram Fallback

Complex state-machine diagrams, bit-timing waveforms, and heavily merged frame layouts often cannot be reliably parsed into text/Markdown by layout models alone:

* Export detected `Picture` regions as cropped PNGs (e.g., `generate_picture_images = True`).
* For vector diagrams that get misclassified as scattered text, detect `Figure X —` captions and crop the surrounding bounding box using `pymupdf` (`fitz`).
* Pass cropped PNGs to a frontier vision-language model (VLM) to transcribe them into structured Markdown tables or state-transition lists, then splice the result back into the document at the figure's anchor.

### Step 3: ISO-Aware Post-Processing

Layout models understand geometry, not ISO conventions. A deterministic Python pass over the parsed document tree handles:

1. **Clause Tree Construction:** Walk headings with a regex (`^(\d+(?:\.\d+)*)\s+(.+)$`) so every paragraph, table, and figure inherits its exact parent `clause_id` and `page_no`.
2. **Multi-Page Table Merging:** Detect consecutive tables split across page breaks (e.g., *"Table 4 (continued)"* or identical repeating header rows) and merge them into a single logical Markdown table.
3. **Informative Filtering:** Explicitly tag `NOTE` and `EXAMPLE` blocks (`is_informative = True`) so downstream requirement miners do not treat informative text as mandatory `"SHALL"` requirements.

### Step 4: Cross-Reference Indexing & Markdown Export

* Build an in-memory index mapping every `clause_id`, `Table N`, and `Figure N` to its Markdown content and page number.
* Export clean, clause-delimited Markdown files (with embedded metadata comments or companion JSON provenance) ready for context-bundled requirement mining and `rapidfuzz` quote verification.

---

## 3. Potential Pitfalls & Mitigations

| Pitfall | Description | Mitigation |
| :--- | :--- | :--- |
| **Mangled Bit-Field Tables** | Standard PDF extractors collapse merged cells, scrambling bit positions and field widths. | Use `TableFormerMode.ACCURATE` in Docling; fall back to VLM image transcription for heavily merged frame diagrams. |
| **OCR Noise on Digital PDFs** | Running OCR on born-digital specs introduces subtle typos in hex literals, register names, and bit values. | Set `do_ocr = False` by default; only enable OCR if a page has zero programmatic text. |
| **Split Multi-Page Tables** | ISO tables frequently span 2–4 pages with repeated headers, causing parsers to emit fragmented tables. | Add a deterministic post-processing heuristic to merge adjacent tables sharing identical column headers across page breaks. |
| **Vector Diagrams as Text Soup** | Timing diagrams drawn with PDF vector lines and text labels can be parsed as fragmented text snippets instead of a `Picture`. | Anchor on `Figure X —` captions and use `pymupdf` bounding-box cropping + VLM fallback. |
| **Informative vs. Normative Mix-up** | Mining `NOTE` or `EXAMPLE` blocks as mandatory requirements pollutes `requirements.toml` with false positives. | Detect and tag `NOTE` / `EXAMPLE` blocks deterministically during post-processing before LLM extraction. |
| **Broken Cross-References** | Naive token-count chunking separates a clause from the `Table` or `Clause` it references. | Chunk strictly by leaf clause and inject referenced nodes into the prompt bundle via regex lookup. |
| **ISO Copyright / Redistribution** | Committing ISO PDFs or large verbatim Markdown exports to a public repo violates copyright. | Keep ISO PDFs and exports local (`.gitignore`); use an open, redistributable spec (e.g., Wishbone B4 or open UART/SPI) for public repo demos and CI. |

---

## 4. Candidate Software Stacks

### Option 1: Docling + PyMuPDF (Recommended Primary Local Stack)

* **Core Libraries:** `docling`, `pymupdf` (`fitz`), `pydantic`, `rapidfuzz`
* **Pros:** Open-source (MIT), runs locally (CPU or GPU, or via `ghcr.io/docling-project/docling-serve`), strong `TableFormer` merged-cell accuracy, native LaTeX formula enrichment, and exact page/bounding-box provenance (`prov`) on every element.
* **Cons:** Requires downloading local model weights on first run; needs a small Python post-processing layer for multi-page ISO tables and clause trees.

### Option 2: Marker + Surya (Alternative Local Open-Source Stack)

* **Core Libraries:** `marker-pdf`, `surya-ocr`, `pymupdf`
* **Pros:** Very fast on GPU, strong Markdown formatting and equation handling, supports optional LLM-assisted table/diagram cleanup built into the pipeline.
* **Cons:** Heavier GPU preference for best speed; less granular programmatic object tree (`DoclingDocument`-style provenance) than Docling.

### Option 3: PyMuPDF4LLM (Lightweight / Zero-ML Fallback)

* **Core Libraries:** `pymupdf4llm`, `pymupdf`
* **Pros:** Extremely fast, pure CPU, zero ML model downloads, great for simple specs or quick unit tests in CI.
* **Cons:** Struggles with complex merged-cell ISO bit-field tables and multi-column layouts compared to vision-backed parsers.

### Option 4: Managed Document-Parsing APIs (Zero-Ops Commercial Stack)

* **Services:** **Reducto**, **Extend**, **LlamaExtract**
* **Pros:** Production-grade layout parsing, merged-cell table extraction, and per-field bounding-box citations out of the box without managing local GPU/Docker infrastructure.
* **Cons:** Paid APIs, external data transfer (may be a blocker for proprietary or licensed specs in enterprise environments), and still requires your own ISO cross-reference and RTL scope-filtering layer on top.