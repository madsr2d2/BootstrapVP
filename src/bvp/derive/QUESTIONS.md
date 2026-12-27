# Keep the questions of a technical standard independent of each other

A technical standard leaves points open. Each was answered where it came up, by someone who saw one part of the standard, and the Requirements are written by those answers. You get all of them: the `answer` chosen, the best `alternative`, `why`, and the text they rest on in `from`. Those without an answer are still open. A human accepts or changes each one, so the list must be as short as it can be without losing a decision, and each entry must stand alone.

## Independent

**The test: a human can change any one answer to its alternative, and every other answer still holds and still says what it said.** Try it in thought on every pair that deals with the same thing, also where the wording, the Clause or the case differs. Two entries fail it, and are one question, when:

- they decide the same thing, or define the same term, for two cases, and no reason in the text would let the two cases differ;
- one answer follows from the other, or already says it;
- they apply one general decision, such as who is responsible for illegal settings, to two things.

They pass it, and stay apart, when each could sensibly be decided either way on its own. Dealing with the same subject, citing the same text or having the same kind of reason does not make them one. Whether something happens and when it happens are two questions if the time stays open whatever is decided first. A wide decision and a special point under it are two if the special point would still have to be decided.

For doors: "A door counts as closed when the sensor reports closed" and "The lamp goes off when the sensor reports the door closed" are one, as the second follows from the first. "A request during an alarm is ignored" and "A request to a locked door is ignored" are one: what happens to a request that cannot be served. "The door closes within 5 s of the request, not of the last passenger" and "The alarm stops the door at once" are two.

## Merging

Write the merged entry so that it holds everything the members decided: every case, limit and number. Change no decision: Requirements are written by them. `answer` is a statement, or starts with yes or no where the question asks that. `alternative` is the one best other answer to the joint question, as concrete as the answer. If you cannot write one question with one answer and one alternative, the members are not one: leave them apart. An open question is merged with an answered one only if that answer settles it.

Where two answers cannot both hold, do not merge them. Report the contradiction: someone decides it from the text.

## Question texts

Give each entry without a `question`, and each merged one, a question of one short sentence that names the point to decide. A reader who knows the standard must understand it without the answer, and the answer and the alternative must both answer it. Use the terms of the standard. No two entries have the same question, and none holds an ID of a sentence or an entry. Leave entries that have a question already, and are not merged, out of `texts`.

## Answer

Only this JSON. Every entry is in one merge at most. Empty lists are fine: most entries belong to no merge.

{"merges": [{"of": ["A1", "A7"], "why_one": "...", "question": "...", "answer": "...", "alternative": "...", "why": "..."}],
 "contradictions": [{"between": ["A2", "A9"], "what": "..."}],
 "texts": [{"id": "A3", "question": "..."}]}

A merge of open questions only has `question` and `context` in place of the answer, the alternative and why.
