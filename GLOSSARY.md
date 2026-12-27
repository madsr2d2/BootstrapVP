# Verification Traceability

An open-source pipeline that turns protocol specifications into traceable, provably-checked requirements for cocotb / PyUVM testbenches of VHDL designs.

## Specification structure

**Specification**:
A published standard (e.g. ISO 11898-1) that is the normative source of truth for a design's behaviour.
_Avoid_: Spec PDF, standard document, source doc

**Clause**:
A numbered section of a Specification, identified by its Clause ID (e.g. `10.4.2.3`). A numbered term (e.g. `3.34`) is a Clause too.
_Avoid_: Section, chapter

**Leaf clause**:
A Clause with no sub-clauses; the smallest unit a Specification is divided into.

**Chunk**:
The part of a Specification a model reads in one go: whole Clauses that follow each other, cut along the Specification's own sections and as large as a size limit allows. A long section (e.g. 6.6) becomes several Chunks.
_Avoid_: Chapter (the Specification has its own), reading unit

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

**Clause role**:
What a Clause is to the Requirements: it *binds*, or it only *explains*, which means it is background (ADR 0019). Requirements are derived from every Clause that is not background.
_Avoid_: Clause type, relevance

## Pipeline stages

**Conversion**:
Turning a Specification PDF into agent-ready Markdown that keeps its Clauses, tables, Figures, page anchors and Informative blocks intact.
_Avoid_: Extraction, digestion, parsing (parsing is one step inside Conversion)

**Specification profile**:
A Specification's house style: how it writes Figure and Table captions, how it marks Informative blocks, its list glyphs, and its Normative vocabulary. Each Specification has its own; the converter itself has no settings (ADR 0018).
_Avoid_: Spec config

**Selection**:
Giving each Clause its role: a model proposes, code checks, a human approves (`bvp select`). The approved roles are part of the Specification profile.
_Avoid_: Filtering, exclusion step

**Figure crop**:
An image of a Verified Figure cut from its region on its page of the Specification, recorded with its provenance (page, region, source, verdict or agreement). Only Verified Figures have one; a Figure not verified yet may have a **provisional crop** of the region found for it, which Chunks carry marked unverified (ADR 0017).
_Avoid_: Picture, image, screenshot

**Figure registry**:
Every Figure of a Specification with its number, caption, page and region, located from its caption in the PDF.

**Figure review**:
The human check of each Figure in the registry: either confirming its region and caption pairing, or drawing the right box.

**Verified Figure**:
A Figure trusted downstream: a human confirmed its current region and caption pairing on the card of a Requirement or question citing it. Conversions made with docling also hold *auto-checked* Figures, where two readings agreed (ADR 0018). A card citing a Figure cannot be accepted until it is a Verified Figure (ADR 0017).
_Avoid_: Checked figure, approved figure

**Table registry**:
Every Table part of a Specification with its number (if captioned), caption, Clause and page, each caption located in the PDF and paired with the grid printed below it.

**Table review**:
The human check of each Table part's converted grid against the page: either confirming the grid, or marking it wrong and writing the right cells.

**Verified Table**:
A Table part whose current converted grid a human has confirmed, or whose cells the reviewer wrote instead. Conversions made with docling also hold *auto-checked* Tables, where two readings agreed (ADR 0018). A card citing a Table cannot be accepted until it is verified (ADR 0017). Only a human-confirmed grid is table gold.
_Avoid_: Checked table, approved table

**Rebuilt**:
Said of a Table or formula whose content comes from the PDF's own lines and character positions, by fixed rules, and not from a model. It still needs a human to verify it where a Requirement or question cites it.

**Table proposal**:
The last resort, for a Table the rules cannot rebuild: cells prepared for a Table known to be converted wrong, shown in Table review for the reviewer to accept. It verifies nothing until accepted.

**Formula review**:
The human check of the LaTeX converted for each formula against the page: either confirming it, or marking it wrong and writing the right LaTeX.

**Verified Formula**:
A formula whose current converted LaTeX a human has confirmed in Formula review, or whose LaTeX the reviewer wrote or accepted instead. A card citing a formula cannot be accepted until it is verified (ADR 0017).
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
A human's reason why a Traceability miss is acceptable (header or footer, formula layout, artefact, or other with a note), tied to the miss by fingerprint; it lapses when the miss changes. Only Clauses whose every miss is explained go to Deriving.

**Numbering fault**:
A disagreement about Clause numbering between the converted Clauses, the Clause headings printed in the PDF and its contents list: a Clause missing, misplaced, duplicated, skipped or out of order, or text held by another Clause than the one it is printed under. It is charged to the Clause whose converted text it makes wrong, which does not go to Deriving, and it cannot be explained away.
_Avoid_: Numbering miss, numbering error

**Repair**:
A mechanical correction of a Traceability miss, taken from the PDF's text layer under an exact condition and recorded on what it corrected.

**Must-fix miss**:
A Traceability miss a human has judged unacceptable: Conversion must be repaired there. It stays unexplained, so its Clause does not go to Deriving.
_Avoid_: Rejected miss, wrong miss

**Clause bundle**:
What a Chunk is assembled from, one per Clause: its converted text, plus the Clauses, Tables and Figures it refers to, as context.

**Deriving**:
Writing the Requirements of a Chunk from its Normative text, Tables and Figures, read as a whole (ADR 0012). It replaces Mining, which went one Clause bundle at a time (ADR 0009).
_Avoid_: Mining (for new work), extraction

**Comparison**:
The check of each Requirement, by a fresh model, against the text it cites: what is lost, changed or added. Its findings go to repair, which may reject them.
_Avoid_: Critic pass (the check that belonged to Mining)

**Joining**:
Bringing the Requirements of all Chunks to one set: merging those one checker can judge, answering open questions another Chunk settles, and deciding contradictions from the text of both sides.

**Mining gold**:
What a human marked by hand in a few Clauses as obliging a design: sentences, Table rows and Figures. Recall is measured against it.

## Requirements

**Requirement**:
One behaviour a Specification demands that one checker can judge: one pass sentence and one comparison, with cases that differ only in a parameter. It is derived from Normative text, Tables and Figures, cites each of them, and carries an ID such as `R12`, numbered in printed order. Once the whole Specification is joined the IDs are frozen: kept for as long as the Requirement exists, and never reused.
_Avoid_: Rule, spec item, check

**Parameter**:
Something a test of a Requirement varies, with a closed list of values. The Parameters are the coverage list of its checker: full coverage is every combination of values the rule allows.
_Avoid_: Coverpoint, variable

**Black-box Requirement**:
A Requirement whose checker needs only what the interfaces of a design show. The others name what must be seen inside.

**Permission**:
What a Specification allows and no design can fail, so that it gets no checker and is no Requirement. It tells the checkers what they must not flag. The limit of a permission ("not before ...") is a Requirement.
_Avoid_: Optional requirement

**Question**:
A point a Specification leaves open and a Requirement rests on. It is open, answered, or accepted by a human. The deriving model answers it if two readings can be defended: the answer, the best other answer, why, the text on both sides, and every Requirement written by it. Questions are orthogonal: any answer can be changed without changing or contradicting another. Where a passage of the text settles the point, the Requirement cites that passage and there is no question. A Requirement can be accepted once every question it rests on is.
_Avoid_: Interpretation, guess

**Assumption**:
What the deriving model calls an answer it gave itself, in its replies. In the review it is a Question that is answered.

**Policy**:
A rule the user of the tool sets once for how to decide a kind of unclear point, such as whether something is optional. The text of a Specification goes before a Policy, and a Policy before a model's judgement.
_Avoid_: Default, convention

**Open question**:
A Question the model could not answer: a point without which a Requirement cannot be written, and that no reading of a Specification settles: it depends on the scope of the project, or on a document that is not given. A human answers it. What a Specification leaves each design to choose is no question, but a condition of the Requirement.

**Affected Requirement**:
A Requirement that has to change because of the answer to a Question. Those written by the answer before, or that share a citation with an Open question, are only candidates: once the answer is agreed, the agent checks each, edits the affected ones and gives a reason for the others. It also searches all Requirements by topic for affected ones that cite other passages. The answer can be accepted once none is unchecked and the search is done.

**Normative level**:
The strength of a Requirement's obligation: `SHALL` (shall, shall not), `SHOULD` (should, should not) or `MAY` (may, need not). "Can" and "cannot" state possibility or capability, not an obligation, and never make a Requirement.

**Normative vocabulary**:
A Specification's own rules for which statements bind and at what Normative level, part of its Specification profile. For ISO these are the verbal forms (shall, should, may) plus declarative statements; for Wishbone, its RULE, RECOMMENDATION and PERMISSION tags.

**Declarative requirement**:
A Requirement read from a statement in Normative text that has no modal verb ("The SOF consists of a single dominant bit"). Its Normative level is `SHALL`.
_Avoid_: Implicit requirement

**Out-of-scope requirement**:
A Requirement a digital testbench cannot check, such as one on the physical layer. It is kept, but marked.

**Grounding**:
Tying a Requirement to the printed text it rests on (`bvp ground`). Each citation must name a sentence, Table or Figure that exists and binds; code looks its text up, and that text is itself traced to the printed page.
_Avoid_: Validation, verification (overloaded with RTL verification)
