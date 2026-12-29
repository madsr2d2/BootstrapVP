# Mining is skill-driven and exactly grounded

> **What was left of it is replaced** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): Clause bundles and Specification profiles are gone. Still valid: bvp holds no API keys, and every citation is checked by code.

> **Partly replaced by ADR 0012** (2026-12-13): Requirements are derived from Chunks and cite numbered sentences, Tables and Figures. One Clause at a time, copied quotes, prose only and the Critic pass no longer apply. ADR 0012 is built, so the Mining skill, `bvp-queue`, the Critic pass, the held-back list and Requirement IDs of the form `<Clause ID>/R<n>` are gone. Still valid: bvp holds no API keys, the Specification decides what binds, Clause bundles and Specification profiles. `bvp-score` is gone too ([ADR 0018](0018-conversion-uses-pymupdf-alone.md)).

Mining is done by an Agent Skill that Claude Code runs over Clause bundles. bvp itself makes no LLM calls: deterministic commands write the bundles (`bvp-bundle`), and validate and ground what comes back (`bvp-ground`). A Requirement's verbatim quote must occur exactly in its own Clause's converted text, with no similarity threshold. Decided in a grilling session on 2026-12-12.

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

- **`bvp-bundle` writes one bundle per Clause to `out/bundles/`**, as JSON and as the Markdown the miner reads. The front matter is no Clause and gets none. Every run deletes the earlier bundles first, so none outlives the review that let it through the gate.
- **A referenced Clause comes with its own text and the list of its direct sub-clauses, not their text.** Otherwise "see Clause 6" would pull in most of the Specification. A referenced Clause that the gate refuses is omitted, with the gate's reasons.
- **A referenced term comes as its own Clause.** Conversion gives every numbered term a record (ADR 0011).
- **A bare number counts as a reference if such a Clause exists.** If it doesn't, it is noted as missing only where it must be a reference (after "see" or "in", listed beside one that is, or with three or more parts), because `3.5` may be a value. A reference into another document is noted, never resolved here.
- **Everything in an Annex titled "(informative)" is marked informative**, like a NOTE. ([ADR 0019](0019-a-model-proposes-the-clauses-to-derive-from.md) widens this to any Clause, and to a list a human approves.)
- **The gates work per Clause and per Figure.** ADRs 0006 and 0008 made `load_mining_clauses`, which refuses all or nothing, the one entry point. `bvp-bundle` uses the same gate through `open_gate`, so one refused Clause does not stop the others. Likewise ADR 0005 refuses every crop if one is unverified, which still holds for the vision step, while a bundle omits and names only the unverified Figure. The conditions are the same code in both cases, and Mining's only way in is now the bundles. `load_mining_clauses` had no caller left and has since been removed.
- **Measured on ISO 11898-1:** all 311 Clauses, the 56 terms included, have a bundle. The only omitted references are one into ISO 11898-2 and three uncaptioned pictures.

## As built: Grounding and `requirements.toml` (#15)

`bvp-ground batch.json` validates, grounds and merges a JSON list of mined Requirements. What fails is returned with its reason. The skill runs the corrected batch with `--retry`, and what fails then goes to the rejected log (`rejected-requirements.jsonl`, one line each), never into `requirements.toml`.

- **The quote is looked up in the Clause bundle**, in its own Clause's normative prose. A quote found only in an Informative block, a Table or a context Clause is returned, and the reason says where it was found.
- **A quote may not be cut inside a word or number.** "Shall be 1" is a run of characters in "shall be 15", "1,5", "1 000" and "1<sup>5</sup>", so occurring exactly is not enough to catch a changed value.
- **A quote may run over neighbouring blocks** (a list's opening line and an item), but not over an Informative block or a Table between them. A formula counts as part of the prose around it: its LaTeX is a Verified Formula's. `page` is where it starts. The command sets it, along with `id` and `status`; a batch that gives them is refused.
- **A mined Requirement is a known one if Clause, quote and text are the same under the normalisation.** The known one is kept as the reviewer left it. A differing level, form or `out_of_scope` is reported, not applied. A reworded text is a new Requirement, reported as sharing its quote, because only a human can tell a rewording from a second obligation.
- **Only a new critic note changes a known Requirement**: it is added, and an accepted Requirement goes back to `needs_review`.
- **Every run grounds the kept Requirements again.** Their `page` follows a new conversion, and one whose quote no longer occurs is reported for the reviewer, not removed.
- **Only a second failure is counted.** A quote corrected on the retry is not in the metrics; what is in the rejected log is, split into not grounded and invalid.
- **Nothing is removed on re-mining**, since a batch may be a retry or the Critic pass's additions. `requirements.toml` also keeps the highest number each Clause has given out (`last_number`), so the number of a Requirement deleted by hand is not reused.
- **`metrics/requirements.json` holds counts only**, so it can be committed (ADR 0001).

## As built: the Mining skill and Critic pass (#16)

`/bvp-mine` is the Agent Skill in `skills/bvp-mine/` (linked from `.claude/skills/`, where Claude Code looks for it). Only a person starts it, because a run mines a whole Specification. The session that runs it only hands out batches. For each batch a miner subagent reads `MINER.md`, and then a fresh one reads `CRITIC.md`. Both share the rules in `REQUIREMENTS.md`.

- **`bvp-queue` decides what is mined, not the agent.** It puts the Clauses with normative prose in batches of about 8 000 characters, so that a miner reads closely and a run stays affordable (one subagent per Clause would be about 500). A started queue is not overwritten without `--restart`.
- **Held-back Clauses are refused by code, twice.** `specs/held-back.toml` lists the unlabelled Mining gold (#17). `bvp-queue` never queues those Clauses, and `bvp-ground` refuses a batch that mines one as a whole, without logging it: a rejected log with its Requirements would give the gold away. If the list is missing, neither command runs.
- **The Critic pass flags a Requirement by its ID**: `{"flag": "6.2/R1", "note": "..."}`. Copying out the quote and text instead would turn a slip in the copy into a new Requirement. The critic gets the kept Requirements with no status, note or source (`bvp-queue --critic N`).
- **Grounding runs wait for each other**, since several subagents ground at once and each run rewrites `requirements.toml` whole.
- **An ISO Scope is not mined**: the ISO/IEC Directives allow no requirements in it. A "Note 1 to entry" under a term is, because they allow requirements there.
- **The metrics count the Critic pass**: miner Requirements it flagged, and Requirements it added.
- **Mining anew is not idempotent.** A reworded Requirement enters as a second one with the same quote (#15), so an interrupted run is carried on, not restarted.

## As built: Specification profiles (#13)

A Specification profile is a TOML file in `specs/profiles/`. `bvp-convert`, `bvp-review` and `bvp-score` take it as `--specification-profile` (ISO 11898-1's by default). `bvp-convert` records it as `specification-profile.json` beside its output, where `bvp-bundle` reads it.

- **Every function that reads house style takes the profile, with no default.** A forgotten profile would silently read Wishbone as ISO.
- **Wishbone B4 prints `Illustration 1-2: …` under its Figures**, though its text calls them "Figure 1-2". Figure numbers are therefore a whole number or a text such as `3-5`.
- **Wishbone repeats some captions in the text before the Figure.** The last one printed is the Figure's, and prose that opens with the caption of a Figure pictured elsewhere stays prose.
- **An Informative label's extent is part of the profile.** ISO's `NOTE` marks the block it opens. Wishbone's `OBSERVATION 4.00` stands on a line of its own, so it marks everything up to the next label that binds, or the end of the Clause. Wishbone's untagged prose is never mined, so marking too much costs nothing.
- **The Normative levels are recorded but not used yet.** They are there for the Mining skill. Conversion only uses Wishbone's labels, to see where an Informative passage ends.
- **Not covered yet:** `bvp.mining.references` still reads references as ISO prints them, so "Figure 3-5" is taken for a range, 3 to 5, and a Wishbone bundle lacks the Figures and Tables it refers to. Wishbone's contents list, with underscore leaders, is not recognised as one either.
- **Wishbone's Figures have no region yet**: a frame is drawn around each drawing and its caption, and the region is looked for above the caption. The reviewer would have to draw every box.
- **Measured on Wishbone B4:** all 70 Figures and all 14 captioned Tables are registered, and no list-marker miss is left. The 14 Table captions are still misses, because Wishbone prints them inside the Table's own frame, as its first row.

## Considered options

- **LLM calls from bvp through the Claude API**: rejected. The charter avoids making engineers manage another set of API keys, and ADR 0004 already routes model work through Claude Code.
- **Mining only modal verbs**: rejected. It would miss ISO's declarative obligations, which testbenches need most.
