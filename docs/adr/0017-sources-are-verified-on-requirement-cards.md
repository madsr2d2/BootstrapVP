# Sources are checked only where they are cited, and only when two readings disagree

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): there are no converted sources to verify. The card shows the cited lines on the page.

> **Changed by [ADR 0018](0018-conversion-uses-pymupdf-alone.md)** (2026-12-24): docling was the second reading, and it is gone. In a new conversion no source is trusted by agreement, so every source a Requirement or question **cites** is checked by a human, on its card. Everything else here still holds. Where the text says "docling's crop", "grid" or "LaTeX", it means conversions made before that date.

Stage 1 asked a reviewer to verify every Figure, Table and formula before any Requirement
was derived, which is the friction the charter names as a risk: nothing can be derived
until all of it is done, and each source is judged without knowing what it will be used
for. In the ISO 11898-1 run, the reviewer confirmed all 84 sources as converted (43
Figures, 27 Tables, 14 formulas) without correcting one: the review cost time and found
nothing. Decided on 2026-12-20, revising ADRs 0005 and 0008 and the formula gate of ADR 0006.

**A source two independent readings agree on is trusted without a human** (status
`agreed`, beside `verified`):

- a Figure, when docling's crop and the region found from its caption overlap (IoU ≥ 0.9,
  `figure_registry.AGREEMENT_IOU`);
- a Table, when the grid docling read and the grid rebuilt from the PDF's own rules are the
  same (`rebuild_tables.same_grid`);
- a formula, when docling's LaTeX and the LaTeX rebuilt from the PDF's characters print the
  same symbols in the same order, ignoring only markup (`rebuild_formulas.same_latex`).

A human verdict, either way, outranks agreement. On ISO 11898-1 with no verdicts, 64 of the
84 sources are agreed: 34 Figures, 23 Tables and 7 formulas. The other 20 are the
doubtful ones. The 7 formulas left include every one where docling misread a symbol or lost a
bracket.

**Sources have no review tabs.** The review has two panes, Requirements and questions (and
Text, only while there are text misses to decide). A source that is not trusted is checked
on the card of a Requirement or question citing it: clicking the citation opens that
Figure's box editor, that Table's grid or that formula's LaTeX beside the card. A card cannot
be accepted while a source it cites is neither verified nor agreed; the review server
refuses it, not only the page. An agreed source shows as *auto-checked* and can still be
corrected there. In the same run, 8 of 119 Requirements and 2 of 50 questions cite a source
to check.

A source no Requirement or question cites is never reviewed: nothing downstream rests on it.

Sources not trusted yet pass the Clause gate and go into bundles and Chunks. A Figure not
trusted gets a **provisional crop**, cut from the region found from its caption
(`figure-N.provisional.png`, `provisional_path` in `figure-crops.json`); it is never pinned
into the clause records, so they and `load_vision_crops` hold trusted Figures only.
Bundles mark such a Table or Figure `verified: false`. The text check counts the lines inside
any Table with a grid as that grid's to account for, trusted or not, so an unchecked Table
does not stall its Clause as a traceability miss.

A correction made on a card works as before: re-convert, re-bundle, re-chunk and re-ground,
and ADR 0015's fingerprints reopen the Requirements whose sources changed and name the
Chunks to derive again. A Figure's fingerprint is what its crop shows (number, caption,
page, region, turn), not the verdict or agreement that trusted it, so confirming a source
without changing it reopens nothing.

What still blocks a Clause before derivation: an unexplained text miss, a numbering fault,
and a formula with no place on a page, which no one could review.

## Considered options

- **Keep the Stage 1 gate, edit sources from Requirement cards afterwards**: rejected. It
  keeps the up-front review of every source, which is the friction to remove.
- **Review every cited source on its cards**: rejected. Most cited sources are ones both
  readings agree on, and checking them again is the cost this decision removes.
- **Keep Figures, Tables and Formulas tabs for uncited sources**: rejected. They are no
  input to any Requirement, and the tabs keep the review burden this decision removes.
- **Let unverified sources through and only show their status**: rejected. An accepted
  Requirement could then rest on a doubtful Table nobody checked.

## Consequences

- Agreement is not proof: docling and the PDF's rules can be wrong the same way, for
  example both reading a Table with a merged cell split. The ISO 11898-1 verdicts hold no
  wrong source to test the rule against; re-check it when a Specification's review finds one.
- A badly converted source that nothing cites goes unchecked. If it should have yielded a
  Requirement, the review does not reveal that.
- Derivation can start right after `bvp convert`: the vision model may see a provisional
  crop and the model may read a doubtful grid, so a bad conversion can mislead a
  derivation. The reviewer catches it on the card, and the fix reopens what it touched.
- Changing the Figure fingerprint marks Requirements grounded before this change as citing
  a changed Figure on their next `bvp ground`; re-accept them once.
- `bvp review update` (the agent's path) cannot accept a Requirement at all, so only the review
  server has to check cited sources.
