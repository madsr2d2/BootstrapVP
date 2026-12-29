# Clause headings are read from the PDF, and numbering is checked against it

> **Built, then removed** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): Clause headings are not read, and nothing depends on their numbering.

> **Still holds.** The parser is now PyMuPDF with our own rules, not docling ([ADR 0018](0018-conversion-uses-pymupdf-alone.md)), and `bvp-score` is gone. The records are still the same 311 Clauses with no fault.

ISO 11898-1 prints a term's number (`3.34`) on a line of its own, above the term. docling reads most of these as separate headings, and the clause builder wanted a title beside the number, so only 5 of the 56 terms got a record. The other 51 sat inside the record before them. A Requirement's ID is tied to its Clause ID and permanent (ADR 0009), so this had to be right before Mining.

## Headings

`bvp.conversion.clause_headings` decides from the PDF what opens a Clause, whatever the parser labels it. A Clause ID is a heading where:

- it is printed in bold, with nothing but bold print beside it;
- it starts at the left margin of the running text, taken as where most lines start, for odd and even pages separately (an Annex's heading may be centred instead);
- it is not in a ruled grid, the contents list, a page number or a repeated page header.

A number read on its own takes the bold print right below it as its title, so the record of 3.34 is headed by both. An abbreviation below the term (`CBFF`) stays in the text.

## The numbering check

`bvp-convert` compares the records with the printed headings and the contents list, and writes every Numbering fault to `numbering.json`. Each is charged to the Clause it makes wrong:

| Fault | Charged to |
| :-- | :-- |
| a printed heading opens no record, at any level | the Clause whose record holds it |
| a contents entry has no record, and no heading was found | the last Clause before it |
| a line much like a heading (its ID in bold) fails a heading rule, and its ID would be the next one | the Clause whose record holds it |
| a number is skipped | the last Clause before it |
| a record's heading is not printed as one, or is left out of the contents list while the Clauses beside it are listed | that Clause, and the one before, whose text it cuts off |
| a title takes in print that is not bold | that Clause |
| text is in the record of another Clause than the one it is printed under | both Clauses |
| an ID has several records, or is out of order | that Clause, and its neighbour |

The Clause gate refuses every Clause with a fault, and all of them if the check is missing or was made for other records.

- **A fault cannot be explained**, unlike a Traceability miss. An explanation would let a wrong Clause ID into a permanent Requirement ID. Conversion must be repaired.
- **A record whose heading is not recognised is refused, not merged away.** The rules may be wrong about a heading, and dropping it would move its text to another Clause in silence.
- **Scoring does not use the printed headings.** `bvp-score` still judges the parser's own output (ADR 0010), so no candidate's scores change. `clause_numbering` in the metrics counts the records, printed headings and faults of the default profile.

- **A fault charged to the front matter refuses no Clause.** It means the first Clause is missing, and Mining never reads the front matter.

## Measured on ISO 11898-1

The PDF prints 311 Clause headings, and the records are the same 311 in the same order, with all 56 terms and no fault. All 97 contents entries have a record. Every Table, formula and text decision still holds.

## Known limits

The rules describe how ISO prints headings. A heading whose number is not bold, and that neither the parser reads as one nor the contents list names, is seen only by the gap it leaves, so a last sub-clause printed that way is missed. A bold line that opens with the next number at the left margin is taken for a heading where the contents list does not reach its level. Text printed in several columns would be reported as misplaced. A Specification with another house style needs its own rules (#13).
