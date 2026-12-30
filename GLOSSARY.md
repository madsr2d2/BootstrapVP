# BootstrapVP

The terms of BootstrapVP (`bvp`), which turns technical Specifications into reviewed Requirements that cite the lines they rest on, for testbenches in any language or framework.

## Specification structure

**Specification**:
A published standard (e.g. ISO 11898-1) that is the normative source of truth for a design's behaviour.
_Avoid_: Spec PDF, standard document, source doc

**Clause**:
A numbered section of a Specification, identified by its Clause ID (e.g. `10.4.2.3`). People and prompts name Clauses; citations name Lines.
_Avoid_: Section, chapter

**Figure**:
A captioned diagram in a Specification, such as a timing diagram, frame layout or state machine, often carrying Normative content not repeated in prose. It is cited by its caption.
_Avoid_: Image, picture, graph

**Table**:
A grid of cells printed in a Specification, outside its cover and contents list. It is cited by the Lines of its caption and of the rows that count.
_Avoid_: Grid, matrix

**Normative text**:
Text in a Specification that imposes obligations on a conforming design.
_Avoid_: Mandatory text

**Informative block**:
A block a Specification marks as non-binding, such as an ISO `NOTE` or `EXAMPLE` or a Wishbone `OBSERVATION`. It explains but imposes no obligation.
_Avoid_: Note text, non-normative text

## Drafting

**Drafting**:
Turning the pages of a Specification into Requirements with `bvp draft`: a model derives them, code checks them, and a Comparison and a repair follow (ADR 0021).
_Avoid_: Conversion, extraction, mining

**Line**:
A printed line of the PDF, found by code and named by its page and its place on it from the top: `p12-7`. It is what Requirements cite.

**Citation**:
The Lines a claim rests on, `[p12-7]` or `[p12-7:9]`, standing right after the claim. A Requirement cites in its rule, a Question in its context.
_Avoid_: Source, quote, reference

**Binding line**:
A Line with a word that may bind, such as "shall" or "must" (`--binding`). Each is cited, or explained by a reason why nothing cites it.

**Deriving**:
The first step of Drafting: one model reads all pages in one go and writes the Requirements, Permissions, Assumptions and Open questions.
_Avoid_: Mining, extraction

**Comparison**:
The check of each Requirement, by a fresh model, against the text it cites: what is lost, changed, added or silently decided. Its findings go to a Repair, which may reject them.

**Repair**:
The step that settles the findings of code and of a Comparison, by changing the Requirements or by rejecting a finding with a reason.

**Report**:
What Drafting leaves for the reviewer besides the Requirements (`report.md`): the findings still open or rejected, and the Requirements not compared as they stand.

## Requirements

**Requirement**:
One behaviour a Specification demands that one checker can judge: one pass sentence and one comparison, with cases that differ only in a parameter. It is derived from Normative text, Tables and Figures, cites the Lines it rests on, and carries an ID such as `R12`, numbered in printed order. Once all are reviewed the IDs are frozen (`bvp review update freeze`): kept for as long as the Requirement exists, and never reused.
_Avoid_: Rule, spec item, check

**Parameter**:
Something a test of a Requirement varies, with a closed list of values. The Parameters are the coverage list of its checker: full coverage is every combination of values the rule allows.
_Avoid_: Coverpoint, variable

**Permission**:
What a Specification allows and no design can fail, so that it gets no checker and is no Requirement. It tells the checkers what they must not flag. The limit of a permission ("not before ...") is a Requirement.
_Avoid_: Optional requirement

**Question**:
A point a Specification leaves open and a Requirement rests on. It is open, answered, or accepted by a human. Where the human overrules the model's answer, the Question keeps both, and the human's reason if they gave one. The deriving model answers it if two readings can be defended: the answer, the best other answer, why, the text on both sides, and every Requirement written by it. Questions are orthogonal: any answer can be changed without changing or contradicting another. Where a passage of the text settles the point, the Requirement cites that passage and there is no question. A Requirement can be accepted once every question it rests on is.
_Avoid_: Interpretation, guess

**Assumption**:
What the deriving model calls an answer it gave itself, in its replies. In the review it is a Question that is answered.

**Default**:
A built-in rule for how to decide a kind of point the text leaves open, such as whether something is optional. The text goes before a Default, and a Default before a model's judgement. There are eight, the same in the prompts and in the `bootstrap-pv` skill.
_Avoid_: Policy, convention

**Open question**:
A Question the model could not answer: a point without which a Requirement cannot be written, and that no reading of a Specification settles: it depends on the scope of the project, or on a document that is not given. A human answers it. What a Specification leaves each design to choose is no question, but a condition of the Requirement.

**Affected Requirement**:
A Requirement that has to change because of the answer to a Question. Those written by the answer before, or that share a citation with an Open question, are only candidates: once the answer is agreed, the agent checks each, edits the affected ones and gives a reason for the others. It also searches all Requirements by topic for affected ones that cite other passages. The answer can be accepted once none is unchecked and the search is done.

**Strength**:
How strongly a Requirement binds: `SHALL`, `SHOULD` or `MAY`, by the words the Specification itself says bind. "Can" and "cannot" state possibility or capability, not an obligation. A recommendation is a Requirement too, of strength `SHOULD`.
_Avoid_: Normative level, priority

**Declarative requirement**:
A Requirement read from a statement in Normative text that has no modal verb ("The SOF consists of a single dominant bit"). Its Strength is `SHALL`.
_Avoid_: Implicit requirement

**Out-of-scope requirement**:
A Requirement the reviewer does not want checked now, such as one on the physical layer or a deferred feature. It is kept, but marked, with a reason.

**Grounding**:
Checking, in code, that a Requirement has every field and that each Line it cites exists in the PDF it was derived from. Whether the Line says what the Requirement claims is for the Comparison and the reviewer.
_Avoid_: Validation, verification (overloaded with RTL verification)
