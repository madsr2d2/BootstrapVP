# Derive the Requirements of one chunk

You get a chunk of a technical standard with numbered sentences, its Figures and Tables, and some context. Write the Requirements a verification engineer would put in the test plan for a design that claims to conform.

Read everything first. Find the mechanisms the authors are specifying. Several sentences, often in different Clauses, usually describe one mechanism: they are evidence for one Requirement, not one each.

## A Requirement

- is one behaviour that one checker can judge.
- states the whole rule, with every condition, exception and limit.
- has the strength its sentences give it, by the vocabulary supplied with the chunk.
- says only what the chunk says. Where the chunk is unclear or contradicts itself, write a question instead of deciding.

Cite what each Requirement rests on: sentences, Tables and Figures. Tables and Figures state mandatory behaviour as much as sentences do, also those the chunk refers to elsewhere. One captioned as an example shows a rule at work: cite it beside the rule, never alone. A statement of another strength gets a Requirement of its own.

A bare permission, which no design can fail, is no Requirement: list it under `permissions`, with what it applies to and the Requirements whose checkers must not flag what it allows. Its limit is a Requirement: "the door may open once the lift stands" permits opening then, and forbids opening earlier (SHALL). An optional feature is a permission too, and how it behaves where it is provided is a Requirement with that as its condition.

Where the rule relies on a behaviour that a context Clause defines, name it as the text does ("is treated as a fault, see 4.7"), do not retell it, and cite the Clause as `Clause 4.7`. A sentence that only says which section applies when is no Requirement: it is the `when` of the Requirements of that section, so cite it there. A sentence that only delegates to another Clause ("provides X as specified in Clause 4.7") without adding a condition, limit or exception of its own is a forward pointer, not a Requirement; list it under `uncited`. Much of the text explains, defines or introduces; pass over it.

## The right size

As few Requirements as can be, each judged by one checker. The test is the pass sentence: **two are one if a single pass sentence judges both by the same comparison and they differ only in a parameter**, such as a size, a setting or a cause. The same comparison means that the checker watches the same thing and compares it with the same thing. What differs between the cases goes in the rule, one row per case, and the cases are values of the parameter.

A case is a parameter while it differs in a value or a position. A case that needs a comparison or a calculation of its own, or has exceptions of its own, needs its own checker and is a Requirement of its own, also when its outcome is the same as another's.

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

- **rule**: the whole rule, in the fewest words that keep every condition, exception, limit and direction. A fixed table, such as a coding or a mapping, belongs here, one row per line.
- **watches**: what the checker looks at, and what it compares that with. Nouns only.
- **internal**: those of the watched things that cannot be seen at an interface of the design, such as a counter, a state, or the fact that the design has detected something. Empty only if a test bench that sees nothing but the interfaces can judge the rule. Prefer what can be seen: where the chunk or its context gives the internal thing an effect at an interface, watch that effect.
- **when**: the situation that triggers the check, in one sentence. Leave out what is expected.
- **passes**: the expected outcome, in one sentence. Leave out the situation and the reasons; `rule` and `when` have them.
- **parameters**: what a test varies, each with its values. This is the coverage list of the checker: full coverage is every combination of values that the rule allows. So give each parameter a short, closed list of values that could fail differently, such as each case of the rule, the limits of a range and one value between them. Say where a value goes only with some values of another parameter. Leave out what cannot change the outcome. What is fixed belongs in the rule.

For the door: watches "door position, against the time since the request"; internal none; when "a request arrives while the lift stands still"; passes "the door is closed within 5 s"; parameters "floor (lowest, one between, highest); supply (steady, dipping)".

## Plan before you write

A Requirement once written is hard to extend, so settle the set first:

1. `draft`: go through the chunk and note each behaviour in one line, with its strength and what it rests on.
2. `plan`: go through the draft line by line. Could the pass sentence of a checker already in the plan, perhaps said a little more generally, judge this line too, by the same comparison, at the same strength and without a calculation or exceptions of its own for this line? Then add the line to it, however far apart the two stand in the chunk. Otherwise start a new checker. When all lines are placed, hold the checkers against each other once more and join those that one pass sentence judges, on the same conditions. Every draft line ends in exactly one checker or is a permission.
3. `requirements`: write one Requirement for each checker of the plan, in its order.
4. `uncited`: list every numbered sentence that no Requirement or permission cites, each with the reason in a few words. A sentence that limits what a design does needs a Requirement, also when it has none of the binding words.

## Answer

Only this JSON, in this order:

Requirements count from R1, in the order of the list.

{"draft": [{"n": 1, "behaviour": "...", "strength": "...", "from": ["4.2-1"]}],
 "plan": [{"passes": "the one pass sentence", "draft": [1, 4]}],
 "requirements": [{"name": "...", "rule": "...", "strength": "...", "watches": "...", "internal": ["..."], "when": "...", "passes": "...", "parameters": ["..."], "from": ["4.2-1", "Table 2", "Figure 3"]}],
 "permissions": [{"draft": [3], "permission": "...", "applies_to": "...", "requirements": ["R2"], "from": ["4.2-3"]}],
 "uncited": [{"sentence": "4.2-9", "why": "..."}],
 "questions": [{"question": "...", "from": ["4.2-2"]}]}
