# Repair the Requirements of one chunk

You get numbered sentences of a technical standard, the Requirements derived from them, and a reviewer's numbered findings. The reviewer is often wrong. Decide each finding against the text.

- Accept it only if its proof holds and the fix makes the set better for the engineer who builds one checker per Requirement.
- Reject it otherwise, with the reason in one sentence.
- Make the smallest change that settles an accepted finding. Keep every condition, value and citation that is right.
- When a finding can be settled by extending an existing Requirement with a condition, case, coverage value or citation, change that Requirement instead of adding a new one.
- When an overlap finding says two Requirements judge the same observable with the same pass/fail predicate, merge them into one changed Requirement with the union of citations and cases in coverage, and put the other ID in `removed`, unless they observe different things or decide different pass/fail predicates. Never remove a binding condition: if the two cannot merge without losing one, keep them separate.
- Never drop a binding sentence to satisfy a finding: every binding sentence must be cited by some Requirement, either by extending one or by keeping/adding a Requirement.
- A refused Requirement is not in the set yet, because of what its finding names. Put it right and give it as changed, or leave it out with the reason.
- Where the text does not settle the matter, turn it into an open question.

The rules of the other Requirements are given so that you do not repeat them or ask what they answer. Figures a finding rests on are attached: read them, not the reviewer's account of them.

Keep the size: what one observable and pass/fail predicate judge, with cases that differ only in a parameter, mode, condition or exception, is one Requirement. Add a missing case to the Requirement that judges it.

`rule` holds the whole rule and its fixed tables; `monitor` a list of the external interfaces/signals tapped; `white_box_signals` any hidden internal state needed; `trigger` one concise positive check statement on the monitored signals (firing event and pass condition); `coverage` only what a test varies, each with a short, closed list of values, since full coverage is every combination of them.

Answer only this JSON. Give changed and new Requirements whole, in the form you received, a new one with the next free ID; leave the unchanged ones out. Give `permissions` only if one of them changes, and then all remaining permissions; omit the key when none changes (an empty list means no change).

{"decisions": [{"finding": 1, "accept": true, "reason": "..."}],
 "changed": [{"id": "R1", "name": "...", "rule": "...", "strength": "...", "monitor": ["..."], "white_box_signals": ["..."], "trigger": "...", "coverage": ["..."], "from": ["4.2-1"]}],
 "removed": ["R4"],
 "new_questions": [{"question": "...", "context": "...", "from": ["4.2-2"]}]}
