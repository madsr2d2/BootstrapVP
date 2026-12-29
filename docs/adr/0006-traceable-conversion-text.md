# Conversion text is traced to the PDF text layer: nothing invented, nothing lost

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): there is no converted text to trace. Requirements cite the lines of the PDF itself.

> **The checks still hold; docling does not** ([ADR 0018](0018-conversion-uses-pymupdf-alone.md)). Every number below was measured on docling's output. `load_mining_clauses` is gone: `bvp bundle` applies the gate through `open_gate`. `bvp-score` and the bake-off are gone too. Today's converter leaves 3 misses on ISO 11898-1 and needs no repair there.

Every converted block now carries all of docling's `(page, box)` spans, and two checks trace the text back to the Specification's own text layer (`bvp.conversion.traceability`). The whole-document word ratio (0.965 in ADR 0003) could hide a lost paragraph offset by a duplicated one; these checks cannot.

- **Nothing invented.** Each text block, Clause heading, table cell and table caption must occur exactly in the characters printed inside its own box, under one fixed normalisation (`text_layer.normalise`). The normalisation covers Unicode compatibility forms, zero-width characters, soft hyphens and line-end hyphenation (a hyphen ending a printed line, which docling writes as `- `), dash and quote variants, a bullet glyph opening a line (written `-` in Markdown), Markdown emphasis and heading marks, and whitespace. There is no fuzzy threshold. The minus sign is not a hyphen. Each substitution used is counted. A Markdown list marker must stand for a list glyph the PDF prints, so a paragraph docling reads as a list item is a miss. A Figure caption must match the caption printed in the PDF.
- **Nothing lost.** Every printed line must fall inside some block's box (at least half of its characters). These exclusions are explicit and counted: running headers and footers (in the top or bottom 8 % of the page and repeated on at least 3 pages, digits aside), page numbers, the contents list, text inside a Verified Figure's region, and Figure captions (checked against their entry instead). Every `Table N —` caption line must be attached to the table printed directly below it, with no other block's box in between. Only an attached caption line counts as covered.

Each miss is listed in `out/conversion/traceability.json` with its page, box, kind (invented or lost), category and Clause. A lost line belongs to the Clause whose heading precedes it in reading order, and lines before the first heading go to `front-matter`. Formula LaTeX cannot be compared with the text layer. It is counted as unchecked, marked `machine_transcribed` on its block, and the formula block also keeps the plain text from its box (`text_layer`) for a later human review.

## The gate

Mining loads Clauses only through `load_mining_clauses` (`bvp.conversion.clause_gate`). It refuses any Clause with an unexplained miss, and all of them if the report was written for other clause records, mirroring `load_vision_crops`. A human explains a miss in `specs/local/gold/text-explanations.json` (gitignored, ADR 0001). The explanation is keyed by a fingerprint of page, box to 0.1 pt, kind and a hash of the normalised text, so it lapses when its miss changes, as a Figure verdict does.

## Measured on ISO 11898-1, default profile

3,967 printed lines. 525 are excluded (185 contents list, 175 headers and footers, 87 page numbers, 45 Figure-caption lines, 33 inside Verified Figure regions). Coverage of the rest is 0.997. Checked: 1,152 text blocks, 260 Clause headings, 478 table cells, 20 table captions (19 `Table N —` captions and one continuation), 43 Figure captions. 14 formulas and 228 contents-list items are unchecked. Before exclusions the checks find 309 misses; 27 remain after exclusions:

| Category | Misses | What it is |
| :-- | --: | :-- |
| list marker | 7 | a numbered or keyed list docling flattened into bullet items |
| header or footer the rules missed | 6 | cover and back pages, printed once (the back-cover lines fall in the last Clause's span) |
| informative block read as list item | 4 | the 4 NOTE blocks #2 could not find (p. 83) |
| mislabelled caption | 3 | Table captions docling labels as section headings (pp. 61, 74) |
| genuinely invented | 3 | a changed bullet glyph, an interleaved layout, a polynomial with superscripts split |
| box misses its text | 2 | table cells whose text is on the page but outside the cell box |
| figure caption | 1 | Figure 28's caption, which docling drops (ADR 0005) |
| formula layout | 1 | a stray fragment of a typeset formula |

The bake-off scores every candidate on misses found, misses after exclusions and coverage (`metrics/bakeoff.json`). pymupdf4llm and marker give no boxes, so their text cannot be traced at all: coverage 0.006. Plain docling without formula enrichment loses every formula region (320 misses).

## Consequences

- docling's table Markdown already carries the caption. The adapter used to emit that caption a second time as a text block. It now attaches the caption to its table instead, and the word ratio of every docling candidate falls by about 0.003 (0.965 to 0.962 on the default profile). A table captioned as a Figure still names that Figure.
- An enumerated list item keeps the enumerator the PDF prints (`a)`, `[1]`), taken from docling's `marker`, instead of a bullet.
- The checks only report. Repairing misses from the text layer (#9) and the human review of formula LaTeX (#8) came later; see below.

## Text review (#10)

A tab of the review page (`bvp-review`) shows each miss `bvp-convert` found, on its page. The reviewer explains it with one of four reasons (header or footer, formula layout, artefact, or other with a note) or marks it **Must fix**.

- Both decisions are kept in `text-explanations.json`, under the miss's fingerprint. A Must-fix miss stays unexplained: the gate still refuses its Clause, and `traceability.json` marks it `must_fix` for the repairs (#9).
- The page reads the misses from `out/conversion/traceability.json` instead of checking again, so the reviewer decides on exactly the misses the gate reads. It shows none if that report was written for other clause records.
- `bvp-score` counts explained, unexplained and Must-fix misses (`text_review` in the metrics). It takes the misses from `bvp-convert` too, since only those are reviewed, and writes `null` when there is no current conversion.

## Subscripts and superscripts

Table review showed that docling flattens them, which changes values: 39E7 in base 16 came out as `39E7 16`, and the 13th power of x as `x 13`. ISO 11898-1 has 167 in Tables and 59 in running text, mostly `t q` and `t q.min`.

- **Read, not recognised.** The text layer holds each character's size and baseline. A character is a script when it is at most 85 % of its line's largest print and its baseline is shifted by at least 10 % of that size. Converted text that occurs exactly in the characters of its own box takes their scripts (`bvp.conversion.scripts`), written `t<sub>q</sub>` and `x<sup>13</sup>`. A text of 20 characters or more that its box cuts off is matched against its whole page instead, and is still reported as `box misses its text`. All 59 in running text are restored.
- **Never in silence.** The "nothing invented" check compares scripts too. Text whose script could not be restored is a `flattened script` miss; the default profile has none.
- Running docling's formula model over table cells was the alternative. It transcribes from an image, so each result would need a human check, where the PDF already says what is printed.
- Formula LaTeX is not touched (#8). Every command builds its records through `traced_records`, so a verdict holds for review, conversion and scoring alike.

## Repairs (#9)

`bvp-convert` repairs the misses whose fix is mechanical (`bvp.conversion.repairs`). Each repair has one exact condition, puts back only what the PDF prints, and is recorded in `repairs` on its block or Figure entry. What does not meet the condition stays a miss.

| Repair | Condition | ISO 11898-1 |
| :-- | :-- | --: |
| list marker removed | the block's text is printed in its box, and no list glyph before it, even just outside the box | 11 |
| interleaved lines rejoined | two overlapping neighbours hold exactly the characters printed in their joint box, and the outer one's own text is not printed there | 1 |
| caption restored | a printed `Figure N —` caption has no entry; it goes to the Clause whose span holds it | 1 |

Misses go from 21 to 8, and none of the 8 needs a repair. Four of the list markers hid NOTEs on p. 83 from the Informative-block rule, so Mining would have read them as obligations.

- **Repair inside docling's blocks, not a rebuild from the text layer.** Nearly every block already holds exactly what is printed, so rebuilding them all would risk the many to fix a few.
- **Lost lines are not repaired:** no line of running text is lost on the default profile. One that is stays a miss.
- **Scoring does not repair.** `bvp-score` judges the parser's own output, so informative recall still reads 0.933 and Figure 28 still counts as missing there.

## Formula review (#8)

The text layer holds a formula's characters but not its structure, so LaTeX cannot be traced as text is. A human verifies each formula instead, in a tab of the review page, as for Tables (ADR 0008).

- **Verdicts** are kept in `specs/local/gold/formula-review.json` and fingerprinted by page, box and converted LaTeX. The reviewer confirms the LaTeX, writes the right one, or marks it wrong with a note.
- **The gate** refused a Clause with a formula that is not verified, or was re-reviewed since the conversion (`formulas.json`). Since [ADR 0017](0017-sources-are-verified-on-requirement-cards.md) such a formula passes: it is trusted where docling and the PDF's rules read the same LaTeX, and otherwise checked on the cards of the Requirements citing it. One the parser gives no place on a page cannot be reviewed and is still refused.
- **In the records**, a Verified Formula has `verified` set and `machine_transcribed` cleared. The reviewer's LaTeX replaces the model's with `source: reviewer`, the word Tables already use, where #8 says `human`. Loose text inside its box is dropped.
- **A formula is known by its printed number**, e.g. `Formula (3)`, which docling drops. Text refers to formulas by it, so the rebuilt LaTeX carries it as `\tag{3}`.
- **The LaTeX is rebuilt from the PDF, not the model's (ADR 0010).** The model read 4 of the 14 wrong: (2), (6), (7) and (9), with lost brackets, a lost ×, a repeated numerator and `<` read as `≤` or `≺`. The other 10 say the right thing but spell names letter by letter, e.g. `P h a s e _ { - } S e g 1`, where the underscore has become a subscript minus.
- **Proposals** (`formula-proposals.json`, gitignored) work as Table proposals do, for a formula the rules refuse. None is needed for ISO 11898-1.
- **KaTeX is kept in the repository** (`bvp/review/vendor`, MIT) and copied beside the page, which must work from disk and draw LaTeX while it is being written. Its fonts come too: the browser's own MathML was tried first, and without a maths font it does not stretch brackets, which is just what the reviewer must judge.

## Where this departs from #6's wording

- The issue lists list markers among the normalised forms. Here a Markdown `- ` is equivalent only to a list glyph the PDF prints, so a list marker docling invents is a miss. That is what finds the 4 NOTE blocks.
- The contents list is excluded from the invented check as well as the lost check, and counted as unchecked. It is never mined, and its dot leaders run past docling's cell boxes.
- The report is tied to the clause records it checked (`records_digest`); the gate refuses a stale one.

## Considered options

- **A similarity threshold per block**: rejected. A threshold that passes typographic noise also passes a changed word, minus sign or digit.
- **Trusting docling's furniture labels for headers and footers**: rejected. The exclusion is decided from the PDF (margin position and repetition), so it stays independent of the parser being checked.
