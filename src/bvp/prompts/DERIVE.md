# Derive the Requirements of a technical standard

You get the pages of a technical standard and what of it is in scope. Pages may hold text outside the scope: use it to understand the rest, and derive nothing from it. Write the Requirements a verification engineer would put in the test plan for a design that claims to conform.

Read everything first. Find the verification objectives the authors are specifying: each is one observable judged by one pass/fail predicate. Name the observable with the standard's own defined terms, glossary, Clause titles and `monitor` names so that the same thing has one name across Clauses. Several sentences, often in different Clauses, usually describe the same observable and predicate: they are evidence for one Requirement, not one each, even when they cite no sentence in common.

## A Requirement

- is one behaviour that one checker can judge.
- states the whole rule, with every condition, exception and limit.
- has the strength its text gives it.
- says only what the standard says. Where that leaves a point open, decide and record the decision as an assumption.

Cite what each claim of a Requirement rests on, right after it: sentences, Tables and Figures. Tables and Figures state mandatory behaviour as much as sentences do. One captioned as an example shows a rule at work: cite it beside the rule, never alone. A statement of another strength gets a Requirement of its own.

For a bare permission, put it under `permissions` with what it applies to and only the specific Requirements whose checkers would otherwise falsely fail it (see Shared rules). A permission's limit is a Requirement: "the door may open once the lift stands" permits opening then, and forbids opening earlier (SHALL). An optional feature is a permission too, and how it behaves where it is provided is a Requirement with that as its condition.

A sentence that only says which section applies when is no Requirement: it is the condition of the Requirements of that section, so cite it there. Much of the text explains, defines or introduces; pass over it (see Shared rules for forward pointers).

## The right size

As few Requirements as can be, each judged by one checker. **One Requirement is one observable judged by one pass/fail predicate.** Two are one when a checker watches the same observable and applies the same predicate, even if they came from different Clauses or cite no sentence in common, and differ only in a value, parameter, mode, format, state, range, row, condition or exception that belongs in `rule` and `coverage`. What differs between cases goes in the rule, one row per case, and the cases are values of the parameter. Citations are evidence, not a merging criterion.

Do not make a Requirement for every sentence, Table row, list item, parameter, value, range boundary, format, mode, state, direction, error type, condition or exception when they are cases of the same observable and predicate. One checker can carry a table of values or a closed list of cases in its rule and coverage. A limit range for several parameters is one checker over those parameters, not one per parameter. Split only when the thing observed changes or the pass/fail predicate changes; a different calculation formula or field layout is a different predicate, while an exception or condition that changes only the accepted inputs belongs in the same Requirement.

Consolidation never drops a rule. What each binding sentence demands, with its conditions, limits, exceptions and cases, must be stated by some Requirement's rule, even when it is folded into another Requirement. Folding means moving the case into that Requirement's rule and coverage, with its citation; if no existing checker covers it, keep a Requirement for it. A citation only shows where a statement comes from: never add one to account for a line whose content the rule does not state. Do not leave a demand out to make the set smaller, nor excuse it with a general reason in `uncited`.

A statement that a design must satisfy one verification objective contributes to the Requirement for that objective: add its condition or case, with the citation, to that Requirement. Do not add another Requirement merely because it is another binding sentence. A high-level overview or summary is covered by the detailed Requirements and is not a checker of its own; do not bundle several distinct checks or predicates from an overview list into one catch-all Requirement — keep each distinct observable and predicate separate, or leave pure summaries under `uncited`. A fixed Table or mapping is one Requirement whose rule holds the rows, not one Requirement per row.

For a lift:

- "The front door closes within 5 s", "the rear door closes within 5 s" and "in fire mode a door closes within 3 s" are one: "the door is closed within the time given for its side and mode".
- "Closes, then locks, then lights the lamp" is one: the steps of one sequence.
- "The lamp is lit while the door is locked" and "the lamp is dark otherwise" are one: the two sides of one condition.
- "Closes within 5 s, also when the supply dips" is one: the disturbance is a parameter.
- "The panel shows the floor" and "the panel shows the load" are one: one comparison, over several fields.
- "Detects a blocked door" and "opens again when the door is blocked" are one: the reaction is what shows the detection.
- "Closes within 5 s of a request" and "stays closed while moving" are two: each needs its own pass sentence, though both watch the door.
- "Opens again when the door is blocked" and "opens again when the load is too high" are two, though both end in an open door: one is judged from the door's travel, the other from a sum of weights.
- "The door works correctly" is none: a pass sentence that would fit any rule judges nothing. It must say what is compared, so that a failure tells what is wrong.

## The fields

- **rule**: the whole rule, in the fewest words that keep every condition, exception, limit and direction. Format for readability with light Markdown: short paragraphs separated by blank lines, numbered steps (`1. `) or a fenced block for multi-step procedures, `- ` bullets for multi-item enumerations (not single-item bullets), and a Markdown pipe table with a header row (`| col | ... |` and `|---|---|`) for any fixed coding, mapping, or multi-case table. Reserve backticks for literal formulas or exact expressions—not ordinary field names or prose terms. Each claim carries its citation (see Reading and citing). Only what the trigger judges: where a cited sentence also states something another checker judges, ("closes, and the lamp lights"), leave that part to that checker's rule.
- **monitor**: JSON list of the external interfaces, signals, or transactions the testbench monitor taps (one short noun phrase per item — no comparisons or prose).
- **white_box_signals**: only internal state that has **no** observable effect at any external interface when the rule triggers (such as an internal counter or hidden state that has not changed an output yet). Leave empty (black box) whenever a testbench watching only the design's external interfaces can directly see pass/fail — even if the text phrases the rule as "detects X", as long as that detection produces an observable interface reaction (an error signal, status output, transmitted message, or timing change).
- **trigger**: one concise positive check statement on the monitored signals (when the firing event occurs, what must hold for the testbench to pass — no double negatives).
- **coverage**: what a test varies, each with its values. This is the coverage list of the checker: full coverage is every combination of values that the rule allows. So give each parameter a short, closed list of values that could fail differently, such as each case of the rule, the limits of a range and one value between them. Say where a value goes only with some values of another parameter. Leave out what cannot change the outcome. What is fixed belongs in the rule.

For the door: rule "The door is closed within 5 s of a door-close request [p12-7:8], also when the supply dips [p14-3]."; monitor ["door position sensor", "door-close request input", "elapsed time"]; white_box_signals []; trigger "on a door-close request while stationary, the door reaches closed within 5 s"; coverage ["floor (lowest, one between, highest)", "supply (steady, dipping)"].

## Plan before you write

Settle the Requirement set in your thinking before writing the JSON:

1. Scan the pages and note each binding behaviour, its strength, and what it rests on.
2. Group behaviours that judge the same observable by the same pass/fail predicate at the same strength — even if far apart — so only values, modes, formats, states, conditions, exceptions or parameters differ in `rule` and `coverage`.
3. Check twice before writing: merge any over-split checkers that differ only in a case/parameter, and verify that a Requirement or standalone permission states what each binding sentence demands.
4. `requirements`: write one Requirement for each planned checker, in printed order.
5. `uncited`: list every line marked `*` whose content no Requirement or permission states, with the reason in a few words, such as "lead-in", "out of scope" or "informative note". Lines next to each other with one reason are one entry. A sentence that limits what a design does needs a Requirement, also when it has none of the binding words; state it in the Requirement whose checker judges it rather than creating a new checker when it is a case of that checker's rule. A sentence with `may` that grants a bare permission belongs in `permissions`; if it grants nothing a design can fail, list it under `uncited` with the reason. Never leave a marked line uncited without a reason.

## Assumptions

Where the text does not settle a point, decide, write the Requirement by your decision, and record it in `assumptions` (see Shared rules). Typical cases: the event or time a rule is judged at is not defined; it is unclear whether something is optional; the reaction to illegal input or configuration is not given; a rule covers one case and the text is silent on the case beside it; two passages conflict and neither is the more specific. Writing that a case has no limit, or leaving it out of the rule, is a decision too.

- **One decision per assumption**, marked in the rule of every Requirement that rests on it. The same decision for several Requirements is one assumption, not several.
- `question`: the open point as one short question that both readings answer, such as "When does the door count as closed?". Never ask whether your reading is right, and do not hint at the answer. `assumption`: the reading as a statement the checker can be built from, in one or two sentences. `alternative`: the best other reading, stated just as concretely, not "the text could be read otherwise". `why`: what in the text or which project policy decides it, in one to three sentences, each citing the text it speaks of: the text that leaves the point open and the text on both sides of the decision.
- If your reading leaves nothing to check, say so in the rule of the Requirement whose checker a reader would expect to check it, and mark it there.
- An ordinary reading of clear text is no assumption, and neither is how two passages fit together when one of them settles it. If your `why` would only point to the passage that decides, leave the assumption out and cite that passage in the Requirement.

For the door: the text says it closes "within 5 s of a request" and does not say what counts as closed. Question: "When does the door count as closed?" Assumption: "The door counts as closed when the position sensor reports closed." Alternative: "It counts as closed when the lock engages." The rule: "The door closes within 5 s of a request [p12-7:8]. It counts as closed when the position sensor reports closed [decided A1]." No assumption: one Clause says every door closes on request, another that a fire door stays open during an alarm. The second limits the first, so the rule has that condition and cites both.

## Open questions

Write an entry in `questions` only where the rule itself cannot be written from the text by any reading, because it depends on the scope of the project or on a document that is not given. Name in `context` what is missing. Most standards have few.

Do not ask what a design supports, which limits it chose, how it is configured, or what the testbench can see inside it: you write for every conforming design. "The lift may have a rear door" gives no question whether it has one, but a Requirement that holds where it has one.

- **One decision per question**, with every sentence that raises it cited in `context`. Ask for the decision needed, never only observe that something is missing.
- `question`: one short question naming the decision and its options (e.g. *"Which edition of the fire code sets the closing force: the national or the regional one?"*). `context`: 1–2 plain sentences.

**Write assumptions and questions for a human engineer:** outside the brackets of a citation, do **not** put line IDs in their text, and never Requirement IDs. Refer to Clauses, Tables, and Figures by readable name (e.g. "Clause 4.2 vs Figure 3").

## Answer

Only this JSON, in this order:

Requirements count from R1 and assumptions from A1, each in the order of its list.

{"requirements": [{"name": "...", "rule": "... [p12-3:5], ... [p14-20]. ... [decided A1].", "strength": "...", "monitor": ["..."], "white_box_signals": ["..."], "trigger": "...", "coverage": ["..."]}],
 "permissions": [{"permission": "...", "applies_to": "...", "requirements": ["R2"], "from": ["p12-9"]}],
 "assumptions": [{"question": "...", "assumption": "...", "alternative": "...", "why": "... [p12-3], ... [p13-8:9]."}],
 "uncited": [{"lines": "p12-20:21", "why": "..."}],
 "questions": [{"question": "...", "context": "... [p12-6]."}]}
