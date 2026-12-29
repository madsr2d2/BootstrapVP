# Tables and formulas are rebuilt from the PDF by rules; models are the fallback

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): nothing is rebuilt. The model reads Tables and formulas from the image of the page.

> **The rules still hold; docling's part is gone** ([ADR 0018](0018-conversion-uses-pymupdf-alone.md)). PyMuPDF and our own rules now also find where a Table or formula is, which this ADR rejected under "Rebuilding without docling". There is no docling reading to fall back on where the rules refuse, and not every source needs a human, only those a Requirement or question cites (ADR 0017).

docling's models read a Table's grid and a formula's LaTeX off an image. They got 4 of 27 Tables and 4 of 14 formulas of ISO 11898-1 wrong. The first answer was proposals: an AI wrote the right cells or LaTeX and a human accepted them. That worked once, but a second Specification would have needed the same hand work, and nothing in the repository could repeat it.

A born-digital PDF already holds what the models guess at: the lines a Table is ruled with, the bar of each fraction, and the size, place and baseline of every character. So code now reads those (`bvp.conversion.rebuild`), in this order:

1. **docling says where** a Table or formula is. That part it does well.
2. **Rules say what it holds.** Same input, same output, and no model.
3. **docling's reading stays where the rules refuse**, marked as the parser's.
4. **An AI proposal** is the last resort, for what is still wrong (ADR 0008).
5. **A human verifies every one**, whoever read it, and the gate still holds back the rest.

## The rules

- **Ruled Tables.** The lines are the grid. A line missing between two cells means they are merged. A line drawn twice is one line.
- **Tables with no lines.** Columns are parted by vertical strips blank over the whole Table, at least 5 pt wide. A row with text in one column only, and not the first, goes on with the row above.
- **Formulas.** The widest fraction bar splits its part into what stands above, below, left and right of it, and so on inside each. Smaller print is a script: raised is a superscript, the rest a subscript. Tall brackets are stacks of bracket pieces in the Symbol font. The number at the right becomes `\tag`.

They refuse rather than guess. A grid must hold every character printed in the Table exactly once, and its cells must be rectangles. A formula with a sign no rule names, characters on several lines with no bar, a bar over nothing or an incomplete bracket is left to the model.

## Measured on ISO 11898-1

| | docling | Rebuilt | Refused |
| :-- | --: | --: | --: |
| Tables as the human verified them, of 27 | 23 | **27** | 0 |
| Formulas right, of 14 | 10 | **14** | 0 |

The Table gold was verified before the rules were written, so it is a fair test, though 4 of its grids were written by an AI and accepted by the human. The formulas were compared with LaTeX an AI wrote from the print, and wait for Formula review. The rules were written with this one document in view. A second Specification (#3) is what will show how far they carry.

## Consequences

- A rebuilt grid replaces docling's only where the two say different things. So the 23 verdicts on grids docling read right did not lapse.
- What docling read is kept on the block (`replaced`), and the review page shows it.
- `bvp-score` still scores the parser's own output, so engines can be compared. `rebuilt_from_pdf` in the metrics counts what the rules replaced.
- **Known limits.** There are no rules for roots, sums with limits, matrices or formulas over several lines. A Table ruled only between rows is refused. Nothing works on scanned pages.
- **One reading is a convention.** ISO sets "bit" in t_bit small but level with the line in some formulas. Small print on the line is taken for a subscript, as it is printed in running text.

## Considered options

- **A Claude Code skill that writes proposals**: kept in mind for what the rules refuse, not built. Nothing in ISO 11898-1 needs it.
- **A better table or formula model**: rejected. TableFormer v2 read fewer Tables right (ADR 0003), and any model can be wrong in a way that looks right.
- **Rebuilding without docling**: rejected. Finding Tables and formulas on a page is what its layout model is good at.
