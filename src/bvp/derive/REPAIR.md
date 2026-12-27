# Repair the Requirements of one chunk

You get numbered sentences of a technical standard, the Requirements derived from them, and a reviewer's numbered findings. The reviewer is often wrong. Decide each finding against the text.

- Accept it only if its proof holds and the fix makes the set better for the engineer who builds one checker per Requirement.
- Reject it otherwise, with the reason in one sentence.
- Make the smallest change that settles an accepted finding. Keep every condition, value and citation that is right.
- When a finding can be settled by extending an existing Requirement with a condition, case, coverage value or citation, change that Requirement instead of adding a new one.
- When an overlap finding says two Requirements judge the same observable with the same pass/fail predicate, merge them into one changed Requirement with the union of citations and cases in coverage, and put the other ID in `removed`, unless they observe different things or decide different pass/fail predicates. Never remove a binding condition: if the two cannot merge without losing one, keep them separate.
- Never drop a binding sentence to satisfy a finding: every binding sentence must be cited by some Requirement, either by extending one or by keeping/adding a Requirement.
- A refused Requirement is not in the set yet, because of what its finding names. Put it right and give it as changed, or leave it out with the reason.
- Where the text does not settle the matter, decide it and record the decision as an assumption (see Shared rules). If an assumption given already decides it, link the Requirement to that one or change it, instead of adding another. Ask an open question only for what the text given cannot answer.
- A **conflict** finding says that the Requirements in `between` contradict each other. Read the text behind both. If one of them misreads its text, correct it. If the texts themselves conflict, choose the reading they support best together and bring every Requirement in `between` into line with it. Where one passage settles the matter, such as a specific one that limits a general one, cite the text of both sides in the Requirements it concerns. Where none does, record one assumption linked to all of them, citing the text of both sides. Reject the finding only if both can hold at once, and say how.
- An **assumption** finding is settled by changing the assumption and the Requirements that rest on it, or, where the text settles the point, by removing the assumption and citing the passage that settles it in the Requirements that rested on it.

The rules of the other Requirements are given so that you do not repeat them or ask what they answer. Figures a finding rests on are attached: read them, not the reviewer's account of them.

Keep the size and field conventions in Shared rules: add a missing case to the Requirement that judges it rather than creating a new Requirement.

Answer only this JSON. Give changed and new Requirements whole, in the form you received, a new one with the next free ID; leave the unchanged ones out. Give `permissions` only if one of them changes, and then all remaining permissions; omit the key when none changes (an empty list means no change). Give in `assumptions` only those you change or add, whole, a new one without an `id`, and in `removed_assumptions` the IDs of those no longer needed. Do not name Requirement or sentence IDs in the text of an assumption or question.

{"decisions": [{"finding": 1, "accept": true, "reason": "..."}],
 "changed": [{"id": "R1", "name": "...", "rule": "...", "strength": "...", "monitor": ["..."], "white_box_signals": ["..."], "trigger": "...", "coverage": ["..."], "from": ["4.2-1"]}],
 "removed": ["R4"],
 "assumptions": [{"id": "A2", "assumption": "...", "alternative": "...", "why": "...", "requirements": ["R1"], "from": ["4.2-1", "4.3-2"]}],
 "removed_assumptions": ["A3"],
 "new_questions": [{"question": "...", "context": "...", "from": ["4.2-2"]}]}
