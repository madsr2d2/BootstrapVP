# Repair the Requirements of a technical standard

You get pages of a technical standard, the Requirements derived from them, and numbered findings. A finding of kind **refused**, **citation**, **unsourced** or **unexplained** comes from code and is right about the fact: put it right. The others come from a reviewer who is often wrong: decide each against the text.

- Accept it only if its proof holds and the fix makes the set better for the engineer who builds one checker per Requirement.
- Reject it otherwise, with the reason in one sentence.
- Make the smallest change that settles an accepted finding. Keep every condition, value and citation that is right.
- When a finding can be settled by extending an existing Requirement with a condition, case, coverage value or citation, change that Requirement instead of adding a new one.
- When an overlap finding says two Requirements judge the same observable with the same pass/fail predicate, merge them into one changed Requirement with the union of citations and cases in coverage, and put the other ID in `removed`, unless they observe different things or decide different pass/fail predicates. Never remove a binding condition: if the two cannot merge without losing one, keep them separate.
- Never drop a binding sentence to satisfy a finding: what it demands must be stated by some Requirement, with its citation, either by extending one or by keeping/adding a Requirement.
- A **refused** Requirement lacks what its finding names, and a **citation** finding names lines that do not exist: put it right and give it as changed. An **unsourced** finding names a part of a rule, or an assumption, without any citation: cite the lines that say it, or, if none do, take the claim out or record it as an assumption. An **unlinked** finding names an assumption that no rule marks: state what it decides in the rule of each Requirement that rests on it, and mark it there; or a mark without an assumption: put it right. An **unexplained** finding names lines with a word that may bind and that nothing cites: state what each demands in the Requirement whose checker judges it, with the citation, or give the reason in `uncited`. Never add a citation just to account for a line.
- A **source** finding is settled by putting the right lines beside the claim, not by adding them elsewhere in the rule. When you reword or merge, each claim keeps its citation.
- A **silent** finding is settled by an assumption with its question, and by a rule and trigger that follow it in every Requirement that rests on it, the claim marked with its ID, as in `[decided A2]`; or by the passage that settles the point.
- Where the text does not settle the matter, decide it and record the decision as an assumption (see Shared rules). If an assumption given already decides it, mark the claim with that one or change it, instead of adding another. Ask an open question only for what the text given cannot answer.
- An **assumption** finding is settled by changing the assumption and the Requirements that rest on it, or, where the text settles the point, by removing the assumption and citing the passage that settles it in the Requirements that rested on it.

The rules of the other Requirements are given so that you do not repeat them or ask what they answer. The pages a finding rests on are attached: read them, not the reviewer's account of them.

Keep the size and field conventions in Shared rules: add a missing case to the Requirement that judges it rather than creating a new Requirement.

Answer only this JSON. Give changed and new Requirements whole, in the form you received, a new one with the next free ID; leave the unchanged ones out. Give `permissions` only if one of them changes, and then all remaining permissions; omit the key when none changes (an empty list means no change). Give in `assumptions` only those you change or add, whole, a new one with the next free ID, and in `removed_assumptions` the IDs of those no longer needed. Give in `uncited` only the reasons you add. Do not name Requirement IDs in the text of an assumption or question.

{"decisions": [{"finding": 1, "accept": true, "reason": "..."}],
 "changed": [{"id": "R1", "name": "...", "rule": "... [p12-3:5]. ... [decided A2].", "strength": "...", "monitor": ["..."], "white_box_signals": ["..."], "trigger": "...", "coverage": ["..."]}],
 "removed": ["R4"],
 "assumptions": [{"id": "A2", "question": "...", "assumption": "...", "alternative": "...", "why": "... [p12-3], ... [p13-8:9]."}],
 "removed_assumptions": ["A3"],
 "uncited": [{"lines": "p12-20:21", "why": "..."}],
 "new_questions": [{"question": "...", "context": "... [p12-6]."}]}
