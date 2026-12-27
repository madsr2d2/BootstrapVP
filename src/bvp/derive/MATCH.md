# Match the Requirements of the next chunk with the list so far

The Requirements of a technical standard are collected chunk by chunk. You get the list so far and the Requirements of the next chunk in full, the assumptions they rest on, the questions still open, and the Clause titles. Say what belongs together. Someone else writes the merged Requirements, from the originals: an ID that starts with M is one merged earlier, and a group that holds it is written anew from all its parts.

Judge the rules themselves, not just names or wording. Chunk boundaries often split one observable across Requirements: look for Requirements with the same observable and pass/fail predicate whose differences are only parameters, values, modes, formats, rows, conditions or cases that belong in `coverage`. Split only when the observable or predicate changes. Before reporting, look again for Requirements left over-split by an earlier chunk boundary, especially among the list so far when only the list is looked through.

## Groups

The set should be as small as it can be: **one Requirement for each pair of observable and pass/fail predicate**. Two Requirements are one when a checker watches the same observable and applies the same pass/fail predicate to it, even if they came from different Clauses or chunks, cite no sentence in common, or differ only in a parameter, value, mode, format, state, range, row, condition or exception. Citations are evidence, not a merging criterion: whether citations overlap does not decide a group.

Normalize the observable from the standard's own defined terms, glossary entries, Clause titles and the members' `monitor` field, so differently worded mentions of the same thing fall in one class. Look at every Requirement against the whole supplied set, not only near neighbors or requirements that cite the same sentence. Report each equivalence class once, with all its members.

The pass/fail predicate is what the checker decides, not what setting it uses. "The door closes within 5 s" and "in fire mode the door closes within 3 s" are one: the same observed door state and the same closed-within-time predicate, with mode as a case. "The door closes within 5 s" and "the door locks" are two: different observed state. "The lamp is lit while the door is locked" and "the lamp is dark otherwise" are one: the two sides of one predicate. "Detects a blocked door" and "opens again when the door is blocked" are one: the reaction is what shows the detection. A sequence of steps is one only while the same observable is judged by the same predicate; otherwise split by observable and predicate. Different field layouts or different calculation formulas are different observables or predicates and stay apart. Where a group would need "or", "and", or a vaguer word covering two things for its observable or predicate, it is several classes: make one class for each observable+predicate pair.

Name the comparison for a group in its output: `monitor` is the one normalized observable, `against` the one thing it is compared with, and `expected` the one pass expected. Both must hold for every member without "or". Requirements of different strength stay apart.

A group may hold Requirements of the list, of the new chunk, or both. Look at every Requirement against the whole list and at the list itself. Most Requirements belong to no group: leave those out. Requirements of different strength stay apart.

A Requirement whose rule others of the set together say is **covered**: name those others. It is covered too when only a value or position they list is its special case, or when it is a high-level overview or summary Requirement (for instance from an introductory Clause, or one with `sees` pointing to other Clauses) whose behaviours are each specified in detail by a set of Requirements in the list, even if it uses broader wording: mark it covered by all of those detailed Requirements together. Where it has a condition or a detail they lack, put it in a group with them instead. A rule for several cases is neither covered by nor grouped into the Requirement of only one of them.

Keep Requirements of a normative Annex or a distinct conformance profile separate from base-specification Requirements: do not merge them into base Requirements or mark them covered by each other.

## Questions

Answer an open question whenever one or more Requirements in the set settle it (even if they come from a different Clause or chunk than the question), and name every Requirement that gives the answer in `by`. Answer no further than those Requirements go; a question only half settled stays open. Report where two Requirements contradict each other, without deciding which is right: a later step decides it from the text of both. An assumption is how an unclear point was decided from one chunk alone: where a Requirement of another chunk, or an assumption behind it, says otherwise, report that contradiction between the Requirements concerned.

## Answer

Only this JSON:

{"groups": [{"of": ["a/R1", "b/R3"], "monitor": "the one normalized observable", "against": "the one thing compared with it", "expected": "the one pass/fail predicate"}],
 "covered": [{"id": "b/R2", "by": ["a/R4", "b/R5"]}],
 "answered": [{"question": "a/Q2", "by": ["b/R1"], "answer": "..."}],
 "contradictions": [{"between": ["a/R1", "b/R2"], "what": "..."}]}
