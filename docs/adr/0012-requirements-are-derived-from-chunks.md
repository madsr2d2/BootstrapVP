# Requirements are derived from large chunks and checked against what they cite

> **Partly replaced** ([ADR 0021](0021-draft-from-pages-in-one-go.md), 2026-12-29): Chunks and Joining are gone, as the model reads all pages in one go. Still valid: checker-sized Requirements, citations checked by code, and a Comparison by a fresh model followed by a repair.

A model reads a Chunk of a Specification in one go: whole neighbouring Clauses, up to a size limit, with its Tables and Figures, and writes the Requirements a verification engineer would put in a test plan. Each Requirement cites the sentences, Tables and Figures it rests on. Code checks the citations, a fresh model checks each Requirement against the text it cites, and the chunks' Requirements are then joined into one set. This replaces Mining one Clause at a time (ADR 0009). Decided on 2026-12-13, after prototypes on a local branch, since deleted.

> **Changed since:** nothing is held back any more: every Clause goes into a Chunk, and `specs/held-back.toml` is gone. The prompts and scripts moved from the skill into `bvp.derive` (`bvp derive`, `bvp join`, `bvp revise`), which starts the harness you choose (`--harness`) and holds no API key. A run that stops leaves `unfinished.json`, not `answer.json`. An unclear point is now decided and recorded as an Assumption instead of asked, and the join decides contradictions with the cited text of both sides (ADR 0020).

## Why

Mining Clause by Clause gave 1,153 Requirements for ISO 11898-1. That is an inventory of sentences, not the set its authors had in mind, and nobody builds 1,153 checkers. A Clause read alone looks full of obligations, because the reader cannot see that its neighbours describe the same mechanism.

Grouping the 1,153 afterwards also failed. Independent groupings agreed only 0.45 to 0.60 (adjusted Rand index), and a full run took 5.6 million tokens to reach 254.

Read by Chunk, with an agreed size rule:

| | Mined | Derived | Joined |
|---|---|---|---|
| 7.5 | 40 | 7 | |
| 6.4 and 6.5 | 91 | 31 | 22 |
| 6.6.13 to 6.6.21, with the final rules | | 44 | 36 |

The first prototype runs together took about 290,000 tokens. The last row took 177,537, with check and join.

## What is decided

- **A Requirement is one behaviour that one checker can judge**, and there are as few as can be. Two are one if a single pass sentence judges both by the same comparison, the same thing watched against the same thing, and they differ only in a parameter, such as a size, a setting or a cause. A case that needs a comparison, a calculation or exceptions of its own is a Requirement of its own, also when its outcome is the same as another's. It is no longer atomic per sentence.
- **The model plans before it writes**: it notes each behaviour, sorts them into checkers, and then writes one Requirement per checker. A Requirement once written is hard to extend, so without a plan it starts a new one instead.
- **A bare permission is not a Requirement.** No design can fail it. It goes to a list of its own, so that no checker flags what is allowed. Its limit ("not before ...") is a Requirement.
- **Every sentence nothing cites has a reason.** One fault of the prototype was a mandatory limit stated without "shall" and silently left out.
- **Its fields**: `rule` (everything fixed, also tables), `watches` (what is compared with what), `internal` (the watched things no interface shows), `when` (only the situation), `passes` (only the outcome), `parameters` (what a test varies, with a closed list of values: the checker's coverage list, fully covered by every combination the rule allows), the Normative level, and its citations. Values in `parameters` are suggestions for a test, not the Specification's words. Since renamed: `watches` is `monitor`, `internal` is `white_box_signals`, `parameters` is `coverage`, and `trigger` holds both `when` and `passes`.
- **An empty `internal` makes it a black-box Requirement.** It can be checked on any design from outside.
- **Sentences, Tables and Figures are all evidence**, also a Table or Figure the Chunk refers to in another Clause. Informative text is not. A Figure captioned as an example is cited beside the rule it shows, never alone.
- **The model cites numbers, not quotes.** Code numbers the sentences and looks the text up, so a quote cannot be wrong. The chain from Requirement to printed page stays unbroken. This replaces exact Grounding of copied quotes.
- **The check is one verdict per Requirement**: what is lost, changed or added against the cited text. Of nine planted errors, an open search by Sonnet 5.5 with hints found 5, and this form with Opus 5.5 found 8. Neither gave a false alarm.
- **Repair may reject a finding**, with a reason, and makes the smallest change that settles an accepted one.
- **The join sees Requirements, open questions and Clause titles, not the text.** It merges, answers a question only where another Chunk settles it, and reports contradictions. Code carries the citations over. The check then runs on the joined set, with the answers, and a repair follows it.
- **Open questions are a result.** Where the Specification is unclear, the model asks instead of deciding.
- **Every step has a token cap**, and replies are kept, so a rerun repeats no paid call.

## Consequences

- `requirements.toml` gets a new schema. The 1,153 mined Requirements are not migrated. They stayed as a local comparison until 2026-12-25.
- **An ID is `R<n>`, in printed order** by the Clause that most of the cited sentences stand in, then the first sentence cited there. It is `<Clause ID>/R<n>` no more: a joined Requirement rests on many Clauses, and one of them in its name misleads. `from` shows them all, so the Clause used for the order is no field of its own. Numbers are given anew with each run until `bvp-ground --freeze` makes them final, when the whole Specification is joined. After that a new Requirement gets the next free number.
- **`requirements.toml` is the only place where Requirements are read and reviewed.** Deriving and joining write working files with labels of their own, and a short report on the run.
- Held-back Clauses stay out of every Chunk, as before. No Requirement may be derived from them until their gold is labelled.
- Mining gold changes (#17): it marks what a Clause obliges, not how that is cut into Requirements, so recall does not depend on size.
- bvp itself still makes no LLM calls, and Specification text still goes to Claude only (ADR 0001).

## As built: Chunks (#21)

`bvp-chunks` cuts the Clause bundles into Chunks and writes `out/chunks/`, as the Markdown a model reads and as JSON with the text behind every ID a Requirement may cite.

- **A section that fits the limit is one Chunk; one that does not is cut into its sub-sections**, and small neighbours are read together. Parts of a cut sub-section are not joined with the next one, and the Specification's main sections are never joined. One Clause is never cut. The limit counts the Chunk's own text, 15 000 characters by default: the largest Chunk tried in the prototype had about that much.
- **A captioned Table or Figure is cited by its printed name** (`Table 4`), everything else by its number in its Clause (`6.4.3-2`). Uncaptioned Tables and formulas count along with the sentences.
- **Cutting text into sentences changes no character of it**, so a citation leads to exactly what the Clause bundle holds.
- **Nothing in an informative Annex can be cited**, a Figure included. Such a Chunk is written, but holds no evidence.
- **The Tables and Figures of a held-back Clause are left out too**, and named as held back, so that the model does not ask about the gap.
- **Measured on ISO 11898-1:** the 301 Clauses not held back are in 20 Chunks, each Clause in one. Two hold nothing that binds. 6.6 is cut into five, the largest with 140 citable items.

## As built: the Requirements file and its checks (#22)

`bvp-ground` takes a model's answer and the Chunks it was derived from, and checks it. What passes goes to `requirements.toml`, with the Permissions, the open questions and the reasons for uncited sentences beside the Requirements. With `--check` it only reports, for a Chunk that is still to be joined.

- **A citation that does not exist, is Informative or is held back is taken off, and reported.** The Requirement is refused only if nothing that binds is left, or only a Table or Figure captioned as an example. Models add such citations to nearly every answer beside good ones, so refusing the whole Requirement would cost a repair for nothing.
- **Findings are for a model or a human to judge**: a sentence with a binding word that nothing cites, with the reason if there is one; any other sentence without a reason; a `strength` other than the strongest level cited; a number in a cited sentence that no Requirement citing it holds.
- **An ID is kept by likeness**: shared citations and shared wording of name and pass sentence count alike, and the most alike are paired first. Neither does alone. Two Requirements may cite the same sentence, and two reads word the same thing differently.
- **Grounding a Chunk again replaces what came from its Clauses.** A review holds while the text is the same. A Requirement no longer derived goes, unless a human accepted or rejected it.
- **A Requirement's Clause is the one most of the sentences it cites stand in.** It is mostly, not always, the one with the main rule.
- **Mining's commands are gone**: `bvp-queue` and the `bvp-mine` skill. The 1,153 mined Requirements were kept locally as `mined-requirements.toml` until 2026-12-25, and then deleted.

## As built: deriving one Chunk (#23)

The `bvp-derive` skill holds the three prompts and `derive.py`, which runs the loop for one Chunk: derive, `bvp-ground`'s checks, Comparison, repair, at most twice. The script lives with the skill and not in the `bvp` package, which still makes no model call.

- **Each step is a fresh `claude -p` call** without tools, settings or memory. The Comparison so never sees how a Requirement came about, and a call costs what it is given and no more.
- **The second Comparison reads only what the repair changed**, with the text that rests on and the other Requirements that cite the same.
- **What code finds and a repair rejects is not repaired again.** It stays in the report, with the reason.
- **A number no Requirement holds is not repaired, only reported.** On four Chunks of clause 6 every such finding the repair judged was an ordinal or the count of a list, and they made the repair dear. The same holds for numbers a merge loses from its parts: the one such finding was false and cost 26,000 tokens.
- **A reply is kept under a fingerprint of what was asked**, so a stopped run goes on where it stopped. A call that could pass the token cap is not made. The estimate is generous, so a run may stop early, but not late.
- **Several Chunks can be derived together** with `bvp derive <numbers|all> --jobs <n>`: each keeps its own output directory and cap, output lines are prefixed by Chunk number, and any failed Chunk is reported in the exit code.
- **Tried on a Chunk the prompts had never seen** (6.6.12 of ISO 11898-1, 62 binding sentences): 18 Requirements, 14 of them black box, every binding sentence cited, one finding, accepted and repaired, 68,000 tokens.

## As built: the join (#24)

`join.py` of the same skill folds in the Chunks in printed order, as many at a time as hold up to 100 Requirements: match, write, code checks, Comparison, repair. With more than two folds, one last match looks through the whole list.

- **A match is carried out only if code agrees**: every ID known, all of one strength. A Requirement that makes two comparisons may be in two groups, and leaves the set only when both are written. What is not carried out is reported.
- **A group that holds a merged Requirement reopens it**: it is written anew from all its original parts, and loses what a repair did to the merged text. A match cannot split a merge by itself.
- **A merge takes over the citations of all it replaces**, and a covered Requirement leaves its citations to those that cover it. So nothing cited gets lost, and the Comparison sees what must still be said.
- **An answer closes a question only if the Comparison finds it right.** A contradiction becomes an open question that cites both sides.
- **A repair sees the other Requirements of the same Clauses**, not the whole set, which grows with each Chunk.
- **Nothing is stored between Chunks but the replies.** The set is worked out from them again, which costs nothing. `made-of.json` names the originals of each Requirement.
- **A Clause cited whole is only named in the join** if its sentences are judged there with Requirements of their own. Such Clauses were about half the text a Comparison read.
- **Two orders are compared by which originals end up together**, as their wording always differs.

## As measured: fewer tokens (#30)

Each run reports its tokens by step. Each idea was tried on Chunks already joined, or on derived sets with known faults.

| Idea | Result | Decision |
|---|---|---|
| Write no prompt cache | No call shares a beginning with another, so the cache was only paid for. The price is now the plain one. | Adopted |
| Report lost numbers, do not repair them | One false finding had cost 26,000 tokens. | Adopted |
| Only name a Clause whose sentences are judged in the joined set | The text to compare fell from 73,000 to 50,000 characters. No false finding in the two Comparisons it was tried on. | Adopted |
| Compare only the joined set, not each Chunk | It missed one of four known faults, with the Clause it broke in full in front of it. The Comparison of the Chunk had found it. It saved little inside the join. | Rejected |
| Match several Chunks in one call (`--at-once`) | 45,278 tokens for match and write instead of 72,964 on one set of Chunks. On another, 67 Requirements became 36, and one of those joined nine and watched two different things. | Adopted with the size rule below, up to 100 Requirements a fold |

The last row showed a gap in the size rule: a pass sentence can be stretched with "and" over two comparisons. The rule now asks for **one comparison**: the checker watches one thing and compares it with one thing. It names no kind of behaviour, as that would fit the prompts to one protocol.

The rule alone was not enough: matched again, the merge of nine came back with a pass sentence about "one side" and "the other". **Each group must now name what is watched, and against what, before its pass sentence.** The merge of nine became two, one for each comparison, and the 67 Requirements become 42. One of the nine had made both comparisons itself, so it is in both merges. Both were then written and read beside their parts: each took its own half of the shared one.

## Not settled yet

- Whether the same join, run twice, gives the same set. Three joins with changing prompts gave 20, 18 and 22. Reads of one Chunk cover the same rules but cut them differently: 27 and 30.
- Whether the check finds Requirements that overlap, or that bind the user and not the design.
- Whether a Requirement that a digital testbench cannot check needs a mark of its own, as mined ones had.

## Considered options

- **Grouping mined Requirements**: rejected, see above.
- **A cross-family ensemble for the first read**: postponed. It would send Specification text to another provider, which ADR 0001 does not allow, and no blind spot has been shown yet.
- **Proposing many candidates and choosing a minimal cover in code**: not built. Two reads of one chunk cited nearly the same sentences and differed only in size, which the size rule settles more cheaply.
