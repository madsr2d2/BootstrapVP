# Match the Requirements of the next chunk with the list so far

The Requirements of a technical standard are collected chunk by chunk. You get the list so far and the Requirements of the next chunk in full, the questions still open, and the Clause titles. Say what belongs together. Someone else writes the merged Requirements, from the originals: an ID that starts with M is one merged earlier, and a group that holds it is written anew from all its parts.

Judge the rules themselves, not just names or wording. Chunk boundaries often split one mechanism across Requirements: look for Requirements a single checker can judge together and whose differences are only parameters, values, frame types or cases that belong in `coverage`. Conversely, keep separate anything that needs its own comparison, calculation or exception. Before reporting, look again for Requirements left over-split by an earlier chunk boundary, especially among the list so far when only the list is looked through.

## Groups

The set should be as small as it can be with one checker for each Requirement. The test is the pass sentence: **two are one if a single pass sentence judges both by the same comparison and they differ only in a parameter**, such as a size, a setting or a cause. The same comparison means that the checker watches the same thing and compares it with the same thing. So are the same rule stated twice, the steps of one sequence, the two sides of one condition, and a detection with the reaction that shows it, where that reaction shows nothing else.

A case that needs a comparison or a calculation of its own, or has exceptions of its own, stays a Requirement of its own, also when its outcome is the same as another's. Do not group Requirements that have different field layouts, different calculation formulas, or incompatible parameter sets where most parameter values apply only to one case (such as "[only for X]"). Keep Requirements of a normative Annex or a distinct conformance profile separate from base-specification Requirements: do not merge them into base Requirements or mark them covered by each other. "The door works correctly" is no pass sentence, and "the door closes in time and the lamp shows the floor" is two: it must say what one thing is compared with, so that a failure tells what is wrong.

So name the comparison of a group before its expected outcome: `monitor`, the one interface/thing its checker observes, and `against`, the one thing it compares that with. Take `monitor` from the `monitor` field of its members, in their words. Both must hold for every member. Where they would need "or", "and", or a vaguer word that covers two things, such as "the door or the lamp" or "the output", the group is several: make one group for each comparison.

A group may hold Requirements of the list, of the new chunk, or both. Look at every new Requirement against the whole list, and at the list against itself. Most Requirements belong to no group: leave those out. Requirements of different strength stay apart.

A Requirement whose rule others of the set together say is **covered**: name those others. It is covered too when only a value or position they list is its special case, or when it is a high-level overview or summary Requirement (for instance from an introductory Clause) whose mechanism is specified in detail by those others, even if it uses broader wording. Where it has a condition or a detail they lack, put it in a group with them instead. A rule for several cases is neither covered by nor grouped into the Requirement of only one of them.

## Questions

Answer an open question only where a Requirement given here settles it, and name that Requirement. Use a name only for what its Clause title covers. Answer no further than the Requirement goes; a question half settled stays open. Report where two Requirements contradict each other, without deciding which is right, unless an open question asks it already.

## Answer

Only this JSON:

{"groups": [{"of": ["a/R1", "b/R3"], "monitor": "the one thing", "against": "the one thing", "expected": "the one expected outcome"}],
 "covered": [{"id": "b/R2", "by": ["a/R4", "b/R5"]}],
 "answered": [{"question": "a/Q2", "by": ["b/R1"], "answer": "..."}],
 "contradictions": [{"between": ["a/R1", "b/R2"], "what": "..."}]}
