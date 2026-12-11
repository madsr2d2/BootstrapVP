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
A captioned diagram in a Specification (`Figure N —`), such as a timing diagram, frame layout or state machine, often carrying Normative content not repeated in prose.
_Avoid_: Image, picture, graph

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
