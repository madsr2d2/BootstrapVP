# What a Requirement is

One atomic, testable obligation, quoted from the Clause's own normative prose.

## Which statements bind

The Specification profile (`out/conversion/specification-profile.json`) decides, in `normative_vocabulary`:

- `marked_by: "verbal form"` (ISO): a statement binds at the level `levels` gives its verbal form. Its `form` is `modal`.
- `marked_by: "label"` (Wishbone): only text under a label in `levels` binds, at that label's level, whatever verbs it uses. Its `form` is `modal`.
- `declarative: true`: a statement with no modal verb binds too, as `SHALL` with `form: "declarative"`, if it says what a conforming design does or what its frames, fields, bits, states or timing are: "The SOF consists of a single dominant bit."

These impose nothing, so leave them out:

- "can" and "cannot", which state possibility, in any wording;
- blocks marked `[Informative: context, never mined]`;
- everything under the bundle's `# Context` heading, which is there to understand the Clause by;
- Table rows and Figures. A sentence that binds the design to one ("shall be as given in Table 4") is a Requirement; what is in the rows is not, for now;
- an ISO Scope (Clause 1), which says what the document covers; its obligations are stated later;
- definitions of terms and abbreviations, purposes and reasons, and sentences that only say where something is specified. An ISO "Note 1 to entry" under a term is no Informative block: what it says of the design binds.

## One obligation each

Split a sentence that states several obligations: each gets a Requirement, and they may share the quote. "A node shall stop and shall clear its counter" is two. A list under "shall:" is one per item. Keep together what only makes sense together: a condition or exception and its obligation, one value and its tolerance, or alternatives of which a design needs only one.

State an obligation the Clause repeats only once, from its fullest wording.

## Fields

```json
{
  "clause_id": "6.2",
  "normative_level": "SHALL",
  "form": "modal",
  "verbatim_quote": "A node shall not send more than 8 bits.",
  "requirement_text": "A node never sends more than 8 bits.",
  "out_of_scope": false
}
```

- `verbatim_quote`: copied character for character from the bundle, one unbroken run of text in whole words and numbers, `<sub>`, `<sup>` and LaTeX included. Take the whole sentence. For a list item, take the list's opening line through to the item. It may run over neighbouring blocks but not over an Informative block or a Table.
- `requirement_text`: the obligation in one sentence that stands on its own. Name the subject that "it" or "this" refers to, with its frame format or mode if the Clause limits it to one. Keep every "not", condition, exception, value and unit, and the strength: `SHALL` reads as fact or "shall", `SHOULD` as "should", `MAY` as "may". Take every value from the quote.
- `out_of_scope`: `true` for what a digital testbench, driving and sampling the design's digital signals, cannot check: voltages and other analogue properties, the cable and transceiver hardware, oscillator hardware, how people plan a network or write documentation.
