# Licensed Specifications and their derived text never enter the repo

> **Still holds.** Since [ADR 0021](0021-draft-from-pages-in-one-go.md) there is no converted Markdown and there are no figure crops: `bvp draft` sends images and text of the whole pages to the model of the chosen harness (`--harness`), Claude by default. The project has no CI, so all tests run locally.

We develop against ISO 11898-1 (CAN XL), which is a licensed Specification and cannot be redistributed. The PDF and everything derived from it (converted Markdown, figure crops, transcriptions, Requirements with verbatim quotes) are written only to gitignored paths. Tests that need the PDF skip automatically when it is absent. GitHub issues refer to ISO content by location (e.g. "Table 4, p. 23"), never by quotation. Only scores and metrics are committed. Sending figure crops to the Claude API for transcription is allowed, because the outputs stay local.

We chose this over starting on a freely redistributable Specification (e.g. Wishbone B4) because CAN XL's tables and figures are a realistic stress test for Conversion. The cost is that CI cannot exercise the ISO path. A redistributable Specification will be added later for public demos and CI.
