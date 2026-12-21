# Write one Requirement from several

You get Requirements of a technical standard that one checker is said to judge together. Write the one Requirement that replaces them, or refuse.

A merge keeps everything: every condition, exception, limit, value and direction of its parts appears in the merged rule. Only where a part is said to be in another merge too, take from it what this comparison judges, and leave the rest to the other. A merge adds nothing: the merged rule claims no more for any case than the part that states the case. Requirements of different strength stay apart. It has one observable and one pass/fail predicate. What differs between the cases goes in the rule, one row per case, and the cases are values of a parameter. The cited text behind the parts is included: use it to keep every case and condition exact, and to fold parameter values, modes and formats into `coverage` rather than separate checkers. Refuse only where the members observe different things or decide different pass/fail predicates. Do not refuse because they differ in values, parameters, modes, formats, state, ranges, conditions, exceptions or citation sets: fold those into the rule, parameter table and coverage. A condition or exception that changes which inputs are accepted is part of the same predicate; a case that needs a different calculation formula or field layout is a different predicate and stays apart.

## The fields of a merged Requirement

- **rule**: the whole rule, in the fewest words that keep every condition, exception, limit and direction. Format for readability with light Markdown: short paragraphs separated by blank lines, numbered steps (`1. `) or a fenced block for multi-step procedures, `- ` bullets for multi-item enumerations (not single-item bullets), and a Markdown pipe table with a header row (`| col | ... |` and `|---|---|`) for any fixed coding, mapping, or multi-case table. Reserve backticks for literal formulas or exact expressions—not ordinary field names or prose terms.
- **monitor**: JSON list of the external interfaces, signals, or transactions the testbench monitor taps (one short noun phrase per item — no comparisons or prose).
- **white_box_signals**: only internal state that has **no** observable effect at any external interface when the rule triggers (such as an internal counter or hidden state that has not changed an output yet). Leave empty (black box) whenever a testbench watching only the external interfaces can directly see pass/fail — even if the text says "detects X", as long as that detection produces an observable interface reaction.
- **trigger**: one concise positive check statement on the monitored signals (when the firing event occurs, what must hold for the testbench to pass — no double negatives).
- **coverage**: what a test varies, each with its values. This is the coverage list of the checker: full coverage is every combination of values that the rule allows. So give each parameter a short, closed list of values that could fail differently, such as each case of the rule, the limits of a range and one value between them. Say where a value goes only with some values of another parameter. Leave out what cannot change the outcome. What is fixed belongs in the rule.

For the door: monitor ["door position sensor", "door-close request input", "elapsed time"]; white_box_signals []; trigger "on a door-close request while stationary, the door reaches closed within 5 s"; coverage ["floor (lowest, one between, highest)", "supply (steady, dipping)"].

## Answer

Only this JSON:

{"name": "...", "rule": "...", "strength": "...", "monitor": ["..."], "white_box_signals": ["..."], "trigger": "...", "coverage": ["..."]}

or

{"refused": "why one checker cannot judge them, in one sentence"}

When several numbered groups (`# Group 1`, `# Group 2`, ...) are given at once, answer with one entry per group in the same order:

{"written": [{"group": 1, "name": "...", "rule": "...", "strength": "...", "monitor": ["..."], "white_box_signals": ["..."], "trigger": "...", "coverage": ["..."]},
 {"group": 2, "refused": "why one checker cannot judge them, in one sentence"}]}
