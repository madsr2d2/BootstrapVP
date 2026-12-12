# Verification Traceability

An open-source pipeline that turns protocol specifications into traceable, provably-checked requirements for cocotb / PyUVM testbenches of VHDL designs.

## Specification structure

**Specification**:
A published standard (e.g. ISO 11898-1) that is the normative source of truth for a design's behaviour.
_Avoid_: Spec PDF, standard document, source doc

**Clause**:
A numbered section of a Specification, identified by its Clause ID (e.g. `10.4.2.3`).
_Avoid_: Section, chapter, chunk

**Leaf clause**:
A Clause with no sub-clauses; the smallest unit a Specification is divided into.

**Figure**:
A captioned diagram in a Specification, such as a timing diagram, frame layout or state machine, often carrying Normative content not repeated in prose. Its `Figure N —` caption is what makes it a Figure, even where it is laid out like a table.
_Avoid_: Image, picture, graph

**Table**:
A grid of cells printed in a Specification, outside its cover and contents list. A `Table N —` caption, where printed, gives it its number, whatever a parser labels it; an uncaptioned Table (e.g. the CRC polynomials in 6.6.4.4) is known by its Clause and its order there. A Table split across pages is one Table in as many parts, each part on its own page (e.g. "Table 4 (continued)").
_Avoid_: Grid, matrix

**Normative text**:
Text in a Specification that imposes obligations on a conforming design.
_Avoid_: Mandatory text

**Informative block**:
A `NOTE` or `EXAMPLE` in a Specification that explains but imposes no obligation.
_Avoid_: Note text, non-normative text

## Pipeline stages

**Conversion**:
Turning a Specification PDF into agent-ready Markdown that keeps its Clauses, tables, Figures, page anchors and Informative blocks intact.
_Avoid_: Extraction, digestion, parsing (parsing is one step inside Conversion)

**Conversion profile**:
A named set of Conversion settings, recorded with each converted Specification so the output can be reproduced.
_Avoid_: Config, preset, settings

**Conversion scoring**:
Measuring Conversion against what the Specification PDF says about itself (contents, captions, NOTE/EXAMPLE lines, text layer) and against hand-checked gold, for each Conversion profile and candidate parser (`canary-score`). It judges Conversion; it is not a pipeline stage.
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

**Traceability miss**:
A place where converted text departs from the Specification's text layer: text not printed inside its own box (*invented*), or a printed line that no converted block holds (*lost*). Each is located by page and box, classified, and attributed to a Clause.
_Avoid_: Diff, error, mismatch

**Text explanation**:
A human's reason why a Traceability miss is acceptable, tied to the miss by fingerprint; it lapses when the miss changes. Only Clauses whose every miss is explained go to Mining.

**Mining**:
Deriving Requirements from converted Normative text.
_Avoid_: Extraction, digestion

## Requirements

**Requirement**:
A single atomic, testable obligation derived from Normative text, carrying a stable ID tied to its Clause.
_Avoid_: Rule, spec item, check

**Normative level**:
The strength of a Requirement's obligation: `SHALL`, `SHOULD` or `MAY`.

**Grounding**:
Confirming that a Requirement's verbatim quote actually occurs in its Specification's text.
_Avoid_: Validation, verification (overloaded with RTL verification)
