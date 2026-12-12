# Mining is skill-driven and exactly grounded

Mining is done by an Agent Skill that Claude Code runs over Clause bundles. canary itself makes no LLM calls: deterministic commands write the bundles (`canary-bundle`), and validate and ground what comes back (`canary-ground`). A Requirement's verbatim quote must occur exactly in its own Clause's converted text, with no similarity threshold. Decided in a grilling session on 2026-12-12.

Three points depart from the project charter, which planned a cross-family ensemble and `rapidfuzz` grounding:

- **One model family plus a Critic pass, not a cross-family union.** Each bundle is mined once. Then a Critic pass, a fresh read without the miner's reasoning, flags dropped "not"s, softened mandates and misread values, and may add Requirements the miner missed (`source: critic`, `needs_review`), but never deletes or edits one. The ensemble waits until Mining recall, measured against blind hand-labelled Mining gold for 10 ISO Clauses, shows that one family misses Requirements.
- **Exact Grounding, not `partial_ratio >= 85`.** The quote must occur in its Clause's converted text under ADR 0006's normalisation, and that text is already traced to the printed page. This gives an unbroken chain from quote to PDF. A threshold that passes typographic noise also passes a dropped "not" or a changed digit (ADR 0006's argument). A Requirement that fails Grounding is sent back to the miner once with the reason. If it fails again it goes to a rejected log, never into `requirements.toml`, and the failures are counted in the metrics.
- **The Specification decides what binds.** Each Specification has a Normative vocabulary, kept in its Specification profile beside its caption patterns, Informative-block markers and list glyphs. That profile describes the document's typography; it is not per-PDF parser tuning, which ADR 0003 still rules out. For ISO, the verbal forms of the ISO/IEC Directives: shall → `SHALL`, should → `SHOULD`, may/need not → `MAY`, while can/cannot are not obligations. ISO states much of its frame format and bit timing without a modal verb, so declarative statements in Normative text are mined too, as `SHALL` marked `form: declarative`. Wishbone B4 tags its own obligations: RULE, RECOMMENDATION and PERMISSION bind, while OBSERVATION and SUGGESTION are informative and its untagged prose is context only. Wishbone says so itself: "Any text not labeled with one of these keywords describes the operation in a narrative style."

## Also decided

- A Requirement's ID is `<Clause ID>/R<n>`. It is numbered when the Requirement is first accepted, kept across re-mining by matching on quote and text, and never reused. Several Requirements may share one quote sentence, each stating one obligation.
- A Clause bundle holds the Clause plus the Clauses, Tables and Figures it refers to, one level deep. Only Verified Tables and Figures are included, a Figure as its crop. An omitted item is noted in the bundle.
- First version: Requirements come from prose only. Requirements from Table rows need their own Grounding rule, a quote matched to a cell.
- The charter's `layer` taxonomy is dropped. An `out_of_scope` flag marks Requirements a digital testbench cannot check.
- `requirements.toml` is kept per Specification, with a status for each Requirement (`needs_review`, `accepted`, `rejected` with a reason), and reviewed as a git diff. ISO's is gitignored (ADR 0001); Wishbone's is committed.
- Recall matching: each gold Requirement pairs with at most one mined Requirement in the same Clause, with overlapping quotes and the same Normative level, and the pairing is chosen to maximise matches. It is deterministic. An LLM judge would itself need checking.

## As built: Clause bundles (#14)

- **`canary-bundle` writes one bundle per Clause to `out/bundles/`**, as JSON and as the Markdown the miner reads. The front matter is no Clause and gets none. Every run deletes the earlier bundles first, so none outlives the review that let it through the gate.
- **A referenced Clause comes with its own text and the list of its direct sub-clauses, not their text.** Otherwise "see Clause 6" would pull in most of the Specification. A referenced Clause that the gate refuses is omitted, with the gate's reasons.
- **A referenced term comes as its own entry.** Conversion misses most headings in Clause 3, so one record holds several terms. They are split where a bare ID is printed on its own.
- **A bare number counts as a reference if such a Clause exists.** If it doesn't, it is noted as missing only where it must be a reference (after "see" or "in", listed beside one that is, or with three or more parts), because `3.5` may be a value. A reference into another document is noted, never resolved here.
- **Everything in an Annex titled "(informative)" is marked informative**, like a NOTE.
- **The gates work per Clause and per Figure.** ADRs 0006 and 0008 made `load_mining_clauses`, which refuses all or nothing, the one entry point. `canary-bundle` uses the same gate through `open_gate`, so one refused Clause does not stop the others. Likewise ADR 0005 refuses every crop if one is unverified, which still holds for the vision step, while a bundle omits and names only the unverified Figure. The conditions are the same code in both cases, and Mining's only way in is now the bundles.
- **Measured on ISO 11898-1:** all 260 Clauses have a bundle. The only omitted references are one into ISO 11898-2 and three uncaptioned pictures.

## Considered options

- **LLM calls from canary through the Claude API**: rejected. The charter avoids making engineers manage another set of API keys, and ADR 0004 already routes model work through Claude Code.
- **Mining only modal verbs**: rejected. It would miss ISO's declarative obligations, which testbenches need most.
