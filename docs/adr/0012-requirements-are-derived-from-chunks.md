# Requirements are derived from large chunks and checked against what they cite

A model reads a Chunk of a Specification in one go: whole neighbouring Clauses, up to a size limit, with its Tables and Figures, and writes the Requirements a verification engineer would put in a test plan. Each Requirement cites the sentences, Tables and Figures it rests on. Code checks the citations, a fresh model checks each Requirement against the text it cites, and the chunks' Requirements are then joined into one set. This replaces Mining one Clause at a time (ADR 0009). Decided on 2026-12-13, after prototypes on the maintainer's local branch `prototype/canary-distil`.

## Why

Mining Clause by Clause gave 1,153 Requirements for ISO 11898-1. That is an inventory of sentences, not the set its authors had in mind, and nobody builds 1,153 checkers. A Clause read alone looks full of obligations, because the reader cannot see that its neighbours describe the same mechanism.

Grouping the 1,153 afterwards also failed. Independent groupings agreed only 0.45 to 0.60 (adjusted Rand index), and a full run took 5.6 million tokens to reach 254.

Read by Chunk, with an agreed size rule:

| | Mined | Derived | Joined |
|---|---|---|---|
| 7.5 | 40 | 7 | |
| 6.4 and 6.5 | 91 | 31 | 22 |

All prototype runs together took about 290,000 tokens.

## What is decided

- **A Requirement is one behaviour that one checker can judge**: one trigger, one pass criterion. The steps of one sequence, the two sides of one condition, a behaviour with the disturbances it must withstand, and one comparison over many fields each stay in one Requirement. It is no longer atomic per sentence.
- **Its fields**: `rule` (everything fixed, also tables), `watches` (what is compared with what), `internal` (the watched things no interface shows), `when` (only the situation), `passes` (only the outcome), `parameters` (what a test varies), the Normative level, and its citations. Values in `parameters` are suggestions for a test, not the Specification's words.
- **An empty `internal` makes it a black-box Requirement.** It can be checked on any design from outside.
- **Sentences, Tables and Figures are all evidence**, also a Table or Figure the Chunk refers to in another Clause. Informative text is not. A Figure captioned as an example is cited beside the rule it shows, never alone.
- **The model cites numbers, not quotes.** Code numbers the sentences and looks the text up, so a quote cannot be wrong. The chain from Requirement to printed page stays unbroken. This replaces exact Grounding of copied quotes.
- **Nothing has to be set aside.** Sentences with a binding word that nobody cites are reported by code. All other uncited text is passed over.
- **The check is one verdict per Requirement**: what is lost, changed or added against the cited text. Of nine planted errors, an open search by Sonnet 5.5 with hints found 5, and this form with Opus 5.5 found 8. Neither gave a false alarm.
- **Repair may reject a finding**, with a reason, and makes the smallest change that settles an accepted one.
- **The join sees Requirements, open questions and Clause titles, not the text.** It merges, answers a question only where another Chunk settles it, and reports contradictions. Code carries the citations over. The check then runs on the joined set, with the answers.
- **Open questions are a result.** Where the Specification is unclear, the model asks instead of deciding.
- **Every step has a token cap**, and replies are kept, so a rerun repeats no paid call.

## Consequences

- `requirements.toml` gets a new schema. The 1,153 mined Requirements stay as a local comparison and are not migrated.
- An ID still reads `<Clause ID>/R<n>`. The Clause is the one that states the main rule, and the other citations may lie elsewhere.
- Held-back Clauses stay out of every Chunk, as before. No Requirement may be derived from them until their gold is labelled.
- Mining gold changes (#17): it marks what a Clause obliges, not how that is cut into Requirements, so recall does not depend on size.
- canary itself still makes no LLM calls, and Specification text still goes to Claude only (ADR 0001).

## As built: Chunks (#21)

`canary-chunks` cuts the Clause bundles into Chunks and writes `out/chunks/`, as the Markdown a model reads and as JSON with the text behind every ID a Requirement may cite.

- **A section that fits the limit is one Chunk; one that does not is cut into its sub-sections**, and small neighbours are read together. Parts of a cut sub-section are not joined with the next one, and the Specification's main sections are never joined. One Clause is never cut. The limit counts the Chunk's own text, 15 000 characters by default: the largest Chunk tried in the prototype had about that much.
- **A captioned Table or Figure is cited by its printed name** (`Table 4`), everything else by its number in its Clause (`6.4.3-2`). Uncaptioned Tables and formulas count along with the sentences.
- **Cutting text into sentences changes no character of it**, so a citation leads to exactly what the Clause bundle holds.
- **Nothing in an informative Annex can be cited**, a Figure included. Such a Chunk is written, but holds no evidence.
- **The Tables and Figures of a held-back Clause are left out too**, and named as held back, so that the model does not ask about the gap.
- **Measured on ISO 11898-1:** the 301 Clauses not held back are in 20 Chunks, each Clause in one. Two hold nothing that binds. 6.6 is cut into five, the largest with 140 citable items.

## Not settled yet

- Whether the same join, run twice, gives the same set. Three joins with changing prompts gave 20, 18 and 22.
- Whether the parts of 6.6 derive as well as the smaller Chunks tested so far. They are denser, with up to 13 Figures each.
- Whether the check finds Requirements that overlap, or that bind the user and not the design.
- Keeping IDs when a Chunk is derived again, now that there is no quote to match on.

## Considered options

- **Grouping mined Requirements**: rejected, see above.
- **A cross-family ensemble for the first read**: postponed. It would send Specification text to another provider, which ADR 0001 does not allow, and no blind spot has been shown yet.
- **Proposing many candidates and choosing a minimal cover in code**: not built. Two reads of one chunk cited nearly the same sentences and differed only in size, which the size rule settles more cheaply.
