# Verification Traceability

An open-source pipeline that turns protocol specifications into traceable, provably-checked requirements for cocotb / PyUVM testbenches of VHDL designs.

## Specification structure

**Specification**:
A published standard (e.g. ISO 11898-1) that is the normative source of truth for a design's behaviour.
_Avoid_: Spec PDF, standard document, source doc

**Clause**:
A numbered section of a Specification, identified by its Clause ID (e.g. `10.4.2.3`). A numbered term (e.g. `3.34`) is a Clause too.
_Avoid_: Section, chapter, chunk

**Leaf clause**:
A Clause with no sub-clauses; the smallest unit a Specification is divided into.

**Figure**:
A captioned diagram in a Specification, such as a timing diagram, frame layout or state machine, often carrying Normative content not repeated in prose. Its caption (ISO's `Figure N —`, Wishbone's `Illustration N-M:`) is what makes it a Figure, even where it is laid out like a table.
_Avoid_: Image, picture, graph

**Table**:
A grid of cells printed in a Specification, outside its cover and contents list. A caption (`Table N —` in ISO), where printed, gives it its number, whatever a parser labels it; an uncaptioned Table (e.g. the CRC polynomials in 6.6.4.4) is known by its Clause and its order there. A Table split across pages is one Table in as many parts, each part on its own page (e.g. "Table 4 (continued)").
_Avoid_: Grid, matrix

**Normative text**:
Text in a Specification that imposes obligations on a conforming design.
_Avoid_: Mandatory text

**Informative block**:
A block a Specification marks as non-binding, such as an ISO `NOTE` or `EXAMPLE` or a Wishbone `OBSERVATION`. It explains but imposes no obligation.
_Avoid_: Note text, non-normative text

## Pipeline stages

**Conversion**:
Turning a Specification PDF into agent-ready Markdown that keeps its Clauses, tables, Figures, page anchors and Informative blocks intact.
_Avoid_: Extraction, digestion, parsing (parsing is one step inside Conversion)

**Conversion profile**:
A named set of Conversion settings, recorded with each converted Specification so the output can be reproduced.
_Avoid_: Config, preset, settings

**Specification profile**:
A Specification's house style: how it writes Figure and Table captions, how it marks Informative blocks, its list glyphs, and its Normative vocabulary. It describes the document, where a Conversion profile tunes the parser; each Specification has its own.
_Avoid_: Spec config

**Conversion scoring**:
Measuring Conversion against what the Specification PDF says about itself (contents, captions, NOTE/EXAMPLE lines, text layer) and against hand-checked gold, for each Conversion profile (`canary-score`). It judges Conversion; it is not a pipeline stage.
_Avoid_: Bake-off, benchmark

**Figure crop**:
An image of a Verified Figure cut from its region on its page of the Specification, recorded with its provenance (page, region, source, verdict). Only Verified Figures have one.
_Avoid_: Picture, image, screenshot

**Figure registry**:
Every Figure of a Specification with its number, caption, page and region, located from its caption in the PDF.

**Figure review**:
The human check of each Figure in the registry: either confirming its region and caption pairing, or drawing the right box.

**Verified Figure**:
A Figure whose current region and caption pairing a human has confirmed in Figure review. Only Verified Figures go downstream.
_Avoid_: Checked figure, approved figure

**Table registry**:
Every Table part of a Specification with its number (if captioned), caption, Clause and page, each caption located in the PDF and paired with the grid printed below it.

**Table review**:
The human check of each Table part's converted grid against the page: either confirming the grid, or marking it wrong and writing the right cells.

**Verified Table**:
A Table part whose current converted grid a human has confirmed in Table review, or whose cells the reviewer wrote instead. Only Verified Tables go downstream, and a Verified Table's grid is table gold.
_Avoid_: Checked table, approved table

**Rebuilt**:
Said of a Table or formula whose content comes from the PDF's own lines and character positions, by fixed rules, and not from a parser's model. The parser only says where it is. It still needs a human to verify it.

**Table proposal**:
The last resort, for a Table the rules cannot rebuild: cells prepared for a Table known to be converted wrong, shown in Table review for the reviewer to accept. It verifies nothing until accepted.

**Formula review**:
The human check of the LaTeX converted for each formula against the page: either confirming it, or marking it wrong and writing the right LaTeX.

**Verified Formula**:
A formula whose current converted LaTeX a human has confirmed in Formula review, or whose LaTeX the reviewer wrote or accepted instead. Only Verified Formulas go downstream.
_Avoid_: Checked formula, approved formula

**Formula proposal**:
The last resort, for a formula the rules cannot rebuild: LaTeX prepared for it, shown in Formula review for the reviewer to accept. It verifies nothing until accepted.

**Script**:
A subscript or superscript in a Specification, written `t<sub>q</sub>` or `x<sup>13</sup>` in converted text. It is read from the PDF's text layer, never guessed, and counts as part of the text.

**Traceability miss**:
A place where converted text departs from the Specification's text layer: text not printed inside its own box (*invented*), or a printed line that no converted block holds (*lost*). Each is located by page and box, classified, and attributed to a Clause.
_Avoid_: Diff, error, mismatch

**Text review**:
The human decision on each Traceability miss: either explaining it, or marking it Must fix.

**Text explanation**:
A human's reason why a Traceability miss is acceptable (header or footer, formula layout, artefact, or other with a note), tied to the miss by fingerprint; it lapses when the miss changes. Only Clauses whose every miss is explained go to Mining.

**Numbering fault**:
A disagreement about Clause numbering between the converted Clauses, the Clause headings printed in the PDF and its contents list: a Clause missing, misplaced, duplicated, skipped or out of order, or text held by another Clause than the one it is printed under. It is charged to the Clause whose converted text it makes wrong, which does not go to Mining, and it cannot be explained away.
_Avoid_: Numbering miss, numbering error

**Repair**:
A mechanical correction of a Traceability miss, taken from the PDF's text layer under an exact condition and recorded on what it corrected.

**Must-fix miss**:
A Traceability miss a human has judged unacceptable: Conversion must be repaired there. It stays unexplained, so its Clause does not go to Mining.
_Avoid_: Rejected miss, wrong miss

**Clause bundle**:
What Mining reads for one Clause: its converted text, plus the Clauses, Tables and Figures it refers to, as context.

**Mining**:
Deriving Requirements from converted Normative text, one Clause bundle at a time.
_Avoid_: Extraction, digestion

**Critic pass**:
A fresh read of a Clause bundle and the Requirements mined from it, without the miner's reasoning, that flags the Requirements that drop a "not", soften a mandate or misread a value. It may add the Requirements Mining missed, but never deletes or edits one.

**Mining gold**:
Requirements a human wrote by hand for a few Clauses, against which Mining's recall is measured.

**Held-back Clause**:
A Clause that must not be mined for now, such as a Mining gold Clause a human has not labelled yet. It may still be context in another Clause's bundle.
_Avoid_: Excluded Clause, skipped Clause

## Requirements

**Requirement**:
A single atomic, testable obligation derived from Normative text, carrying a stable ID tied to its Clause (e.g. `10.4.2.3/R2`). Its ID is kept for as long as the Requirement exists, and never reused. Several Requirements may quote the same sentence.
_Avoid_: Rule, spec item, check

**Normative level**:
The strength of a Requirement's obligation: `SHALL` (shall, shall not), `SHOULD` (should, should not) or `MAY` (may, need not). "Can" and "cannot" state possibility or capability, not an obligation, and are never mined.

**Normative vocabulary**:
A Specification's own rules for which statements bind and at what Normative level, part of its Specification profile. For ISO these are the verbal forms (shall, should, may) plus declarative statements; for Wishbone, its RULE, RECOMMENDATION and PERMISSION tags.

**Declarative requirement**:
A Requirement read from a statement in Normative text that has no modal verb ("The SOF consists of a single dominant bit"). Its Normative level is `SHALL`.
_Avoid_: Implicit requirement

**Out-of-scope requirement**:
A Requirement a digital testbench cannot check, such as one on the physical layer. It is kept, but marked.

**Grounding**:
Confirming that a Requirement's verbatim quote occurs exactly in its own Clause's converted text, which is itself traced to the Specification's printed text. There is no similarity threshold.
_Avoid_: Validation, verification (overloaded with RTL verification)
