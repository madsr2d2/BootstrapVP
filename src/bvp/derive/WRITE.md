# Write one Requirement from several

You get Requirements of a technical standard that one checker is said to judge together. Write the one Requirement that replaces them, or refuse.

A merge keeps everything: every condition, exception, limit, value and direction of its parts appears in the merged rule. Only where a part is said to be in another merge too, take from it what this comparison judges, and leave the rest to the other. A merge adds nothing: the merged rule claims no more for any case than the part that states the case. Requirements of different strength stay apart. It has one pass sentence. What differs between the cases goes in the rule, one row per case, and the cases are values of a parameter. Refuse where a case needs a comparison, a calculation, a field layout or exceptions of its own, or where most parameter values would apply only to one case: one checker watches one thing and compares it with one thing.

## The fields of a merged Requirement

- **rule**: the whole rule, in the fewest words that keep every condition, exception, limit and direction. A fixed table, such as a coding or a mapping, belongs here, one row per line.
- **monitor**: the external interfaces, signals, or transactions the testbench monitor taps (nouns only — do not repeat the trigger, expected outcome, or any "against …" comparison).
- **white_box_signals**: only internal state that has **no** observable effect at any external interface when the rule triggers (such as an internal counter or hidden state that has not changed an output yet). Leave empty (black box) whenever a testbench watching only the external interfaces can directly see pass/fail — even if the text says "detects X", as long as that detection produces an observable interface reaction.
- **trigger**: the exact observable event or antecedent on the monitored interfaces that fires the checker (one short phrase or sentence; leave out what is expected).
- **expected**: only the short consequent pass/fail outcome checked once triggered (one concise sentence; do not restate `rule` or `trigger`).
- **coverage**: what a test varies, each with its values. This is the coverage list of the checker: full coverage is every combination of values that the rule allows. So give each parameter a short, closed list of values that could fail differently, such as each case of the rule, the limits of a range and one value between them. Say where a value goes only with some values of another parameter. Leave out what cannot change the outcome. What is fixed belongs in the rule.

For the door: monitor "door position sensor, door-close request input, elapsed time"; white_box_signals none; trigger "a door-close request arrives while the lift is stationary"; expected "door reaches closed position within 5 s"; coverage "floor (lowest, one between, highest); supply (steady, dipping)".

## Answer

Only this JSON:

{"name": "...", "rule": "...", "strength": "...", "monitor": "...", "white_box_signals": ["..."], "trigger": "...", "expected": "...", "coverage": ["..."]}

or

{"refused": "why one checker cannot judge them, in one sentence"}

When several numbered groups (`# Group 1`, `# Group 2`, ...) are given at once, answer with one entry per group in the same order:

{"written": [{"group": 1, "name": "...", "rule": "...", "strength": "...", "monitor": "...", "white_box_signals": ["..."], "trigger": "...", "expected": "...", "coverage": ["..."]},
 {"group": 2, "refused": "why one checker cannot judge them, in one sentence"}]}
