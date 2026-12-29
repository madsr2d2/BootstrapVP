# Tables are verified by a human, like Figures

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): there are no converted Tables to verify. The reviewer reads the Table on the page.

> Revised by [ADR 0017](0017-sources-are-verified-on-requirement-cards.md): a Table goes into Chunks marked unverified and is checked on the cards of the Requirements citing it, which cannot be accepted before.
>
> Since [ADR 0018](0018-conversion-uses-pymupdf-alone.md) docling and its table engines are gone, and grids come from our own rules. `bvp-score`, `load_mining_clauses` and the choice of engine below are history.

A Table's grid goes to Mining only once a human has confirmed it in Table review, or written its cells instead. The grids reviewed this way are the table gold that ADRs 0002 and 0003 have been waiting for. Decided in a grilling session on #7 (2026-12-12).

#6's checks trace each table cell's text to its own box, but they cannot see structure. A merged or split column passes when every word is still printed somewhere in the table. The second table on p. 61 is an example: docling joins the headers of several columns into one. Tables carry Normative content that the prose does not repeat, such as the CRC polynomials in 6.6.4.4 and the bit-timing ranges in Tables 11 to 13. So, as with Figures (ADR 0005), every grid must be right, not most of them.

## What a Table is

A Table is any grid printed in a Specification, outside its cover and contents list, whether or not it has a caption. ISO 11898-1 has 27 Table parts: 23 under a `Table N —` caption, and 4 without one (the abbreviations list on pp. 12 to 14, and the CRC polynomials on p. 32). Each page of a split Table is its own part ("Table 4 (continued)"). The Table registry locates each caption in the PDF and pairs it with the grid printed directly below it, using ADR 0006's attach rule. So docling's labels cannot hide a Table: the captions of Tables 11, 12 and 14, which docling reads as headings, are attached to their grids and the bogus headings dropped. An uncaptioned Table is known by its Clause and its order in it.

The docling adapter now decides Figure or Table by caption kind: a `Figure N —` caption makes a table block a Figure. ADR 0003's rule, under which a captioned table with no cells was a Figure, held only for TableFormer v1. It was the reason TableFormer v2 and cell-matching-off were ruled out without being measured.

## Review, verdicts, gold

- A card shows the PDF crop beside the converted grid. The reviewer marks it correct, or wrong and writes the right cells: one pipe row per line, `^` and `<` for merged cells, prefilled from docling's grid.
- **Correct** means the rows and columns as printed and each cell's text as printed. A merged cell's text may be repeated across its span or left blank. Header-row detection is not judged. This is what `table_cell_accuracy` measures, so "verified" and "gold" mean the same thing.
- The reviewer's cells replace docling's grid in the clause records, with source `reviewer`, as a reviewer-drawn box replaces docling's crop for a Figure. Loose text blocks inside that table's box are then dropped, so Mining does not see their text twice.
- Verdicts are kept in `specs/local/gold/table-review.json`, gitignored (ADR 0001). Each verdict's fingerprint is the page, the table box to 0.1 pt and a hash of the normalised grid, so it lapses whenever the grid changes. That includes switching the table engine. A captioned Table with no grid has no table box, so its fingerprint uses the caption's box.
- `bvp-score` reads table gold from these verdicts. The hand-filled table entries in `scoring-gold.json` are dropped.

## The gate

`load_mining_clauses` refuses any Clause that holds an unverified Table, as well as any Clause with an unexplained miss. Mining keeps one entry point.

Inside a table, every printed line must fall inside some cell's box, not just the table's. Otherwise it is a `dropped table cell` miss. Once a Table is verified, its lines are excluded and counted, as lines inside a Verified Figure's region are.

A Verified Table's cells are not checked for invented text either, but counted as unchecked: the human verdict replaces that check, and the reviewer's cells have no boxes to trace. Its `Table N —` caption must still be attached to it (ADR 0006), because the reviewer confirms the grid, not the caption pairing. A Verified Table with no grid excludes no lines.

These exclusions apply in `bvp-convert` only. `bvp-score` checks every profile without them: verdicts belong to the default profile's grids, and excluding those areas would hide the dropped cells that tell table engines apart.

Text that docling read as a loose block beside the grid is also dropped from its table. Measured (#11): the default profile has 3 such misses: an abbreviation row on p. 12 (2 lines), which docling emits as loose text, and a one-character cell of a CRC polynomial on p. 32. Every other profile that uses TableFormer v1 with cell matching on the default layout has the same 3. TableFormer v2 has 35, cell matching off 38, and the table-crops layout, which reads whole pages as tables, 510. Coverage on the default profile goes from 0.9974 to 0.9965.

## Choosing the table engine (#7)

TableFormer v1 with cell matching stays unless an alternative gets at least 3 more of the 27 Tables entirely right *and* has higher mean cell accuracy, with Figure recall unchanged under the caption rule. Switching lapses every verdict and costs a full re-review, and the margin pays for that. Once the gold exists, pymupdf4llm and marker are scored once for the record and then removed (ADR 0007). They give no boxes, so whatever their table score, their text cannot be traced.

## As built (#12)

- **The grid is docling's own rows, not its Markdown export.** That export joins every header row into one, because Markdown allows only one. In the second table on p. 61 it folded a body row into the header, on top of the two header rows TableFormer had already joined. The adapter now writes the pipe table from the recognised rows, with merged text repeated, so the reviewer judges the grid Mining reads. Merged cells are kept as `^` and `<` beside it (`bvp.conversion.grid`).
- **Measured.** The registry finds the 27 Table parts, and every one has a grid on the default profile. Attaching the captions of Tables 11, 12 and 14 takes the misses from 30 to 27. Figure recall on the default profile is unchanged (0.9302), and TableFormer v2 and cell matching off now reach the same value, up from 0.5814.
- **Annex captions (`Table A.1 —`) and `Table N (continued)` lines count as Table captions**, in the registry and in ADR 0006's attachment check.
- **A Table can be marked wrong with its cells still to be written.** It stays unverified.
- **A table the parser missed has no box.** The reviewer's cells take the place of its caption, which then counts as attached although there is no box to be directly below. Rows the parser emitted there as loose text are not recognised as the table's, so they stay beside the cells. No Table in ISO 11898-1 is in this state; `bvp-convert` names any that is.
- **The gate compares verdicts with the records.** `bvp-convert` writes `tables.json`, the verdict each grid was converted under. A Clause is refused if that verdict was made or changed since, until `bvp-convert` runs again.

## After the first review

The maintainer's first Table review marked 5 grids wrong and led to these changes:

- **Scripts count as text**, and are restored from the PDF (ADR 0006). This lapsed the verdicts on the 9 reviewed Tables that print any, 4 of them marked correct.
- **Inside a table, every character must fall inside some cell's box**, not half of each line. Table 8's last row had lost the subscript b after all 8 values without a miss. The default profile goes from 3 `dropped table cell` misses to 13: those 8, and 2 characters in Table 4 that stick out of a cell whose text is already reported.
- **A wrong Table can carry a note** saying what is wrong, instead of its cells.
- **Table proposals.** Cells prepared for a Table known to be wrong (`specs/local/gold/table-proposals.json`, gitignored) are shown in place of the converted grid. Accepting them makes an ordinary verdict with the reviewer's cells. A proposal has the fingerprint of the grid it corrects, lapses with it, and is never used downstream.

## Grids rebuilt from the PDF

Since ADR 0010 the grid under review is rebuilt from the PDF's lines wherever that says something other than docling's. All 4 Tables corrected through proposals now come out right by themselves, so proposals are the last resort. Cells a reviewer wrote keep their verdict when the new grid says exactly the same.

## Considered options

- **Hand-filled gold for 5 tables, engine trusted elsewhere** (#7 as first written): rejected. It measures the engine but does not protect Mining from the tables it gets wrong.
- **Review only captioned tables**: rejected. The CRC polynomials have no caption.
- **Gold only from grids marked correct**: rejected. Every such grid scores 1.0 for the engine that produced it, so only corrected grids tell engines apart.
