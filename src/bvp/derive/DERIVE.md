# Derive the Requirements of one chunk

You get a chunk of a technical standard with numbered sentences, its Figures and Tables, and some context. Write the Requirements a verification engineer would put in the test plan for a design that claims to conform.

Read everything first. Find the verification objectives the authors are specifying: each is one observable judged by one pass/fail predicate. Name the observable with the standard's own defined terms, glossary, Clause titles and `monitor` names so that the same thing has one name across Clauses. Several sentences, often in different Clauses, usually describe the same observable and predicate: they are evidence for one Requirement, not one each, even when they cite no sentence in common.

## A Requirement

- is one behaviour that one checker can judge.
- states the whole rule, with every condition, exception and limit.
- has the strength its sentences give it, by the vocabulary supplied with the chunk.
- says only what the chunk says. Where the chunk is unclear or contradicts itself, write a question instead of deciding.

Cite what each Requirement rests on: sentences, Tables and Figures. Tables and Figures state mandatory behaviour as much as sentences do, also those the chunk refers to elsewhere. One captioned as an example shows a rule at work: cite it beside the rule, never alone. A statement of another strength gets a Requirement of its own.

A bare permission, which no design can fail, is no Requirement: list it under `permissions` only when it is a standalone allowance (not tied to a single Requirement), with what it applies to and only the specific Requirements whose checkers would otherwise falsely fail it. When a `may` allowance is specific to one Requirement (an optional shortcut, alternate value, or permitted relaxation of that rule), fold it directly into that Requirement's `rule` (and `coverage` where relevant) instead of splitting it into `permissions`. A permission's limit is a Requirement: "the door may open once the lift stands" permits opening then, and forbids opening earlier (SHALL). An optional feature is a permission too, and how it behaves where it is provided is a Requirement with that as its condition.

Where the rule relies on a behaviour that a context Clause defines, name it as the text does ("is treated as a fault, see 4.7"), do not retell it, and cite the Clause as `Clause 4.7`. A sentence that only says which section applies when is no Requirement: it is the `when` of the Requirements of that section, so cite it there. A sentence that only delegates to another Clause ("provides X as specified in Clause 4.7") without adding a condition, limit or exception of its own is a forward pointer, not a Requirement; list it under `uncited`. Much of the text explains, defines or introduces; pass over it.

## The right size

As few Requirements as can be, each judged by one checker. **One Requirement is one observable judged by one pass/fail predicate.** Two are one when a checker watches the same observable and applies the same predicate, even if they came from different Clauses or cite no sentence in common, and differ only in a value, parameter, mode, format, state, range, row, condition or exception that belongs in `rule` and `coverage`. What differs between cases goes in the rule, one row per case, and the cases are values of the parameter. Citations are evidence, not a merging criterion.

Do not make a Requirement for every sentence, Table row, list item, parameter, value, range boundary, format, mode, state, direction, error type, condition or exception when they are cases of the same observable and predicate. One checker can carry a table of values or a closed list of cases in its rule and coverage. A limit range for several parameters is one checker over those parameters, not one per parameter. Split only when the thing observed changes or the pass/fail predicate changes; a different calculation formula or field layout is a different predicate, while an exception or condition that changes only the accepted inputs belongs in the same Requirement.

Consolidation never drops a rule. Every binding sentence, condition, limit, exception or case must still be cited by some Requirement's `from`, even when it is folded into another Requirement. Folding means moving the case into that Requirement's rule and coverage and adding its citation; if no existing checker covers a binding sentence, keep a Requirement for it. Do not omit a binding sentence to make the set smaller, and do not use a general `uncited` reason to excuse one.

A statement that a design must satisfy one verification objective contributes to the Requirement for that objective: add its citation, condition or case to that Requirement. Do not add another Requirement merely because it is another binding sentence. A high-level overview or summary is covered by the detailed Requirements and is not a checker of its own. A fixed Table or mapping is one Requirement whose rule holds the rows, not one Requirement per row.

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

- **rule**: the whole rule, in the fewest words that keep every condition, exception, limit and direction. Format for readability with light Markdown: short paragraphs separated by blank lines, numbered steps (`1. `) or a fenced block for multi-step procedures, `- ` bullets for multi-item enumerations (not single-item bullets), and a Markdown pipe table with a header row (`| col | ... |` and `|---|---|`) for any fixed coding, mapping, or multi-case table. Reserve backticks for literal formulas or exact expressions—not ordinary field names or prose terms. Only what the trigger judges: where a cited sentence also states something another checker judges, ("closes, and the lamp lights"), leave that part to that checker's rule.
- **monitor**: JSON list of the external interfaces, signals, or transactions the testbench monitor taps (one short noun phrase per item — no comparisons or prose).
- **white_box_signals**: only internal state that has **no** observable effect at any external interface when the rule triggers (such as an internal counter or hidden state that has not changed an output yet). Leave empty (black box) whenever a testbench watching only the design's external interfaces can directly see pass/fail — even if the text phrases the rule as "detects X", as long as that detection produces an observable interface reaction (an error signal, status output, transmitted message, or timing change).
- **trigger**: one concise positive check statement on the monitored signals (when the firing event occurs, what must hold for the testbench to pass — no double negatives).
- **coverage**: what a test varies, each with its values. This is the coverage list of the checker: full coverage is every combination of values that the rule allows. So give each parameter a short, closed list of values that could fail differently, such as each case of the rule, the limits of a range and one value between them. Say where a value goes only with some values of another parameter. Leave out what cannot change the outcome. What is fixed belongs in the rule.

For the door: monitor ["door position sensor", "door-close request input", "elapsed time"]; white_box_signals []; trigger "on a door-close request while stationary, the door reaches closed within 5 s"; coverage ["floor (lowest, one between, highest)", "supply (steady, dipping)"].

## Plan before you write

A Requirement once written is hard to extend, so settle the set first:

1. `draft`: go through the chunk and note each behaviour in one line, with its strength and what it rests on.
2. `plan`: go through the draft line by line. Could a checker already in the plan, perhaps said a little more generally, judge this line too by the same observable and pass/fail predicate, at the same strength, with only values, modes, formats, states, conditions, exceptions or parameters differing? Then add the line to it, however far apart the two stand in the chunk. Otherwise start a new checker. When all lines are placed, hold the checkers against each other once more and join those that have the same observable and predicate. Every draft line ends in exactly one checker or is a permission.
3. Before writing, check the plan for over-splitting: two checkers that differ only in a value, mode, format, state, condition, exception, table row or parameter belong in one checker with those cases in `coverage`. If an existing checker already judges the same observable and predicate, extend its `rule`, `coverage` and citations instead of adding another. Check the other way too: every binding draft line must land in a checker or a permission; a binding line with no checker needs a new Requirement rather than being dropped.
4. `requirements`: write one Requirement for each checker of the plan, in its order.
5. `uncited`: list every numbered sentence that no Requirement or permission cites, each with the reason in a few words. Include lead-ins, labels, list items and other fragments too; a short reason such as "list item" or "label" is enough for a fragment that states no obligation. A sentence that limits what a design does needs a Requirement, also when it has none of the binding words; cite it under the Requirement whose checker judges it rather than creating a new checker when it is a case of that checker's rule. A sentence with `may` that grants a bare permission belongs in `permissions`; if it grants nothing a design can fail, list it under `uncited` with the reason. Never leave a numbered sentence uncited without a reason.

## Open questions

Write an entry in `questions` only when an ambiguity, contradiction, or missing detail prevents writing a sharp checker without guessing:

- **One decision per question** — never bundle two unrelated questions together, never write a bare observation ("X is not specified") without asking what decision is needed, and never write two questions that ask the same decision; put every sentence that raises one ambiguity in that question's `from`.
- **Write for a human engineer:** do **not** put raw sentence IDs (like `6.4.1-3..6.4.1-6`) inside `question` or `context` — put those in `from`. Refer to Clauses, Tables, and Figures by readable name (e.g. "Clause 6.4.1 vs Figure 3").
- **Split `question` and `context`:**
  - `question`: one short, scannable question naming the concrete decision and options (e.g. *"Should verification treat time-stamping as mandatory, optional, or out of scope?"*).
  - `context`: 1–2 plain sentences stating what conflicts or is missing in the spec (e.g. *"Clause 6.4.1 states the LLC sub-layer shall provide time-stamping, whereas Clause 6.2 treats it as optional (constant 0 when unsupported)."*).

## Answer

Only this JSON, in this order:

Requirements count from R1, in the order of the list.

{"draft": [{"n": 1, "behaviour": "...", "strength": "...", "from": ["4.2-1"]}],
 "plan": [{"expected": "the one expected outcome", "draft": [1, 4]}],
 "requirements": [{"name": "...", "rule": "...", "strength": "...", "monitor": ["..."], "white_box_signals": ["..."], "trigger": "...", "coverage": ["..."], "from": ["4.2-1", "Table 2", "Figure 3"]}],
 "permissions": [{"draft": [3], "permission": "...", "applies_to": "...", "requirements": ["R2"], "from": ["4.2-3"]}],
 "uncited": [{"sentence": "4.2-9", "why": "..."}],
 "questions": [{"question": "...", "context": "...", "from": ["4.2-2"]}]}
